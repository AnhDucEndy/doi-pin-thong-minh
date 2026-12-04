"""S1-only existing foreign relation checks; catalog and denied SELECT only."""
import hashlib
import json
import re
from pathlib import Path

import psycopg
from psycopg import sql

from .adapter import require


def target_names(targets, config):
    require(isinstance(targets, list) and 1 <= len(targets) <= 3, 'FOREIGN_TARGET_SET')
    pairs = []
    for target in targets:
        require(isinstance(target, dict) and set(target) == {'schema', 'table'}, 'FOREIGN_TARGET_FIELDS')
        schema, table = target['schema'], target['table']
        require(isinstance(schema, str) and re.fullmatch(r'phase5_test_[a-f0-9]{12}', schema)
                and schema != config.schema and table == 'users', 'FOREIGN_TARGET_SCOPE')
        pairs.append((schema, table))
    require(len(set(pairs)) == len(pairs), 'FOREIGN_TARGET_DUPLICATE')
    return pairs


def catalog(connection, config, targets):
    """Called by separate admin collector, and rechecked by runtime before SELECT."""
    pairs = target_names(targets, config)
    rows = []
    for schema, table in pairs:
        row = connection.execute(
            "SELECT n.oid,c.oid,pg_get_userbyid(n.nspowner),pg_get_userbyid(c.relowner),"
            "c.relkind,obj_description(n.oid,'pg_namespace') "
            "FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid "
            "WHERE n.nspname=%s AND c.relname=%s", (schema, table)).fetchone()
        require(row is not None, 'FOREIGN_TARGET_MISSING')
        require(row[2:5] == ('doi_pin_migrator', 'doi_pin_migrator', 'r')
                and row[5] == 'g6_business:' + schema.removeprefix('phase5_test_'), 'FOREIGN_TARGET_IDENTITY')
        rows.append(dict(schema=schema, table=table, schema_oid=row[0], relation_oid=row[1],
                         schema_owner=row[2], relation_owner=row[3], kind=row[4], marker=row[5]))
    return rows


def collect(config, admin, targets):
    from .admission import collect_identity
    identity = collect_identity(config, admin)
    rows = catalog(admin, config, targets)
    for row in rows:
        rights = admin.execute("SELECT has_schema_privilege(%s,%s,'USAGE'),"
            "has_table_privilege(%s,%s,'SELECT'),has_any_column_privilege(%s,%s,'SELECT')",
            (config.role, row['schema_oid'], config.role, row['relation_oid'], config.role, row['relation_oid'])).fetchone()
        require(rights == (False, False, False), 'FOREIGN_TARGET_RUNTIME_GRANT')
    return dict(identity=identity, runtime_role=config.role, targets=rows, runtime_rights_denied=True)


def load(output, config):
    output = Path(output)
    read = lambda name: json.loads((output / name).read_text(encoding='utf8'))
    manifest, record = read('S1_EXECUTION_MANIFEST.json'), read('FOREIGN_PROBE_ADMISSION.json')
    sha = lambda name: hashlib.sha256((output / name).read_bytes()).hexdigest()
    gate = read('SETUP_REVIEW_APPROVAL.json')
    require(gate['foreign_probe_sha256'] == sha('FOREIGN_PROBE_ADMISSION.json')
            and gate['manifest_sha256'] == sha('S1_EXECUTION_MANIFEST.json'), 'FOREIGN_APPROVAL_BINDING')
    require(record['manifest_sha256'] == sha('S1_EXECUTION_MANIFEST.json')
            and record['runtime_admission_sha256'] == sha('REAL_FIXTURE_ADMISSION.json'), 'FOREIGN_ADMISSION_BINDING')
    names = manifest['foreign_probe_targets']
    target_names(names, config)
    require([{k:r[k] for k in ('schema','table')} for r in record['targets']] == names
            and record['targets'] == manifest['foreign_probe_catalog'], 'FOREIGN_TARGET_BINDING')
    require(record['identity'] == dict(database=config.database, system_identifier=config.system_identifier, port=config.target[0])
            and record['runtime_role'] == config.role and record['runtime_rights_denied'] is True, 'FOREIGN_ROLE_BINDING')
    return names, record


def revalidate(output, config, admin):
    names, expected = load(output, config)
    actual = collect(config, admin, names)
    require(all(actual[k] == expected[k] for k in actual), 'FOREIGN_CATALOG_CHANGED')


def prove(config, connect, names, expected, record):
    """No DDL/DML or historical data read: LIMIT0 must return exact42501."""
    target_names(names, config)
    require([{k:r[k] for k in ('schema','table')} for r in expected] == names, 'FOREIGN_TARGET_BINDING')
    for name, bound in zip(names, expected):
        with connect() as connection:
            connection.execute('SET TRANSACTION READ ONLY')
            require(connection.execute('SELECT session_user,current_user').fetchone() == (config.role,config.role), 'FOREIGN_RUNTIME_ROLE')
            require(catalog(connection, config, [name]) == [bound], 'FOREIGN_CATALOG_CHANGED')
            try:
                connection.execute(sql.SQL('SELECT 1 FROM {} LIMIT 0').format(sql.Identifier(name['schema'], name['table'])))
            except psycopg.errors.InsufficientPrivilege as error:
                require(error.sqlstate == '42501', 'FOREIGN_SECURITY_SQLSTATE')
                connection.rollback()
                record(dict(event='historical_read_denied', schema=name['schema'], table=name['table'],
                            relation_oid=bound['relation_oid'], sqlstate='42501'))
            else:
                require(False, 'HISTORICAL_READ_CONTROL')
