"""Standalone fresh-profile4 native pre-business integration, no real fixture."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'services/backend')]
import argparse,json,hashlib
from test_s1_dispatch_cli import cli


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--fixture5',action='store_true');p.add_argument('--fixture-index',type=int,choices=range(6,13));p.add_argument('--cap11',action='store_true');p.add_argument('--cap12',action='store_true');p.add_argument('--negative',choices=('expiry','allocation','ownership','ownerfixture','ownerprovenance','missingowner','foreignbinding','budget','scenario','previous','replacement','index13'))
    args=p.parse_args();root=Path(args.output).resolve()
    assert root.is_relative_to(ROOT/'.local') and not root.exists();root.mkdir(parents=True)
    root,o,invoke=cli.__wrapped__(root,native_fixture4=not (args.fixture5 or args.fixture_index),native_fixture5=args.fixture5,native_fixture_index=args.fixture_index,native_cap11=args.cap11,native_cap12=args.cap12)
    index=args.fixture_index or (5 if args.fixture5 else 4)
    sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    if args.negative:
        gate=json.loads((o/'SETUP_REVIEW_APPROVAL.json').read_text())
        if args.negative=='expiry':gate.update(issued_at='2000-01-01T00:00:00+00:00',not_after='2000-01-01T00:01:00+00:00')
        elif args.negative=='ownership':gate['ledger_ownership_sha256']='0'*64
        elif args.negative in ('ownerfixture','ownerprovenance'):
            path=o/'LEDGER_OBSERVER_OWNERSHIP.json';owner=json.loads(path.read_text())
            if args.negative=='ownerfixture':owner['fixture']='otherfixture'
            else:owner['provenance']['kind']='OFFICIAL_CLONE'
            path.write_text(json.dumps(owner));gate['ledger_ownership_sha256']=sha(path)
        elif args.negative=='missingowner':(o/'LEDGER_OBSERVER_OWNERSHIP.json').unlink()
        elif args.negative=='scenario':
            assert args.fixture_index;path=o/'public.json';value=json.loads(path.read_text());value['x05_index']=9 if args.cap12 else 10;path.write_text(json.dumps(value))
        elif args.negative=='previous':
            assert args.fixture_index;path=root/f'.local/s1-laptop/authorizations/fixture{index-1}.verified.json';value=json.loads(path.read_text());value['verdict']='BLOCKED';path.write_text(json.dumps(value))
        elif args.negative=='replacement':
            assert (args.cap11 and index==7) or (args.cap12 and index==12);path=root/'.local/s1-laptop/authorizations'/('S1_FINAL12_REPLACEMENT_20261204.json' if args.cap12 else 'S1_DATASHAPE_REPLACEMENT_20261202.json');value=json.loads(path.read_text());value['failed_status']='PASS';path.write_text(json.dumps(value))
        elif args.negative=='index13':
            assert args.cap12;path=o/'environment_profile.json';value=json.loads(path.read_text());value['fixture_index']=13;path.write_text(json.dumps(value))
        elif args.negative=='foreignbinding':
            assert args.fixture5 or args.fixture_index;gate['foreign_probe_sha256']='0'*64
        elif args.negative=='budget':
            assert args.fixture5 or args.fixture_index;path=root/'.local/s1-laptop/authorizations'/('S1_BUDGET_EXTENSION_FINAL12_20261204.json' if args.cap12 else 'S1_BUDGET_EXTENSION_DATASHAPE_20261202.json' if args.cap11 else 'S1_BUDGET_EXTENSION_20261202.json');extension=json.loads(path.read_text());extension['limit']=11 if args.cap12 else 10 if args.cap11 else 11;path.write_text(json.dumps(extension))

        else:
            path=root/f'.local/s1-laptop/authorizations/fixture{index}.provision.once.json';d=json.loads(path.read_text());d['fixture']='wrong';path.write_text(json.dumps(d))
        (o/'SETUP_REVIEW_APPROVAL.json').write_text(json.dumps(gate))
        result=invoke();assert result.returncode!=0
        assert not (o/'portable_setup_authorization_consumed.json').exists() and not (o/'setup_intent.json').exists()
        text=result.stderr.decode();expected={'expiry':'FRESH_APPROVAL_EXPIRED','ownership':'APPROVAL_LEDGER_OWNERSHIP','allocation':'FIXTURE5_ALLOCATION' if index>=5 else 'FIXTURE4_ALLOCATION',
            'ownerfixture':'FRESH_LEDGER_OWNERSHIP','ownerprovenance':'FRESH_LEDGER_OWNERSHIP','missingowner':'FRESH_LEDGER_OWNERSHIP','foreignbinding':'FOREIGN_APPROVAL_BINDING','budget':'APPROVED_BUDGET_EXTENSION','scenario':'X05_EXACT_SCENARIO_BINDING','previous':'PREVIOUS_FIXTURE_NOT_VERIFIED','replacement':'FAILED_FIXTURE_REPLACEMENT_SCOPE','index13':'GLOBAL_FINITE_BUDGET'}[args.negative]
        assert expected in text,text
        data=dict(passed=True,negative=args.negative,exit=result.returncode,consumed=False)
    else:
        result=invoke();assert result.returncode==0,result.stderr.decode(errors='replace')
        boundary=json.loads((o/'CONTROLLED_BOUNDARY.json').read_text())
        assert boundary['native_process_edge'] and boundary['durable_validation'] and boundary['same_issue'] and boundary['same_take']
        assert (root/f'.local/s1-laptop/authorizations/fixture{index}.once.json').exists()
        assert not (root/'.local/s1-laptop/authorizations/fixture3.once.json').exists()
        marker=(o/'portable_setup_authorization_consumed.json').read_bytes()
        replay=invoke();assert replay.returncode!=0 and b'NO_SETUP_REPLAY' in replay.stderr
        assert (o/'portable_setup_authorization_consumed.json').read_bytes()==marker
        data=dict(passed=True,actual_entrypoint='tools.g6_business.s1_profile',fixture_index=index,execute_boundary_exit=0,replay_exit=replay.returncode,
            native_cim=True,official_wal_ledger=True,database_business_edges='SYNTHETIC',actual_business=False,boundary=boundary)
    data['tool_hashes']={p.name:sha(p) for p in (root/'tools/g6_business').glob('*.py')}
    (root/'FRESH_CONTROL_RESULT.json').write_text(json.dumps(data,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in data.items() if k not in ('tool_hashes','boundary')}))


if __name__=='__main__':main()
