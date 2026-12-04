"""Windows exclusive, sealed-source SQLite snapshots; source is never opened by SQLite.

Only a separately approved ownership record supplies expected files. SHM is
preserved/hashed but never trusted as database content. Exports are private local
evidence, not a license to regard an old snapshot as current after locks release.
"""
from contextlib import closing
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from .adapter import require,atomic_json

ROOT=Path(__file__).resolve().parents[2]


def digest(data):return hashlib.sha256(data).hexdigest()


def ledger_path(value):
    # Inspect the supplied logical path before resolve can erase a reparse alias.
    logical=Path(value).absolute()
    require(logical.is_relative_to(ROOT) and '..' not in logical.parts,'LEDGER_OWNED_PATH')
    for p in (logical,*logical.parents):
        if not p.is_relative_to(ROOT):break
        require(not p.is_symlink() and not p.is_junction(),'LEDGER_ALIAS_OR_REPARSE')
    require(logical.resolve()==logical and logical.name=='payment.sqlite3','LEDGER_OWNED_PATH')
    return logical


class Info(ctypes.Structure):
    _fields_=[('attributes',wintypes.DWORD),('created',wintypes.FILETIME),
        ('accessed',wintypes.FILETIME),('written',wintypes.FILETIME),
        ('volume',wintypes.DWORD),('size_high',wintypes.DWORD),('size_low',wintypes.DWORD),
        ('links',wintypes.DWORD),('index_high',wintypes.DWORD),('index_low',wintypes.DWORD)]


class ExclusiveFiles:
    def __init__(self,ledger):
        self.ledger=ledger_path(ledger);self.handles={};self.data={};self.facts={}

    def names(self):
        # Include unexpected companions, not just two suffixes in a broad ignore.
        return {p.name for p in self.ledger.parent.glob(self.ledger.name+'*')}

    def info(self,h):
        value=Info();require(self.k.GetFileInformationByHandle(h,ctypes.byref(value)),'LEDGER_FILE_IDENTITY')
        require(not value.attributes & 0x400 and value.links==1,'LEDGER_ALIAS_OR_REPARSE')
        return dict(volume=value.volume,index=(value.index_high<<32)|value.index_low,
            created=(value.created.dwHighDateTime<<32)|value.created.dwLowDateTime,
            written=(value.written.dwHighDateTime<<32)|value.written.dwLowDateTime,
            bytes=(value.size_high<<32)|value.size_low)

    def __enter__(self):
        require(os.name=='nt','LEDGER_WINDOWS_ONLY')
        require(self.ledger.name=='payment.sqlite3' and self.ledger.is_relative_to(ROOT)
            and not self.ledger.is_symlink(),'LEDGER_OWNED_PATH')
        self.k=ctypes.WinDLL('kernel32',use_last_error=True)
        self.k.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
        self.k.CreateFileW.restype=wintypes.HANDLE
        self.k.GetFileInformationByHandle.argtypes=[wintypes.HANDLE,ctypes.POINTER(Info)]
        self.k.ReadFile.argtypes=[wintypes.HANDLE,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
        self.k.CloseHandle.argtypes=[wintypes.HANDLE]
        try:
            names=self.names();base=self.ledger.name
            require(base in names and names<={base,base+'-wal',base+'-shm'},'LEDGER_UNEXPECTED_COMPANION')
            for name in [base,*sorted(names-{base})]:
                p=self.ledger.with_name(name)
                require(not p.is_symlink(),'LEDGER_ALIAS_OR_REPARSE')
                # Share=0 fails if a reader, writer or writable mapping exists;
                # handles are noninheritable and held through snapshot inspection.
                h=self.k.CreateFileW(str(p),0x80000000,0,None,3,0x00200000,None)
                require(h not in (None,ctypes.c_void_p(-1).value),'LEDGER_NOT_EXCLUSIVE')
                self.handles[name]=h
                meta=self.info(h);require(meta['bytes']<=16*1024*1024,'LEDGER_SIZE_BOUND')
                buffer=ctypes.create_string_buffer(max(1,meta['bytes']));read=wintypes.DWORD()
                require(self.k.ReadFile(h,buffer,meta['bytes'],ctypes.byref(read),None)
                    and read.value==meta['bytes'],'LEDGER_READ_COMPLETE')
                data=buffer.raw[:read.value]
                self.data[name]=data;self.facts[name]={**meta,'sha256':digest(data)}
            self.verify()
            return self
        except BaseException:
            self.__exit__(*__import__('sys').exc_info());raise

    def verify(self):
        require(self.names()==set(self.handles),'LEDGER_INVENTORY_CHANGED')
        for name,h in self.handles.items():
            require(self.info(h)=={k:v for k,v in self.facts[name].items() if k!='sha256'},'LEDGER_IDENTITY_CHANGED')

    def __exit__(self,typ,value,tb):
        errors=[]
        for name,h in reversed(list(self.handles.items())):
            if not self.k.CloseHandle(h):errors.append(name)
        self.handles.clear()
        if errors and typ is None:require(False,'LEDGER_HANDLE_CLOSE')
        elif errors and value is not None:value.add_note('LEDGER_HANDLE_CLOSE')


def ownership(record,ledger):
    ledger=ledger_path(ledger);base=ledger.name
    require(record['kind']=='S1_PREBUSINESS_LEDGER_OWNERSHIP_V1'
        and record['ledger']==str(ledger) and record['fixture']
        and record['provenance']['kind'] in ('OFFICIAL_CLONE','OFFICIAL_CREATION','REVIEWED_OBSERVER_COMPANIONS')
        and len(record['provenance']['evidence_sha256'])==64,'LEDGER_OWNERSHIP')
    names=set(record['files'])
    require(base in names and names<={base,base+'-wal',base+'-shm'},'LEDGER_OWNERSHIP_FILES')
    require((base+'-wal' in names)==(base+'-shm' in names),'LEDGER_COMPANION_PAIR')
    if base+'-shm' in names:
        require(record['provenance']['kind']=='REVIEWED_OBSERVER_COMPANIONS'
            and record['files'][base+'-shm']['bytes']==32768,'LEDGER_COMPANION_PROVENANCE')
    return {str(Path('ledgers')/n).replace('\\','/') for n in names}


def seal_new_clone(ledger,fixture,expected_main_sha256,evidence_sha256,*,official_creation=False):
    """Trusted prepare only: no sidecar adoption; bind copied original digest."""
    ledger=ledger_path(ledger)
    with ExclusiveFiles(ledger) as captured:
        require(set(captured.facts)=={ledger.name} and captured.facts[ledger.name]['sha256']==expected_main_sha256,
            'LEDGER_NEW_CLONE_ONLY')
        return dict(kind='S1_PREBUSINESS_LEDGER_OWNERSHIP_V1',ledger=str(ledger),fixture=fixture,
            provenance=dict(kind='OFFICIAL_CREATION' if official_creation else 'OFFICIAL_CLONE',evidence_sha256=evidence_sha256),files=captured.facts)


def observe(ledger,record):
    """Export a consistent copied main+WAL snapshot, read its committed state."""
    ledger=ledger_path(ledger);ownership(record,ledger)
    with ExclusiveFiles(ledger) as captured:
        require(captured.facts==record['files'],'LEDGER_SEAL_MISMATCH')
        data=captured.data[ledger.name]
        require(data[:16]==b'SQLite format 3\x00','LEDGER_SQLITE_HEADER')
        directory=ROOT/'.local/s1-ledger-observations'/uuid4().hex
        require(directory.parent.resolve()==directory.parent,'LEDGER_EXPORT_ALIAS')
        directory.mkdir(parents=True,exist_ok=False)
        for name in (ledger.name,ledger.name+'-wal'):
            if name in captured.data:
                with (directory/name).open('xb') as stream:
                    raw=captured.data[name];require(stream.write(raw)==len(raw),'LEDGER_SNAPSHOT_WRITE')
                    stream.flush();os.fsync(stream.fileno())
        atomic_json(directory/'SOURCE.json',dict(ledger=str(ledger),files=captured.facts,
            ownership_sha256=digest(json.dumps(record,sort_keys=True).encode()),source_exclusive=True))
        # Source SHM never enters the snapshot. SQLite reconstructs its own WAL
        # index on this disposable copy. No immutable=1 or source checkpoint.
        with closing(sqlite3.connect((directory/ledger.name).as_uri()+'?mode=ro',uri=True,timeout=1,isolation_level=None)) as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            integrity=db.execute('PRAGMA integrity_check').fetchall()
            tables={v[0] for v in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            require(tables=={'charges','callback_deliveries'},'LEDGER_TABLES')
            counts={name:db.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in sorted(tables)}
            db.rollback()
        captured.verify()
        result=dict(counts=counts,integrity_ok=integrity==[('ok',)],
            wal_bytes=len(captured.data.get(ledger.name+'-wal',b'')),source_files=captured.facts,
            source_unchanged=True,connection_closed=True,
            snapshot_export=str(directory))
    result['source_handles_closed_on_return']=True
    atomic_json(directory/'RESULT.json',result)
    return result


def assert_empty(ledger,record):
    result=observe(ledger,record)
    require(result['integrity_ok'] and result['wal_bytes']==0
        and all(v==0 for v in result['counts'].values()),'LEDGER_NOT_CLEAN_EMPTY')
    return result
