"""Shared setup for the integration test suite.

Loads a gitignored ``.env`` file at the repo root, if present, into the
process environment before test collection. The senscritique library itself
never reads env vars or dotenv files, by design (see AUTH_SPEC.md); only this
test suite does, so ``tests/integration/test_live_auth.py`` can pick up
``SENSCRITIQUE_EMAIL`` / ``SENSCRITIQUE_PASSWORD`` without adding a
python-dotenv dependency. Real environment variables always win: this never
overwrites a value that is already set.
"""

from __future__ import annotations

import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = _REPO_ROOT / ".env"


def _load_dotenv(path: Path) -> None:
    """Parse a minimal ``KEY=VALUE`` dotenv file into ``os.environ``.

    Blank lines and lines starting with ``#`` are skipped. Values may be
    wrapped in matching single or double quotes, which are stripped. This is
    intentionally not a full dotenv parser (no interpolation, no export
    keyword, no multiline values): just enough for two plain credential
    lines. Existing environment variables are never overwritten.
    """
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


_load_dotenv(_ENV_FILE)
