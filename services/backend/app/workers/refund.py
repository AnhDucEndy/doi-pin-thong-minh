"""Explicit isolated-development Refund worker; no CLI/default startup hook."""
import json
import os
from uuid import UUID

import httpx
from sqlalchemy import select, update

from app.api.payments import secret
from app.application import refund_processing as processing
from app.application.identity import DomainError, utcnow
from app.config import ConfigNotReady
from app.domain.refund_protocol import BINDING, PROTOCOL, checked, private_url, require_connected_database

KINDS = ('REFUND', 'REFUND_STATUS', 'REFUND_SEAL', 'REFUND_PERMISSION')


def provider_request(operation, payload):
    base = private_url(os.getenv('PAYMENT_MOCK_URL', 'http://127.0.0.1:8001').rstrip('/'))
    headers = {'X-Service-Key': secret('PAYMENT_SERVICE_KEY'), 'X-Refund-Protocol': PROTOCOL}
    cmd = payload['command']
    with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
        if operation in ('STATUS', 'SEAL_UNACCEPTED'):
            context = {**{k: cmd[k] for k in BINDING + ('attempt_id', 'generation')}, 'mode': operation}
            if operation == 'SEAL_UNACCEPTED':
                context['reconcile_request_id'] = payload['reconcile_request_id']
            checked('QueryContext', context)
            response = client.get(base + '/mock/v1/refunds/' + cmd['provider_key'], headers=headers,
                                  params={'context': json.dumps(context, allow_nan=False)})
        else:
            body = payload['permission'] if operation == 'REQUEST_RETRY_PERMISSION' else cmd
            checked('ProviderRefundCommand', body)
            key = body['reconcile_request_id'] if operation == 'REQUEST_RETRY_PERMISSION' else body['attempt_id']
            response = client.post(base + '/mock/v1/refunds', json=body,
                                   headers={**headers, 'Idempotency-Key': key})
        response.raise_for_status()
        return checked('ProviderResponse', response.json())


def process_one(db, identity, transport=None):
    """Internal unit of work. Public development entry is tick(), gated below."""
    transport = transport or provider_request
    box = db.table('outbox_messages')
    with db.sessions() as session:
        message = processing.assets.get_row(session, db, 'outbox_messages', identity)
    if message['kind'] not in KINDS:
        return False
    actor = None
    financial = message['kind'] == 'REFUND' and message['attempts'] == 0
    needs_authority = (message['kind'] == 'REFUND_PERMISSION' and message['attempts'] == 0) or financial
    if needs_authority and message['payload'].get('authority'):
        auth = message['payload']['authority']
        actor = {'user': {'id': UUID(auth['user_id'])}, 'session': {'id': UUID(auth['session_id'])}}
    with db.sessions.begin() as session:
        context = processing.lock_context(session, db, message['aggregate_id'], actor=actor,
            outbox_id=identity, sources=needs_authority)
        claimed = processing.claim(session, db, context, utcnow())
        if claimed is None:
            return False
        operation, payload = claimed
    # Durable marker is committed. Any exception/crash here is recovered by
    # STATUS for financial dispatch, never a second ATTEMPT_REFUND.
    try:
        response = transport(operation, payload)
    except (httpx.HTTPError, ValueError, ConfigNotReady, DomainError):
        with db.sessions.begin() as session:
            context = processing.lock_context(session, db, message['aggregate_id'])
            if context['refund']['state'] == 'PENDING':
                processing.change(session, db, context, 'UNKNOWN')
        return True
    with db.sessions.begin() as session:
        context = processing.lock_context(session, db, message['aggregate_id'], outbox_id=identity)
        try:
            if operation == 'REQUEST_RETRY_PERMISSION':
                processing.register_permission(session, db, context, response, payload)
            else:
                processing.save_result(session, db, context, response)
        except DomainError:
            # Caller transaction rolls back the result, inbox and audits. The
            # dispatch marker persists, so recovery remains query-only.
            raise
        terminal = context['refund']['state'] in ('FAILED', 'SUCCEEDED')
        if operation == 'REQUEST_RETRY_PERMISSION' or terminal:
            session.execute(update(box).where(box.c.id == identity).values(delivered_at=utcnow()))
    return True


def tick(db, *, development=False, settings=None, transport=None):
    if not development or settings is None:
        raise ConfigNotReady('CONFIG_NOT_READY')
    require_connected_database(db, settings)
    box = db.table('outbox_messages')
    with db.sessions() as session:
        ids = list(session.scalars(select(box.c.id).where(box.c.kind.in_(KINDS),
            box.c.delivered_at.is_(None), box.c.next_attempt_at <= utcnow()).order_by(box.c.created_at, box.c.id).limit(100)))
    return sum(process_one(db, identity, transport) for identity in ids)
