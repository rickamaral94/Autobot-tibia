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
from ..perception.calibration import load_png, match_template
from ..perception.vision_state import read_number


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
            "delete", "insert", "home", "end", "page_up", "page_down"}


def parse_combo(combo: str):
    """'ctrl+shift+F3' -> (['ctrl','shift'], 'f3')."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("tecla vazia")
    return parts[:-1], parts[-1]


class DesktopInput(InputBackend):
    name = "teclado_mouse"

    def __init__(self, calib, focus: FocusGuard, automation_allowed: bool = False,
                 controller_factory=None, capture=None, protected_items=()):
        # Legacy metadata only; client selection is controlled by calibration/focus.
        self.calib = calib
        self.focus = focus
        self._kb = None
        self._mouse = None
        self._factory = controller_factory
        self.capture = capture
        self.protected_items = set(protected_items)
        self._templates = {}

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
        if kind == Kind.MOVE_ITEM:
            return bool(c.container_grids) and self.capture is not None
        if kind == Kind.TRADE_BUY:
            return c.trade_buy is not None and self.capture is not None
        if kind == Kind.TRADE_SELL:
            return c.trade_sell is not None and self.capture is not None
        if kind == Kind.CLOSE_WINDOW:
            return self.capture is not None and (c.trade_close is not None or
                any(grid.close is not None for grid in c.container_grids.values()))
        if kind == Kind.LOGOUT:
            return bool(c.input.logout_key)
        if kind == Kind.STOP_ATTACK:
            return bool(c.input.stop_attack_key)
        if kind in (Kind.EQUIP_ITEM, Kind.UNEQUIP_ITEM):
            return bool(c.equipment_slots and c.container_grids) and self.capture is not None
        if kind == Kind.SET_FIGHT_MODE:
            return bool(c.fight_modes)
        if kind == Kind.SET_MOVEMENT_MODE:
            return bool(c.movement_modes)
        if kind == Kind.USE_TOOL:
            return c.game_view is not None and bool(c.tool_hotkeys)
        return False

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
        if not (0 <= x < self.calib.resolution[0] and 0 <= y < self.calib.resolution[1]):
            raise ValueError("clique fora da captura calibrada")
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

    def _tpl(self, file):
        if file not in self._templates:
            path = self.calib.base_dir() / file
            self._templates[file] = load_png(path) if path.exists() else None
        return self._templates[file]

    def _use_click(self, x: int, y: int) -> None:
        """Use an object with the configured controls; release modifiers on any interruption."""
        cfg = self.calib.input
        modifier = cfg.use_at_modifier
        if modifier is None:
            self.click(x, y, button=cfg.use_at_button)
            return
        self._ensure()
        key = self._key_obj(modifier)
        self._check_input()
        try:
            self._kb.press(key)
            self.click(x, y, button=cfg.use_at_button)
        finally:
            self._kb.release(key)

    def _image(self):
        self._check_input()
        if self.capture is None:
            raise ValueError("comando exige captura para confirmar a interface")
        image = self.capture()
        if list(image.shape[1::-1]) != self.calib.resolution:
            raise ValueError("resolução mudou durante a operação")
        return image

    def _guard(self, cfg, image=None):
        image = self._image() if image is None else image
        tpl = self._tpl(cfg.file)
        if tpl is None or match_template(image, tpl, cfg.region)[0] < cfg.threshold:
            raise ValueError("interface esperada não confirmada pelo template")
        return image

    def _set_quantity(self, point, count):
        self.click(point.x, point.y)
        self.press("ctrl+a")
        for char in str(count):
            self._check_input()
            self._kb.type(char)
        self._wait(self.calib.input.ui_settle_s)

    def _trade(self, cmd, snapshot):
        p = cmd.payload
        cfg = self.calib.trade_buy if cmd.kind == Kind.TRADE_BUY else self.calib.trade_sell
        count, item, expected = p.get("count"), p.get("item"), p.get("unit_price")
        if not isinstance(count, int) or count <= 0 or not isinstance(expected, int) or expected <= 0:
            raise ValueError("quantidade/preço de comércio inválidos")
        if item in self.protected_items and cmd.kind == Kind.TRADE_SELL:
            raise ValueError("venda de item protegido recusada")
        w = snapshot.npc_window
        if not w.known or w.value.kind != "trade":
            raise ValueError("janela de comércio desconhecida")
        offers = {row[0]: row[1 if cmd.kind == Kind.TRADE_BUY else 2] for row in w.value.offers}
        if offers.get(item) != expected or cfg is None or item not in cfg.items:
            raise ValueError("item/preço não corresponde à oferta observada ou à calibração")
        if cmd.kind == Kind.TRADE_BUY and (p.get("max_total") is None or count*expected > p["max_total"]):
            raise ValueError("compra fora do orçamento informado")
        self._guard(cfg.anchor)
        if cfg.tab:
            self.click(cfg.tab.x, cfg.tab.y)
            self._wait(self.calib.input.ui_settle_s)
        binding = cfg.items[item]
        self.click(binding.select.x, binding.select.y)
        self._wait(self.calib.input.ui_settle_s)
        self._set_quantity(cfg.quantity, count)
        image = self._guard(cfg.anchor)
        self._guard(binding.selected, image)
        price, _ = read_number(image, binding.price, self._tpl)
        quantity, _ = read_number(image, cfg.quantity_readback, self._tpl)
        if price != expected or quantity != count:
            raise ValueError("preço/quantidade na tela diverge; confirmação cancelada")
        self.click(cfg.confirm.x, cfg.confirm.y)

    def _container(self, ref, snapshot):
        if not snapshot.open_containers.known:
            raise ValueError("recipientes desconhecidos")
        matches = [c for c in snapshot.open_containers.value if c.ref == ref]
        if len(matches) > 1:
            raise ValueError("identificador de recipiente duplicado")
        view = matches[0] if matches else None
        if view is None:
            raise ValueError(f"recipiente {ref} não está aberto")
        grid = self.calib.container_grids.get(ref) or self.calib.container_grids.get(view.kind)
        if grid is None:
            raise ValueError(f"grade de {ref} não calibrada")
        return view, grid

    def _drag_points(self, start, end):
        self._ensure()
        off=self.calib.capture_region
        ox,oy=(off.x,off.y) if off else (0,0)
        if not self._factory:
            from pynput import mouse
            button=mouse.Button.left
        else:
            button="left"
        self._check_input()
        self._mouse.position=(ox+start.x,oy+start.y)
        self._mouse.press(button)
        try:
            self._wait(self.calib.input.ui_settle_s)
            self._check_input()
            self._mouse.position=(ox+end.x,oy+end.y)
            self._wait(self.calib.input.ui_settle_s)
            self._check_input()
        finally:
            self._mouse.release(button)

    def _equip(self, cmd, snapshot):
        p=cmd.payload
        def usable(observation):
            return observation.usable(snapshot.ts, p.get("min_confidence", .8),
                                      p.get("max_observation_age_s", 1.0))
        if p.get("require_safe_zone") and (
                not usable(snapshot.in_protection_zone) or not snapshot.in_protection_zone.value):
            raise ValueError("troca de equipamento exige zona segura confirmada")
        if p.get("require_safe_zone") is not None:
            if not usable(snapshot.combat_lock) or snapshot.combat_lock.value:
                raise ValueError("trava de combate impede troca de equipamento")
            if not usable(snapshot.equipment) or not usable(snapshot.open_containers):
                raise ValueError("equipamento ou recipientes desatualizados para trocar set")
        slot,item=p["slot"],p.get("item")
        binding=self.calib.equipment_slots.get(slot)
        if binding is None or not snapshot.equipment.known or \
                (snapshot.equipment.value.get(slot) or None) != p.get("previous"):
            raise ValueError("slot ou equipamento anterior não confirmado")
        self._guard(binding.anchor)
        if not snapshot.open_containers.known:
            raise ValueError("mochilas desconhecidas para trocar equipamento")
        backpacks=[c for c in snapshot.open_containers.value if c.kind=="backpack"]
        if cmd.kind==Kind.EQUIP_ITEM:
            if not item:
                raise ValueError("item de equipamento ausente")
            for view in backpacks:
                found=next((s for s in view.slots if s.item==item),None)
                if found is not None:
                    _,grid=self._container(view.ref,snapshot)
                    self._guard(grid.anchor)
                    if p.get("previous") and (view.capacity_slots is None or len(view.slots)>=view.capacity_slots):
                        raise ValueError("não há espaço confirmado para guardar o equipamento anterior")
                    self._drag_points(grid.center(found.index),binding.point)
                    return
            raise ValueError("slot do item a equipar desconhecido")
        for view in backpacks:
            _,grid=self._container(view.ref,snapshot)
            if view.capacity_slots is None or view.capacity_slots>grid.rows*grid.columns:
                continue
            occupied={s.index for s in view.slots}
            free=next((i for i in range(view.capacity_slots) if i not in occupied),None)
            if free is not None and sum(s.count for s in view.slots)==sum(n for _,n in view.items):
                self._guard(grid.anchor)
                self._drag_points(binding.point,grid.center(free))
                return
        raise ValueError("sem espaço confirmado para desequipar")

    def _move_item(self, p, snapshot):
        source, sg = self._container(p["src"], snapshot)
        dest, dg = self._container(p["dst"], snapshot)
        item, count = p["item"], p["count"]
        if source.ref == dest.ref or dest.kind not in ("backpack", "depot"):
            raise ValueError("destino de movimento inválido")
        if source.kind != "corpse" and item in self.protected_items:
            raise ValueError("movimento de item protegido recusado")
        slot = next((s for s in source.slots if s.item == item and s.count >= count), None)
        if not isinstance(count, int) or count <= 0 or slot is None:
            raise ValueError("slot/quantidade de origem não confirmados")
        if sum(s.count for s in source.slots) != sum(n for _, n in source.items):
            raise ValueError("slots da origem incompletos")
        if dest.capacity_slots is None or dest.capacity_slots > dg.rows*dg.columns:
            raise ValueError("capacidade visível do destino desconhecida ou fora da grade")
        occupied = {s.index for s in dest.slots}
        if sum(s.count for s in dest.slots) != sum(n for _, n in dest.items):
            raise ValueError("slots do destino incompletos")
        free = next((i for i in range(dest.capacity_slots) if i not in occupied), None)
        if free is None:
            raise ValueError("nenhum slot livre confirmado")
        a, b = sg.center(slot.index), dg.center(free)
        needs_quantity = sg.quantity_dialog == "always" or \
            (sg.quantity_dialog == "partial" and count != slot.count)
        dialog = self.calib.quantity_dialog
        if needs_quantity and dialog is None:
            raise ValueError("divisão de pilha exige diálogo de quantidade calibrado")
        image = self._guard(sg.anchor)
        self._guard(dg.anchor, image)
        self._ensure()
        off = self.calib.capture_region
        ox, oy = (off.x, off.y) if off else (0, 0)
        button = "left"
        if not self._factory:
            from pynput import mouse
            button = mouse.Button.left
        self._check_input()
        self._mouse.position = (ox+a.x, oy+a.y)
        self._mouse.press(button)
        try:
            self._wait(self.calib.input.ui_settle_s)
            self._check_input()
            self._mouse.position = (ox+b.x, oy+b.y)
            self._wait(self.calib.input.ui_settle_s)
            self._check_input()
        finally:
            self._mouse.release(button)
        if needs_quantity:
            self._wait(self.calib.input.ui_settle_s)
            self._guard(dialog.anchor)
            self._set_quantity(dialog.field, count)
            image = self._guard(dialog.anchor)
            quantity, _ = read_number(image, dialog.readback, self._tpl)
            if quantity != count:
                raise ValueError("quantidade da pilha não confirmada; operação interrompida")
            self.click(dialog.confirm.x, dialog.confirm.y)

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
                self._use_click(int(x), int(y))
        elif cmd.kind in (Kind.TRADE_BUY, Kind.TRADE_SELL):
            self._trade(cmd, snapshot)
        elif cmd.kind == Kind.MOVE_ITEM:
            self._move_item(p, snapshot)
        elif cmd.kind == Kind.CLOSE_WINDOW:
            ref = p.get("ref")
            if ref == "trade":
                if not snapshot.npc_window.known or snapshot.npc_window.value.kind != "trade":
                    raise ValueError("comércio não está aberto")
                cfg = self.calib.trade_buy or self.calib.trade_sell
                if cfg is None or self.calib.trade_close is None:
                    raise ValueError("fechamento de comércio não calibrado")
                self._guard(cfg.anchor)
                point = self.calib.trade_close
            else:
                _, grid = self._container(ref, snapshot)
                self._guard(grid.anchor)
                point = grid.close
            if point is None:
                raise ValueError("botão de fechar não calibrado")
            self.click(point.x, point.y)
        elif cmd.kind in (Kind.LOGOUT, Kind.STOP_ATTACK):
            key = c.input.logout_key if cmd.kind == Kind.LOGOUT else c.input.stop_attack_key
            if not key:
                raise ValueError("hotkey não calibrada")
            self.press(key)
        elif cmd.kind in (Kind.EQUIP_ITEM, Kind.UNEQUIP_ITEM):
            self._equip(cmd,snapshot)
        elif cmd.kind in (Kind.SET_FIGHT_MODE,Kind.SET_MOVEMENT_MODE):
            modes=c.fight_modes if cmd.kind==Kind.SET_FIGHT_MODE else c.movement_modes
            binding=modes.get(p.get("mode"))
            if binding is None:
                raise ValueError("modo de combate não calibrado")
            if binding.anchor:
                self._guard(binding.anchor)
            if binding.hotkey:
                self.press(binding.hotkey)
            else:
                self.click(binding.point.x,binding.point.y)
        elif cmd.kind == Kind.USE_TOOL:
            if c.game_view is None or c.tool_hotkeys.get(p.get("item")) != p.get("hotkey"):
                raise ValueError("ferramenta/hotkey use-with não calibrada")
            if not snapshot.position.known or not snapshot.supply(p["item"]):
                raise ValueError("posição ou ferramenta desconhecida")
            me,target=snapshot.position.value,p["pos"]
            if target.z != me.z:
                raise ValueError("alvo da ferramenta em outro andar")
            gv=c.game_view
            dx,dy=target.x-me.x,target.y-me.y
            x=gv.region.x+(gv.tiles_x//2+dx+.5)*gv.region.w/gv.tiles_x
            y=gv.region.y+(gv.tiles_y//2+dy+.5)*gv.region.h/gv.tiles_y
            if not (gv.region.x<=x<gv.region.x+gv.region.w and gv.region.y<=y<gv.region.y+gv.region.h):
                raise ValueError("alvo da ferramenta fora da tela")
            self.press(p["hotkey"])
            self._wait(c.input.ui_settle_s)
            self.click(int(x),int(y))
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
