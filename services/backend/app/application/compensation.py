"""P8-COMP-0.1 isolated development path. Legacy Refund interlocks remain intact."""
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from sqlalchemy import insert, select, update

from app.api import compensation_schemas as dto
from app.application import recovery as r, no_delivery as nd
from app.application.identity import idempotent, utcnow, DomainError
from app.domain.compensation import verified_refund
from app.domain.recovery import canonical_hash
from app.workers.device import station_locks

PROTOCOL = 'P8-COMP-0.1'


def refuse(code='EVIDENCE_REQUIRED', status=422):
    raise DomainError(status, code)


def latest(session, db, swap_id):
    t = db.table('compensation_operations')
    return session.execute(select(t).where(t.c.swap_id == swap_id)
                           .order_by(t.c.created_at.desc(), t.c.id).limit(1)).mappings().first()


def proofs(session, db, identity):
    t = db.table('compensation_proofs')
    return session.execute(select(t).where(t.c.operation_id == identity).order_by(t.c.id)).mappings().all()


def finished(session, db, identity):
    t = db.table('compensation_finalizations')
    return session.execute(select(t).where(t.c.operation_id == identity)).mappings().first()


def lock(session, db, swap_id, actor=None):
    initial = r.assets.get_row(session, db, 'swap_transactions', swap_id)
    r.assets.station_lock(session, db, initial['station_id'])
    ops = db.table('recovery_operations'); comps = db.table('compensation_operations')
    participants = set(session.scalars(select(ops.c.created_by).where(ops.c.station_id == initial['station_id'])))
    participants.update(session.scalars(select(comps.c.created_by).where(comps.c.swap_id == swap_id)))
    participants.add(initial['customer_id'])
    if actor: participants.add(actor['user']['id'])
    station_locks(session, db, initial['station_id'], participants)
    swap = r.assets.get_row(session, db, 'swap_transactions', swap_id)
    case = r.case_for(session, db, swap_id)
    payments = db.table('payments'); refunds = db.table('refunds')
    charge = session.execute(select(payments).where(payments.c.swap_id == swap_id).with_for_update()).mappings().one()
    refund = session.execute(select(refunds).where(refunds.c.payment_id == charge['id']).with_for_update()).mappings().first()
    if refund is None: refuse('STATE_CONFLICT', 409)
    op = latest(session, db, swap_id)
    identities = {actor['session']['id']} if actor else set()
    if op:
        identities.add(op['auth_session_id'])
        for p in proofs(session, db, op['id']):
            if p['actor_user_id']:
                identities.add(UUID(p['payload']['auth_session_id']))
    tokens = {key:r.assets.get_row(session, db, 'auth_sessions', key, lock=True) for key in sorted(identities)}
    return dict(swap=swap, case=case, charge=charge, refund=refund, op=op, tokens=tokens)


def financial(session, db, c):
    attempts = db.table('refund_attempts'); events = db.table('payment_events')
    attempt = session.execute(select(attempts).where(attempts.c.refund_id == c['refund']['id'])
                              .order_by(attempts.c.generation.desc()).limit(1)).mappings().first()
    if attempt is None: refuse('REFUND_RESULT_MISMATCH',409)
    receipts = session.execute(select(events).where(events.c.refund_id == c['refund']['id'],
        events.c.processed_at.is_not(None)).order_by(events.c.created_at.desc(),events.c.id)).mappings().all()
    receipt = next((p for p in receipts if p['payload'].get('result') == 'SUCCEEDED'
                    and p['payload'].get('attempt_id') == str(attempt['id'])),None)
    if receipt is None: refuse('REFUND_RESULT_MISMATCH',409)
    boxes = db.table('outbox_messages')
    if session.scalar(select(boxes.c.id).where(boxes.c.aggregate_id == c['refund']['id'],
            boxes.c.kind.in_(['REFUND_STATUS','REFUND_SEAL','REFUND_PERMISSION']),boxes.c.delivered_at.is_(None)).limit(1)):
        refuse('RECONCILIATION_REQUIRED',409)
    return verified_refund(c['swap'],c['charge'],c['refund'],attempt,receipt,decision_at=utcnow())


def base(session, db, c):
    swap,case = c['swap'],c['case']
    if swap['state'] != 'COMPENSATING' or case['state'] == 'RESOLVED' or case['new_pin_delivered'] != 'NO':
        refuse('STATE_CONFLICT',409)
    financial(session,db,c)
    fence = nd.station_fence(session,db,swap['station_id'])
    if not fence or fence['swap_id'] != swap['id'] or fence['id'] != case['operation_id']:
        refuse('RECOVERY_FENCE_CONFLICT',409)
    if fence['context_hash'] != canonical_hash({k:v for k,v in fence['context'].items() if k != 'context_hash'}):refuse()
    certs=db.table('refund_eligibility_certificates');reds=db.table('refund_certificate_redemptions')
    rev=db.table('refund_certificate_revocations')
    cert=session.execute(select(certs).join(reds,reds.c.certificate_id==certs.c.id).where(
            reds.c.refund_id==c['refund']['id'],reds.c.payment_id==c['charge']['id'],certs.c.operation_id==fence['id'],
            ~select(rev.c.id).where(rev.c.certificate_id==certs.c.id).exists())).mappings().one_or_none()
    if not cert or cert['payload_hash']!=canonical_hash(cert['payload']):refuse()
    c['certificate']=cert['payload']
    if c['op']:
        if case['assigned_to'] != c['op']['created_by']:refuse('FORBIDDEN',403)
        ctx=c['op']['context']
        if (ctx['fence_context_hash']!=fence['context_hash'] or ctx['refund_id']!=str(c['refund']['id'])
                or ctx['case_id']!=str(case['id']) or ctx['customer_id']!=str(swap['customer_id'])
                or ctx['base_case_version']+1+len(proofs(session,db,c['op']['id']))!=case['version']):
            refuse('VERSION_CONFLICT',409)
        creator={'user':{'id':c['op']['created_by']},'session':{'id':c['op']['auth_session_id']}}
        nd.authority(session,db,creator,swap,c['tokens'],'TECHNICIAN')
    return fence


def old_external(session,db,c,returning=False):
    swap=c['swap'];old=r.assets.get_row(session,db,'batteries',swap['old_battery_id'])
    from app.application.swaps import resources
    items=resources(session,db,swap)
    if not items or not swap['consented_at'] or swap['pickup_observed_at']:refuse('RESOURCE_CONFLICT',409)
    ret,supply,_,new=items
    if (r.assets.get_row(session,db,'stations',swap['station_id'])['state']!='ACTIVE'
            or any(s['station_id']!=swap['station_id'] or s['service_state']!='ACTIVE'
                   or s['door_state']!='CLOSED' for s in (ret,supply))
            or old['family']!=new['family'] or old['family']!=swap['policy_snapshot']['battery_family']
            or new['compartment_id']!=supply['id'] or new['holder_user_id'] is not None
            or supply['observed_serial']!=new['serial'] or not supply['observed_present']):refuse('RESOURCE_CONFLICT',409)
    if returning:
        if (not swap['return_observed_at'] or old['location_kind']!='COMPARTMENT'
                or old['compartment_id']!=ret['id'] or old['holder_user_id'] is not None
                or not ret['observed_present'] or ret['observed_serial']!=old['serial']
                or not r.historical_return(session,db,swap,old)):refuse('RECONCILIATION_REQUIRED',409)
        return old
    if (swap['return_observed_at'] is not None or old['location_kind']!='CUSTOMER'
            or old['holder_user_id']!=swap['customer_id'] or old['compartment_id'] is not None):
        refuse('RECONCILIATION_REQUIRED',409)
    if ret['observed_present'] or ret['observed_serial'] or r.assets.pin_at(session,db,ret):refuse()
    events=db.table('device_events')
    history=session.execute(select(events).where(events.c.swap_id==swap['id'],
        events.c.compartment_id==swap['return_compartment_id'],events.c.kind.in_(['DOOR','PRESENCE']))).mappings().all()
    if any(e['accepted'] and e['processed_at'] and e['payload'].get('present') is True
           and e['payload'].get('observed_serial')==old['serial'] for e in history):refuse()
    return old


def operation(c,body=None):
    op=c['op']
    if op is None:refuse('RESOURCE_NOT_FOUND',404)
    if body is not None and (op['id']!=body.operation_id or op['context_hash']!=body.context_hash):
        refuse('RECOVERY_CONTEXT_MISMATCH',409)
    if canonical_hash(op['context'])!=op['context_hash']:refuse()
    if utcnow()>=op['expires_at']:refuse('RECOVERY_OPERATION_EXPIRED',409)
    if (op['context']['base_swap_version']!=c['swap']['version']
            or op['context']['refund_version']!=c['refund']['version']):refuse('VERSION_CONFLICT',409)
    return op


def snapshot(session,db,c):
    table=db.table('resource_reservations')
    old=r.assets.get_row(session,db,'batteries',c['swap']['old_battery_id'])
    return jsonable_encoder(dict(old={k:old[k] for k in ('id','location_kind','holder_user_id','compartment_id','version')},
        swap={k:c['swap'][k] for k in ('id','state','version','closed_at')},
        case={k:c['case'][k] for k in ('id','state','version','old_pin_settled','new_pin_delivered')},
        refund={k:c['refund'][k] for k in ('id','state','version')},
        holds=[dict(row) for row in session.execute(select(table.c.id,table.c.released_at).where(
            table.c.swap_id==c['swap']['id']).order_by(table.c.id)).mappings()]))


def audit(session,db,c,actor,action,before,**refs):
    session.execute(insert(db.table('audit_events')).values(id=uuid4(),actor_type='USER' if actor.get('role') else 'DEVICE',
        actor_id=str(actor['id']),aggregate_type='recovery',aggregate_id=c['case']['id'],action=action,
        before_data=before,after_data={'state':snapshot(session,db,c),'references':jsonable_encoder(refs)},correlation_id=c['swap']['id']))


def protected(request,session,actor,key,swap_id,body,status,role,execute):
    if not getattr(request.app.state,'compensation_development',False):refuse('CONFIG_NOT_READY',422)
    db=request.app.state.db; state={}
    def authorize():
        state.update(lock(session,db,swap_id,actor))
        nd.authority(session,db,actor,state['swap'],state['tokens'],role)
    return idempotent(session,db,actor['user']['id'],request.method+' '+request.url.path,key,
        body.model_dump(mode='json'),status,lambda:execute(db,state),authorize=authorize)


def display_limits(op, ps):
    """Read-only upper bound from the original evidence, never a grant."""
    observed = [t for p in ps if p['source_kind'] != 'TERMINAL_ACK'
                for t in (p['observed_at'], p['received_at'])]
    for p in ps:
        if p['source_kind'] == 'SIMULATOR':
            observed.append(datetime.fromisoformat(p['payload']['no_delivery']['observed_at']))
    return dict(expires_at=op['expires_at'],
                proof_deadline=min(op['expires_at'], min(observed) + timedelta(seconds=15)) if observed else None,
                terminal_ack=any(p['source_kind'] == 'TERMINAL_ACK' for p in ps))


def view(session,db,c,*,include_limits=False):
    op=c['op']; ps=proofs(session,db,op['id']) if op else []
    return jsonable_encoder(dict(protocol_version=PROTOCOL,case_id=c['case']['id'],swap_id=c['swap']['id'],
        version=c['case']['version'],swap_version=c['swap']['version'],refund_version=c['refund']['version'],
        operation_id=op['id'] if op else None,context_hash=op['context_hash'] if op else None,
        expires_at=op['expires_at'] if op else None,old_serial=op['context']['old_serial'] if op else None,
        returning=op['context']['returning'] if op else None,
        proofs=[dict(id=p['id'],source_kind=p['source_kind'],payload_hash=p['payload_hash'],
                     confirmed=p['payload'].get('confirm'),observed_at=p['observed_at']) for p in ps],
        state=c['case']['state'],old_pin_settled=c['case']['old_pin_settled'],new_pin_delivered=c['case']['new_pin_delivered'],
        **({'limits': display_limits(op, ps)} if include_limits and op else {})))


def record(request,session,actor,key,swap_id,body):
    def execute(db,c):
        r.assets.version(c['case'],body.expected_version)
        fence=base(session,db,c)
        if isinstance(body,dto.Begin):
            if c['case']['assigned_to']!=actor['user']['id']:refuse('FORBIDDEN',403)
            r.assets.version(c['swap'],body.swap_version);r.assets.version(c['refund'],body.refund_version)
            returning=body.action=='BEGIN_OLD_RETURN'
            old=old_external(session,db,c,returning)
            if c['op']:refuse('RECOVERY_OPERATION_ACTIVE',409)
            before=snapshot(session,db,c);now=utcnow();identity=uuid4()
            dev,_,slots,times=r.current_snapshot(session,db,c['swap'])
            now=utcnow()
            if not all(r.assets.fresh(t,now,c['swap']['policy_snapshot']) for t in times):refuse('EVENT_STALE')
            new=r.assets.get_row(session,db,'batteries',c['swap']['new_battery_id'])
            context=jsonable_encoder(dict(protocol_version=PROTOCOL,operation_id=identity,case_id=c['case']['id'],
                swap_id=swap_id,station_id=c['swap']['station_id'],device_id=dev['id'],boot_id=dev['boot_id'],
                customer_id=c['swap']['customer_id'],created_by=actor['user']['id'],refund_id=c['refund']['id'],
                refund_version=c['refund']['version'],old_battery_id=old['id'],old_serial=old['serial'],
                new_battery_id=new['id'],expected_serial=new['serial'],
                supply_compartment_id=c['swap']['supply_compartment_id'],return_compartment_id=c['swap']['return_compartment_id'],
                fence_operation_id=fence['id'],fence_context_hash=fence['context_hash'],
                base_swap_version=c['swap']['version'],base_case_version=c['case']['version'],returning=returning,
                ledger_id=c['certificate']['ledger_id'],fence_generation=c['certificate']['fence_generation'],
                created_at=now,expires_at=now+timedelta(seconds=120)))
            op=session.execute(insert(db.table('compensation_operations')).values(id=identity,swap_id=swap_id,
                case_id=c['case']['id'],refund_id=c['refund']['id'],fence_operation_id=fence['id'],created_by=actor['user']['id'],
                auth_session_id=actor['session']['id'],context=context,context_hash=canonical_hash(context),
                created_at=now,expires_at=now+timedelta(seconds=120)).returning(db.table('compensation_operations'))).mappings().one()
            c['op']=op;c['case']=r.change_case(session,db,c['case'])
            audit(session,db,c,actor['user'],'COMPENSATION_PROOF_STARTED',before,operation_id=identity)
        else:
            op=operation(c,body)
            if actor['user']['id']!=op['created_by']:refuse('FORBIDDEN',403)
            if isinstance(body,dto.Authorize):
                r.assets.version(c['swap'],body.swap_version);r.assets.version(c['refund'],body.refund_version)
                if not op['context']['returning']:refuse('STATE_CONFLICT',409)
                by=final_proof(session,db,c,actor,body,authorizing=True)
                before=snapshot(session,db,c);identity=uuid4();now=utcnow()
                deadline=min([op['expires_at']]+[t+timedelta(seconds=15) for p in by.values()
                    for t in (p['observed_at'],p['received_at'])]+[dto.Observation.model_validate(
                    by['SIMULATOR']['payload']).no_delivery.observed_at+timedelta(seconds=15)])
                payload=jsonable_encoder(dict(auth_session_id=actor['session']['id'],valid_until=deadline,
                    operation_id=op['id'],context_hash=op['context_hash'],proofs=sorted(str(p['id']) for p in by.values())))
                session.execute(insert(db.table('compensation_proofs')).values(id=identity,operation_id=op['id'],
                    source_kind='AUTHORIZATION',actor_user_id=actor['user']['id'],event_id=uuid4(),
                    observed_at=now,payload=payload,payload_hash=canonical_hash(payload)))
                c['case']=r.change_case(session,db,c['case'])
                audit(session,db,c,actor['user'],'COMPENSATION_RETURN_AUTHORIZED',before,authorization_id=identity)
            else:human(session,db,c,actor,body,'TECHNICIAN')
        nd.authority(session,db,actor,c['swap'],c['tokens'],'TECHNICIAN')
        return view(session,db,c)
    return protected(request,session,actor,key,swap_id,body,200,'TECHNICIAN',execute)


def validate_source(session,db,c,payload):
    body=dto.Observation.model_validate(payload);op=operation(c,body);ctx=op['context'];swap=c['swap']
    fence=base(session,db,c);old=old_external(session,db,c,ctx['returning'])
    q=body.no_delivery.quiescence
    if (str(q.ledger_id)!=ctx['ledger_id'] or q.fence_generation!=ctx['fence_generation']
            or q.command_digest!=c['certificate']['command_digest'] or q.service_digest!=c['certificate']['service_digest']
            or not op['created_at']<=body.no_delivery.observed_at<=body.observed_at
            or str(body.boot_id)!=c['certificate']['boot_id'] or ctx['old_battery_id']!=str(old['id'])
            or ctx['old_serial']!=old['serial'] or body.old_possession.never_accepted==ctx['returning']
            or body.return_slot_empty!=(not ctx['returning'] or bool(body.effect_count_delta))
            or body.terminal_sealed!=body.return_slot_empty):refuse()
    if body.effect_count_delta:
        by={p['source_kind']:p for p in proofs(session,db,op['id'])}
        auth=by.get('AUTHORIZATION')
        if (not ctx['returning'] or not auth or auth['id']!=body.authorization_id
                or not auth['observed_at']<=body.observed_at<datetime.fromisoformat(auth['payload']['valid_until'])
                or body.no_delivery.model_dump(mode='json')!=by['SIMULATOR']['payload']['no_delivery']
                or body.seq<=by['SIMULATOR']['payload']['seq']):refuse()
    elif body.authorization_id is not None:refuse()
    now=utcnow()
    if not body.no_delivery.observed_at<=body.observed_at<=now<body.no_delivery.observed_at+timedelta(seconds=15):
        refuse('EVENT_STALE')
    _,_,_,times=r.current_snapshot(session,db,swap)
    if any(not r.assets.fresh(t,utcnow(),swap['policy_snapshot']) for t in times):refuse('EVENT_STALE')
    if (op['fence_operation_id']!=fence['id'] or body.boot_id!=UUID(ctx['boot_id'])
            or body.device_id!=UUID(ctx['device_id']) or body.old_possession.serial!=old['serial']
            or body.old_possession.customer_id!=swap['customer_id'] or body.old_possession.swap_id!=swap['id']
            or body.no_delivery.operation_id!=op['id'] or body.no_delivery.context_hash!=op['context_hash']
            or body.seq<=body.no_delivery.seq or body.observed_at<body.no_delivery.observed_at):refuse()
    virtual={**dict(op),'base_swap_version':ctx['base_swap_version'],'consumed_at':None,'cancelled_at':None,
             'context':ctx,'context_hash':op['context_hash'],'expected_serial':ctx['expected_serial']}
    packet,dev=nd.validate_observation(session,db,swap,c['case'],virtual,body.no_delivery.model_dump(mode='json'))
    if dev['boot_id']!=body.boot_id or dev['id']!=body.device_id:refuse()
    if body.observed_at>utcnow() or any(not r.assets.fresh(t,utcnow(),swap['policy_snapshot'])
            for t in (body.observed_at,body.no_delivery.observed_at)):refuse('EVENT_STALE')
    if (packet.quiescence.fence_generation<1 or not packet.quiescence.fence_active):refuse()
    return body,dev


def human(session,db,c,actor,body,source):
    op=operation(c,body);by={p['source_kind']:p for p in proofs(session,db,op['id'])}
    prefix='POST_' if 'POST_SIMULATOR' in by else ''
    receipt=by.get(prefix+'SIMULATOR')
    if prefix+source in by:refuse('RECOVERY_ATTESTATION_EXISTS',409)
    if (not receipt or receipt['id']!=body.receipt_id or receipt['payload_hash']!=body.receipt_hash):refuse()
    if actor['user']['id']!=(op['created_by'] if source=='TECHNICIAN' else c['swap']['customer_id']):refuse('FORBIDDEN',403)
    validate_source(session,db,c,receipt['payload']);before=snapshot(session,db,c);now=utcnow()
    nd.authority(session,db,actor,c['swap'],c['tokens'],source)
    payload=body.model_dump(mode='json');payload['auth_session_id']=str(actor['session']['id'])
    identity=uuid4()
    session.execute(insert(db.table('compensation_proofs')).values(id=identity,operation_id=op['id'],source_kind=prefix+source,
        event_id=uuid4(),actor_user_id=actor['user']['id'],observed_at=now,payload=payload,payload_hash=canonical_hash(payload)))
    c['case']=r.change_case(session,db,c['case'])
    audit(session,db,c,actor['user'],'COMPENSATION_HUMAN_ATTESTED',before,operation_id=op['id'],source_kind=prefix+source,confirmed=body.confirm,proof_id=identity)
    validate_source(session,db,c,receipt['payload'])
    return identity


def confirmation(request,session,actor,key,swap_id,body):
    def execute(db,c):
        identity=human(session,db,c,actor,body,'CUSTOMER')
        return {'id':str(identity),
                'operation_id':str(c['op']['id']),'accepted':True,'confirmed':body.confirm}
    return protected(request,session,actor,key,swap_id,body,201,'CUSTOMER',execute)


def final_proof(session,db,c,actor,body,authorizing=False):
    op=operation(c,body);ps=proofs(session,db,op['id']);by={p['source_kind']:p for p in ps}
    required={'SIMULATOR','TECHNICIAN','CUSTOMER'}
    post=op['context']['returning'] and not authorizing
    if post:required.update({'AUTHORIZATION','POST_SIMULATOR','POST_CUSTOMER','POST_TECHNICIAN'})
    if set(by)!=required:refuse()
    if post:validate_source(session,db,c,by['POST_SIMULATOR']['payload'])
    validate_source(session,db,c,by['SIMULATOR']['payload'])
    now=utcnow()
    for source,p in by.items():
        if p['payload_hash']!=canonical_hash(p['payload']) or not all(r.assets.fresh(t,now,c['swap']['policy_snapshot'])
                for t in (p['observed_at'],p['received_at'])):refuse('EVENT_STALE')
        if source=='AUTHORIZATION':
            check_authorization(op,by)
            nd.authority(session,db,{'user':{'id':p['actor_user_id']},'session':{'id':UUID(p['payload']['auth_session_id'])}},
                         c['swap'],c['tokens'],'TECHNICIAN')
        elif not source.endswith('SIMULATOR'):
            receipt=by['POST_SIMULATOR' if source.startswith('POST_') else 'SIMULATOR']
            if p['payload'].get('confirm') is not True:refuse('RECONCILIATION_REQUIRED',409)
            if p['payload']['receipt_id']!=str(receipt['id']) or p['payload']['receipt_hash']!=receipt['payload_hash']:refuse()
            nd.authority(session,db,{'user':{'id':p['actor_user_id']},'session':{'id':UUID(p['payload']['auth_session_id'])}},
                         c['swap'],c['tokens'],source.removeprefix('POST_'))
    nd.authority(session,db,actor,c['swap'],c['tokens'],'TECHNICIAN')
    if actor['user']['id']!=op['created_by']:refuse('FORBIDDEN',403)
    return by


def check_authorization(op, by):
    """An authorization is specific to one exact PRE set and one operator."""
    auth=by['AUTHORIZATION']
    payload=auth['payload']
    pre=[by[name] for name in ('SIMULATOR','TECHNICIAN','CUSTOMER')]
    if (auth['actor_user_id']!=op['created_by'] or auth['payload_hash']!=canonical_hash(payload)
            or payload['operation_id']!=str(op['id']) or payload['context_hash']!=op['context_hash']
            or payload['proofs']!=sorted(str(p['id']) for p in pre)
            or any(p['payload_hash']!=canonical_hash(p['payload']) for p in pre)
            or any(p['payload'].get('confirm') is not True for p in pre[1:])):
        refuse('RECOVERY_CONTEXT_MISMATCH',409)
    until=datetime.fromisoformat(payload['valid_until'])
    if not utcnow()<until<=op['expires_at']:refuse('EVENT_STALE')


def finalize(request,session,actor,key,swap_id,body):
    def execute(db,c):
        r.assets.version(c['case'],body.expected_version);r.assets.version(c['swap'],body.swap_version)
        r.assets.version(c['refund'],body.refund_version)
        by=final_proof(session,db,c,actor,body)
        from app.application.swaps import resources
        items=resources(session,db,c['swap'])
        if not items:refuse('RESOURCE_CONFLICT',409)
        station=r.assets.get_row(session,db,'stations',c['swap']['station_id'])
        if station['state']!='ACTIVE':refuse('STATE_CONFLICT',409)
        if items[0]['service_state']!='ACTIVE' or items[1]['service_state']!='ACTIVE':refuse('RESOURCE_CONFLICT',409)
        # No new locks/HTTP follow this final current proof decision.
        before=snapshot(session,db,c)
        _,_,_,times=r.current_snapshot(session,db,c['swap'])
        final_proof(session,db,c,actor,body);now=utcnow()
        swap=c['swap'];table=db.table('swap_transactions')
        if c['op']['context']['returning']:
            old=items[2];pins=db.table('batteries');slots=db.table('compartments')
            session.execute(update(pins).where(pins.c.id==old['id']).values(location_kind='CUSTOMER',
                holder_user_id=swap['customer_id'],compartment_id=None,version=old['version']+1))
            session.execute(update(slots).where(slots.c.id==items[0]['id']).values(observed_present=False,
                observed_serial=None,observed_at=by['POST_SIMULATOR']['observed_at'],version=items[0]['version']+1))
        ops=db.table('recovery_operations')
        session.execute(update(ops).where(ops.c.id==c['op']['fence_operation_id']).values(consumed_at=now))
        c['swap']=session.execute(update(table).where(table.c.id==swap_id,table.c.version==swap['version'])
            .values(state='CLOSED_COMPENSATED',closed_at=now,version=swap['version']+1).returning(table)).mappings().one()
        holds=db.table('resource_reservations')
        released=session.execute(update(holds).where(holds.c.swap_id==swap_id,holds.c.released_at.is_(None))
                                 .values(released_at=now).returning(holds.c.id)).all()
        if len(released)!=3:refuse('RESOURCE_CONFLICT',409)
        c['case']=r.change_case(session,db,c['case'],state='RESOLVED',old_pin_settled=True,
                                new_pin_delivered='NO',resolution_note=body.resolution_note)
        terminal=jsonable_encoder(dict(protocol_version=PROTOCOL,operation_id=c['op']['id'],swap_id=swap_id,
            case_id=c['case']['id'],case_version=c['case']['version'],swap_version=c['swap']['version'],
            refund_id=c['refund']['id'],refund_version=c['refund']['version'],context_hash=c['op']['context_hash'],
            fence_operation_id=c['op']['fence_operation_id'],receipt_hash=by.get('POST_SIMULATOR',by['SIMULATOR'])['payload_hash'],
            proof_ids=sorted(str(p['id']) for p in by.values()),
            released_hold_ids=sorted(str(row[0]) for row in released),state='CLOSED_COMPENSATED'))
        session.execute(insert(db.table('compensation_finalizations')).values(operation_id=c['op']['id'],swap_id=swap_id,
            case_version=c['case']['version'],swap_version=c['swap']['version'],payload=terminal,payload_hash=canonical_hash(terminal)))
        audit(session,db,c,actor['user'],'COMPENSATION_FINALIZED',before,operation_id=c['op']['id'],
              receipt_id=by.get('POST_SIMULATOR',by['SIMULATOR'])['id'],finalization_hash=canonical_hash(terminal))
        # Audit writes can block. Recheck time-sensitive inputs before commit.
        times=list(times)+[t for p in by.values() for t in (p['observed_at'],p['received_at'])]
        times.append(dto.Observation.model_validate(by['SIMULATOR']['payload']).no_delivery.observed_at)
        decision=utcnow()
        if (decision>=c['op']['expires_at'] or decision>=min(times)+timedelta(seconds=15)
                or any(t['expires_at']<=decision for t in c['tokens'].values())
                or not all(r.assets.fresh(t,decision,swap['policy_snapshot']) for t in times)):refuse('EVENT_STALE')
        nd.authority(session,db,actor,c['swap'],c['tokens'],'TECHNICIAN')
        return view(session,db,c)
    return protected(request,session,actor,key,swap_id,body,200,'TECHNICIAN',execute)


def tasks(session,db,dev):
    if 'compensation_operations' not in db.tables:return None
    current=r.assets.get_row(session,db,'devices',dev['id'],lock=True)
    if not current['enabled'] or current['key_hash']!=dev['key_hash']:refuse('DEVICE_DISABLED',403)
    ops=db.table('compensation_operations')
    swap_ids=select(db.table('swap_transactions').c.id).where(db.table('swap_transactions').c.station_id==dev['station_id'])
    op=session.execute(select(ops).where(ops.c.swap_id.in_(swap_ids)).order_by(ops.c.created_at.desc()).limit(1)).mappings().first()
    if not op:return None
    final=finished(session,db,op['id']);ps=proofs(session,db,op['id'])
    if any(p['source_kind']=='TERMINAL_ACK' for p in ps):return None
    if op['context']['device_id']!=str(current['id']):refuse('DEVICE_STATION_FORBIDDEN',403)
    if op['context']['boot_id']!=str(current['boot_id']):refuse('RECOVERY_CONTEXT_MISMATCH',409)
    if not final and utcnow()>=op['expires_at']:return {'items':[]}
    auth=next((p for p in ps if p['source_kind']=='AUTHORIZATION'),None)
    task=dict(protocol_version=PROTOCOL,task_kind='COMPENSATION_COMMITTED' if final else 'COMPENSATION_INSPECT',
        context={**op['context'],'context_hash':op['context_hash']},finalization_hash=final['payload_hash'] if final else None,effect_allowed=False)
    if final:task['terminal']=final['payload']
    elif auth:
        if any(p['source_kind']=='POST_SIMULATOR' for p in ps):return {'items':[]}
        c=lock(session,db,op['swap_id'])
        for p in ps:
            if p['actor_user_id']:
                nd.authority(session,db,{'user':{'id':p['actor_user_id']},'session':{'id':UUID(p['payload']['auth_session_id'])}},
                    c['swap'],c['tokens'],'CUSTOMER' if p['source_kind']=='CUSTOMER' else 'TECHNICIAN')
        validate_source(session,db,c,next(p['payload'] for p in ps if p['source_kind']=='SIMULATOR'))
        check_authorization(op,{p['source_kind']:p for p in ps})
        task.update(task_kind='COMPENSATION_RETURN',authorization_id=auth['id'],valid_until=auth['payload']['valid_until'],effect_allowed=True)
    return {'items':[task]}


def receive(request,session,dev,body):
    if not getattr(request.app.state,'compensation_development',False):refuse('CONFIG_NOT_READY',422)
    db=request.app.state.db;initial=r.assets.get_row(session,db,'compensation_operations',body.operation_id)
    if initial['context']['device_id']!=str(dev['id']):refuse('DEVICE_STATION_FORBIDDEN',403)
    c=lock(session,db,initial['swap_id']);op=c['op']
    if not op or body.operation_id!=op['id'] or body.context_hash!=op['context_hash']:refuse('RECOVERY_CONTEXT_MISMATCH',409)
    key_hash=dev['key_hash'];dev=r.assets.get_row(session,db,'devices',dev['id'],lock=True)
    if not dev['enabled'] or dev['key_hash']!=key_hash:refuse('DEVICE_DISABLED',403)
    packet=body.model_dump(mode='json');hashed=canonical_hash(packet);ps=proofs(session,db,op['id'])
    source='TERMINAL_ACK' if isinstance(body,dto.TerminalAck) else 'SIMULATOR'
    if isinstance(body,dto.Observation) and body.effect_count_delta:source='POST_SIMULATOR'
    prior=next((p for p in ps if p['source_kind']==source),None)
    if prior:
        if prior['payload_hash']!=hashed:refuse('IDEMPOTENCY_CONFLICT',409)
        return {'accepted':True,'duplicate':True,'id':str(prior['id'])}
    if body.boot_id!=dev['boot_id'] or body.device_id!=dev['id']:refuse()
    if source=='TERMINAL_ACK':
        final=finished(session,db,op['id'])
        if not final or body.finalization_hash!=final['payload_hash'] or c['swap']['state']!='CLOSED_COMPENSATED':refuse()
        if (body.boot_id!=UUID(op['context']['boot_id']) or final['payload_hash']!=canonical_hash(final['payload'])
                or body.observed_at<c['swap']['closed_at']
                or (final['case_version'],final['swap_version'])!=(c['case']['version'],c['swap']['version'])
                or body.seq<=max(p['payload']['seq'] for p in ps if p['device_id'])):refuse('EVENT_OUT_OF_ORDER')
    else:validate_source(session,db,c,packet)
    now=utcnow()
    if body.observed_at>now or not r.assets.fresh(body.observed_at,now,c['swap']['policy_snapshot']):refuse('EVENT_STALE')
    identity=uuid4();before=snapshot(session,db,c)
    session.execute(insert(db.table('compensation_proofs')).values(id=identity,operation_id=op['id'],source_kind=source,
        event_id=body.event_id,device_id=dev['id'],observed_at=body.observed_at,payload=packet,payload_hash=hashed))
    if source!='TERMINAL_ACK':c['case']=r.change_case(session,db,c['case'])
    audit(session,db,c,dev,'COMPENSATION_TERMINAL_ACK' if source=='TERMINAL_ACK' else 'COMPENSATION_INSPECTION_ACCEPTED',
          before,operation_id=op['id'],receipt_id=identity)
    if source=='TERMINAL_ACK' and utcnow()>=body.observed_at+timedelta(seconds=15):
        refuse('EVENT_STALE')
    return {'accepted':True,'duplicate':False,'id':str(identity)}
