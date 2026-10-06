"""
Every script module must at least import. A diagnostic that references
a helper removed from app/helix/helix.py would otherwise only be
discovered by the next person who needs it against production.
"""

import importlib
import pkgutil

import pytest

import scripts
import scripts.diagnostics

# Scripts known not to import, with the reason. Remove an entry when the
# script is fixed or deleted (docs/SCRIPTS_REFERENCE.md explains both
# options for each).
KNOWN_BROKEN = {
    "scripts.diagnostics.inspect_change_metadata": (
        "imports get_change_metadata, which app/helix/helix.py does not "
        "define"
    ),
}


def _modules(package):
    for info in pkgutil.iter_modules(package.__path__, package.__name__ + "."):
        if not info.ispkg:
            yield info.name


SCRIPT_MODULES = sorted(
    list(_modules(scripts)) + list(_modules(scripts.diagnostics))
) + ["app.cli.plan", "wsgi"]


@pytest.mark.parametrize("name", SCRIPT_MODULES)
def test_script_module_imports(name, monkeypatch, tmp_path):
    # wsgi builds the app at import time; keep it offline and quiet.
    monkeypatch.setenv("HELIX_ENABLED", "false")
    monkeypatch.setenv("EXECUTION_STORE_DIR", str(tmp_path))
    monkeypatch.delenv("APP_ENV", raising=False)
    if name in KNOWN_BROKEN:
        pytest.xfail(KNOWN_BROKEN[name])
    importlib.import_module(name)
