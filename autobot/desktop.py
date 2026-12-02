"""Inicializador gráfico para o executável Windows; não inicia ações no jogo."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import traceback
import urllib.request
import webbrowser


def resources() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))


def data_directory() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) \
        if sys.platform == "win32" else Path.home() / ".local" / "share"
    return base / "AutobotTibia"


def prepare_data(destination: Path, source: Path | None = None) -> Path:
    """Instala exemplos ausentes, preservando os arquivos editados pelo usuário."""
    import yaml
    from .config.client_presets import official_calibration
    source = source or resources()
    destination.mkdir(parents=True, exist_ok=True)
    for src in (source / "profiles").rglob("*.yaml"):
        dst = destination / src.relative_to(source)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(src, dst)
    for name in ("calibration", "logs"):
        (destination / name).mkdir(exist_ok=True)
    calibration = destination / "calibration" / "calibracao.yaml"
    if not calibration.exists():
        calibration.write_text(yaml.safe_dump(official_calibration().model_dump(mode="json"),
            allow_unicode=True, sort_keys=False), encoding="utf-8")
    return destination


class DesktopService:
    def __init__(self, directory: Path):
        self.directory, self.app, self.server, self.thread = directory, None, None, None

    def start(self, mode="sim", profile=None, state_file=None):
        if self.app is not None:
            raise ValueError("encerre o painel atual antes de abrir outro")
        if mode not in ("sim", "real"):
            raise ValueError("modo inválido")
        from .app import BotApp
        from .ui.server import PanelServer
        filename = "tibia_oficial.yaml" if mode == "real" else "sim_cavaleiro.yaml"
        profile = Path(profile) if profile else self.directory / "profiles" / "characters" / filename
        app = BotApp(profile, mode=mode, log_dir=self.directory / "logs",
            calibration_path=str(self.directory / "calibration" / "calibracao.yaml"),
            state_file=str(Path(state_file)) if state_file else None)
        try:
            server = PanelServer(app, port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True, name="autobot-panel")
            thread.start()
        except Exception:
            app.shutdown()
            raise
        self.app, self.server, self.thread = app, server, thread
        return f"http://127.0.0.1:{server.httpd.server_address[1]}/"

    def stop(self):
        # Cancela primeiro a entrada física, antes de esperar o servidor HTTP.
        if self.app is not None:
            self.app.ctrl.emergency_stop("encerramento pelo aplicativo Windows")
        try:
            if self.server is not None:
                self.server.shutdown()
                self.server.httpd.server_close()
            if self.thread is not None:
                self.thread.join(timeout=2)
        finally:
            if self.app is not None:
                self.app.shutdown()
            self.app = self.server = self.thread = None


def self_test(directory: Path) -> dict:
    """Exercita recursos e API do pacote sem capturar tela nem enviar entradas reais."""
    from .config.loader import load_bundle
    from .app import environment_report
    prepare_data(directory)
    for name in ("sim_cavaleiro.yaml", "tibia_oficial.yaml"):
        load_bundle(directory / "profiles" / "characters" / name)
    assert (resources() / "autobot" / "ui" / "static" / "index.html").is_file()
    environment = environment_report()
    import numpy as np
    from PIL import Image
    from .perception.calibration import Calibration
    from .perception.screen import ScreenPerception
    from .core.types import ManualClock
    assert Image.fromarray(np.zeros((2, 2, 3), dtype=np.uint8)).size == (2, 2)
    calibration = Calibration.load(directory / "calibration" / "calibracao.yaml")
    calibration = calibration.model_copy(update={"resolution": [32, 32]})
    image = np.zeros((calibration.resolution[1], calibration.resolution[0], 3), dtype=np.uint8)
    ScreenPerception(calibration, lambda: image, ManualClock(0)).read()
    if getattr(sys, "frozen", False):
        assert environment["mss_captura"] and environment["pynput_entrada"] and environment["windows_graphics_capture"], environment
        import importlib
        importlib.import_module("mss.windows")
    service = DesktopService(directory)
    try:
        url = service.start()
        def get(path):
            with urllib.request.urlopen(url + path, timeout=10) as response:
                return response.read()
        status = json.loads(get("api/status"))
        assert status["modo"] == "sim" and status["estado"] == "PAUSADO"
        assert "Logs e aprendizado" in get("").decode("utf-8")
        assert json.loads(get("api/profile"))["data"]["name"]
        assert json.loads(get("api/learning"))["format"] == "autobot.feedback.v1"
        assert json.loads(get("api/knowledge/summary"))["counts"]["equipment"] >= 1600
        assert json.loads(get("api/knowledge?kind=creatures&text=Dragon"))["results"]
        assert get("api/knowledge/map.png?x=32369&y=32241&z=7").startswith(b"\x89PNG")
        service.app.ctrl.log.emit(0, "config", "Autoteste do executável concluído")
        assert json.loads(get("api/logs"))["persistent"]
        assert service.app.ctrl.arbiter.sent_count == 0
        assert service.app.ctrl.arbiter.backend.name == "simulador"
        return {"passed": True, "frozen": bool(getattr(sys, "frozen", False)),
                "platform": sys.platform, "mode": "sim", "state": status["estado"],
                "physical_inputs": 0, "environment": environment,
                "data_directory": str(directory)}
    finally:
        service.stop()


def show_launcher(directory: Path):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    root = tk.Tk()
    root.title("Autobot — Windows")
    root.geometry("680x460")
    root.minsize(620, 440)
    service = DesktopService(directory)
    preferences_file = directory / "launcher.json"
    try:
        preferences = json.loads(preferences_file.read_text(encoding="utf-8"))
        if not isinstance(preferences, dict):
            preferences = {}
    except (OSError, ValueError):
        preferences = {}
    mode = tk.StringVar(value=preferences.get("mode") if preferences.get("mode") in ("sim", "real") else "sim")
    profile = tk.StringVar(value=preferences.get("profile") if isinstance(preferences.get("profile"), str) else "")
    state_file = tk.StringVar(value=preferences.get("state_file") if isinstance(preferences.get("state_file"), str) else "")
    status = tk.StringVar(value="Escolha o modo e abra o painel.")
    frame = ttk.Frame(root, padding=18)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Autobot", font=("Segoe UI", 18, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Painel local · configurações e logs salvos neste computador").pack(anchor="w", pady=(0, 12))
    ttk.Radiobutton(frame, text="Simulador — conhecer e testar o painel", variable=mode, value="sim").pack(anchor="w")
    ttk.Radiobutton(frame, text="Cliente real — abre em modo observação", variable=mode, value="real").pack(anchor="w")
    ttk.Label(frame, text="Perfil personalizado (opcional)").pack(anchor="w", pady=(12, 0))
    row = ttk.Frame(frame); row.pack(fill="x")
    entry = ttk.Entry(row, textvariable=profile); entry.pack(side="left", fill="x", expand=True)
    def browse(variable, suffix):
        selected = filedialog.askopenfilename(initialdir=directory if suffix == "json" else directory / "profiles" / "characters",
            filetypes=[(suffix.upper(), f"*.{suffix}"), ("Todos os arquivos", "*.*")])
        if selected:
            variable.set(selected)
    ttk.Button(row, text="Escolher…", command=lambda: browse(profile, "yaml")).pack(side="left", padx=(8, 0))
    ttk.Label(frame, text="Arquivo de estado JSON (opcional, no cliente real)").pack(anchor="w", pady=(12, 0))
    row = ttk.Frame(frame); row.pack(fill="x")
    ttk.Entry(row, textvariable=state_file).pack(side="left", fill="x", expand=True)
    ttk.Button(row, text="Escolher…", command=lambda: browse(state_file, "json")).pack(side="left", padx=(8, 0))
    ttk.Label(frame, textvariable=status, wraplength=560).pack(anchor="w", pady=12)
    buttons = ttk.Frame(frame); buttons.pack(fill="x")
    def fail(exc):
        with open(directory / "startup-error.log", "a", encoding="utf-8") as log:
            traceback.print_exc(file=log)
        messagebox.showerror("Autobot", f"Não foi possível abrir o painel: {exc}\n\nDetalhes na pasta de dados.")
    def start():
        try:
            url = service.start(mode.get(), profile.get().strip() or None, state_file.get().strip() or None)
            preferences_file.write_text(json.dumps({"mode": mode.get(), "profile": profile.get(),
                "state_file": state_file.get()}, ensure_ascii=False, indent=2), encoding="utf-8")
            status.set(f"Painel em {url}\nPara trocar o modo ou perfil, encerre o painel atual.")
            start_button.configure(state="disabled")
            webbrowser.open(url)
        except Exception as exc:
            fail(exc)
    def stop():
        try:
            service.stop()
            status.set("Painel encerrado. Entradas do robô desativadas.")
            start_button.configure(state="normal")
        except Exception as exc:
            fail(exc)
    def open_data():
        if sys.platform == "win32":
            os.startfile(directory)
        else:
            webbrowser.open(directory.as_uri())
    def close():
        try:
            service.stop()
        finally:
            root.destroy()
    start_button = ttk.Button(buttons, text="Abrir painel", command=start)
    start_button.pack(side="left")
    ttk.Button(buttons, text="Encerrar painel", command=stop).pack(side="left", padx=8)
    ttk.Button(buttons, text="Pasta de dados", command=open_data).pack(side="left")
    ttk.Label(frame, text="Fechar o navegador não encerra o aplicativo. Use Encerrar painel ou feche esta janela.",
        wraplength=560).pack(anchor="w", pady=(12, 0))
    root.protocol("WM_DELETE_WINDOW", close)
    root.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Autobot para Windows")
    parser.add_argument("--data-dir", type=Path, default=data_directory())
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    directory = args.data_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    # O modo windowed não oferece stdout/stderr para bibliotecas de terceiros.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(directory / "launcher.log", "a", encoding="utf-8"))
    if args.self_test:
        try:
            result = self_test(directory)
        except Exception as exc:
            result = {"passed": False, "error": repr(exc), "traceback": traceback.format_exc()}
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if result["passed"] else 1
    mutex = None
    if sys.platform == "win32":
        from tkinter import messagebox
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        kernel.CreateMutexW.restype = ctypes.c_void_p
        ctypes.set_last_error(0)
        mutex = kernel.CreateMutexW(None, False, "Local\\AutobotTibiaDesktop")
        if not mutex:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            messagebox.showinfo("Autobot", "O aplicativo já está aberto nesta sessão do Windows.")
            kernel.CloseHandle(ctypes.c_void_p(mutex))
            return 0
    try:
        prepare_data(directory)
        show_launcher(directory)
    finally:
        if mutex:
            kernel.CloseHandle(ctypes.c_void_p(mutex))
    return 0
