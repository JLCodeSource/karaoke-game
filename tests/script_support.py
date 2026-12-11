"""Loading a script from scripts/ as a module, and putting a fake command on PATH, for the tests of the scripts."""

import importlib.util
import os
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load_script(name: str) -> ModuleType:
    """The module of scripts/NAME.py, loaded by path (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def script_function(name: str, script: str = "test-changed.sh") -> str:
    """The text of the shell function NAME in scripts/SCRIPT, up to its closing brace."""
    text = (SCRIPTS / script).read_text()
    start = text.index(f"{name}() {{")
    return text[start : text.index("\n}\n", start)]


def fake_on_path(folder: Path, name: str, script: str) -> str:
    """Write ``script`` as an executable ``name`` in ``folder``/bin; return a PATH that finds it before the real one."""
    bin_dir = folder / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / name).write_text(script)
    (bin_dir / name).chmod(0o755)
    return f"{bin_dir}:{os.environ['PATH']}"
