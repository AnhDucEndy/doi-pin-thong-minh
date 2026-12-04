"""Single canonical, process-local authority for the reviewed S1 dispatch.

No disk token or recovery path. Durable approval consumption belongs to Profile;
only its successful completion may issue a token. Both CLI and imported consumers
import these primitives, never maintain their own registry.
"""
from pathlib import Path
from threading import Lock

from .adapter import require

_TOKENS = {}
_LOCK = Lock()


def issue_dispatch(output):
    from .s1_execute import source_hashes
    binding = (str(Path(output).resolve()), source_hashes())
    token = object()
    with _LOCK:
        _TOKENS[token] = binding
    return token


def take_dispatch(output, token):
    from .s1_execute import source_hashes
    expected = (str(Path(output).resolve()), source_hashes())
    with _LOCK:
        # A failed binding consumes this token too; it cannot be tried elsewhere.
        actual = _TOKENS.pop(token, None)
    require(token is not None and actual == expected, 'NEW_IN_PROCESS_SETUP_DISPATCH')
