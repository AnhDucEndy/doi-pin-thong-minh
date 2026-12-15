"""Explicit commands only, on the selected simulator."""
import io
from pathlib import Path
import queue
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import int01


@pytest.mark.parametrize('action', ['inspect', 'return', 'committed', 'verify'])
def test_private_operator_pipe(action, monkeypatch, capsys):
    monkeypatch.setattr(sys, 'stdin', io.StringIO(f'{action} S01 selected\nprivate-test\n'))
    commands = queue.Queue()
    int01.console(commands)
    assert commands.get_nowait() == ([action, 'S01', 'selected'], 'private-test')
    assert commands.empty() and not capsys.readouterr().out


@pytest.mark.parametrize('action,kind,count', [
    ('nack', 'OPEN_SUPPLY', 1), ('nack-supply', 'OPEN_RETURN', 1),
    ('nack-supply', 'OPEN_SUPPLY', 0), ('nack-supply', 'OPEN_SUPPLY', 2),
    ('nack-supply', 'OPEN_SUPPLY', 1),
])
def test_only_exact_authorized_fault(action, kind, count, monkeypatch):
    from simulators.device.main import Simulator
    sim = Mock(scenario='success')
    item = dict(id='selected', kind=kind)
    sim.http.get.return_value.raise_for_status.return_value.json.return_value = {
        'items': [dict(id='different', kind=kind)] + [item] * count}
    calls = []
    monkeypatch.setattr(Simulator, 'handle', lambda s, c: calls.append((s.scenario, c)))
    args = ([action, 'S01', 'selected'], None, {'S01': sim}, None, {})
    if count == 1 and kind == 'OPEN_SUPPLY' and action == 'nack-supply':
        int01.operate(*args)
        assert calls == [('nack', item)]
    else:
        with pytest.raises(int01.Refused):
            int01.operate(*args)
        assert not calls
    assert sim.scenario == 'success'
