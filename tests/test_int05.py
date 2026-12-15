from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import int01
from app.application.compensation import display_limits


def test_menu_numbers_never_retarget():
    menu = int01.OperatorMenu()
    for identity in ('first', 'first', 'second'):
        menu.command('S01', dict(kind='OPEN_RETURN', id=identity))
    menu.show('S01', 'COMPENSATION_RETURN', 'op', ('return',))
    assert menu.resolve(['command', 'S01', '1'])[-1] == 'first'
    assert menu.resolve(['nack', 'S01', '2'])[-1] == 'second'
    assert menu.resolve(['return', 'S01', '3'])[-1] == 'op'
    for args in ('command S02 1', 'nack-supply S01 2', 'return S01 2', 'inspect S01 3', 'command S01 0'):
        with pytest.raises(int01.Refused):
            menu.resolve(args.split())


def test_rfid_uses_selected_device_only(capsys):
    sim, other = Mock(), Mock()
    response = sim.http.post.return_value
    response.status_code = 201
    response.json.return_value = dict(state='VERIFIED', id='swap')
    int01.operate(['rfid', 'S02'], 'private-test', {'S01': other, 'S02': sim}, None, {})
    assert sim.http.post.call_args.kwargs['json'] == dict(method='RFID', credential='private-test')
    assert 'private-test' not in capsys.readouterr().out
    other.http.post.assert_not_called()


def test_deadline_cannot_be_extended_by_post_or_ack():
    start = datetime.now(timezone.utc)
    op = dict(expires_at=start + timedelta(seconds=120))
    assert display_limits(op, [])['proof_deadline'] is None
    proofs = [dict(source_kind='SIMULATOR', observed_at=start+timedelta(seconds=2),
                   received_at=start+timedelta(seconds=3), payload={'no_delivery': {'observed_at': start.isoformat()}}),
              dict(source_kind='POST_SIMULATOR', observed_at=start+timedelta(seconds=10),
                   received_at=start+timedelta(seconds=11))]
    assert not display_limits(op, proofs)['terminal_ack']
    proofs.append(dict(source_kind='TERMINAL_ACK'))
    assert display_limits(op, proofs)['terminal_ack']
    assert display_limits(op, proofs)['proof_deadline'] == start+timedelta(seconds=15)
    op['expires_at'] = start+timedelta(seconds=12)
    assert display_limits(op, proofs)['proof_deadline'] == op['expires_at']
