"""Explicit new-run machine binding. Historical PC recovery approvals stay sealed.

No inventory, database, provision, process launch or environment mutation on import.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import re
import subprocess
import sys
from uuid import UUID

from .adapter import Config, require, atomic_json
from .s1_dispatch import issue_dispatch, take_dispatch

ROOT = Path(__file__).resolve().parents[2]
BRANCH = 'wip/phase8b-b1b-transfer-20261119'
# Provenance reference only, never an implicit execution default.
LAPTOP_HEAD = '128441a601af15ca3a1cfafea404b585edf2fdb9'


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_binding(output):
    # A malformed fixed recovery sidecar must fail, never fall back to fresh setup.
    from .s1_recovery import ATTEMPT, Recovery
    if Path(output).resolve() == (ROOT / ATTEMPT).resolve():
        return Recovery.load(output)
    return Profile.load(output)


def same_admission(actual, expected):
    # Persisted admit() proof uses publish(default=str); native SQL tuples are
    # JSON arrays. Preserve every value/field while comparing that wire form.
    require(json.loads(json.dumps(actual,default=str)) == expected, 'IMMEDIATE_REAL_ADMISSION')


@dataclass(frozen=True)
class Profile:
    output: Path
    config: Config
    head: str
    authority_file: Path
    manifest: dict

    @classmethod
    def load(cls, output, *, _expected_source=None):
        from .s1_execute import source_hashes
        output = Path(output).resolve()
        require(output.is_relative_to(ROOT / '.local/s1-laptop'), 'LAPTOP_OUTPUT')
        if _expected_source is not None:
            from .s1_recovery import ATTEMPT, source_binding
            require(output==(ROOT/ATTEMPT).resolve()
                and source_binding(output) is not None
                and _expected_source==source_binding(output), 'RECOVERY_SCOPED_SOURCE_OVERRIDE')
        require(subprocess.run(['git','check-ignore','--quiet','--',str(output)],cwd=ROOT).returncode == 0, 'IGNORED_OUTPUT')
        d = json.loads((output / 'environment_profile.json').read_text(encoding='utf8'))
        require(set(d) == {'profile','head','branch','workspace','authority_file','source_hashes','fixture_index','fixture_limit'}, 'PROFILE_FIELDS')
        require(d['profile']=='laptop' and bool(re.fullmatch('[a-f0-9]{40}',d['head'])) and d['branch']==BRANCH, 'NEW_MACHINE_BINDING')
        require(Path(d['workspace']).resolve()==ROOT, 'WORKSPACE_BINDING')
        require((d['fixture_index'] in (3,4) and d['fixture_limit']==9) or (5<=d['fixture_index']<=10 and d['fixture_limit']==10) or (7<=d['fixture_index']<=11 and d['fixture_limit']==11) or (d['fixture_index']==12 and d['fixture_limit']==12), 'GLOBAL_FINITE_BUDGET')
        # Recovery alone may supply a sealed prior source, after validating an
        # additive independent rebinding. Ordinary CLI always requires current.
        require(d['source_hashes']==(source_hashes() if _expected_source is None else _expected_source), 'FINAL_SOURCE_BINDING')
        require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()==d['head'], 'HEAD')
        require(subprocess.check_output(['git','branch','--show-current'],cwd=ROOT).decode().strip()==BRANCH, 'BRANCH')
        require(not subprocess.check_output(['git','diff','--cached','--name-only'],cwd=ROOT).strip(), 'INDEX')
        packet=json.loads((output/'public.json').read_text(encoding='utf8'))
        require(packet.get('fresh_s1') is True and not any(k in packet for k in ('continuation_origin','seeded_fixture_origin')), 'FRESH_LAPTOP_ONLY')
        c=packet['config'];c=Config(**{**c,'ports':tuple(c['ports']),'routes':tuple(tuple(x) for x in c['routes'])}).validate()
        require(c.profile=='laptop' and c.run_id not in ('6db373d934f2','add4db6f26ea'), 'NO_PC_FIXTURE')
        if d['fixture_index']>=4:
            require(c.run_id not in ('3492520f14a0','b6405a86fdf0') if d['fixture_index']>=5 else c.run_id!='3492520f14a0','FRESH_UNUSED_FIXTURE')
            require('recovery01' not in output.parts,'FRESH_ONLY')
        if d['fixture_index']>=6:
            finite=json.loads((output/'S1_EXECUTION_MANIFEST.json').read_text())
            order=10 if d['fixture_limit']==12 else d['fixture_index']-1 if d['fixture_limit']==11 else d['fixture_index']
            require(packet.get('x05_index')==order==finite.get('x05_index')
                and finite['scenario']=='S1_X05_'+str(order),'X05_EXACT_SCENARIO_BINDING')
        authority=(ROOT/d['authority_file']).resolve()
        require(authority.is_relative_to(output) and authority.is_file(), 'EXPLICIT_PRIVATE_AUTHORITY')
        require(subprocess.run(['git','check-ignore','--quiet','--',str(authority)],cwd=ROOT).returncode==0, 'PRIVATE_IGNORED')
        return cls(output,c,d['head'],authority,d)

    def authority(self):
        from dotenv import dotenv_values
        from .provision import authority_parameters
        values=dotenv_values(self.authority_file,interpolate=False)
        require(all(values.get(k) for k in ('DATABASE_ADMIN_URL','MIGRATION_DATABASE_URL')), 'NO_AUTHORITY_FALLBACK')
        admin=authority_parameters(self.config,values['DATABASE_ADMIN_URL'],'postgres')
        authority_parameters(self.config,values['MIGRATION_DATABASE_URL'],'doi_pin_migrator')
        return values,admin

    def approval(self):
        from .s1_execute import source_hashes
        o=self.output
        manifest=json.loads((o/'S1_EXECUTION_MANIFEST.json').read_text(encoding='utf8'))
        admission=json.loads((o/'CLEAN_SEEDED_ADMISSION.json').read_text(encoding='utf8'))
        gate=json.loads((o/'SETUP_REVIEW_APPROVAL.json').read_text(encoding='utf8'))
        index=self.manifest['fixture_index']
        require(manifest['fixture_runid']==self.config.run_id and manifest['budget_used_before']==index-1 and manifest['budget_used_after']==index and manifest['fixture_limit']==self.manifest['fixture_limit'], 'FRESH_BUDGET')
        if index>=4:
            from datetime import datetime,timezone
            allocation=json.loads((ROOT/f'.local/s1-laptop/authorizations/fixture{index}.provision.once.json').read_text(encoding='utf8'))
            require(allocation==dict(output=str(o),fixture=self.config.run_id,budget_before=index-1,budget_after=index,
                manifest_sha256=sha(o/'S1_EXECUTION_MANIFEST.json')),'FIXTURE4_ALLOCATION' if index==4 else 'FIXTURE5_ALLOCATION')
            issued=datetime.fromisoformat(gate['issued_at']);expires=datetime.fromisoformat(gate['not_after'])
            require(issued.tzinfo is not None and expires.tzinfo is not None
                and 0<(expires-issued).total_seconds()<=600 and issued<=datetime.now(timezone.utc)<expires,'FRESH_APPROVAL_EXPIRED')
            require((o/'LEDGER_OBSERVER_OWNERSHIP.json').is_file(),'FRESH_LEDGER_OWNERSHIP')
            owner=json.loads((o/'LEDGER_OBSERVER_OWNERSHIP.json').read_text(encoding='utf8'))
            require(owner['fixture']==self.config.run_id and owner['provenance']['kind']=='OFFICIAL_CREATION',
                'FRESH_LEDGER_OWNERSHIP')
        if index>=5:
            require(gate['foreign_probe_sha256']==sha(o/'FOREIGN_PROBE_ADMISSION.json'),'FOREIGN_APPROVAL_BINDING')
            extension_file=ROOT/'.local/s1-laptop/authorizations'/('S1_BUDGET_EXTENSION_FINAL12_20261204.json' if self.manifest['fixture_limit']==12 else 'S1_BUDGET_EXTENSION_DATASHAPE_20261202.json' if self.manifest['fixture_limit']==11 else 'S1_BUDGET_EXTENSION_20261202.json')
            extension=json.loads(extension_file.read_text())
            expected=(11,12,1) if self.manifest['fixture_limit']==12 else (6,11,5) if self.manifest['fixture_limit']==11 else (4,10,6)
            require(extension['verdict']=='PASS' and (extension['used_before'],extension['limit'],extension['remaining_required_fixtures'])==expected
                and manifest['budget_extension_sha256']==sha(extension_file),'APPROVED_BUDGET_EXTENSION')
        if index==12 and self.manifest['fixture_limit']==12:
            replacement=ROOT/'.local/s1-laptop/authorizations/S1_FINAL12_REPLACEMENT_20261204.json'
            review=json.loads(replacement.read_text());failed=ROOT/'.local/s1-laptop/fixture11-20261202-d6d1415eaa4d'
            require(review['verdict']=='APPROVED_REPLACEMENT_NOT_PASS' and review['reviewer']=='independent_setup_review'
                and review['failed_index']==11 and review['allocation_index']==12 and review['x05_index']==10
                and review['failed_status']=='FAILED' and Path(review['failed_output']).resolve()==failed.resolve()
                and review['primary_failure_sha256']==sha(failed/'PRIMARY_FAILURE.json')
                and review['consumed_sha256']==sha(failed/'portable_setup_authorization_consumed.json')
                and manifest['replacement_review_sha256']==sha(replacement),'FAILED_FIXTURE_REPLACEMENT_SCOPE')
        elif index==7 and self.manifest['fixture_limit']==11:
            replacement=ROOT/'.local/s1-laptop/authorizations/S1_DATASHAPE_REPLACEMENT_20261202.json'
            review=json.loads(replacement.read_text());failed=Path(review['failed_output'])
            require(review['verdict']=='APPROVED_REPLACEMENT_NOT_PASS' and review['failed_index']==6
                and review['allocation_index']==7 and review['x05_index']==6 and review['failed_status']=='FAILED'
                and review['primary_failure_sha256']==sha(failed/'PRIMARY_FAILURE.json')
                and review['consumed_sha256']==sha(failed/'portable_setup_authorization_consumed.json')
                and manifest['replacement_review_sha256']==sha(replacement),'FAILED_FIXTURE_REPLACEMENT_SCOPE')
        elif index>=6:
            previous=ROOT/f'.local/s1-laptop/authorizations/fixture{index-1}.verified.json'
            review=json.loads(previous.read_text())
            result=Path(review['output'])/'S1_VERTICAL_RESULT.json'
            require(review['verdict']=='PASS' and review['index']==index-1 and review['reviewer']=='independent_setup_review'
                and manifest['previous_review_sha256']==sha(previous) and review['result_sha256']==sha(result)
                and json.loads(result.read_text())['passed'] is True,'PREVIOUS_FIXTURE_NOT_VERIFIED')
        require(gate['verdict']=='PASS' and gate['head']==self.head and gate['profile']=='laptop'
            and gate['fixture_runid']==self.config.run_id and gate['output']==str(o), 'NEW_SETUP_REVIEW')
        require(gate['source_hashes']==manifest['source_hashes']==source_hashes(), 'APPROVAL_SOURCE')
        for key,name in [('manifest_sha256','S1_EXECUTION_MANIFEST.json'),('admission_sha256','CLEAN_SEEDED_ADMISSION.json'),('profile_sha256','environment_profile.json'),('public_sha256','public.json'),('private_sha256','private_s1.json')]:
            require(gate[key]==sha(o/name), 'APPROVAL_BINDING:'+key)
        if (o/'LEDGER_OBSERVER_OWNERSHIP.json').exists():
            require(gate['ledger_ownership_sha256']==sha(o/'LEDGER_OBSERVER_OWNERSHIP.json'),'APPROVAL_LEDGER_OWNERSHIP')
        require(admission['passed'] is True and admission['profile']=='laptop' and admission['head']==self.head
            and admission['fixture']==self.config.run_id and admission['system_identifier']==self.config.system_identifier, 'MACHINE_ADMISSION')
        return gate

    def consume_setup(self):
        from .s1_execute import source_hashes
        o=self.output;gate=self.approval()
        require(not any((o/name).exists() for name in ('setup_intent.json','portable_setup_authorization_consumed.json')), 'NO_SETUP_REPLAY')
        identifier=str(UUID(gate['authorization_id']))
        directory=ROOT/'.local/s1-laptop/authorizations';directory.mkdir(parents=True,exist_ok=True)
        index=self.manifest['fixture_index']
        atomic_json(directory/f'fixture{index}.once.json',dict(output=str(o),head=self.head,fixture=self.config.run_id,authorization_id=identifier,budget_used_before=index-1,budget_used_after=index))
        # Global one-use identity + exact output binding, separate from PC markers.
        atomic_json(directory/(identifier+'.once.json'),dict(output=str(o),profile='laptop',head=self.head,fixture=self.config.run_id,approval_sha256=sha(o/'SETUP_REVIEW_APPROVAL.json')))
        atomic_json(o/'portable_setup_authorization_consumed.json',dict(authorization_id=identifier,source_hashes=source_hashes(),head=self.head,profile_sha256=sha(o/'environment_profile.json')))
        return issue_dispatch(o)

    def validate_consumed(self):
        from .s1_execute import source_hashes
        gate=self.approval();o=self.output
        consumed=json.loads((o/'portable_setup_authorization_consumed.json').read_text())
        identifier=str(UUID(gate['authorization_id']))
        directory=ROOT/'.local/s1-laptop/authorizations'
        once=json.loads((directory/(identifier+'.once.json')).read_text())
        index=self.manifest['fixture_index']
        budget=json.loads((directory/f'fixture{index}.once.json').read_text())
        require(consumed==dict(authorization_id=identifier,source_hashes=source_hashes(),head=self.head,profile_sha256=sha(o/'environment_profile.json')), 'CONSUMED_BINDING')
        require(once==dict(output=str(o),profile='laptop',head=self.head,fixture=self.config.run_id,approval_sha256=sha(o/'SETUP_REVIEW_APPROVAL.json')), 'GLOBAL_AUTHORIZATION_BINDING')
        require(budget==dict(output=str(o),head=self.head,fixture=self.config.run_id,authorization_id=identifier,budget_used_before=index-1,budget_used_after=index), 'GLOBAL_FIXTURE_BINDING')


def empty_mock_ledger(output):
    from .s1_ledger_observer import assert_empty,ledger_path
    output=Path(output).absolute();ledger=ledger_path(output/'ledgers/payment.sqlite3')
    require(ledger.is_relative_to(output) and ledger.is_file(), 'OWNED_EMPTY_MOCK_LEDGER')
    record=json.loads((output/'LEDGER_OBSERVER_OWNERSHIP.json').read_text(encoding='utf8'))
    return assert_empty(ledger,record)


def execute(output):
    """Future setup only: no plan/provision fallback; independent admission required."""
    from .s1_execute import admit_fixture, run
    p=Profile.load(output)
    if p.manifest['fixture_index']>=4:
        from .s1_process_guard import inventory,tail,path
        require(tail(sys.orig_argv,ROOT)[1:5]==['-m','tools.g6_business.s1_profile','execute','--output']
            and path(sys.orig_argv[6],ROOT)==path(p.output,ROOT),'FRESH_INTENDED_COMMAND')
        require(not inventory(ROOT,sys.orig_argv)['survivors'],'FRESH_SURVIVING_PROCESS')
        p.approval()  # Repeat after live checks at consume; no authority from a stale initial check.
    actual=admit_fixture(p.output)  # Real current dedicated-runtime admission, no mock result.
    expected=json.loads((p.output/'REAL_FIXTURE_ADMISSION.json').read_text(encoding='utf8'))
    same_admission(actual,expected)
    from .s1_scope import runtime_readonly
    from psycopg import sql
    secret=json.loads((p.output/'private_s1.json').read_text(encoding='utf8'))
    with runtime_readonly(p.config,secret['runtime_password']) as db:
        if p.manifest['fixture_index']>=4:
            expected=json.loads((p.output/'CLEAN_SEEDED_ADMISSION.json').read_text(encoding='utf8'))['seeded_digests']
            actual={name:list(db.execute(sql.SQL("SELECT count(*),md5(COALESCE(string_agg(md5(to_jsonb(t)::text),'' ORDER BY md5(to_jsonb(t)::text)),'')) FROM {} t").format(sql.Identifier(p.config.schema,name))).fetchone()) for name in expected}
            require(len(expected)==39 and actual==expected,'FRESH_FULL_SEEDED_CONTENT')
        # Live clean-seeded boundary, not a historical/adopted PC fixture.
        for table,count in [('users',3),('device_events',10),*[(t,0) for t in ('auth_sessions','audit_events','qr_challenges','swap_transactions','payments','recovery_cases','recovery_operations','recovery_attestations','device_commands','resource_reservations','outbox_messages','refunds')]]:
            require(db.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(p.config.schema,table))).fetchone()[0]==count, 'CLEAN_SEEDED:'+table)
        require(db.execute(sql.SQL("SELECT count(*) FROM {} WHERE accepted=false AND processing_error='SIMULATION_SEED_UNVERIFIED' AND kind='TELEMETRY'").format(sql.Identifier(p.config.schema,'device_events'))).fetchone()[0]==10, 'ONLY_UNVERIFIED_OFFICIAL_SEED_EVENTS')
    require(not (p.output/'ledgers/S01.sqlite3').exists(), 'FRESH_DEVICE_LEDGER')
    empty_mock_ledger(p.output)
    if p.manifest['fixture_index']>=5:
        import psycopg
        from .s1_foreign_probe import revalidate
        _,admin=p.authority()
        with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=5000 -clock_timeout=2000') as connection:
            revalidate(p.output,p.config,connection)
    token=p.consume_setup()
    run(p.output,continuation=False,_laptop_dispatch=token)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['validate','execute']);parser.add_argument('--output',required=True)
    args=parser.parse_args()
    if args.stage=='validate':Profile.load(args.output);print('PROFILE SOURCE BINDING PASS; LIVE ADMISSION NOT RUN')
    else:execute(args.output)
