"""Actual harmless S1 child-env/native-role verification, no business mutation."""
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend'),str(ROOT/'.venv/Lib/site-packages')]


def main():
    from tools.g6_business.adapter import Config,require
    from tools.g6_business.s1_scope import CHILD_KEYS,runtime_readonly
    require({k.upper() for k in os.environ}<=CHILD_KEYS,'S1_CHILD_ENV')
    d=json.loads(os.environ['S1_CONFIG']);c=Config(**{**d,'ports':tuple(d['ports']),'routes':tuple(tuple(r) for r in d['routes'])}).validate()
    with runtime_readonly(c,os.environ['S1_RUNTIME_PASSWORD']) as db:
        row=db.execute('SELECT current_database(),session_user,current_user,current_schema(),pg_backend_pid(),current_setting(\'transaction_read_only\')').fetchone()
        # search_path is set by native guard; no admin metadata call in child.
        require(row[:4]==(c.database,c.role,c.role,c.schema) and row[5]=='on','S1_ACTUAL_NATIVE_BINDING')
    print(json.dumps(dict(pid=os.getpid(),parent_pid=os.getppid(),environment_keys=sorted(os.environ),
                         database=row[0],role=row[1],schema=row[3],pg_pid=row[4],read_only=row[5])))
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as e:
        print(json.dumps(dict(error_type=type(e).__name__)),file=sys.stderr);raise SystemExit(1)
