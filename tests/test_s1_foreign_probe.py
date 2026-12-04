import hashlib
import json
from pathlib import Path
from dataclasses import asdict

import pytest

from tools.g6_business.adapter import Config, Denied
from tools.g6_business.s1_foreign_probe import load, target_names


@pytest.fixture
def bound(tmp_path):
    c=Config('abcdef123456','phase5_test_abcdef123456','g6r_abcdef123456','g6_laptop',
        '7712738307604140070',(18765,18766,18767),((18765,'GET','/health'),),profile='laptop')
    names=[dict(schema='phase5_test_123456abcdef',table='users')]
    target={**names[0], 'relation_oid':42,'schema_oid':41,'schema_owner':'doi_pin_migrator',
            'relation_owner':'doi_pin_migrator','kind':'r','marker':'g6_business:123456abcdef'}
    def write(name,v):(tmp_path/name).write_text(json.dumps(v))
    write('S1_EXECUTION_MANIFEST.json',dict(foreign_probe_targets=names,foreign_probe_catalog=[target]))
    write('REAL_FIXTURE_ADMISSION.json',dict(synthetic=True))
    sha=lambda name:hashlib.sha256((tmp_path/name).read_bytes()).hexdigest()
    record=dict(manifest_sha256=sha('S1_EXECUTION_MANIFEST.json'),runtime_admission_sha256=sha('REAL_FIXTURE_ADMISSION.json'),
        identity=dict(database=c.database,system_identifier=c.system_identifier,port=c.target[0]),runtime_role=c.role,
        runtime_rights_denied=True,targets=[target])
    write('FOREIGN_PROBE_ADMISSION.json',record)
    write('SETUP_REVIEW_APPROVAL.json',dict(foreign_probe_sha256=sha('FOREIGN_PROBE_ADMISSION.json'),
        manifest_sha256=sha('S1_EXECUTION_MANIFEST.json')))
    return tmp_path,c,record


def test_reviewed_exact_binding(bound):
    p,c,r=bound
    assert load(p,c)[1]==r


@pytest.mark.parametrize('change,code',[
    ('manifest','FOREIGN_ADMISSION_BINDING'),('admission','FOREIGN_ADMISSION_BINDING'),
    ('target','FOREIGN_TARGET_BINDING'),('role','FOREIGN_ROLE_BINDING'),('identity','FOREIGN_ROLE_BINDING'),
])
def test_changed_admission_denied(bound,change,code):
    p,c,r=bound
    if change=='manifest':(p/'S1_EXECUTION_MANIFEST.json').write_text('{}')
    elif change=='admission':(p/'REAL_FIXTURE_ADMISSION.json').write_text('{}')
    else:
        if change=='target':r['targets'][0]['relation_oid']+=1
        if change=='role':r['runtime_role']='postgres'
        if change=='identity':r['identity']['port']=5432
        (p/'FOREIGN_PROBE_ADMISSION.json').write_text(json.dumps(r))
    # Exercise inner semantic guards with a separately bound synthetic envelope.
    gate=json.loads((p/'SETUP_REVIEW_APPROVAL.json').read_text())
    gate['foreign_probe_sha256']=hashlib.sha256((p/'FOREIGN_PROBE_ADMISSION.json').read_bytes()).hexdigest()
    gate['manifest_sha256']=hashlib.sha256((p/'S1_EXECUTION_MANIFEST.json').read_bytes()).hexdigest()
    (p/'SETUP_REVIEW_APPROVAL.json').write_text(json.dumps(gate))
    with pytest.raises(Denied,match=code):load(p,c)


def test_no_empty_or_own_relation(bound):
    _,c,_=bound
    with pytest.raises(Denied,match='FOREIGN_TARGET_SET'):target_names([],c)
    with pytest.raises(Denied,match='FOREIGN_TARGET_SCOPE'):target_names([dict(schema=c.schema,table='users')],c)


def test_unreviewed_record_change_denied(bound):
    p,c,r=bound;r['targets'][0]['relation_oid']+=1
    (p/'FOREIGN_PROBE_ADMISSION.json').write_text(json.dumps(r))
    with pytest.raises(Denied,match='FOREIGN_APPROVAL_BINDING'):load(p,c)
