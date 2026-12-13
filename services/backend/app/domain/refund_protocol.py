"""Frozen Refund-only wire validation. Does not extend Charge DTOs."""
from functools import lru_cache
import hashlib
import json
from urllib.parse import urlparse

from jsonschema import Draft202012Validator, FormatChecker

from app.config import ROOT, ConfigNotReady
from app.application.identity import DomainError

PROTOCOL = 'P8-REF-0.1'
BINDING = ('payment_id', 'refund_id', 'provider_key', 'original_provider_reference', 'amount_minor', 'currency')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@lru_cache(maxsize=None)
def validator(name):
    definitions = json.loads((ROOT / 'docs/implementation-contracts/P8-REF-0.1/contract.schema.json').read_text(encoding='utf-8-sig'))['$defs']
    return Draft202012Validator({'$defs': definitions, '$ref': '#/$defs/' + name}, format_checker=FormatChecker())


def checked(name, value):
    if not validator(name).is_valid(value):
        raise DomainError(422, 'VALIDATION_ERROR')
    return value


def private_url(value, *, callback=False):
    parsed = urlparse(value)
    if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost')
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path != ('/v1/payment-events' if callback else '')):
        raise ConfigNotReady('CONFIG_NOT_READY')
    return value


def require_isolated_database(settings):
    """Development opt-in cannot select retained/original databases or schemas."""
    from sqlalchemy.engine import make_url
    url = make_url(settings.database_url)
    if (url.drivername != 'postgresql+psycopg' or url.host != '127.0.0.1'
            or not url.port or url.port < 5450 or url.database is None
            or not url.database.startswith('b3_test_') or not settings.schema.startswith('b3_test_')
            or url.query):
        raise ConfigNotReady('CONFIG_NOT_READY')


def require_connected_database(db, settings):
    from sqlalchemy import select, text
    from sqlalchemy.engine import make_url
    require_isolated_database(settings)
    if db.engine.url != make_url(settings.database_url):
        raise ConfigNotReady('CONFIG_NOT_READY')
    with db.sessions() as session:
        actual = session.execute(text('SELECT current_database(), current_schema()')).one()
        revision = session.scalar(select(db.table('alembic_version').c.version_num))
        if actual != (db.engine.url.database, settings.schema) or revision not in ('0011_refund_retry_claim','0012_compensation'):
            raise ConfigNotReady('CONFIG_NOT_READY')
