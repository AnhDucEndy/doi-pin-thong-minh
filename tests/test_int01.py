"""Launcher boundaries only. No PostgreSQL or provider operations."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import int01


@pytest.mark.parametrize('url', [
    '127.0.0.1:5432/b3_test_86a3792eed7a',
    '127.0.0.1:5448/doi_pin_g6_df268aa6e107',
    '127.0.0.1:5450/b3_test_other',
    'localhost:5450/b3_test_86a3792eed7a',
    '127.0.0.1:5450/b3_test_86a3792eed7a?host=elsewhere',
])
def test_database_target(url):
    with pytest.raises(int01.Refused):
        int01.check_url('postgresql+psycopg://doi_pin_runtime:dummy@' + url, 'doi_pin_runtime')


def test_wrong_role():
    with pytest.raises(int01.Refused):
        int01.check_url('postgresql+psycopg://postgres:dummy@127.0.0.1:5450/' + int01.DB, 'doi_pin_runtime')


def test_service_actions_on_one_live_object(monkeypatch):
    monkeypatch.setenv('PYTHON_DOTENV_DISABLED', '1')
    from simulators.device import service
    sim = SimpleNamespace(http=Mock(), boot='same')
    perform = Mock()
    monkeypatch.setattr(service, 'perform', perform)
    tasks = sim.http.get.return_value.raise_for_status.return_value.json
    for command, kind in [('verify', 'VERIFY_NO_DELIVERY_INSPECT'), ('inspect', 'COMPENSATION_INSPECT'),
                          ('return', 'COMPENSATION_RETURN'), ('committed', 'COMPENSATION_COMMITTED')]:
        task = dict(task_kind=kind, context={'operation_id': 'current'}, effect_allowed=command == 'return',
                    protocol_version='0.3' if command == 'verify' else 'P8-COMP-0.1')
        for bad in [[], [task, task], [dict(task, protocol_version='other')],
                    [dict(task, effect_allowed=command != 'return')], [dict(task, context={})]]:
            tasks.return_value = {'items': bad}
            with pytest.raises(int01.Refused):
                int01.service(sim, command, 'current', 'tech')
            perform.assert_not_called()
        tasks.return_value = {'items': [task]}
        int01.service(sim, command, 'current', 'tech')
        perform.assert_called_once_with(sim, task, technician_token='tech')
        perform.reset_mock()


def test_no_implicit_financial_tick(monkeypatch):
    monkeypatch.setenv('PYTHON_DOTENV_DISABLED', '1')
    ticks = {'payment': Mock(), 'refund': Mock()}
    with pytest.raises(int01.Refused):
        int01.operate(['refund', 'extra'], None, {}, None, ticks)
    int01.operate(['payment'], None, {}, None, ticks)
    ticks['payment'].assert_called_once_with()
    ticks['refund'].assert_not_called()


def test_no_instance_path_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(int01, 'HOME', tmp_path)
    (tmp_path / 'current').write_text('../historical')
    with pytest.raises(int01.Refused):
        int01.active()
