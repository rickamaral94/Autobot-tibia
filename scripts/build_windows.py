"""Gera Autobot.exe no próprio Windows, incluindo runtime, perfis e painel."""
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.platform != "win32":
        raise SystemExit("Este build deve ser executado no Windows (ou no workflow Windows do GitHub).")
    import PyInstaller
    import PyInstaller.__main__
    PyInstaller.__main__.run([
        str(ROOT / "scripts" / "windows_entry.py"), "--onefile", "--windowed", "--noupx",
        "--name", "Autobot", "--noconfirm", "--clean", "--paths", str(ROOT),
        "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        "--add-data", f"{ROOT / 'profiles'};profiles",
        "--add-data", f"{ROOT / 'autobot' / 'ui' / 'static'};autobot/ui/static",
        "--add-data", f"{ROOT / 'autobot' / 'knowledge' / 'data'};autobot/knowledge/data",
        "--hidden-import", "pynput.keyboard._win32", "--hidden-import", "pynput.mouse._win32",
        "--hidden-import", "mss.windows", "--collect-all", "windows_capture", "--collect-submodules", "pydantic",
    ])
    dist = ROOT / "dist"
    shutil.copy2(ROOT / "docs" / "WINDOWS.txt", dist / "LEIA-ME.txt")
    executable = dist / "Autobot.exe"
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_text(f"{digest}  Autobot.exe\n", encoding="utf-8")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    (dist / "build-info.json").write_text(json.dumps({"commit": commit, "python": platform.python_version(),
        "pyinstaller": PyInstaller.__version__, "platform": platform.platform(), "sha256": digest}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
