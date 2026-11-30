"""Affected exact telemetry partition and captured standalone-smoke gate controls."""
from copy import deepcopy
from pathlib import Path
import json
from uuid import uuid4

import pytest

from tools.g6_business.adapter import Denied
from tools.g6_business.s1_runner import classify_boot_batch
from tools.g6_business.s1_recovery02 import smoke_gate

ROOT=Path(__file__).resolve().parents[1]
EVIDENCE=ROOT/'.local/pc-b1b/s1-recovery02-8ecad6bdc1664c44b52611037ca65bc4'


def batch():
    current=[dict(id=str(uuid4()),seq=i,kind='SNAPSHOT' if i==0 else 'HEARTBEAT' if i==1 else 'TELEMETRY') for i in range(7)]
    old=[str(uuid4()) for _ in range(7)]
    return current,dict(event_ids=old+[v['id'] for v in current]),old


def test_actual_first_batch_partition_preserves_historical_and_current():
    current,packet,old=batch()
    assert classify_boot_batch(current,packet,old)=={v['id'] for v in current}


@pytest.mark.parametrize('mutate',[
    lambda c,p,o:p['event_ids'].pop(),
    lambda c,p,o:p['event_ids'].append(p['event_ids'][0]),
    lambda c,p,o:c[6].update(seq=5),
    lambda c,p,o:c[6].update(kind='HEARTBEAT'),
    lambda c,p,o:o.__setitem__(0,c[0]['id']),
    lambda c,p,o:p['event_ids'].__setitem__(0,str(uuid4())),
    lambda c,p,o:c.clear()])
def test_actual_partition_refuses_missing_duplicate_or_wrong_batch(mutate):
    current,packet,old=batch();mutate(current,packet,old)
    with pytest.raises(Denied):classify_boot_batch(current,packet,old)


def test_actual_executable_smoke_gate():
    result=smoke_gate(EVIDENCE)
    assert result['component_hashes'] and result['positive_sha256'] and result['negative_sha256']


@pytest.mark.parametrize('control',['positive','poison','component'])
def test_smoke_evidence_or_source_drift_fails_closed(tmp_path,control):
    paths=['smoke02/SMOKE_RESULT.json','smoke_privileged_negative/EXIT.json','smoke_privileged_negative/stderr.log','SMOKE_COMPONENT_HASHES.json']
    for name in paths:
        target=tmp_path/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((EVIDENCE/name).read_bytes())
    name={'positive':'smoke02/SMOKE_RESULT.json','poison':'smoke_privileged_negative/EXIT.json','component':'SMOKE_COMPONENT_HASHES.json'}[control]
    path=tmp_path/name;value=json.loads(path.read_text(encoding='utf-8-sig'))
    if control=='positive':value['policy_module']='tools.g6_business.s1_vertical'
    elif control=='poison':value['exit']=0
    else:value[next(iter(value))]='0'*64
    path.write_text(json.dumps(value))
    with pytest.raises(Denied):smoke_gate(tmp_path)
