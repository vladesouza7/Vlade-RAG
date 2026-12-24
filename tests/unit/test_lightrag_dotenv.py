"""Importing the LightRAG adapter leaves the process environment alone (phase 6, ADR-0032).

LightRAG calls ``load_dotenv(".env")`` when it is imported. Without a guard, the ``.env`` of the
working directory enters ``os.environ``, and every ``Settings`` built later reads it: a local
``VLADE_GRAPH__DATABASE_URL`` turned the graph on in unrelated tests.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("lightrag")

# A new interpreter: in this one, LightRAG may already be imported. The storage module is the
# one LightRAG imports later, when the first instance starts.
_PROBE = """
import importlib
import os
import vlade_rag.knowledge.graph.lightrag
importlib.import_module("lightrag.kg.postgres_impl")
print(os.environ.get("VLADE_TEST_DOTENV_PROBE", "<unset>"))
"""


def test_the_working_directory_env_file_stays_out(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("VLADE_TEST_DOTENV_PROBE=leaked\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "VLADE_TEST_DOTENV_PROBE"}
    done = subprocess.run(  # noqa: S603 - fixed command: this interpreter and a constant script
        [sys.executable, "-c", _PROBE],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "<unset>"
