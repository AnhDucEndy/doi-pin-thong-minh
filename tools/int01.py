"""Windows, local B3 only. A start always creates a new development instance."""
import argparse
from contextlib import ExitStack, contextmanager
from getpass import getpass
import json
import os
from pathlib import Path
import queue
import secrets
import socket
import subprocess
import sys
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'services/backend')]
HOME = ROOT / '.local/int01'
PROFILE = ROOT / '.local/pc-b1b/b3-pg-86a3792eed7a49f18bc0cc72b3e2b7c5/private.json'
NODE = ROOT / '.local/pc-b1b/toolchain/node-v24.22.3-win-x64/node.exe'
WEB = ROOT / 'apps/web'
HOST = '127.0.0.1'
PORTS = (8000, 8001, 5173)
API, MOCK, UI = [f'http://{HOST}:{port}' for port in PORTS]
DB = 'b3_test_86a3792eed7a'
SYSTEM = '7718066056386408486'
REV = '0012_compensation'
STATIONS = ('S01', 'S02')
ACTIONS = {'inspect': 'COMPENSATION_INSPECT', 'return': 'COMPENSATION_RETURN',
           'committed': 'COMPENSATION_COMMITTED', 'verify': 'VERIFY_NO_DELIVERY_INSPECT'}


class Refused(Exception):
    pass


def check(ok, code):
    if not ok:
        raise Refused(code)


def save(path, data):
    with path.open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2)


def check_url(value, role):
    from sqlalchemy.engine import make_url
    u = make_url(value)
    check((u.drivername, u.host, u.port, u.database, u.username) ==
          ('postgresql+psycopg', HOST, 5450, DB, role) and u.password and not u.query, 'B3_URL')


def admit():
    raw = json.loads(subprocess.check_output(
        ['docker', 'inspect', 'doi-pin-b3-86a3792eed7a-db-1'], timeout=10))[0]
    check(raw['Id'] == 'fc27487dec767340d652477089c219e20140351336cddc32af348bdcbd6533f4'
          and raw['State']['Running'] and raw['State']['Health']['Status'] == 'healthy'
          and raw['Image'] == 'sha256:b60e90042aa6b8dbecd58e224b3e36114dbf8ad754465264c2476ad58a86e45c'
          and raw['NetworkSettings']['Ports']['5432/tcp'] == [{'HostIp': HOST, 'HostPort': '5450'}]
          and list(raw['NetworkSettings']['Networks']) == ['doi-pin-b3-86a3792eed7a_default']
          and [m.get('Name') for m in raw['Mounts']] == ['doi-pin-b3-86a3792eed7a_postgres17_data'],
          'B3_CONTAINER')
    p = json.loads(PROFILE.read_text())
    for key, role in [('DATABASE_ADMIN_URL', 'postgres'), ('MIGRATION_DATABASE_URL', 'doi_pin_migrator'),
                      ('DATABASE_URL', 'doi_pin_runtime')]:
        check_url(p[key], role)
    return p


def provision(folder):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from app.config import Settings
    from app.domain.refund_protocol import require_isolated_database, require_connected_database
    from app.infrastructure.db import Database
    from app.seed import seed
    from tools.provision_database import provision_roles, apply_grants, validate_roles

    p = admit()
    schema = folder.name
    settings = Settings(p['DATABASE_URL'], schema)
    require_isolated_database(settings)
    admin = create_engine(p['DATABASE_ADMIN_URL'], hide_parameters=True, connect_args={'connect_timeout': 5})
    print('B3 admission / migration', schema, flush=True)
    try:
        with admin.begin() as conn:
            identity = conn.execute(text("SELECT current_database(),system_identifier::text,"
                                         "current_setting('server_version_num') FROM pg_control_system()")).one()
            check(tuple(identity) == (DB, SYSTEM, '170012'), 'B3_IDENTITY')
            check(not conn.scalar(text('SELECT 1 FROM pg_namespace WHERE nspname=:s'), {'s': schema}),
                  'SCHEMA_COLLISION')
            os.environ.update({k: p[k] for k in ('MIGRATION_DATABASE_URL', 'MIGRATOR_PASSWORD', 'RUNTIME_PASSWORD')})
            os.environ['DATABASE_SCHEMA'] = schema
            with conn.connection.driver_connection.cursor() as cur:
                validate_roles(cur)
                provision_roles(cur, schema)
        command.upgrade(Config(str(ROOT / 'services/backend/alembic.ini')), REV)
        with admin.begin() as conn, conn.connection.driver_connection.cursor() as cur:
            check(apply_grants(cur, schema) == REV, 'GRANTS')
    finally:
        admin.dispose()
        for k in ('MIGRATION_DATABASE_URL', 'MIGRATOR_PASSWORD', 'RUNTIME_PASSWORD'):
            os.environ.pop(k, None)
    passwords = {k: secrets.token_urlsafe(18) for k in ('admin', 'technician', 'customer')}
    keys = {k: secrets.token_urlsafe(32) for k in STATIONS}
    owner = Database(Settings(p['MIGRATION_DATABASE_URL'], schema))
    try:
        seed(owner, passwords, keys)
    finally:
        owner.engine.dispose()
    save(folder / 'accounts.private.json', passwords)
    db = Database(settings)
    require_connected_database(db, settings)
    with db.sessions() as session:
        facts = session.execute(text("SELECT current_user,version_num,has_schema_privilege(current_schema(),'CREATE'),"
                                     "has_table_privilege('audit_events','INSERT'),has_table_privilege('audit_events','UPDATE'),"
                                     "has_table_privilege('audit_events','DELETE') FROM alembic_version")).one()
        check(tuple(facts) == ('doi_pin_runtime', REV, False, True, False, False), 'RUNTIME')
        check(session.scalar(text('SELECT count(*) FROM outbox_messages')) == 0, 'OUTBOX_NOT_EMPTY')
    save(folder / 'admission.json', dict(database=DB, system=SYSTEM, schema=schema, revision=REV,
                                         runtime=facts[0], create=False, audit_append_only=True))
    return settings, db, keys, passwords


def service(sim, action, operation, token):
    from simulators.device.service import perform
    tasks = sim.http.get('/v1/device/recovery-tasks').raise_for_status().json()['items']
    matches = [t for t in tasks if t.get('task_kind') == ACTIONS[action]
               and t.get('protocol_version') == ('0.3' if action == 'verify' else 'P8-COMP-0.1')
               and t.get('context', {}).get('operation_id') == operation
               and t.get('effect_allowed') is (action == 'return')]
    check(len(matches) == 1, 'TASK_NOT_CURRENT_OR_AMBIGUOUS')
    return perform(sim, matches[0], technician_token=token)


class OperatorMenu:
    """Numbers belong to this process only. Never reassign a number to another task."""
    def __init__(self):
        self.items = {}

    def show(self, station, kind, identity, actions):
        key = (station, kind, identity, actions)
        number = self.items.setdefault(key, str(len(self.items) + 1))
        print(f'{station} {kind} {identity} | ' + ' / '.join(
            f'{action} {station} {number}' for action in actions), flush=True)

    def command(self, station, item):
        kind = item['kind']
        if kind in ('OPEN_RETURN', 'OPEN_SUPPLY'):
            self.show(station, kind, item['id'], ('command', 'nack' if kind == 'OPEN_RETURN' else 'nack-supply'))

    def resolve(self, args):
        if len(args) != 3 or not args[2].isdecimal():
            return args
        action, station, number = args
        for (code, kind, identity, actions), index in self.items.items():
            if index == number and code == station and action in actions:
                return [action, station, identity]
        raise Refused('UNKNOWN_SELECTION')

    def display(self, sim):
        code = sim.code
        commands = sim.http.get('/v1/device/commands', params={'limit': 100}).raise_for_status().json()['items']
        tasks = sim.http.get('/v1/device/recovery-tasks').raise_for_status().json()['items']
        print(f'{code} | DEMO-{code} | boot {sim.boot} | {len(commands)} commands | {len(tasks)} tasks')
        for row in sim.conn.execute('SELECT id,status,effects FROM commands ORDER BY rowid DESC LIMIT 3'):
            print('ledger', *row)
        for item in commands:
            self.command(code, item)
        for task in tasks:
            kind = task.get('task_kind')
            op = task.get('context', {}).get('operation_id')
            for action, name in ACTIONS.items():
                if kind == name and op and task.get('effect_allowed') is (action == 'return'):
                    self.show(code, kind, op, (action,))
        print(f'qr {code} | rfid {code} | snapshot {code} | payment | callbacks | refund | stop', flush=True)


def console(commands):
    while True:
        try:
            args = input().split()
            if not args:
                continue
            password = None
            if args[0] in ('qr', 'rfid') and len(args) == 2:
                password = getpass(args[0].upper() + ' (hidden): ') if sys.stdin.isatty() else input()
            elif args[0] in ACTIONS and not sys.stdin.isatty() and len(args) == 3:
                password = input()
            elif args[0] in ACTIONS:
                if not sys.stdin.isatty():
                    continue
                password = getpass('Technician password: ')
            commands.put((args, password))
            password = None
        except (EOFError, KeyboardInterrupt):
            return


def operate(args, password, sims, client, ticks):
    from simulators.device.main import Simulator
    if len(args) == 1 and args[0] in ticks:
        print(args[0], 'tick:', ticks[args[0]](), flush=True)
        return
    check(len(args) >= 2 and args[1] in sims, 'EXPECTED_ACTION_STATION')
    action, code, *params = args
    sim = sims[code]
    if action in ('qr', 'rfid') and not params and password:
        method = action.upper()
        request_id = str(uuid4())
        print(method, 'request', request_id, flush=True)
        response = sim.http.post('/v1/device/verifications', headers={'Idempotency-Key': request_id},
                                 json={'method': method, 'credential': password})
        response.raise_for_status()
        check(response.status_code == 201 and response.json()['state'] == 'VERIFIED', method + '_NOT_VERIFIED')
        print('VERIFIED', response.json()['id'], flush=True)
    elif action == 'snapshot' and not params:
        row = sim.conn.execute("""SELECT id FROM events WHERE sent=1 AND json_extract(body,'$.kind')='SNAPSHOT'
            AND json_extract(body,'$.boot_id')=? AND json_extract(receipt,'$.processing_state')='PROCESSED'
            ORDER BY rowid DESC LIMIT 1""", (sim.boot,)).fetchone()
        check(row, 'NO_PROCESSED_SNAPSHOT')
        print(code, 'SNAPSHOT', row[0], flush=True)
    elif action == 'tasks' and not params:
        tasks = sim.http.get('/v1/device/recovery-tasks').raise_for_status().json()['items']
        for t in tasks:
            print(t.get('task_kind'), t.get('context', {}).get('operation_id'), flush=True)
        print('tasks:', len(tasks), flush=True)
    elif action in ACTIONS and len(params) == 1:
        result = client.post(API + '/v1/auth/login', json={'username': 'technician', 'password': password})
        token = result.raise_for_status().json()['access_token']
        outcome = service(sim, action, params[0], token)
        if action == 'verify':
            from simulators.device.no_delivery import flush
            pending = sim.conn.execute('SELECT operation_id FROM nd_receipts WHERE sent=0').fetchall()
            check([r[0] for r in pending] == params, 'RECEIPT_NOT_UNIQUE_OR_ALREADY_SENT')
            flush(sim)
            row = sim.conn.execute('SELECT status FROM nd_receipt_dispositions WHERE operation_id=?', params).fetchone()
            check(row and row[0] == 202, 'NO_DELIVERY_RECEIPT_UNCONFIRMED')
        print(outcome, flush=True)
    elif action in ('command', 'nack', 'nack-supply') and len(params) == 1:
        items = sim.http.get('/v1/device/commands', params={'limit': 100}).raise_for_status().json()['items']
        exact = [c for c in items if c['id'] == params[0]]
        check(len(exact) == 1, 'COMMAND_NOT_CURRENT')
        original = sim.scenario
        try:
            if action in ('nack', 'nack-supply'):
                expected = 'OPEN_SUPPLY' if action == 'nack-supply' else 'OPEN_RETURN'
                check(exact[0]['kind'] == expected, 'EXPECTED_' + expected[5:])
                sim.scenario = 'nack'
            result = Simulator.handle(sim, exact[0])
        finally:
            sim.scenario = original
        sim.settle(sim.flush())
        print(result, flush=True)
    else:
        raise Refused('INVALID_COMMAND')


def wait_for(probe, name, seconds=30):
    import httpx
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if probe():
                return
        except httpx.TransportError:
            pass
        time.sleep(.15)
    raise Refused('TIMEOUT_' + name)


@contextmanager
def server(app, port):
    import uvicorn
    instance = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, proxy_headers=False,
                              access_log=False, log_config=None, timeout_graceful_shutdown=10))
    thread = threading.Thread(target=instance.run)
    thread.start()
    try:
        wait_for(lambda: instance.started or not thread.is_alive(), str(port))
        check(instance.started, 'SERVER_START')
        yield thread
    finally:
        instance.should_exit = True
        thread.join(20)
        check(not thread.is_alive(), 'SERVER_STOP_TIMEOUT')


@contextmanager
def frontend():
    # Vite receives no Python, DB, device or payment environment. Pipe EOF also
    # shuts down this child if the supervisor exits unexpectedly.
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP') if k in os.environ}
    env['DEV_API_TARGET'] = API
    env['INT01_PORT'] = str(PORTS[2])
    env['INT01_RUN'] = uuid4().hex
    js = """
import {createServer} from 'vite';
process.stdin.on('end', () => process.exit(0)).resume();
const port = Number(process.env.INT01_PORT);
const server = await createServer({envFile:false,cacheDir:'node_modules/.vite-'+port,server:{port,
  headers:{'X-INT01':process.env.INT01_RUN},fs:{strict:true,allow:[process.cwd()]}
}});
await server.listen();
console.log('Vite ready');
"""
    child = subprocess.Popen([NODE, '--input-type=module', '-e', js], cwd=WEB, env=env,
                             stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        yield child, env['INT01_RUN']
    finally:
        child.stdin.close()
        try:
            child.wait(8)
        except subprocess.TimeoutExpired:
            child.terminate()
            child.wait(5)
            raise Refused('VITE_FORCED_STOP')
        check(child.returncode == 0, 'VITE_EXIT')


def smoke(client, passwords):
    results = {}
    for user, password in passwords.items():
        login = client.post(UI + '/v1/auth/login', json=dict(username=user, password=password))
        check(login.status_code == 200, 'LOGIN_' + user)
        data = login.json()
        headers = {'Authorization': 'Bearer ' + data['access_token']}
        read = client.get(UI + '/v1/me', headers=headers)
        check(read.status_code == 200 and read.json()['id'] == data['user']['id']
              and read.json()['role'] == user.upper() and read.json()['username'] == user, 'ME_' + user)
        logout = client.post(UI + '/v1/auth/logout', headers={**headers, 'Idempotency-Key': str(uuid4())})
        logout.raise_for_status()
        results[user] = [login.status_code, read.status_code, logout.status_code]
    return results


@contextmanager
def device_loop(db, policy):
    from app.workers import device
    from app.workers.retry import run_tick
    done = threading.Event()

    def run():
        while not done.is_set():
            run_tick(lambda: device.tick(db, policy), 'device')
            done.wait(.5)

    thread = threading.Thread(target=run)
    thread.start()
    try:
        yield thread
    finally:
        done.set()
        thread.join()


def heartbeats(db, sims):
    from sqlalchemy import text
    with db.sessions() as session:
        rows = session.execute(text("""
            SELECT d.serial, d.boot_id::text, count(*)
            FROM devices d JOIN device_events e ON e.device_id=d.id AND e.boot_id=d.boot_id
            WHERE e.kind='HEARTBEAT' AND e.accepted AND e.processed_at IS NOT NULL
            GROUP BY d.serial,d.boot_id
        """)).all()
    check({serial: boot for serial, boot, _ in rows} ==
          {'DEMO-' + code: sim.boot for code, sim in sims.items()}, 'LIVE_BOOT')
    return {serial: count for serial, _, count in rows}


def run(folder, operator_pipe=False):
    import httpx
    from app.config import approved_policy
    from app.main import create_app
    from app.workers import payment, refund
    from simulators.payment.main import create_app as provider
    from simulators.device.main import Simulator

    menu = OperatorMenu()

    class ManualSimulator(Simulator):
        def handle(self, command):
            # Polling can advertise a command but never actuate it.
            menu.command(self.code, command)

    policy = approved_policy()
    check(NODE.is_file() and (WEB / 'node_modules/vite/package.json').is_file(), 'NODE_VITE')
    for port in PORTS:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((HOST, port))
    os.environ['PAYMENT_MOCK_URL'] = MOCK
    for name in ('DEVICE_KEY_DERIVATION_SECRET', 'PAYMENT_SERVICE_KEY', 'PAYMENT_CALLBACK_KEY'):
        os.environ[name] = secrets.token_urlsafe(32)
    settings, db, keys, passwords = provision(folder)
    with ExitStack() as stack:
        stack.callback(db.engine.dispose)
        client = stack.enter_context(httpx.Client(trust_env=False, timeout=5))
        mock = provider(folder / 'provider.sqlite3', scenario='success', enable_refunds=True)
        provider_thread = stack.enter_context(server(mock, PORTS[1]))
        check(client.get(MOCK + '/mock/v1/charges/' + str(uuid4())).status_code == 401, 'MOCK_AUTH')
        # Only do the initial ticks on the empty fresh outbox before opening the API.
        ticks = {'payment': lambda: payment.tick(db),
                 'refund': lambda: refund.tick(db, development=True, settings=settings)}
        initial = {k: fn() for k, fn in ticks.items()}
        check(initial == {'payment': 0, 'refund': 0}, 'NONEMPTY_WORK')
        from simulators.payment.callbacks import deliver
        ticks['callbacks'] = lambda: deliver(mock.state.ledger, API + '/v1/payment-events')
        api = create_app(settings, enable_refund_development=True, enable_compensation_development=True)
        backend = stack.enter_context(server(api, PORTS[0]))
        health = client.get(API + '/health').raise_for_status().json()
        check(health['database'] == 'connected', 'API')
        worker = stack.enter_context(device_loop(db, policy))
        sims = {}
        for code in STATIONS:
            sim = ManualSimulator(code, keys[code], API, folder / (code + '.sqlite3'), 'physical')
            stack.callback(sim.close)
            sims[code] = sim
            sim.cycle()
        first = heartbeats(db, sims)
        vite, run_id = stack.enter_context(frontend())

        def ready():
            check(vite.poll() is None, 'VITE_EXIT')
            page = client.get(UI).raise_for_status()
            return (page.headers.get('X-INT01') == run_id and '/src/main.tsx' in page.text
                    and client.get(UI + '/health').raise_for_status().json() == health)

        wait_for(ready, 'VITE')
        results = smoke(client, passwords)
        for sim in sims.values():
            sim.cycle()
        second = heartbeats(db, sims)
        check(all(second[k] > first[k] for k in first), 'HEARTBEAT_PROGRESS')
        state = dict(pid=os.getpid(), vite=vite.pid, url=UI, api=API, mock=MOCK, schema=folder.name,
                     roles_login_me_logout=results, empty_ticks=initial, health=health,
                     boots={k: s.boot for k, s in sims.items()}, heartbeats=second)
        save(folder / 'ready.json', state)
        print('READY', UI, 'accounts:', folder.relative_to(ROOT) / 'accounts.private.json', flush=True)
        print('menu S01 | menu S02 | payment | callbacks | refund | stop', flush=True)
        commands = queue.Queue()
        if sys.stdin.isatty() or operator_pipe:
            threading.Thread(target=console, args=(commands,), daemon=True).start()
        due = time.monotonic() + policy['telemetry_interval_seconds']
        watching = set()
        while not (folder / 'stop').exists():
            check(all(t.is_alive() for t in (worker, backend, provider_thread)) and vite.poll() is None,
                  'SERVICE_EXIT')
            if time.monotonic() >= due:
                for sim in sims.values():
                    sim.cycle()
                due = time.monotonic() + policy['telemetry_interval_seconds']
                heartbeats(db, sims)
                for station in sorted(watching):
                    print(station, 'CYCLE_PROCESSED', flush=True)
                watching.clear()
            (folder / 'pulse').touch()
            try:
                args, password = commands.get(timeout=.25)
            except queue.Empty:
                continue
            if args == ['stop']:
                break
            try:
                if args[0] == 'menu':
                    check(len(args) == 2 and args[1] in sims, 'EXPECTED_MENU_STATION')
                    menu.display(sims[args[1]])
                    continue
                operate(menu.resolve(args), password, sims, client, ticks)
                if args[0] in ('verify', 'inspect'):
                    watching.add(args[1])
            except (Refused, httpx.HTTPStatusError) as error:
                reason = str(error) if isinstance(error, Refused) else error.response.status_code
                if isinstance(error, httpx.HTTPStatusError):
                    try:
                        code = error.response.json().get('code')
                        if code in ('RECOVERY_FENCE_CONFLICT', 'ACTIVE_TRANSACTION', 'CREDENTIAL_INVALID',
                                    'QR_EXPIRED', 'QR_ALREADY_USED', 'QR_STATION_FORBIDDEN',
                                    'QUIESCENCE_REQUIRED', 'EVENT_STALE', 'VERSION_CONFLICT', 'FORBIDDEN'):
                            reason = f'{reason} {code}'
                    except (ValueError, AttributeError):
                        pass
                print('Refused', reason, flush=True)
            finally:
                password = None
    save(folder / 'stopped.json', dict(vite_exit=vite.returncode, services_joined=True))


def active():
    name = (HOME / 'current').read_text()
    import re
    check(re.fullmatch('b3_test_[a-f0-9]{16}', name), 'INVALID_INSTANCE')
    return HOME / name


def main():
    global HOME, PORTS, API, MOCK, UI
    import msvcrt
    sys.stdout.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['start', 'status', 'stop'])
    parser.add_argument('--int02', action='store_true', help='Separate local integration instance on 8010/8011/5183')
    parser.add_argument('--operator-pipe', action='store_true', help='Read explicit commands from a private parent pipe')
    args = parser.parse_args()
    if args.int02:
        HOME = ROOT / '.local/int02'
        PORTS = (8010, 8011, 5183)
        API, MOCK, UI = [f'http://{HOST}:{port}' for port in PORTS]
    if args.operator_pipe:
        import stat
        check(args.action == 'start' and stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode), 'PIPE_REQUIRED')
    if args.action != 'start':
        if not (HOME / 'current').exists():
            print('NOT STARTED')
            return
        folder = active()
        if (folder / 'stopped.json').exists() or (folder / 'failed.json').exists():
            print(folder.name, 'STOPPED' if (folder / 'stopped.json').exists() else 'FAILED')
            return
        if args.action == 'stop':
            (folder / 'stop').touch()
            until = time.monotonic() + 60
            while not (folder / 'stopped.json').exists():
                check(time.monotonic() < until and not (folder / 'failed.json').exists(), 'STOP_UNCONFIRMED')
                time.sleep(.25)
            print('STOPPED', folder.name)
            return
        pulse = folder / 'pulse'
        if not pulse.exists() or time.time() - pulse.stat().st_mtime > 20:
            raise Refused('STARTING_OR_UNRESPONSIVE')
        print((folder / 'ready.json').read_text())
        return

    os.chdir(ROOT)
    for key in list(os.environ):
        if key.startswith(('PG', 'DATABASE_', 'MIGRATION_', 'PAYMENT_', 'DEMO_', 'DEVICE_', 'UVICORN_')):
            del os.environ[key]
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    threading.excepthook = lambda a: print('Worker error:', a.exc_type.__name__, flush=True)
    import logging
    logging.disable(logging.CRITICAL)
    HOME.mkdir(parents=True, exist_ok=True)
    check(HOME.resolve().is_relative_to(ROOT / '.local'), 'INSTANCE_ROOT')
    with (HOME / 'lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        folder = HOME / ('b3_test_' + uuid4().hex[:16])
        folder.mkdir()
        (HOME / 'current').write_text(folder.name)
        try:
            run(folder, args.operator_pipe)
        except BaseException as error:
            save(folder / 'failed.json', {'error': type(error).__name__})
            raise
        print('STOPPED', folder.name)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        import traceback
        print('INT01:', str(error) if isinstance(error, Refused) else type(error).__name__,
              getattr(error, 'errno', None))
        for frame in traceback.extract_tb(error.__traceback__):
            print(Path(frame.filename).name, frame.name, frame.lineno)
        sys.exit(1)
