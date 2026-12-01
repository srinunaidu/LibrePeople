"""Wave7 hire-to-backup gate: run each harness in its own process.

Each ``*_test_suite.py`` harness in this gate authors its own process: it
sets its environment (DATABASE_URL, secrets, storage dir) and then imports
the application, which freezes the engine, the settings and the storage
root at import time. Collecting several harnesses into one pytest process
would share those singletons — the second harness would seed the first
harness's database — so the harnesses never run in-process here:

* ``pytest_collect_file`` adds a ``Wave7SuiteFile`` node that runs the
  harness as a subprocess (exactly ``python <suite>.py`` from this
  directory) and asserts a zero exit. pytest 9 calls every
  ``pytest_collect_file`` impl and collects from all of them, so the
  built-in Module node appears too —
* ``pytest_pycollect_makeitem`` (firstresult) suppresses that Module
  node's items for the nine suites, so each harness runs exactly once,
  in its own process. The Module is still imported (its module-level
  harness code seeds only its own temp database), but none of its
  functions run in the shared process.

Scope: ONLY the nine wave7 files below. Every other test file in this
directory collects and runs exactly as before; this file changes nothing
about them.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent

# Feature id: wave7-hire-docs-backup (Tier 1). Contract test command, in order.
WAVE7_SUITES = [
    "hire_test_suite.py",
    "lp_doc_002_test_suite.py",
    "lp_phase2_files_test_suite.py",
    "r2_storage_test_suite.py",
    "admin_status_test_suite.py",
    "update_system_test_suite.py",
    "onboarding_test_suite.py",
    "migration_test_suite.py",
    "schema_alignment_test_suite.py",
]


def pytest_ignore_collect(collection_path, config):
    # Directory runs (plain `pytest` from backend/): skip the harnesses
    # during recursion. Explicit file args bypass this hook in pytest 9
    # (it is only consulted for non-init paths), which is why the two
    # hooks below exist.
    try:
        resolved = Path(collection_path).resolve()
    except Exception:  # noqa: BLE001
        return None
    if resolved.name in WAVE7_SUITES and resolved.parent == BACKEND_DIR:
        return True
    return None


def pytest_collect_file(file_path, parent):
    if Path(file_path).name in WAVE7_SUITES:
        return Wave7SuiteFile.from_parent(parent, path=Path(file_path))
    return None


def pytest_pycollect_makeitem(collector, name, obj):
    module_path = getattr(collector, "path", None)
    if module_path is not None and Path(module_path).name in WAVE7_SUITES:
        return []
    return None


class Wave7SuiteFile(pytest.File):
    def collect(self):
        yield Wave7SuiteItem.from_parent(self, name=self.path.name)


class Wave7SuiteItem(pytest.Item):
    def runtest(self):
        proc = subprocess.run(
            [sys.executable, str(self.path)],
            cwd=str(BACKEND_DIR),
            capture_output=True,
            text=True,
            timeout=900,
        )
        self._proc = proc
        assert proc.returncode == 0, (
            f"{self.path.name} exited {proc.returncode}\n"
            f"--- stdout (tail) ---\n{(proc.stdout or '')[-4000:]}\n"
            f"--- stderr (tail) ---\n{(proc.stderr or '')[-4000:]}"
        )

    def repr_failure(self, excinfo):
        proc = getattr(self, "_proc", None)
        if proc is None:
            return str(excinfo.value)
        return (
            f"{self.path.name} exited {proc.returncode}\n"
            f"--- stdout (tail) ---\n{(proc.stdout or '')[-8000:]}\n"
            f"--- stderr (tail) ---\n{(proc.stderr or '')[-4000:]}"
        )

    def reportinfo(self):
        return self.path, 0, f"wave7:{self.name}"
