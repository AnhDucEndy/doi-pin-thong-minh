"""Exact standalone S1 child response smoke. Synthetic HTTP only; DB/SQLite denied."""
import json
import os
from pathlib import Path
import sys
import threading
from uuid import uuid4

from tools.g6_business.adapter import Config,Denied,require
from tools.g6_business.native import install


def run(output,policy_class):
    from http.server import HTTPServer,BaseHTTPRequestHandler
    import httpx
    from tools.g6_business.s1_vertical import read,publish
    # The class passed from the script must be __main__.Policy, not a package copy.
    require(policy_class.__module__=='__main__','EXACT_SCRIPT_POLICY')
    require(not any(k in os.environ for k in ('DATABASE_ADMIN_URL','MIGRATION_DATABASE_URL','PGPASSWORD','PGSERVICE','PGPASSFILE','HTTP_PROXY','HTTPS_PROXY')),'CHILD_ENV_AUTHORITY')
    require(os.environ.get('PYTHON_DOTENV_DISABLED')=='1','NO_DOTENV_FALLBACK')
    d=read(output/'smoke_public.json')['config']
    c=Config(**{**d,'ports':tuple(d['ports']),'routes':tuple(tuple(v) for v in d['routes'])}).validate()
    events=[];server_count=[]
    def record(value):events.append(value)
    private=dict(runtime_password='synthetic-unused-password',payment_key='synthetic-unused-payment-key',device_keys={'S01':'synthetic-only-device-key-32chars'})
    policy=policy_class(output,c,private,record)
    def forbidden(*a,**kw):raise Denied('SMOKE_DB_SQLITE_FORBIDDEN')
    policy.connect=forbidden
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            case=self.headers.get('X-Smoke-Case','valid');server_count.append(case)
            value=dict(event_id=body['event_id'],duplicate=False,processing_state='QUEUED')
            if case=='badbody':value['duplicate']='false'
            if case=='wrongidentity':value['event_id']=str(uuid4())
            raw=(b'{' if case=='badjson' else json.dumps(value).encode())
            self.send_response(500 if case=='badstatus' else 202);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    # Bind BEFORE native guard installation; no DNS/HTTP fallback after install.
    server=HTTPServer(('127.0.0.1',c.ports[0]),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    results=[]
    try:
        install(c,private['runtime_password'],output,record,connect_policy=forbidden,http_policy=policy.http,sqlite_policy=forbidden,http_response_policy=policy.response)
        import dotenv,psycopg,sqlite3
        require(dotenv.load_dotenv() is False,'NO_DOTENV_FALLBACK')
        with httpx.Client(trust_env=False,follow_redirects=False,timeout=3) as client:
            url='http://127.0.0.1:'+str(c.ports[0])
            body=dict(event_id=str(uuid4()))
            for case in ('valid','badstatus','badbody','wrongidentity','badjson'):
                try:
                    response=client.post(url+'/v1/device/events',json=body,headers={'X-Device-Key':private['device_keys']['S01'],'X-Smoke-Case':case})
                except Denied as e:
                    require(case!='valid','SMOKE_POSITIVE_FAILED');results.append(dict(case=case,rejected=True,code=str(e)))
                else:
                    require(case=='valid' and response.status_code==202 and response.json()['event_id']==body['event_id'],'SMOKE_NEGATIVE_ACCEPTED')
                    results.append(dict(case=case,passed=True))
            before=len(server_count)
            for case,method,path,payload in (
                ('invalidaction','POST','/v1/device/recovery-observations',{'protocol_version':'0.2'}),
                ('refundroute','POST','/mock/v1/refunds',{}),('unknownroute','GET','/not-authorized',{})):
                try:client.request(method,url+path,json=payload,headers={'X-Device-Key':private['device_keys']['S01']})
                except Denied as e:results.append(dict(case=case,rejected=True,code=str(e)))
                else:require(False,'SMOKE_UNAUTHORIZED_ACCEPTED')
            require(len(server_count)==before,'SMOKE_DENIED_REQUEST_REACHED_SERVER')
        try:policy.response(httpx.Request('GET',url+'/not-authorized'),httpx.Response(200,json={}))
        except Denied as e:results.append(dict(case='unauthorizedresponse',rejected=True,code=str(e)))
        else:require(False,'SMOKE_UNAUTHORIZED_RESPONSE')
        for label,call in (('database',lambda:psycopg.connect()),('sqlite',lambda:sqlite3.connect(output/'forbidden.sqlite3'))):
            try:call()
            except Denied as e:results.append(dict(case=label,rejected=True,code=str(e)))
            else:require(False,'SMOKE_STORAGE_REACHED')
        try:policy.eligible(None)
        except Denied as e:
            require(str(e)=='SMOKE_DB_SQLITE_FORBIDDEN','SMOKE_ELIGIBILITY_IMPORT_PATH')
            results.append(dict(case='eligibility_main_import_storage_denied',rejected=True,code=str(e)))
        else:require(False,'SMOKE_ELIGIBILITY_STORAGE_REACHED')
    except Exception as error:
        chain=[];current=error
        while current is not None and len(chain)<8:
            chain.append(dict(type=type(current).__name__,errno=getattr(current,'errno',None),winerror=getattr(current,'winerror',None)))
            current=current.__cause__ or current.__context__
        publish(output/'SMOKE_FAILURE.json',dict(chain=chain,server_requests=len(server_count)))
        raise
    finally:
        server.shutdown();server.server_close();thread.join(timeout=3);require(not thread.is_alive(),'SMOKE_SERVER_JOIN')
    publish(output/'SMOKE_RESULT.json',dict(passed=True,pid=os.getpid(),parent_pid=os.getppid(),executable=sys.executable,
        argv=sys.argv,isolated=sys.flags.isolated,dont_write_bytecode=sys.dont_write_bytecode,policy_module=policy_class.__module__,
        results=results,server_requests=len(server_count),native_events=events,environment_keys=sorted(os.environ),database_traffic=0,sqlite_opens=0))
    print(json.dumps(dict(smoke='PASS',pid=os.getpid(),controls=len(results),actual_policy_module=policy_class.__module__)),flush=True)
