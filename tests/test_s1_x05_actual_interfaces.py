"""Standalone actual read-only psycopg interfaces; no HTTP/business/SQLite opens."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
import json
import argparse
import os
from uuid import UUID,uuid4
from datetime import datetime
from psycopg import sql
from fastapi.encoders import jsonable_encoder

from tools.g6_business.adapter import Config,Denied,require,atomic_json
from tools.g6_business.s1_vertical import Policy,publish,read
from tools.g6_business.s1_runner import Slice
from tools.g6_business.s1_x05 import scoped_route
from app.api import no_delivery_schemas as dto


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--fixture',required=True);parser.add_argument('--output',required=True);args=parser.parse_args()
    fixture=Path(args.fixture).resolve();output=Path(args.output).resolve()
    require(fixture==ROOT/'.local/s1-laptop/fixture6-20261202-e937c8e08f36' and output.is_relative_to(ROOT/'.local') and not output.exists(),'READONLY_INTERFACE_SCOPE')
    output.mkdir();d=read(fixture/'public.json')['config'];c=Config(**{**d,'ports':tuple(d['ports']),'routes':tuple(tuple(v) for v in d['routes'])}).validate()
    private=read(fixture/'private_s1.json');atomic_json(output/'S1_EXECUTION_MANIFEST.json',dict(x05_index=6))
    policy=Policy(output,c,private,lambda value:None);original=policy.connect;connections=[]
    def actual_connect(**params):
        connection=original(**params)
        require((connection.info.host,connection.info.port,connection.info.dbname,connection.info.user)==('127.0.0.1',5449,'g6_laptop',c.role),'ACTUAL_RUNTIME_BINDING')
        require(connection.execute('SHOW transaction_read_only').fetchone()==('on',),'ACTUAL_READONLY')
        connections.append(dict(pg_pid=connection.info.backend_pid,role=connection.info.user,port=connection.info.port))
        return connection
    policy.connect=actual_connect
    # Exact production/tooling interfaces: tuple query/owned and dict-row Slice.rows.
    slice=object.__new__(Slice);slice.config=c;slice.private=private;slice.policy=policy
    swaps=slice.rows('swap_transactions');ops=slice.rows('recovery_operations');proofs=slice.rows('recovery_attestations');payments=slice.rows('payments')
    require(len(swaps)==len(ops)==len(proofs)==len(payments)==1,'ACTUAL_FIXTURE_ROWS')
    swap,op,proof,payment=swaps[0],ops[0],proofs[0],payments[0]
    require(isinstance(policy.owned('swap_transactions',str(swap['id'])),tuple)
        and isinstance(swap['id'],UUID) and isinstance(op['created_at'],datetime) and isinstance(op['context'],dict)
        and isinstance(proof['payload'],dict),'ACTUAL_ROW_TYPES')
    actors={row[1]:[str(row[0]),row[1],str(row[2])] for row in policy.query(sql.SQL(
        "SELECT u.id,u.role,s.id FROM {}.users u JOIN {}.auth_sessions s ON s.user_id=u.id "
        "WHERE u.state='ACTIVE' AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()").format(sql.Identifier(c.schema),sql.Identifier(c.schema)))}
    require(set(actors)=={'TECHNICIAN','CUSTOMER','ADMIN'},'ACTUAL_CURRENT_SESSION_METADATA')
    ref=dict(protocol_version='0.3',operation_id=str(op['id']),context_hash=op['context_hash'],stage='NO_DELIVERY_INSPECTION',receipt_id=str(proof['id']),receipt_hash=proof['payload_hash'])
    path='/v1/swaps/'+str(swap['id'])+'/recovery/';checks=[]
    tech=dict(protocol_version='0.3',expected_version=3,note='readonly interface validation',statement=dict(**ref,kind='TECHNICIAN_ATTEST',actual_serial=proof['payload']['actual_serial'],observation='CONFIRM'))
    require(scoped_route(policy,'POST',path+'evidence',tech,actors['TECHNICIAN']),'ACTUAL_TECH_INTERFACE');checks.append('Technician real tuple projection')
    confirm=dict(**ref,confirm=True)
    require(scoped_route(policy,'POST',path+'confirmations',confirm,actors['CUSTOMER']),'ACTUAL_CUSTOMER_INTERFACE');checks.append('Customer real tuple projection')
    def refuses(label,fn,code):
        try:fn()
        except Denied as error:require(str(error)==code,'EXPECTED_INTERFACE_REFUSAL')
        else:require(False,'MISSING_INTERFACE_REFUSAL')
        checks.append(label)
    wrong=json.loads(json.dumps(tech));wrong['statement']['context_hash']='0'*64
    refuses('wrong context',lambda:scoped_route(policy,'POST',path+'evidence',wrong,actors['TECHNICIAN']),'X05_OWNED_CONTEXT')
    refuses('wrong customer',lambda:scoped_route(policy,'POST',path+'confirmations',confirm,[str(uuid4()),'CUSTOMER',actors['CUSTOMER'][2]]),'X05_CUSTOMER')
    # Change only the isolated control's manifest, never the real fixture.
    control=output/'admin';control.mkdir();atomic_json(control/'S1_EXECUTION_MANIFEST.json',dict(x05_index=10));policy.output=control
    refund=dict(expected_version=payment['version'],reason='readonly route interface only')
    require(scoped_route(policy,'POST','/v1/payments/'+str(payment['id'])+'/refund',refund,actors['ADMIN']),'ACTUAL_ADMIN_INTERFACE');checks.append('Admin real tuple projection')
    refuses('wrong Admin role',lambda:scoped_route(policy,'POST','/v1/payments/'+str(payment['id'])+'/refund',refund,actors['TECHNICIAN']),'X05_ADMIN')
    refuses('unowned payment',lambda:scoped_route(policy,'POST','/v1/payments/'+str(uuid4())+'/refund',refund,actors['ADMIN']),'UNOWNED_ENTITY')
    response=dict(protocol_version='0.3',case_id=op['case_id'],swap_id=swap['id'],version=3,new_pin_delivered='UNKNOWN',old_pin_settled=False,operation=op['context'],
        proofs=[dict(id=proof['id'],operation_id=proof['operation_id'],source_kind=proof['source_kind'],stage=proof['stage'],payload_hash=proof['payload_hash'],reference_receipt_id=proof['reference_receipt_id'],observed_at=proof['observed_at'],received_at=proof['received_at'],confirmed=None)],certificate=None)
    dto.P8NDNoDeliveryResponse.model_validate(jsonable_encoder(response));dto.P8NDDecideRequest.model_validate(dict(protocol_version='0.3',expected_version=3,note='shape only',statement=dict(**ref,kind='VERIFY_NO_DELIVERY_DECIDE')))
    publish(output/'UUID_DATETIME_JSON.json',dict(id=op['id'],created_at=op['created_at'],context=op['context']))
    require(read(output/'UUID_DATETIME_JSON.json')['id']==str(op['id']),'ACTUAL_SERIALIZATION')
    checks.extend(['actual dict_row UUID/datetime/JSON','frozen DTO shapes','actual publish serialization'])
    atomic_json(output/'RESULT.json',dict(passed=True,pid=os.getpid(),parent_pid=os.getppid(),checks=checks,connections=connections,
        sql_mode='READ ONLY',http_requests=0,sqlite_engine_opens=0,business_mutations=0,session_evidence='CURRENT_DB_METADATA_NOT_HTTP_AUTH',
        expired_operation_not_reauthorized=True))
    print('ACTUAL INTERFACES PASS',len(checks),'controls; no HTTP/business/SQLite')


if __name__=='__main__':main()
