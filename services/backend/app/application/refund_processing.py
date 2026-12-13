"""B3 Refund transactions. HTTP is performed only after the caller commits.

No custody, reservation, Payment or compensation writer exists in this module.
"""
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from sqlalchemy import insert, select, update

from app.application import assets, no_delivery as nd, recovery, refund_audit
from app.application.identity import DomainError, utcnow
from app.domain.refund_protocol import BINDING, PROTOCOL, checked, fingerprint
from app.infrastructure.db import advisory_lock


def refuse(code='REFUND_RESULT_MISMATCH'):
    raise DomainError(422 if code == 'REFUND_EVIDENCE_REQUIRED' else 409, code)


def latest(session, db, refund_id):
    table = db.table('refund_attempts')
    row = session.execute(select(table).where(table.c.refund_id == refund_id)
        .order_by(table.c.generation.desc())).mappings().first()
    if row is None:
        refuse('REFUND_EVIDENCE_REQUIRED')
    return dict(row)


def lock_context(session, db, refund_id, *, actor=None, outbox_id=None, sources=False, outbox_all=False):
    initial = assets.get_row(session, db, 'refunds', refund_id)
    charge = assets.get_row(session, db, 'payments', initial['payment_id'])
    swap, case = recovery.lock_context(session, db, charge['swap_id'],
        actor['user']['id'] if actor else initial['requested_by'])
    charge = assets.get_row(session, db, 'payments', charge['id'], lock=True)
    refund = assets.get_row(session, db, 'refunds', refund_id, lock=True)
    message = assets.get_row(session, db, 'outbox_messages', outbox_id, lock=True) if outbox_id else None
    attempt = latest(session, db, refund_id)
    outboxes = None
    if outbox_all:
        box = db.table('outbox_messages')
        outboxes = [dict(row) for row in session.execute(select(box).where(box.c.aggregate_type == 'refund',
            box.c.aggregate_id == refund_id).order_by(box.c.id).with_for_update()).mappings()]
    tokens = {}
    if sources or actor:
        ops = db.table('recovery_operations');proofs = db.table('recovery_attestations')
        operation_ids = select(ops.c.id).where(ops.c.swap_id == swap['id'])
        identities = {actor['session']['id']} if actor else set()
        for proof in session.execute(select(proofs).where(proofs.c.operation_id.in_(operation_ids),
                proofs.c.source_kind.in_(('TECHNICIAN', 'CUSTOMER')))).mappings():
            try:
                identities.add(UUID(proof['payload']['auth_session_id']))
            except (KeyError, ValueError, TypeError):
                refuse('REFUND_EVIDENCE_REQUIRED')
        certs = db.table('refund_eligibility_certificates')
        identities.update(i for i in session.scalars(select(certs.c.issuer_session_id).where(
            certs.c.operation_id.in_(operation_ids))) if i is not None)
        tokens = {i: assets.get_row(session, db, 'auth_sessions', i, lock=True) for i in sorted(identities)}
        if actor:
            nd.authority(session, db, actor, swap, tokens, 'ADMIN')
    return dict(swap=dict(swap), case=dict(case), charge=dict(charge), refund=dict(refund),
                attempt=attempt, message=dict(message) if message else None, tokens=tokens, outboxes=outboxes)


def command(context):
    charge, refund, attempt = (context[k] for k in ('charge', 'refund', 'attempt'))
    value = jsonable_encoder(dict(protocol_version=PROTOCOL, command='ATTEMPT_REFUND',
        payment_id=charge['id'], refund_id=refund['id'], provider_key=refund['provider_key'],
        original_provider_reference=charge['provider_reference'], amount_minor=refund['amount_minor'],
        currency=charge['currency'], attempt_id=attempt['id'], generation=attempt['generation']))
    if attempt['generation']:
        value['retry_permit_id'] = str(attempt['permit_id'])
    return checked('ProviderRefundCommand', value)


def eligibility(session, db, context, payload):
    swap, case, charge, refund = (context[k] for k in ('swap', 'case', 'charge', 'refund'))
    try:
        certificate_id = UUID(payload['eligibility']['certificate_id'])
        operation_id = UUID(payload['eligibility']['operation_id'])
    except (KeyError, ValueError, TypeError):
        refuse('REFUND_EVIDENCE_REQUIRED')
    cert = assets.get_row(session, db, 'refund_eligibility_certificates', certificate_id)
    red = db.table('refund_certificate_redemptions');rev = db.table('refund_certificate_revocations')
    redemption = session.execute(select(red).where(red.c.certificate_id == certificate_id)).mappings().first()
    if (not redemption or redemption['refund_id'] != refund['id'] or redemption['payment_id'] != charge['id']
            or cert['payment_id'] != charge['id'] or cert['operation_id'] != operation_id
            or cert['payload_hash'] != recovery.canonical_hash(cert['payload'])
            or session.scalar(select(rev.c.id).where(rev.c.certificate_id == certificate_id))
            or not cert['validated_at'] <= utcnow() < cert['valid_until']
            or not cert['validated_at'] <= redemption['redeemed_at'] < cert['valid_until']
            or charge['state'] != 'SUCCEEDED' or not charge['verified_at'] or not charge['provider_reference']
            or charge['currency'] != 'VND' or refund['amount_minor'] != charge['amount_minor']
            or case['state'] != 'EVIDENCE_RECORDED' or case['new_pin_delivered'] != 'NO'
            or cert['payload']['case_version'] != case['version']):
        refuse('REFUND_EVIDENCE_REQUIRED')
    op = nd.operation(session, db, swap, case, operation_id)
    if cert['issued_by'] != op['created_by'] or cert['issuer_session_id'] is None:
        refuse('REFUND_EVIDENCE_REQUIRED')
    nd.authority(session, db, {'user': {'id': cert['issued_by']},
        'session': {'id': cert['issuer_session_id']}}, swap, context['tokens'], 'TECHNICIAN')
    proof, packet, dev, until = nd.certificate_proof(session, db, swap, case, op,
        context['tokens'], refund_id=refund['id'])
    if (proof['SIMULATOR']['id'] != cert['receipt_id']
            or proof['TECHNICIAN']['id'] != cert['technician_attestation_id']
            or proof['CUSTOMER']['id'] != cert['customer_attestation_id']
            or str(dev['boot_id']) != cert['payload']['boot_id']
            or str(packet.quiescence.ledger_id) != cert['payload']['ledger_id']
            or packet.quiescence.fence_generation != cert['payload']['fence_generation']
            or utcnow() >= min(cert['valid_until'], until)):
        refuse('REFUND_EVIDENCE_REQUIRED')
    return dict(certificate=cert, sources=proof, observation=packet, device=dev, operation=op)


def audit(session, db, context, action, before, **refs):
    # Provider/system result recording does not require an interactive session.
    refund = context['refund']
    safe = {k: str(v) if isinstance(v, UUID) else v for k, v in refs.items()
            if k in ('attempt_id', 'generation', 'permit_id', 'outbox_id', 'event_id', 'code')}
    session.execute(insert(db.table('audit_events')).values(id=uuid4(), actor_type='SYSTEM',
        actor_id='refund-worker', aggregate_type='refund', aggregate_id=refund['id'], action=action,
        before_data={'refund': before}, after_data={'refund': refund_audit.snapshot(session, db, refund['id']),
        'references': safe}, correlation_id=context['swap']['id']))


def change(session, db, context, state, *, reference=None):
    old = context['refund']
    before = refund_audit.snapshot(session, db, old['id'])
    values = dict(state=state, version=old['version'] + 1)
    if reference and not old['provider_reference']:
        values['provider_reference'] = reference
    if state in ('FAILED', 'SUCCEEDED'):
        values['verified_at'] = utcnow()
    else:
        values['verified_at'] = None
    table = db.table('refunds')
    new = session.execute(update(table).where(table.c.id == old['id'], table.c.version == old['version'])
        .values(**values).returning(table)).mappings().one()
    context['refund'] = dict(new)
    audit(session, db, context, 'REFUND_' + state, before, attempt_id=context['attempt']['id'],
          generation=context['attempt']['generation'])


def bind_result(session, db, context, value, *, callback=False):
    checked('RefundCallback' if callback else 'ProviderResponse', value)
    if value.get('protocol_version') != PROTOCOL:
        refuse()
    refund, charge = context['refund'], context['charge']
    if not callback and value['message_kind'] == 'RETRY_PERMISSION':
        refuse()
    generation, identity = value['generation'], UUID(value['attempt_id'])
    attempts = db.table('refund_attempts')
    attempt = session.execute(select(attempts).where(attempts.c.id == identity,
        attempts.c.refund_id == refund['id'], attempts.c.generation == generation)).mappings().first()
    if not attempt or str(value['provider_key']).lower() != str(refund['provider_key']):
        refuse()
    if value['result'] == 'NOT_FOUND':
        return dict(attempt)
    expected = dict(payment_id=charge['id'], refund_id=refund['id'], provider_key=refund['provider_key'],
        original_provider_reference=charge['provider_reference'], amount_minor=refund['amount_minor'], currency=charge['currency'])
    for key, required in expected.items():
        if callback and key == 'original_provider_reference':
            continue
        if value.get(key) != jsonable_encoder(required):
            refuse()
    reference = value.get('provider_reference')
    if not reference or refund['provider_reference'] and refund['provider_reference'] != reference:
        refuse()
    advisory_lock(session, 'refund-receipt:' + reference)
    table = db.table('refunds')
    if session.scalar(select(table.c.id).where(table.c.provider_reference == reference, table.c.id != refund['id'])):
        refuse()
    if not callback and value['result'] == 'SUCCEEDED' and (value['phase'] != 'FINAL' or value['effect_count'] != 1):
        refuse()
    if not callback and value['result'] == 'FAILED':
        receipt = value.get('no_effect_receipt')
        if (not receipt or value['phase'] != 'FINAL' or value['effect_count'] != 0
                or receipt.get('attempt_id') != str(identity) or receipt.get('generation') != generation
                or any(receipt.get(k) != value.get(k) for k in BINDING)
                or receipt.get('provider_reference') != reference):
            refuse('REFUND_EVIDENCE_REQUIRED')
        checked('NoEffectReceipt', receipt)
    return dict(attempt)


def enqueue(session, db, context, kind, payload, dedup):
    table = db.table('outbox_messages')
    prior = session.scalar(select(table.c.id).where(table.c.dedup_key == dedup))
    if prior:
        return prior
    identity = uuid4()
    session.execute(insert(table).values(id=identity, aggregate_type='refund', aggregate_id=context['refund']['id'],
        kind=kind, dedup_key=dedup, payload=jsonable_encoder(payload)))
    return identity


def query_job(session, db, context):
    identity = context['refund']['id']
    enqueue(session, db, context, 'REFUND_STATUS', {'command': command(context)},
            'refund-status:' + str(identity) + ':' + str(context['attempt']['id']))


def apply_result(session, db, context, value, *, callback=False):
    attempt = bind_result(session, db, context, value, callback=callback)
    refund = context['refund'];state = value['result']
    if attempt['generation'] < context['attempt']['generation'] or refund['state'] in ('SUCCEEDED', 'FAILED'):
        if (state in ('SUCCEEDED', 'FAILED') and state != refund['state']) or (
                attempt['generation'] < context['attempt']['generation'] and state == 'SUCCEEDED'):
            audit(session, db, context, 'REFUND_RESULT_CONFLICT', refund_audit.snapshot(session, db, refund['id']),
                attempt_id=attempt['id'], generation=attempt['generation'], code='AUTHORITATIVE_QUERY_REQUIRED')
            query_job(session, db, context)
        return
    if refund['state'] == 'REQUESTED':
        change(session, db, context, 'PENDING')
    target = state if state in ('FAILED', 'SUCCEEDED') else 'UNKNOWN'
    if context['refund']['state'] == 'UNKNOWN' and target == 'UNKNOWN':
        return
    change(session, db, context, target, reference=value.get('provider_reference'))
    if target in ('FAILED', 'SUCCEEDED'):
        box = db.table('outbox_messages')
        session.execute(update(box).where(box.c.aggregate_id == refund['id'], box.c.kind == 'REFUND',
            box.c.payload['command']['attempt_id'].as_string() == str(attempt['id'])).values(delivered_at=utcnow()))


def receive(session, db, value, *, legacy=False):
    checked('LegacyRefundCallback' if legacy else 'RefundCallback', value)
    identity = value['provider_event_id']
    advisory_lock(session, 'payment-event:' + identity)
    events = db.table('payment_events');hashed = fingerprint(value)
    prior = session.execute(select(events).where(events.c.provider_event_id == identity)).mappings().first()
    if prior:
        if prior['payload_hash'] != hashed:
            refuse('EVENT_ID_CONFLICT')
        return {'accepted': True, 'duplicate': True}
    context = lock_context(session, db, UUID(value['refund_id']))
    if legacy:
        if context['attempt']['generation'] != 0:
            refuse()
        value = {**value, 'protocol_version': PROTOCOL, 'attempt_id': str(context['attempt']['id']), 'generation': 0}
    bind_result(session, db, context, value, callback=True)
    # Apply and processed_at commit with inbox and audit. Bad receipts cannot
    # poison an accepted inbox; any UNIQUE/savepoint error rolls back the request.
    apply_result(session, db, context, value, callback=True)
    session.execute(insert(events).values(id=uuid4(), provider_event_id=identity, payment_id=context['charge']['id'],
        refund_id=context['refund']['id'], payload_hash=hashed, payload=value, processed_at=utcnow()))
    return {'accepted': True, 'duplicate': False}


def save_result(session, db, context, value):
    bind_result(session, db, context, value)
    events = db.table('payment_events');hashed = fingerprint(value);identity = 'refund-result:' + hashed
    if not session.scalar(select(events.c.id).where(events.c.provider_event_id == identity)):
        session.execute(insert(events).values(id=uuid4(), provider_event_id=identity, payment_id=context['charge']['id'],
            refund_id=context['refund']['id'], payload_hash=hashed, payload=value, processed_at=utcnow()))
    apply_result(session, db, context, value)


def claim(session, db, context, now):
    message = context['message'];refund = context['refund'];attempt = context['attempt']
    if message['aggregate_id'] != refund['id'] or message['aggregate_type'] != 'refund':
        refuse()
    if message['delivered_at'] or message['next_attempt_at'] > now:
        return None
    payload = message['payload'];expected = command(context)
    if payload['command'] != expected:
        refuse('IDEMPOTENCY_CONFLICT')
    operation = 'STATUS'
    if message['kind'] == 'REFUND' and message['attempts'] == 0:
        if refund['state'] not in ('REQUESTED', 'FAILED'):
            refuse('STATE_CONFLICT')
        if payload.get('authority'):
            auth = payload['authority']
            nd.authority(session, db, {'user': {'id': UUID(auth['user_id'])},
                'session': {'id': UUID(auth['session_id'])}}, context['swap'], context['tokens'], 'ADMIN')
            if auth['refund_version'] != refund['version']:
                refuse('VERSION_CONFLICT')
        eligibility(session, db, context, payload)
        if attempt['generation']:
            permits = db.table('refund_retry_permissions')
            permit = assets.get_row(session, db, 'refund_retry_permissions', attempt['permit_id'])
            grant = permit['payload']
            auth = payload['authority']
            actor = {'user': {'id': UUID(auth['user_id'])}, 'session': {'id': UUID(auth['session_id'])}}
            nd.authority(session, db, actor, context['swap'], context['tokens'], 'ADMIN')
            if auth['refund_version'] != refund['version']:
                refuse('VERSION_CONFLICT')
            checked('RetryPermit', grant)
            if (permit['payload_hash'] != fingerprint(grant) or permit['attempt_id'] != attempt['id']
                    or permit['refund_id'] != refund['id'] or permit['generation'] != attempt['generation']
                    or grant['attempt_id'] != str(attempt['id']) or grant['permit_id'] != str(permit['id'])
                    or grant['generation'] != attempt['generation']
                    or any(grant[k] != expected[k] for k in BINDING)
                    or datetime.fromisoformat(grant['issued_at'].replace('Z', '+00:00')) != permit['issued_at']
                    or datetime.fromisoformat(grant['expires_at'].replace('Z', '+00:00')) != permit['expires_at']
                    or not permit['issued_at'] <= utcnow() < permit['expires_at']):
                refuse('REFUND_PERMIT_EXPIRED')
            session.execute(insert(db.table('refund_permit_redemptions')).values(
                permit_id=permit['id'], attempt_id=attempt['id'], redeemed_at=utcnow()))
            audit(session, db, context, 'REFUND_PERMIT_CONSUMED', refund_audit.snapshot(session, db, refund['id']),
                permit_id=permit['id'], attempt_id=attempt['id'], generation=attempt['generation'])
        change(session, db, context, 'PENDING')
        eligibility(session, db, context, payload)  # Final guards after audit/storage work, before commit/HTTP.
        operation = 'ATTEMPT_REFUND'
    elif message['kind'] == 'REFUND_SEAL':
        operation = 'SEAL_UNACCEPTED'  # Immutable query-only authority, never permission.
    elif message['kind'] == 'REFUND_PERMISSION':
        # This command is replay-safe across a lost grant response. It cannot
        # perform a financial effect. Registration revalidates the Admin decision.
        if message['attempts'] == 0:
            if refund['state'] != 'FAILED' or payload['authority']['refund_version'] != refund['version']:
                refuse('REFUND_RETRY_NOT_AUTHORIZED')
            eligibility(session, db, context, payload)
        operation = 'REQUEST_RETRY_PERMISSION'
    elif refund['state'] == 'PENDING':
        change(session, db, context, 'UNKNOWN')
    session.execute(update(db.table('outbox_messages')).where(db.table('outbox_messages').c.id == message['id']).values(
        attempts=message['attempts'] + 1, next_attempt_at=now + timedelta(seconds=5)))
    return operation, dict(payload)


def register_permission(session, db, context, response, payload):
    checked('PermitResponse', response)
    if response['message_kind'] != 'RETRY_PERMISSION':
        refuse()
    grant = response['permit'];checked('RetryPermit', grant)
    expected = command(context);auth = payload['authority'];refund = context['refund']
    if (refund['state'] != 'FAILED' or auth['refund_version'] != refund['version']
            or grant['prior_attempt_id'] != expected['attempt_id'] or grant['prior_generation'] != expected['generation']
            or grant['generation'] != expected['generation'] + 1 or grant['attempt_id'] == grant['prior_attempt_id']
            or any(grant[k] != expected[k] for k in BINDING)
            or grant['no_effect_receipt']['receipt_id'] != payload['permission']['no_effect_receipt_id']
            or grant['no_effect_receipt'] != payload['denial_receipt']
            or any(grant['no_effect_receipt'][k] != expected[k] for k in BINDING)
            or grant['no_effect_receipt']['attempt_id'] != expected['attempt_id']
            or grant['no_effect_receipt']['generation'] != expected['generation']):
        refuse('REFUND_RETRY_NOT_AUTHORIZED')
    issued, expires = (datetime.fromisoformat(grant[k].replace('Z', '+00:00')) for k in ('issued_at', 'expires_at'))
    if (expires - issued).total_seconds() != 15 or issued > utcnow():
        refuse('REFUND_RETRY_NOT_AUTHORIZED')
    actor = {'user': {'id': UUID(auth['user_id'])}, 'session': {'id': UUID(auth['session_id'])}}
    permits = db.table('refund_retry_permissions');identity = UUID(grant['permit_id'])
    session.execute(insert(permits).values(id=identity, refund_id=refund['id'],
        prior_attempt_id=UUID(grant['prior_attempt_id']), prior_generation=grant['prior_generation'],
        attempt_id=UUID(grant['attempt_id']), generation=grant['generation'], issued_at=issued, expires_at=expires,
        payload=grant, payload_hash=fingerprint(grant)))
    session.execute(insert(db.table('refund_attempts')).values(id=UUID(grant['attempt_id']), refund_id=refund['id'],
        generation=grant['generation'], permit_id=identity))
    context['attempt'] = latest(session, db, refund['id'])
    audit(session, db, context, 'REFUND_PERMISSION_REGISTERED', refund_audit.snapshot(session, db, refund['id']),
          permit_id=identity, attempt_id=UUID(grant['attempt_id']), generation=grant['generation'])
    # An authenticated canonical grant is a durable fact even after expiry or
    # logout. Persist it so an explicit later reconcile can seal the RESERVED
    # attempt. Recording facts is not financial dispatch authorization.
    try:
        if utcnow() >= expires:
            refuse('REFUND_PERMIT_EXPIRED')
        authorized = lock_context(session, db, refund['id'], actor=actor, sources=True)
        nd.authority(session, db, actor, authorized['swap'], authorized['tokens'], 'ADMIN')
        eligibility(session, db, authorized, payload)
        if utcnow() >= expires:
            refuse('REFUND_PERMIT_EXPIRED')
    except DomainError as error:
        audit(session, db, context, 'REFUND_DISPATCH_BLOCKED', refund_audit.snapshot(session, db, refund['id']),
              permit_id=identity, attempt_id=UUID(grant['attempt_id']), code=error.code)
        return
    dispatch = {'command': command(context), 'eligibility': payload['eligibility'], 'authority': auth}
    enqueue(session, db, context, 'REFUND', dispatch, 'refund:' + str(refund['id']) + ':attempt:' + grant['attempt_id'])


def refresh_eligibility(session, db, context, actor, original):
    """Explicit Admin decision only. New redemption, never edit old source/job.

    The station/Refund/outbox/session locks are already held. The existing
    mandatory eligibility guard runs after INSERT and again before API commit;
    any failure rolls the redemption/version/audits/jobs back together.
    """
    refund, case, charge = (context[k] for k in ('refund', 'case', 'charge'))
    previous = original['payload']['eligibility']
    if str(case['operation_id']) == previous['operation_id']:
        return previous, False  # Existing B3 decision/query semantics are unchanged.
    certs = db.table('refund_eligibility_certificates')
    cert = session.execute(select(certs).where(certs.c.operation_id == case['operation_id'],
        certs.c.payment_id == charge['id'])).mappings().one_or_none()
    if cert is None:
        if refund['state'] == 'UNKNOWN':
            return previous, False  # Financial query is not physical authorization.
        refuse('REFUND_EVIDENCE_REQUIRED')
    current = {'certificate_id': str(cert['id']), 'operation_id': str(cert['operation_id'])}
    if current == previous:
        return current, False
    if context.get('outboxes') is None:
        refuse('REFUND_EVIDENCE_REQUIRED')
    red = db.table('refund_certificate_redemptions')
    existing = session.execute(select(red).where(red.c.certificate_id == cert['id'])).mappings().first()
    if existing:
        if existing['refund_id'] != refund['id'] or existing['payment_id'] != charge['id']:
            refuse()
        return current, False
    if any(row['kind'] == 'REFUND_PERMISSION' and row['attempts'] > 0 and not row['delivered_at']
           for row in context['outboxes']):
        refuse('REFUND_RETRY_NOT_AUTHORIZED')  # Resolve the exact outstanding grant first.
    if refund['state'] == 'REQUESTED' and (context['attempt']['generation'] != 0 or any(
            row['kind'] == 'REFUND' and row['attempts'] > 0 for row in context['outboxes'])):
        refuse('REFUND_RETRY_NOT_AUTHORIZED')
    revocations = db.table('refund_certificate_revocations')
    if (session.scalar(select(revocations.c.id).where(revocations.c.certificate_id == cert['id']))
            or cert['payload_hash'] != recovery.canonical_hash(cert['payload'])
            or not cert['validated_at'] <= utcnow() < cert['valid_until']
            or cert['issued_by'] is None or cert['issuer_session_id'] is None):
        refuse('REFUND_EVIDENCE_REQUIRED')
    # A replacement must descend from this intent's original readonly fence.
    parent_id = UUID(previous['operation_id']);op = nd.operation(session, db,
        context['swap'], case, cert['operation_id']);seen = set()
    while op['id'] != parent_id:
        if op['id'] in seen or not op['supersedes_id']:
            refuse('RECOVERY_CONTEXT_MISMATCH')
        seen.add(op['id'])
        parent = assets.get_row(session, db, 'recovery_operations', op['supersedes_id'])
        if (parent['protocol_version'] != '0.3' or parent['purpose'] != 'VERIFY_NO_DELIVERY'
                or any(parent[k] != op[k] for k in ('case_id', 'swap_id', 'station_id', 'customer_id'))
                or op['context'].get('predecessor_id') != str(parent['id'])
                or op['context'].get('predecessor_context_hash') != parent['context_hash']):
            refuse('RECOVERY_CONTEXT_MISMATCH')
        op = parent
    before_refund = refund_audit.snapshot(session, db, refund['id'])
    before_recovery = nd.audit_snapshot(session, db, case)
    session.execute(insert(red).values(certificate_id=cert['id'], refund_id=refund['id'],
        payment_id=charge['id'], redeemed_at=utcnow()))
    proven = eligibility(session, db, context, {'eligibility': current})
    # The replacement certificate must bind every actual current source fact,
    # not merely a valid hash or a matching NO flag. Existing dispatch checks
    # still run independently when the resulting job is claimed.
    source, packet, dev, operation = (proven[k] for k in ('sources', 'observation', 'device', 'operation'))
    if proven['certificate']['id'] != cert['id'] or proven['certificate']['payload_hash'] != cert['payload_hash']:
        refuse('REFUND_EVIDENCE_REQUIRED')
    expected = dict(protocol_version='0.3', certificate_id=cert['id'], operation_id=operation['id'],
        context_hash=operation['context_hash'], case_id=case['id'], case_version=case['version'],
        swap_id=context['swap']['id'], swap_version=operation['base_swap_version'], payment_id=charge['id'],
        station_id=context['swap']['station_id'], device_id=dev['id'], boot_id=dev['boot_id'],
        serial=operation['expected_serial'], receipt_id=source['SIMULATOR']['id'],
        receipt_hash=source['SIMULATOR']['payload_hash'], technician_attestation_id=source['TECHNICIAN']['id'],
        customer_attestation_id=source['CUSTOMER']['id'], ledger_id=packet.quiescence.ledger_id,
        fence_generation=packet.quiescence.fence_generation, command_digest=packet.quiescence.command_digest,
        service_digest=packet.quiescence.service_digest, new_pin_delivered='NO', effect_count_delta=0)
    if any(cert['payload'].get(key) != jsonable_encoder(value) for key, value in expected.items()):
        refuse('REFUND_EVIDENCE_REQUIRED')
    table = db.table('refunds')
    updated = session.execute(update(table).where(table.c.id == refund['id'], table.c.version == refund['version'])
        .values(version=refund['version'] + 1).returning(table)).mappings().one()
    context['refund'] = dict(updated)  # No state/reference/verified_at/money mutation.
    for row in context['outboxes']:
        if row['kind'] in ('REFUND', 'REFUND_PERMISSION') and row['attempts'] == 0 and not row['delivered_at']:
            box = db.table('outbox_messages')
            session.execute(update(box).where(box.c.id == row['id']).values(delivered_at=utcnow()))
            refund_audit.record(session, db, actor['user']['id'], 'REFUND_JOB_SUPERSEDED', refund['id'],
                before=refund_audit.snapshot(session, db, refund['id']), correlation_id=context['swap']['id'],
                references={'outbox_id': row['id'], 'certificate_id': cert['id']})
    refund_audit.record(session, db, actor['user']['id'], 'REFUND_ELIGIBILITY_REFRESHED', refund['id'],
        before=before_refund, correlation_id=context['swap']['id'], references={
            'certificate_id': cert['id'], 'operation_id': cert['operation_id'], 'attempt_id': context['attempt']['id']})
    user = nd.authority(session, db, actor, context['swap'], context['tokens'], 'ADMIN')
    nd.audit(session, db, user, case, 'ND_CERTIFICATE_REDEEMED', before_recovery,
        certificate_id=cert['id'], operation_id=cert['operation_id'], refund_id=refund['id'])
    return current, True


def reconcile(session, db, context, actor, body):
    refund = context['refund'];assets.version(refund, body.expected_version)
    nd.authority(session, db, actor, context['swap'], context['tokens'], 'ADMIN')
    if refund['state'] not in ('REQUESTED', 'UNKNOWN', 'FAILED'):
        refuse('STATE_CONFLICT')
    cmd = command(context);identity = uuid4();operation = 'REFUND_SEAL'
    box = db.table('outbox_messages')
    original = session.execute(select(box).where(box.c.aggregate_id == refund['id'], box.c.kind == 'REFUND')
        .order_by(box.c.created_at, box.c.id)).mappings().first()
    if not original:
        refuse('REFUND_EVIDENCE_REQUIRED')
    reference, refreshed = refresh_eligibility(session, db, context, actor, original)
    refund = context['refund']
    if refund['state'] == 'REQUESTED' and not refreshed:
        refuse('STATE_CONFLICT')
    payload = dict(command=cmd, reconcile_request_id=str(identity), eligibility=reference,
        authority={'user_id': str(actor['user']['id']), 'session_id': str(actor['session']['id']),
                   'refund_version': refund['version']})
    if refund['state'] == 'REQUESTED':
        operation = 'REFUND'  # Same never-dispatched generation0, same provider idempotency.
    if refund['state'] == 'FAILED':
        # A callback FAILED alone cannot authorize a retry: obtain the exact
        # authoritative denial receipt through query before a later Admin decision.
        events = db.table('payment_events')
        receipts = session.execute(select(events.c.payload).where(events.c.refund_id == refund['id'])).scalars().all()
        result = next((p for p in receipts if p.get('attempt_id') == cmd['attempt_id'] and p.get('no_effect_receipt')), None)
        if result:
            bind_result(session, db, context, result)
            eligibility(session, db, context, payload)
            receipt = result['no_effect_receipt']
            payload['denial_receipt'] = receipt
            payload['permission'] = checked('ProviderRefundCommand', {**{k: cmd[k] for k in BINDING},
                'protocol_version': PROTOCOL, 'command': 'REQUEST_RETRY_PERMISSION', 'reconcile_request_id': str(identity),
                'prior_attempt_id': cmd['attempt_id'], 'prior_generation': cmd['generation'],
                'no_effect_receipt_id': receipt['receipt_id']})
            operation = 'REFUND_PERMISSION'
    outbox_id = enqueue(session, db, context, operation, payload, 'refund-reconcile:' + str(identity))
    audit(session, db, context, 'REFUND_RECONCILE_AUTHORIZED', refund_audit.snapshot(session, db, refund['id']),
          outbox_id=outbox_id, attempt_id=context['attempt']['id'], generation=context['attempt']['generation'])
    if refreshed:
        nd.authority(session, db, actor, context['swap'], context['tokens'], 'ADMIN')
        eligibility(session, db, context, payload)
    return dict(refund)


def protected_reconcile(request, session, actor, key, refund_id, body):
    from app.application.identity import idempotent
    db = request.app.state.db;state = {}
    def authorize():
        state['context'] = lock_context(session, db, refund_id, actor=actor, sources=True, outbox_all=True)
    return idempotent(session, db, actor['user']['id'], request.method + ' ' + request.url.path,
        key, body.model_dump(mode='json'), 202,
        lambda: reconcile(session, db, state['context'], actor, body), authorize=authorize)
