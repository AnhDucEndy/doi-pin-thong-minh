"""Opt-in private Refund provider. No Backend dispatch or asset transitions.

One SQLite writer protects charge binding, master, attempts, denials and permits.
A persisted PREPARED attempt can only finish in its original handler; queries
and duplicate POSTs never resume it. Terminal effect/receipt/callback are atomic.
"""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import sqlite3
import time
from uuid import UUID, NAMESPACE_URL, uuid4, uuid5

from fastapi import Depends, Header, Query
from jsonschema import Draft202012Validator, FormatChecker

from app.application.identity import DomainError
from app.config import ROOT

PROTOCOL = 'P8-REF-0.1'
SCENARIOS = frozenset(('success', 'failure', 'timeout', 'lost-response', 'delayed', 'crash-after-prepare'))
BINDING = ('payment_id', 'refund_id', 'provider_key', 'original_provider_reference', 'amount_minor', 'currency')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def refuse(code='REFUND_ATTEMPT_CONFLICT', status=409):
    raise DomainError(status, code)


@lru_cache(maxsize=None)
def validator(name):
    bundle = json.loads((ROOT/'docs/implementation-contracts/P8-REF-0.1/contract.schema.json').read_text(encoding='utf-8-sig'))
    return Draft202012Validator({'$defs': bundle['$defs'], '$ref': '#/$defs/'+name}, format_checker=FormatChecker())


def validated(name, value):
    if not validator(name).is_valid(value):
        refuse('VALIDATION_ERROR', 422)
    result = dict(value)
    # JSON Schema accepts integral JSON numbers; normalize them and UUID spelling.
    for key in ('payment_id', 'refund_id', 'provider_key', 'attempt_id', 'retry_permit_id',
                'reconcile_request_id', 'prior_attempt_id', 'no_effect_receipt_id'):
        if key in result:
            result[key] = str(UUID(result[key]))
    for key in ('amount_minor', 'generation', 'prior_generation'):
        if key in result:
            result[key] = int(result[key])
    return result


def stamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


class RefundLedger:
    def __init__(self, charges, scenario='success', delay=2):
        if scenario not in SCENARIOS or delay < 0:
            raise ValueError('Invalid Refund simulation scenario')
        self.charges, self.scenario, self.delay = charges, scenario, delay
        with closing(self.connect()) as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS refund_masters (
              provider_key TEXT PRIMARY KEY, payment_id TEXT NOT NULL UNIQUE REFERENCES charges(payment_id),
              refund_id TEXT NOT NULL UNIQUE, original_provider_reference TEXT NOT NULL,
              amount_minor INTEGER NOT NULL CHECK(amount_minor>0), currency TEXT NOT NULL CHECK(currency='VND'),
              mode TEXT NOT NULL CHECK(mode IN ('BASELINE','VERSIONED')), reference TEXT NOT NULL UNIQUE,
              current_generation INTEGER NOT NULL CHECK(current_generation>=0),
              effect_count INTEGER NOT NULL DEFAULT 0 CHECK(effect_count IN (0,1)),
              result TEXT NOT NULL CHECK(result IN ('PENDING','UNKNOWN','FAILED','SUCCEEDED')));
            CREATE TABLE IF NOT EXISTS refund_attempts (
              attempt_id TEXT PRIMARY KEY, provider_key TEXT NOT NULL REFERENCES refund_masters(provider_key),
              generation INTEGER NOT NULL CHECK(generation>=0),
              phase TEXT NOT NULL CHECK(phase IN ('RESERVED','PREPARED','UNKNOWN','FINAL')),
              result TEXT NOT NULL, effect_count INTEGER NOT NULL DEFAULT 0 CHECK(effect_count IN (0,1)),
              denied INTEGER NOT NULL DEFAULT 0 CHECK(denied IN (0,1)), permit_id TEXT,
              owner_token TEXT, receipt TEXT, UNIQUE(provider_key,generation));
            CREATE TABLE IF NOT EXISTS refund_permits (
              permit_id TEXT PRIMARY KEY, provider_key TEXT NOT NULL REFERENCES refund_masters(provider_key),
              generation INTEGER NOT NULL, attempt_id TEXT NOT NULL UNIQUE REFERENCES refund_attempts(attempt_id),
              issued_at REAL NOT NULL, expires_at REAL NOT NULL, consumed_at REAL, grant_body TEXT NOT NULL,
              UNIQUE(provider_key,generation));
            CREATE TABLE IF NOT EXISTS refund_http_requests (
              request_id TEXT PRIMARY KEY, request_hash TEXT NOT NULL, provider_key TEXT NOT NULL,
              attempt_id TEXT, response TEXT);
            CREATE TABLE IF NOT EXISTS refund_journal (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, provider_key TEXT NOT NULL,
              attempt_id TEXT, kind TEXT NOT NULL, payload TEXT NOT NULL, previous_hash TEXT NOT NULL,
              hash TEXT NOT NULL UNIQUE);
            CREATE TABLE IF NOT EXISTS refund_callback_events (
              provider_event_id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL UNIQUE,
              payload TEXT NOT NULL, created_at REAL NOT NULL);
            ''')

    def connect(self):
        c = self.charges.connect()
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA synchronous=FULL')
        return c

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()

    def journal(self, c, master, attempt, kind, payload):
        previous = c.execute('SELECT hash FROM refund_journal WHERE provider_key=? ORDER BY seq DESC LIMIT 1',
                             (master['provider_key'],)).fetchone()
        previous = previous[0] if previous else '0'*64
        value = dict(provider_key=master['provider_key'], attempt_id=attempt, kind=kind,
                     payload=payload, previous_hash=previous)
        hashed = digest(value)
        c.execute('INSERT INTO refund_journal(provider_key,attempt_id,kind,payload,previous_hash,hash) VALUES (?,?,?,?,?,?)',
                  (master['provider_key'], attempt, kind, canonical(payload), previous, hashed))
        return hashed

    def charge_binding(self, c, body):
        row = c.execute('SELECT * FROM charges WHERE payment_id=?', (body['payment_id'],)).fetchone()
        if not row or row['result'] != 'SUCCEEDED' or row['reference'] != body['original_provider_reference'] \
                or row['amount'] != body['amount_minor'] or row['currency'] != body['currency'] or row['currency'] != 'VND':
            refuse('REFUND_RESULT_MISMATCH')

    def master(self, c, body, mode, create=False):
        self.charge_binding(c, body)
        row = c.execute('SELECT * FROM refund_masters WHERE provider_key=?', (body['provider_key'],)).fetchone()
        if row:
            if any(row[k] != body[k] for k in BINDING) or (mode is not None and row['mode'] != mode):
                refuse('IDEMPOTENCY_CONFLICT')
            return row
        if c.execute('SELECT 1 FROM refund_masters WHERE payment_id=? OR refund_id=?',
                     (body['payment_id'], body['refund_id'])).fetchone():
            refuse('RESOURCE_CONFLICT')
        if not create:
            return None
        c.execute('''INSERT INTO refund_masters(provider_key,payment_id,refund_id,original_provider_reference,
            amount_minor,currency,mode,reference,current_generation,result) VALUES (?,?,?,?,?,?,?,?,0,'UNKNOWN')''',
            tuple(body[k] for k in BINDING[2:3]+BINDING[:2]+BINDING[3:]) + (mode, 'mock-refund-'+uuid4().hex))
        return c.execute('SELECT * FROM refund_masters WHERE provider_key=?', (body['provider_key'],)).fetchone()

    def attempt(self, c, master, identity, generation):
        row = c.execute('SELECT * FROM refund_attempts WHERE attempt_id=?', (identity,)).fetchone()
        slot = c.execute('SELECT attempt_id FROM refund_attempts WHERE provider_key=? AND generation=?',
                         (master['provider_key'], generation)).fetchone()
        if row and (row['provider_key'] != master['provider_key'] or row['generation'] != generation) \
                or slot and slot[0] != identity:
            refuse()
        return row

    def reserve(self, c, master, identity, generation, permit=None):
        if c.execute('SELECT 1 FROM refund_attempts WHERE attempt_id=?', (identity,)).fetchone():
            refuse()
        c.execute("INSERT INTO refund_attempts(attempt_id,provider_key,generation,phase,result,permit_id) VALUES (?,?,?,'RESERVED','UNKNOWN',?)",
                  (identity, master['provider_key'], generation, permit))
        return self.attempt(c, master, identity, generation)

    def callback(self, c, master, attempt, result):
        event = dict(provider_event_id=str(uuid4()), payment_id=master['payment_id'], refund_id=master['refund_id'],
                     provider_key=master['provider_key'], provider_reference=master['reference'],
                     result=result, amount_minor=master['amount_minor'], currency=master['currency'])
        if master['mode'] == 'VERSIONED':
            event.update(protocol_version=PROTOCOL, attempt_id=attempt['attempt_id'], generation=attempt['generation'])
        c.execute('INSERT INTO refund_callback_events VALUES (?,?,?,?)',
                  (event['provider_event_id'], attempt['attempt_id'], canonical(event), time.time()))

    def deny(self, c, master, attempt, reason):
        if master['effect_count'] or attempt['phase'] != 'RESERVED':
            refuse('REFUND_RETRY_NOT_AUTHORIZED')
        receipt = {k: master[k] for k in BINDING}
        receipt.update(attempt_id=attempt['attempt_id'], generation=attempt['generation'], receipt_id=str(uuid4()),
                       provider_reference=master['reference'], result='FAILED', journal_state='NEVER_PREPARED',
                       cumulative_effect_count=0, attempt_durably_denied=True, sealed_at=stamp(time.time()))
        receipt['journal_hash'] = self.journal(c, master, attempt['attempt_id'], 'DENIED',
            dict(receipt_id=receipt['receipt_id'], generation=attempt['generation'], reason=reason))
        c.execute("UPDATE refund_attempts SET phase='FINAL',result='FAILED',denied=1,receipt=? WHERE attempt_id=?",
                  (canonical(receipt), attempt['attempt_id']))
        c.execute("UPDATE refund_masters SET result='FAILED' WHERE provider_key=?", (master['provider_key'],))
        self.callback(c, master, attempt, 'FAILED')
        return receipt

    def result(self, master, attempt):
        value = {k: master[k] for k in BINDING}
        phase, result = attempt['phase'], attempt['result']
        if phase == 'PREPARED':
            # No query/replayed POST is authority to complete a PREPARED effect.
            phase, result = 'UNKNOWN', 'UNKNOWN'
        value.update(protocol_version=PROTOCOL, message_kind='ATTEMPT_RESULT',
                     attempt_id=attempt['attempt_id'], generation=attempt['generation'],
                     provider_reference=master['reference'], result=result, phase=phase,
                     effect_count=attempt['effect_count'])
        if attempt['receipt']:
            value['no_effect_receipt'] = json.loads(attempt['receipt'])
        if attempt['permit_id']:
            value['permit_id'] = attempt['permit_id']
        return value

    def summary(self, master, key):
        return dict(provider_key=key, provider_reference=master['reference'] if master else None,
                    result=master['result'] if master else 'NOT_FOUND',
                    amount_minor=master['amount_minor'] if master else None, currency=master['currency'] if master else None)

    def request(self, c, key, body):
        hashed = digest(body)
        row = c.execute('SELECT * FROM refund_http_requests WHERE request_id=?', (key,)).fetchone()
        if row and row['request_hash'] != hashed:
            refuse('IDEMPOTENCY_CONFLICT')
        return row, hashed

    def permit(self, c, master, body):
        if master['mode'] != 'VERSIONED' or master['effect_count'] or master['result'] != 'FAILED' \
                or master['current_generation'] != body['prior_generation']:
            refuse('REFUND_RETRY_NOT_AUTHORIZED')
        prior = self.attempt(c, master, body['prior_attempt_id'], body['prior_generation'])
        if not prior or prior['phase'] != 'FINAL' or prior['result'] != 'FAILED' or not prior['denied'] or not prior['receipt']:
            refuse('REFUND_RETRY_NOT_AUTHORIZED')
        receipt = json.loads(prior['receipt'])
        marker = c.execute("SELECT * FROM refund_journal WHERE provider_key=? AND attempt_id=? AND hash=? AND kind='DENIED'",
            (master['provider_key'], prior['attempt_id'], receipt.get('journal_hash'))).fetchone()
        if not validator('NoEffectReceipt').is_valid(receipt) or not marker \
                or json.loads(marker['payload']).get('receipt_id') != receipt['receipt_id'] \
                or digest(dict(provider_key=marker['provider_key'], attempt_id=marker['attempt_id'], kind=marker['kind'],
                    payload=json.loads(marker['payload']), previous_hash=marker['previous_hash'])) != receipt['journal_hash'] \
                or receipt['receipt_id'] != body['no_effect_receipt_id'] \
                or receipt['provider_reference'] != master['reference'] or prior['effect_count'] != 0 \
                or any(receipt[k] != master[k] for k in BINDING) \
                or receipt['attempt_id'] != prior['attempt_id'] or receipt['generation'] != prior['generation']:
            refuse('REFUND_RETRY_NOT_AUTHORIZED')
        identity, permit, now = str(uuid4()), str(uuid4()), time.time()
        generation = prior['generation']+1
        grant = {k: master[k] for k in BINDING}
        grant.update(permit_id=permit, prior_attempt_id=prior['attempt_id'], prior_generation=prior['generation'],
                     attempt_id=identity, generation=generation, issued_at=stamp(now), expires_at=stamp(now+15),
                     no_effect_receipt=receipt)
        self.reserve(c, master, identity, generation, permit)
        c.execute('INSERT INTO refund_permits VALUES (?,?,?,?,?,?,NULL,?)',
                  (permit, master['provider_key'], generation, identity, now, now+15, canonical(grant)))
        c.execute("UPDATE refund_masters SET current_generation=?,result='UNKNOWN' WHERE provider_key=?",
                  (generation, master['provider_key']))
        self.journal(c, master, identity, 'PERMIT_GRANTED', dict(permit_id=permit, generation=generation))
        return dict(protocol_version=PROTOCOL, message_kind='RETRY_PERMISSION', permit=grant)

    def post(self, body, key, protocol=None):
        tagged = protocol is not None
        if tagged != ('protocol_version' in body) or tagged and protocol != PROTOCOL:
            refuse('VALIDATION_ERROR', 422)
        body = validated('ProviderRefundCommand' if tagged else 'LegacyProviderRefundRequest', body)
        key = str(UUID(str(key)))
        mode = 'VERSIONED' if tagged else 'BASELINE'
        command = body.get('command', 'ATTEMPT_REFUND')
        if tagged and body['protocol_version'] != PROTOCOL:
            refuse('VALIDATION_ERROR', 422)
        expected = body['reconcile_request_id'] if command == 'REQUEST_RETRY_PERMISSION' else body.get('attempt_id', body['provider_key'])
        if key != expected:
            refuse('IDEMPOTENCY_CONFLICT')
        prepared = None
        with self.transaction() as c:
            previous, hashed = self.request(c, key, dict(mode=mode, **body))
            master = self.master(c, body, mode, create=command=='ATTEMPT_REFUND' and body.get('generation', 0)==0)
            if master is None:
                refuse('REFUND_RETRY_NOT_AUTHORIZED')
            if previous and previous['response']:
                return json.loads(previous['response'])
            if command == 'REQUEST_RETRY_PERMISSION':
                response = self.permit(c, master, body)
                c.execute('INSERT INTO refund_http_requests VALUES (?,?,?,?,?)',
                    (key, hashed, master['provider_key'], None, canonical(response)))
                return response
            identity = body.get('attempt_id', str(uuid5(NAMESPACE_URL, 'baseline-refund:'+body['provider_key'])))
            generation = body.get('generation', 0)
            attempt = self.attempt(c, master, identity, generation)
            if previous:
                if not attempt or previous['attempt_id'] != identity:
                    refuse()
                return self.result(master, attempt) if tagged else self.summary(master, body['provider_key'])
            if attempt and attempt['denied']:
                refuse('REFUND_RETRY_NOT_AUTHORIZED')
            if generation != master['current_generation'] or master['effect_count']:
                refuse()
            if generation == 0 and attempt is None:
                attempt = self.reserve(c, master, identity, 0)
            if not attempt or attempt['phase'] != 'RESERVED':
                refuse()
            permit = None
            if generation:
                permit = c.execute('SELECT * FROM refund_permits WHERE permit_id=?', (body['retry_permit_id'],)).fetchone()
                if not permit or permit['provider_key'] != master['provider_key'] or permit['attempt_id'] != identity \
                        or permit['generation'] != generation or attempt['permit_id'] != permit['permit_id']:
                    refuse('REFUND_RETRY_NOT_AUTHORIZED')
                if permit['consumed_at'] is not None:
                    refuse('REFUND_PERMIT_CONSUMED')
                if time.time() >= permit['expires_at']:
                    refuse('REFUND_PERMIT_EXPIRED')
            c.execute('INSERT INTO refund_http_requests VALUES (?,?,?,?,NULL)', (key, hashed, master['provider_key'], identity))
            if self.scenario == 'failure':
                # Immediate provider rejection is before financial preparation.
                # Its durable denial makes any unconsumed grant unusable too.
                self.deny(c, master, attempt, 'MOCK_DECLINED_BEFORE_PREPARE')
            else:
                token = uuid4().hex
                if permit:
                    now = time.time()
                    if now >= permit['expires_at']:
                        refuse('REFUND_PERMIT_EXPIRED')
                    c.execute('UPDATE refund_permits SET consumed_at=? WHERE permit_id=?', (now, permit['permit_id']))
                c.execute("UPDATE refund_attempts SET phase='PREPARED',result='PENDING',owner_token=? WHERE attempt_id=?", (token, identity))
                c.execute("UPDATE refund_masters SET result='PENDING' WHERE provider_key=?", (master['provider_key'],))
                self.journal(c, master, identity, 'PREPARED', dict(generation=generation, permit_id=attempt['permit_id']))
                prepared = (master['provider_key'], identity, token)
        # PREPARED is durable before any effect. No SQLite lock across waits.
        if prepared:
            if self.scenario == 'crash-after-prepare':
                raise DomainError(503, 'MOCK_PREPARED_INTERRUPTED')
            if self.scenario == 'timeout':
                with self.transaction() as c:
                    c.execute("UPDATE refund_attempts SET phase='UNKNOWN',result='UNKNOWN' WHERE attempt_id=?", (identity,))
                    c.execute("UPDATE refund_masters SET result='UNKNOWN' WHERE provider_key=?", (body['provider_key'],))
                raise DomainError(503, 'MOCK_TIMEOUT')
            if self.scenario == 'delayed':
                time.sleep(self.delay)
            self.finish(*prepared)
            if self.scenario == 'lost-response':
                raise DomainError(503, 'MOCK_RESPONSE_LOST')
        return self.query(body['provider_key'], self.context(body) if tagged else None, protocol)

    def finish(self, key, identity, token):
        with self.transaction() as c:
            master = c.execute('SELECT * FROM refund_masters WHERE provider_key=?', (key,)).fetchone()
            attempt = c.execute('SELECT * FROM refund_attempts WHERE attempt_id=?', (identity,)).fetchone()
            if not master or not attempt or attempt['provider_key'] != key or attempt['owner_token'] != token \
                    or attempt['denied'] or attempt['phase'] != 'PREPARED' \
                    or master['current_generation'] != attempt['generation'] or master['effect_count']:
                refuse()
            c.execute("UPDATE refund_masters SET effect_count=1,result='SUCCEEDED' WHERE provider_key=?", (key,))
            c.execute("UPDATE refund_attempts SET phase='FINAL',result='SUCCEEDED',effect_count=1 WHERE attempt_id=?", (identity,))
            self.journal(c, master, identity, 'EFFECT_COMMITTED', dict(generation=attempt['generation'], effect_count=1))
            self.callback(c, master, attempt, 'SUCCEEDED')

    @staticmethod
    def context(body):
        return {**{k: body[k] for k in BINDING+('attempt_id', 'generation')}, 'mode': 'STATUS'}

    def query(self, key, context=None, protocol=None):
        key = str(UUID(str(key)))
        if protocol is None:
            if context is not None:
                refuse('VALIDATION_ERROR', 422)
            with self.transaction() as c:
                master = c.execute('SELECT * FROM refund_masters WHERE provider_key=?', (key,)).fetchone()
                return self.summary(master, key)
        if protocol != PROTOCOL or context is None:
            refuse('VALIDATION_ERROR', 422)
        body = validated('QueryContext', context)
        if body['provider_key'] != key:
            refuse('REFUND_RESULT_MISMATCH')
        seal = body['mode'] == 'SEAL_UNACCEPTED'
        with self.transaction() as c:
            previous, hashed = self.request(c, body['reconcile_request_id'], dict(query=body)) if seal else (None, None)
            master = self.master(c, body, 'VERSIONED', create=seal and body['generation']==0)
            if previous and previous['response']:
                return json.loads(previous['response'])
            attempt = self.attempt(c, master, body['attempt_id'], body['generation']) if master else None
            if seal:
                if master is None or body['generation'] != master['current_generation']:
                    refuse()
                if attempt is None:
                    if body['generation'] != 0:
                        refuse()
                    attempt = self.reserve(c, master, body['attempt_id'], 0)
                if not previous:
                    c.execute('INSERT INTO refund_http_requests VALUES (?,?,?,?,NULL)',
                        (body['reconcile_request_id'], hashed, key, attempt['attempt_id']))
                if attempt['phase'] == 'RESERVED' and not master['effect_count']:
                    self.deny(c, master, attempt, 'SEAL_UNACCEPTED')
                    attempt = self.attempt(c, master, body['attempt_id'], body['generation'])
                response = self.result(master, attempt)
                # Do not freeze an UNKNOWN response: the original live handler
                # may still complete. Terminal denial/success receipts replay.
                if response['phase'] == 'FINAL':
                    c.execute('UPDATE refund_http_requests SET response=? WHERE request_id=?',
                        (canonical(response), body['reconcile_request_id']))
                return response
            if attempt is None:
                return dict(protocol_version=PROTOCOL, message_kind='NOT_FOUND', provider_key=key,
                            attempt_id=body['attempt_id'], generation=body['generation'], result='NOT_FOUND')
            return self.result(master, attempt)


def install_routes(app, charges, auth, *, scenario='success', delay=2):
    ledger = RefundLedger(charges, scenario, delay)
    app.state.refunds = ledger

    def call(action):
        try:
            result = action()
            if not validator('ProviderResponse').is_valid(result):
                refuse('PROVIDER_RESULT_INVALID', 503)
            return result
        except sqlite3.Error as error:
            raise DomainError(503, 'PROVIDER_UNAVAILABLE') from error

    @app.post('/mock/v1/refunds', status_code=202, operation_id='providerRefund')
    def refund(body: dict, key: UUID = Header(alias='Idempotency-Key'),
               protocol: str | None = Header(None, alias='X-Refund-Protocol'), authenticated=Depends(auth)):
        return call(lambda: ledger.post(body, key, protocol))

    @app.get('/mock/v1/refunds/{provider_key}', operation_id='providerQueryRefund')
    def query(provider_key: UUID, context: str | None = Query(None),
              protocol: str | None = Header(None, alias='X-Refund-Protocol'), authenticated=Depends(auth)):
        try:
            packet = json.loads(context, parse_constant=lambda value: (_ for _ in ()).throw(ValueError())) if context is not None else None
        except (ValueError, TypeError):
            refuse('VALIDATION_ERROR', 422)
        return call(lambda: ledger.query(provider_key, packet, protocol))

    return ledger
