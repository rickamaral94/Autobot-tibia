"""Entrada real (teclado/mouse do sistema), verificação de foco e tecla de emergência.

Não há injeção em processo, leitura de memória, ocultação ou qualquer técnica de
evasão: apenas eventos de teclado/mouse comuns do sistema operacional, enviados
SOMENTE quando a janela ativa corresponde ao título configurado do cliente.
"""
from __future__ import annotations

import platform
import re
import shutil
import subprocess
import time
from typing import Callable, Optional

from ..core.commands import Command, InputBackend, InputCancelled, InputFocusLost, Kind
from ..core.types import Snapshot


# ---------------------------------------------------------------------------
# Janela ativa
# ---------------------------------------------------------------------------
def active_window_title() -> Optional[str]:
    """Título da janela em foco, ou None se não for possível saber."""
    system = platform.system()
    try:
        if system == "Windows":
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            return buf.value
        if system == "Linux" and shutil.which("xdotool"):
            out = subprocess.run(["xdotool", "getactivewindow", "getwindowname"],
                                 capture_output=True, text=True, timeout=0.5)
            return out.stdout.strip() if out.returncode == 0 else None
        if system == "Darwin":
            out = subprocess.run(["osascript", "-e", 'tell application "System Events" to get name '
                                  'of first application process whose frontmost is true'],
                                 capture_output=True, text=True, timeout=1.0)
            return out.stdout.strip() if out.returncode == 0 else None
    except Exception:
        return None
    return None


class FocusGuard:
    def __init__(self, title_regex: str, title_fn: Callable[[], Optional[str]] = active_window_title,
                 cache_s: float = 0.2):
        self.rx = re.compile(title_regex) if title_regex else None
        self.title_fn = title_fn
        self.cache_s = cache_s
        self._t = -1e9
        self._v = False
        self.last_title: Optional[str] = None

    def focused(self, *, fresh: bool = False) -> bool:
        if self.rx is None:
            return False          # sem título configurado: nunca envia
        now = time.monotonic()
        if fresh or now - self._t > self.cache_s:
            self.last_title = self.title_fn()
            self._v = bool(self.last_title) and bool(self.rx.search(self.last_title))
            self._t = now
        return self._v


# ---------------------------------------------------------------------------
# Backend de teclado/mouse
# ---------------------------------------------------------------------------
_SPECIAL = {"enter", "esc", "tab", "space", "up", "down", "left", "right", "backspace",
            "delete", "home", "end", "page_up", "page_down"}


def parse_combo(combo: str):
    """'ctrl+shift+F3' -> (['ctrl','shift'], 'f3')."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("tecla vazia")
    return parts[:-1], parts[-1]


class DesktopInput(InputBackend):
    name = "teclado_mouse"

    def __init__(self, calib, focus: FocusGuard, automation_allowed: bool = False,
                 controller_factory=None):
        # Legacy metadata only; client selection is controlled by calibration/focus.
        self.calib = calib
        self.focus = focus
        self._kb = None
        self._mouse = None
        self._factory = controller_factory

    def _ensure(self):
        if self._kb is None:
            if self._factory:
                self._kb, self._mouse = self._factory()
            else:
                from pynput import keyboard, mouse
                self._kb, self._mouse = keyboard.Controller(), mouse.Controller()

    def supports(self, kind: Kind) -> bool:
        c = self.calib
        if kind in (Kind.PRESS_KEY, Kind.SAY, Kind.STEP):
            return True
        if kind == Kind.ATTACK:
            return c.battle_list is not None
        if kind == Kind.WALK_TO:
            return c.minimap is not None
        if kind == Kind.USE_AT:
            return c.game_view is not None
        return False   # MOVE_ITEM, TRADE_*, LOGOUT, CLOSE_WINDOW: pendentes de validação

    def is_target_focused(self) -> bool:
        return self.focus.focused(fresh=True)

    def _check_input(self) -> None:
        cancel = getattr(self, "_cancel_event", None)
        if cancel is not None and cancel.is_set():
            raise InputCancelled("entrada cancelada")
        if not self.focus.focused(fresh=True):
            raise InputFocusLost("janela do cliente perdeu o foco")

    def _wait(self, seconds: float) -> None:
        cancel = getattr(self, "_cancel_event", None)
        if cancel is None:
            time.sleep(seconds)
        elif cancel.wait(seconds):
            raise InputCancelled("entrada cancelada")

    # --- primitivas ---------------------------------------------------
    def _key_obj(self, name: str):
        special = name in _SPECIAL or name in ("ctrl", "shift", "alt") or \
            re.fullmatch(r"f\d{1,2}", name) is not None
        if not special:
            return name
        if self._factory:            # controladores falsos (testes)
            return f"Key.{name}"
        from pynput import keyboard
        return getattr(keyboard.Key, name)

    def press(self, combo: str) -> None:
        self._ensure()
        mods, key = parse_combo(combo)
        hold = self.calib.input.key_hold_s
        mobjs = [self._key_obj(m) for m in mods]
        k = self._key_obj(key)
        held = []
        try:
            for obj in [*mobjs, k]:
                self._check_input()
                self._kb.press(obj)
                held.append(obj)
            self._wait(hold)
        finally:
            # Releases must run even after cancellation/focus loss, to avoid stuck keys.
            for obj in reversed(held):
                self._kb.release(obj)

    def click(self, x: int, y: int, button: str = "left") -> None:
        self._ensure()
        off = self.calib.capture_region
        ox, oy = (off.x, off.y) if off else (0, 0)
        self._check_input()
        self._mouse.position = (ox + x, oy + y)
        self._wait(0.02)
        self._check_input()
        if self._factory:
            self._mouse.click(button)
            return
        from pynput import mouse
        self._mouse.click(mouse.Button.left if button == "left" else mouse.Button.right)

    # --- comandos -----------------------------------------------------
    def send(self, cmd: Command, snapshot: Snapshot) -> None:
        self._check_input()
        p = cmd.payload
        c = self.calib
        if cmd.kind == Kind.PRESS_KEY:
            self.press(p["key"])
        elif cmd.kind == Kind.SAY:
            self._ensure()
            if c.input.say_open_key:
                self.press(c.input.say_open_key)
            for char in p["text"]:
                self._check_input()
                self._kb.type(char)
            self.press(c.input.say_send_key)
        elif cmd.kind == Kind.STEP:
            key = c.input.step_keys.get(f"{p['dx']},{p['dy']}")
            if key is None:
                raise ValueError(f"sem tecla configurada para passo {p['dx']},{p['dy']}")
            self.press(key)
        elif cmd.kind == Kind.ATTACK:
            ref = str(p["ref"])
            creature = next((cr for cr in (snapshot.creatures.value or []) if cr.ref == ref), None)
            row = creature.battle_row if creature is not None else None
            if row is None and ref.startswith("bl:"):
                row = int(ref.split(":")[1])
            if row is None:
                raise ValueError("alvo sem battle_row; associe o ID do JSON à linha visível")
            bl = c.battle_list
            if bl is None or not 0 <= row < bl.max_rows:
                raise ValueError("linha do alvo fora da battle list calibrada")
            self.click(bl.region.x + (bl.bar_x0 + bl.bar_x1) // 2,
                       bl.region.y + row * bl.row_height + bl.row_height // 2)
        elif cmd.kind in (Kind.WALK_TO, Kind.USE_AT):
            me = snapshot.position.value if snapshot.position.known else None
            if me is None:
                raise ValueError("posição desconhecida: clique relativo impossível")
            dest = p["pos"]
            if dest.z != me.z:
                raise ValueError("clique relativo em outro andar recusado")
            dx, dy = dest.x - me.x, dest.y - me.y
            if cmd.kind == Kind.WALK_TO:
                mm = c.minimap
                cx = mm.region.x + mm.region.w / 2
                cy = mm.region.y + mm.region.h / 2
                x, y = cx + dx * mm.pixels_per_tile, cy + dy * mm.pixels_per_tile
                if not (mm.region.x <= x < mm.region.x + mm.region.w
                        and mm.region.y <= y < mm.region.y + mm.region.h):
                    raise ValueError("destino fora do minimapa")
                self.click(int(x), int(y))
            else:
                gv = c.game_view
                tw, th = gv.region.w / gv.tiles_x, gv.region.h / gv.tiles_y
                x = gv.region.x + (gv.tiles_x // 2 + dx + 0.5) * tw
                y = gv.region.y + (gv.tiles_y // 2 + dy + 0.5) * th
                if not (gv.region.x <= x < gv.region.x + gv.region.w
                        and gv.region.y <= y < gv.region.y + gv.region.h):
                    raise ValueError("destino fora da tela de jogo")
                self.click(int(x), int(y), button="right")
        else:
            raise ValueError(f"comando {cmd.kind} não suportado")


# ---------------------------------------------------------------------------
# Tecla global de emergência
# ---------------------------------------------------------------------------
def install_emergency_hotkey(key: str, callback: Callable[[], None]):
    """Registra tecla global (pynput). Retorna o listener ou None se indisponível."""
    try:
        from pynput import keyboard
    except Exception:
        return None
    mods, k = parse_combo(key)
    combo = "+".join([f"<{m}>" for m in mods] + [f"<{k}>" if len(k) > 1 else k])
    try:
        listener = keyboard.GlobalHotKeys({combo: callback})
        listener.daemon = True
        listener.start()
        return listener
    except Exception:
        return None
