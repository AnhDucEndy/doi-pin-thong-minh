"""INT-02 operator commands. Never expose credentials in terminal output."""
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import int01


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('PYTHON_DOTENV_DISABLED', '1')


def test_private_qr_read(capsys):
    sim = SimpleNamespace(http=Mock())
    response = sim.http.post.return_value
    response.status_code = 201
    response.json.return_value = {'state': 'VERIFIED', 'id': 'example'}
    int01.operate(['qr', 'S01'], 'private-test', {'S01': sim}, None, {})
    args, kwargs = sim.http.post.call_args
    assert args == ('/v1/device/verifications',)
    assert UUID(kwargs['headers']['Idempotency-Key']).version == 4
    assert kwargs['json'] == {'method': 'QR', 'credential': 'private-test'}
    out = capsys.readouterr().out
    assert 'VERIFIED example' in out and 'private-test' not in out


def test_wrong_station_and_inline_secret_refused():
    sim = SimpleNamespace(http=Mock())
    for args in [['qr', 'S02'], ['qr', 'S01', 'inline']]:
        with pytest.raises(int01.Refused):
            int01.operate(args, 'private-test', {'S01': sim}, None, {})
    sim.http.post.assert_not_called()


def test_snapshot_current_boot_processed_only(capsys):
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE events(id TEXT, sent INT, body TEXT, receipt TEXT)')
    sim = SimpleNamespace(conn=conn, boot='live')
    for name, boot, status in [('ok', 'live', 'PROCESSED'), ('old', 'old', 'PROCESSED'),
                               ('failed', 'live', 'REJECTED')]:
        conn.execute('INSERT INTO events VALUES (?,1,?,?)', (name, json.dumps(dict(kind='SNAPSHOT', boot_id=boot)),
                                                             json.dumps(dict(processing_state=status))))
    int01.operate(['snapshot', 'S01'], None, {'S01': sim}, None, {})
    assert capsys.readouterr().out.strip() == 'S01 SNAPSHOT ok'
    conn.close()
