"""The furrifier as a PyInstaller exe: what it needs comes from beside the exe, not from a
development checkout or Blender."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsftools import deps, texconv  # noqa: E402


def frozen(monkeypatch, exe: Path):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(exe))


def TEST_TEXCONV_BESIDE_EXE(tmp_path, monkeypatch):
    """A frozen furrifier uses the texconv shipped beside it, ahead of any on the machine."""
    frozen(monkeypatch, tmp_path / 'sf_furrify.exe')
    shipped = tmp_path / 'texconv.exe'
    shipped.write_bytes(b'x')
    monkeypatch.delenv('TEXCONV', raising=False)
    assert texconv.find_texconv() == str(shipped)


def TEST_TEXCONV_ENV_STILL_WINS(tmp_path, monkeypatch):
    """$TEXCONV is the user's explicit choice, and beats the shipped one."""
    frozen(monkeypatch, tmp_path / 'sf_furrify.exe')
    (tmp_path / 'texconv.exe').write_bytes(b'x')
    mine = tmp_path / 'mine' / 'texconv.exe'
    mine.parent.mkdir()
    mine.write_bytes(b'x')
    monkeypatch.setenv('TEXCONV', str(mine))
    assert texconv.find_texconv() == str(mine)


def TEST_DEPS_FROZEN_NEEDS_NO_PYNIFLY(tmp_path, monkeypatch):
    """pyn and esplib are bundled in the exe: no PyNifly on the machine is no error."""
    frozen(monkeypatch, tmp_path / 'sf_furrify.exe')
    monkeypatch.setattr(deps, 'pynifly_dir', lambda: None)
    deps.setup()
