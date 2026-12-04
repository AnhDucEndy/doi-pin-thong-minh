"""Native Windows file exclusivity and actual SQLite WAL snapshot controls."""
from contextlib import closing
import copy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from simulators.payment.main import Ledger
from tools.g6_business import s1_ledger_observer as observer
from tools.g6_business.adapter import Denied


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def make(tmp_path):
    ledger=tmp_path/'payment.sqlite3';Ledger(ledger)
    record=observer.seal_new_clone(ledger,'controlled',sha(ledger),'0'*64)
    return ledger,record


def legacy_record(ledger):
    before=sha(ledger)
    with closing(sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True)) as db:
        assert db.execute('SELECT count(*) FROM charges').fetchone()==(0,)
    assert sha(ledger)==before
    with observer.ExclusiveFiles(ledger) as locked:
        assert set(locked.facts)=={ledger.name,ledger.name+'-wal',ledger.name+'-shm'}
        return dict(kind='S1_PREBUSINESS_LEDGER_OWNERSHIP_V1',ledger=str(ledger),fixture='controlled',
            provenance=dict(kind='REVIEWED_OBSERVER_COMPANIONS',evidence_sha256='1'*64),files=locked.facts)


@pytest.mark.parametrize('companions',[False,True])
def test_repeated_native_observation_preserves_exact_source(tmp_path,companions):
    ledger,record=make(tmp_path)
    if companions:record=legacy_record(ledger)
    before={p.name:sha(p) for p in tmp_path.glob('payment.sqlite3*')}
    exports=[]
    for _ in range(3):
        result=observer.assert_empty(ledger,record)
        exports.append(result['snapshot_export'])
        assert result['counts']=={'charges':0,'callback_deliveries':0}
        assert result['connection_closed'] and result['source_handles_closed_on_return']
        assert {p.name:sha(p) for p in tmp_path.glob('payment.sqlite3*')}==before
        with observer.ExclusiveFiles(ledger) as locked:assert locked.facts==record['files']
    assert len(set(exports))==3


def test_source_never_sqlite_opened_and_snapshot_connection_closed(tmp_path,monkeypatch):
    ledger,record=make(tmp_path);original=sqlite3.connect;connections=[]
    def tracked(database,*a,**kw):
        assert str(database).startswith((observer.ROOT/'.local/s1-ledger-observations').as_uri())
        assert 'immutable' not in database
        assert kw.get('uri') is True
        db=original(database,*a,**kw);connections.append(db);return db
    monkeypatch.setattr(observer.sqlite3,'connect',tracked)
    observer.assert_empty(ledger,record)
    assert len(connections)==1
    with pytest.raises(sqlite3.ProgrammingError):connections[0].execute('SELECT 1')


def test_snapshot_connection_failure_releases_all_source_handles(tmp_path,monkeypatch):
    ledger,record=make(tmp_path)
    def fail(*a,**kw):raise RuntimeError('CONTROLLED_SNAPSHOT_OPEN_FAILURE')
    monkeypatch.setattr(observer.sqlite3,'connect',fail)
    with pytest.raises(RuntimeError,match='CONTROLLED_SNAPSHOT_OPEN_FAILURE'):observer.observe(ledger,record)
    with observer.ExclusiveFiles(ledger) as locked:assert locked.facts==record['files']


def test_committed_wal_row_is_visible_but_never_clean_eligible(tmp_path):
    ledger,record=make(tmp_path)
    script="import sqlite3,os,sys;d=sqlite3.connect(sys.argv[1]);d.execute(\"INSERT INTO charges VALUES('k','p','s','h','r',9000,'VND','SUCCEEDED',NULL)\");d.commit();os._exit(41)"
    p=subprocess.run([sys.executable,'-B','-c',script,str(ledger)],capture_output=True,timeout=15)
    assert p.returncode==41
    with observer.ExclusiveFiles(ledger) as captured:
        assert captured.facts[ledger.name+'-wal']['bytes']>0
        record=dict(kind='S1_PREBUSINESS_LEDGER_OWNERSHIP_V1',ledger=str(ledger),fixture='controlled',
            provenance=dict(kind='REVIEWED_OBSERVER_COMPANIONS',evidence_sha256='2'*64),files=captured.facts)
    result=observer.observe(ledger,record)
    assert result['counts']['charges']==1 and result['wal_bytes']>0
    assert result['integrity_ok']
    with pytest.raises(Denied,match='LEDGER_NOT_CLEAN_EMPTY'):observer.assert_empty(ledger,record)
    (tmp_path/'wal_result.json').write_text(json.dumps(result),encoding='utf8')


@pytest.mark.parametrize('mode',['reader','writer'])
def test_open_sqlite_reader_or_writer_blocks_exclusive_observer(tmp_path,mode):
    ledger,record=make(tmp_path)
    with closing(sqlite3.connect(ledger)) as db:
        db.execute('BEGIN' if mode=='reader' else 'BEGIN IMMEDIATE')
        db.execute('SELECT count(*) FROM charges').fetchone()
        with pytest.raises(Denied,match='LEDGER_NOT_EXCLUSIVE'):observer.observe(ledger,record)
        db.rollback()


@pytest.mark.parametrize('mode',['foreign','stale','unexpected','missing_pair','provenance'])
def test_sidecar_identity_inventory_and_provenance_fail_closed(tmp_path,mode):
    ledger,record=make(tmp_path);record=legacy_record(ledger)
    if mode=='foreign':
        # Replace only a synthetic record's identity; no real file is deleted.
        record=copy.deepcopy(record);record['files'][ledger.name+'-shm']['index']+=1
    elif mode=='stale':
        record=copy.deepcopy(record);record['files'][ledger.name+'-shm']['written']-=1
    elif mode=='unexpected':(tmp_path/'payment.sqlite3-foreign').write_bytes(b'unknown')
    elif mode=='missing_pair':record=copy.deepcopy(record);record['files'].pop(ledger.name+'-shm')
    else:record=copy.deepcopy(record);record['provenance']['kind']='unverified'
    with pytest.raises(Denied):observer.observe(ledger,record)


def test_hardlink_rejected(tmp_path):
    ledger,record=make(tmp_path);os.link(ledger,tmp_path/'alias.sqlite3')
    with pytest.raises(Denied,match='LEDGER_ALIAS_OR_REPARSE'):observer.observe(ledger,record)


def test_junction_ancestor_rejected(tmp_path):
    target=tmp_path/'target';target.mkdir();ledger,record=make(target)
    junction=tmp_path/'alias'
    p=subprocess.run(['cmd','/c','mklink','/J',str(junction),str(target)],capture_output=True,timeout=10)
    assert p.returncode==0,p.stderr.decode(errors='replace')
    with pytest.raises(Denied,match='LEDGER_ALIAS_OR_REPARSE'):
        observer.observe(junction/'payment.sqlite3',record)


def test_profile_helper_does_not_erase_junction_before_validation(tmp_path):
    from tools.g6_business.s1_profile import empty_mock_ledger
    output=tmp_path/'output';(output/'ledgers').mkdir(parents=True)
    ledger,record=make(output/'ledgers')
    (output/'LEDGER_OBSERVER_OWNERSHIP.json').write_text(json.dumps(record))
    junction=tmp_path/'alias'
    p=subprocess.run(['cmd','/c','mklink','/J',str(junction),str(output)],capture_output=True,timeout=10)
    assert p.returncode==0
    with pytest.raises(Denied,match='LEDGER_ALIAS_OR_REPARSE'):empty_mock_ledger(junction)
