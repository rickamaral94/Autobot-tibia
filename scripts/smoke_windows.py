"""Executa o pacote Windows, confere persistência e abre/fecha a janela gráfica."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    executable = args.executable.resolve()
    args.data_dir.mkdir(parents=True, exist_ok=True)
    # os.environ é case-insensitive no Windows; dict comum não preserva isso.
    runtime_env = {key.upper(): value for key, value in os.environ.items()}
    runtime_env["PATH"] = str(Path(runtime_env.get("SYSTEMROOT", runtime_env.get("WINDIR", r"C:\Windows"))) / "System32")
    for name in ("PYTHONPATH", "PYTHONHOME", "TCL_LIBRARY", "TK_LIBRARY"):
        runtime_env.pop(name, None)
    for n in range(2):
        report = args.data_dir.parent / f"frozen-report-{n}.json"
        process = subprocess.run([str(executable), "--self-test", "--data-dir", str(args.data_dir),
            "--report", str(report)], timeout=120, env=runtime_env, cwd=args.data_dir)
        result = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
        print(json.dumps(result, ensure_ascii=True), flush=True)
        assert process.returncode == 0 and result.get("passed") and result.get("frozen"), result
        sentinel = args.data_dir / "profiles" / "characters" / "user-sentinel.yaml"
        if n == 0:
            sentinel.write_text("# perfil do usuario preservado\n", encoding="utf-8")
        else:
            assert sentinel.read_text(encoding="utf-8") == "# perfil do usuario preservado\n"
    # O subsistema PE deve ser GUI: o executável não depende de console.
    import pefile
    pe = pefile.PE(str(executable))
    assert pe.OPTIONAL_HEADER.Subsystem == 2
    pe.close()
    # Verifica criação e fechamento normal da janela Tk, sem clicar no jogo ou no painel.
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    user32.FindWindowW.restype = wintypes.HWND
    process = subprocess.Popen([str(executable), "--data-dir", str(args.data_dir)], env=runtime_env, cwd=args.data_dir)
    try:
        deadline, window = time.monotonic() + 60, None
        while time.monotonic() < deadline and process.poll() is None:
            window = user32.FindWindowW(None, "Autobot — Windows")
            if window:
                break
            time.sleep(.2)
        assert window, "janela gráfica não abriu"
        user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        assert user32.PostMessageW(window, 0x0010, 0, 0)  # WM_CLOSE
        assert process.wait(timeout=30) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
    print(json.dumps({"windows_gui": "passed", "self_test_runs": 2, "profiles_preserved": True,
        "sha256": hashlib.sha256(executable.read_bytes()).hexdigest()}), flush=True)


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("Este teste exige Windows.")
    main()
