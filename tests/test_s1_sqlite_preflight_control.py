"""Standalone full native preflight control, run after pytest has exited.

Only historical/DB/business facts are synthetic; venv, Git readonly metadata,
CIM/native process ownership, SQLite WAL, copied-source binding and actual
recovery CLI/one-use/dispatch/runner are real. Never selects the real fixture.
"""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'services/backend')]
import argparse
import hashlib
import json
from types import SimpleNamespace

from test_s1_recovery import recovery_cli
from tools.g6_business.s1_ledger_observer import assert_empty
from tools.g6_business.adapter import atomic_json


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True)
    parser.add_argument('--mode',choices=('native','native_legacy'),required=True)
    args=parser.parse_args();root=Path(args.output).resolve()
    assert root.is_relative_to(ROOT/'.local') and not root.exists()
    root.mkdir(parents=True)
    workspace,old,o,call=recovery_cli.__wrapped__(root,SimpleNamespace(param=args.mode))
    # The fixture creator has executed real prepare/admit subprocesses. Reviewer
    # reads only exported facts, not SQLite source. Draft is not yet authority.
    assert not (o/'RECOVERY_APPROVAL.json').exists()
    ownership=json.loads((o/'LEDGER_OBSERVER_OWNERSHIP.json').read_text())
    immutable=[p for p in o.rglob('*') if p.is_file()]
    before={str(p.relative_to(o)):sha(p) for p in immutable}
    proofs=[]
    for _ in range(3):
        proof=assert_empty(o/'ledgers/payment.sqlite3',ownership)
        export=Path(proof['snapshot_export'])
        exported=json.loads((export/'RESULT.json').read_text())
        assert exported['connection_closed'] and exported['source_handles_closed_on_return']
        assert exported['counts']=={'charges':0,'callback_deliveries':0}
        assert {str(p.relative_to(o)):sha(p) for p in immutable}==before
        proofs.append(dict(export=str(export),result_sha256=sha(export/'RESULT.json')))
    # Approval binds the immutable first admission and reviewed exact ownership;
    # subsequent observer exports do not overwrite that admission or source files.
    gate=json.loads((root/'CONTROL_APPROVAL_DRAFT.json').read_text())
    atomic_json(o/'RECOVERY_APPROVAL.json',gate)
    p=call();assert p.returncode==0,p.stderr.decode(errors='replace')
    boundary=json.loads((o/'CONTROLLED_BOUNDARY.json').read_text())
    assert boundary['native_process_edge'] and boundary['same_issue'] and boundary['same_take']
    assert boundary['durable_validation'] and boundary['source_handles_available_at_prebusiness_boundary']
    assert (o/'RECOVERY_CONSUMED.json').exists() and (o/'setup_intent.json').exists()
    consumed=(o/'RECOVERY_CONSUMED.json').read_bytes()
    replay=call();assert replay.returncode!=0 and b'RECOVERY_PARTIAL_EXECUTION' in replay.stderr
    assert (o/'RECOVERY_CONSUMED.json').read_bytes()==consumed
    assert {str(p.relative_to(o)):sha(p) for p in immutable}==before
    assert not (o/'setup_complete.json').exists() and not (o/'S1_VERTICAL_RESULT.json').exists()
    result=dict(passed=True,mode=args.mode,prepare_exit=0,admission_exit=0,execute_to_controlled_boundary=0,
        replay_exit=replay.returncode,observer_inspections=3,source_inventory_preserved=True,
        native_cim=True,real_wal=True,database_edges='SYNTHETIC',business_edges='CONTROLLED_PREBUSINESS_STOP',
        actual_business=False,root_git_readonly=True,boundary=boundary,proofs=proofs,
        copied_source_sha256={p.name:sha(p) for p in (root/'tools/g6_business').glob('*.py')},
        launcher_sha256=sha(root/'.venv/Scripts/python.exe'),venv_config_sha256=sha(root/'.venv/pyvenv.cfg'))
    atomic_json(root/'FULL_PREFLIGHT_RESULT.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ('proofs','copied_source_sha256','boundary')}))


if __name__=='__main__':main()
