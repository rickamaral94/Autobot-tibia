"""Percepção para o cliente real.

- ScreenPerception: lê a tela via captura + calibração (barras, ícones, battle list,
  barras de criaturas na tela de jogo, telas de login/morte).
- FileStatePerception: lê um JSON de estado escrito por uma fonte externa permitida
  pelo servidor (ex.: módulo do próprio cliente em servidor de teste). Formato em
  docs/PERCEPCAO.md.
- CompositePerception: combina fontes escolhendo, campo a campo, a observação
  conhecida mais confiável e recente.

O que NÃO é lido da tela nesta versão (fica desconhecido, nunca zero): posição
absoluta, capacidade, inventário, dinheiro, cooldowns, janelas de NPC.
"""
from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from ..core.types import (Clock, Connection, ContainerView, Corpse, Creature, ItemSlot, NpcWindow,
                          Obs, Position, Snapshot)
from .calibration import Calibration, battle_rows, game_view_bars, load_png, match_template, read_bar
from .state import StateFrame


def capture_quality(img):
    if img.ndim != 3 or img.shape[2] < 3 or min(img.shape[:2]) < 32:
        return "Imagem inválida ou pequena demais para reconhecer a interface."
    # Uma tela preta não fornece evidência sobre o estado do personagem.
    sample = img[::max(1,img.shape[0]//90), ::max(1,img.shape[1]//160), :3]
    black_fraction = float((sample.max(axis=2) < 12).mean())
    if black_fraction > (.985 if min(img.shape[:2]) >= 240 else .999999):
        return "Captura preta: não é possível reconhecer o jogo ao vivo. Uma imagem importada serve apenas como referência."
    return None


def mss_capture(region=None) -> Callable[[], np.ndarray]:
    """Captura de tela via mss (sem hooks no processo do jogo)."""
    import mss  # dependência opcional
    # mss 9 uses thread-local native handles. Create it in the capturing thread.
    local = threading.local()

    def grab() -> np.ndarray:
        if not hasattr(local, "sct"):
            local.sct = mss.mss()
        sct = local.sct
        if region is not None:
            mon = {"left": region.x, "top": region.y, "width": region.w, "height": region.h}
        else:
            mon = sct.monitors[1]
        shot = np.asarray(sct.grab(mon))      # BGRA
        return shot[..., [2, 1, 0]]
    return grab


class ScreenPerception:
    source = "tela"

    def __init__(self, calib: Calibration, capture: Callable[[], np.ndarray], clock: Clock,
                 hp_max: Optional[int] = None, mana_max: Optional[int] = None):
        self.calib = calib
        self.capture = capture
        self.clock = clock
        self.hp_max = hp_max
        self.mana_max = mana_max
        self._tpl_cache: dict = {}
        self.last_image: Optional[np.ndarray] = None
        self.last_ms = 0.0
        self._live_digest = None
        self._live_changed_at = None
        self._active_messages = set()

    def _tpl(self, file: str) -> Optional[np.ndarray]:
        if file not in self._tpl_cache:
            p = self.calib.base_dir() / file
            self._tpl_cache[file] = load_png(p) if p.exists() else None
        return self._tpl_cache[file]

    def _template_score(self, img, cfg) -> Optional[float]:
        if cfg is None:
            return None
        tpl = self._tpl(cfg.file)
        if tpl is None:
            return None
        return match_template(img, tpl, cfg.region, stride=1)[0]

    def read_image(self, img: np.ndarray, now: Optional[float] = None) -> Snapshot:
        now = self.clock.now() if now is None else now
        src = self.source
        s = Snapshot.empty(now, src)
        c = self.calib
        problem = capture_quality(img) if min(img.shape[:2]) >= 32 else None
        if problem:
            s.ui_ok = Obs(None, 0.0, now, src, problem)
            return s
        res = c.resolution
        if list(img.shape[1::-1]) != list(res):
            s.ui_ok = Obs(False, 1.0, now, src, f"resolução {img.shape[1]}x{img.shape[0]} != "
                          f"calibrada {res[0]}x{res[1]}")
            return s
        if c.liveness_region is not None:
            # Only a user-calibrated animated region is suitable for this test.
            # A stationary game scene alone is NOT proof of a stalled capture.
            if not c.liveness_region.inside(img.shape):
                s.ui_ok = Obs(False, 1.0, now, src, "região de atividade fora da captura")
                return s
            digest = hashlib.blake2b(c.liveness_region.crop(img).tobytes(), digest_size=16).digest()
            if digest != self._live_digest or self._live_changed_at is None:
                self._live_digest, self._live_changed_at = digest, now
            elif now - self._live_changed_at >= c.liveness_timeout_s:
                s.ui_ok = Obs(False, 1.0, now, src, "região animada sem atualização; captura suspeita")
                return s
        # interface reconhecida?
        anchor = self._template_score(img, c.ui_anchor)
        if anchor is None:
            s.ui_ok = Obs(None, 0.0, now, src, "âncora da interface não calibrada")
        else:
            s.ui_ok = Obs(anchor >= c.ui_anchor.threshold, min(1.0, abs(anchor)), now, src,
                          f"âncora {anchor:.2f}")
        login = self._template_score(img, c.login_screen)
        death = self._template_score(img, c.death_dialog)
        if death is not None:
            s.dead = Obs(death >= c.death_dialog.threshold, min(1.0, abs(death)), now, src)
        if login is not None and login >= c.login_screen.threshold:
            s.connection = Obs(Connection.OFFLINE, login, now, src)
            return s
        if s.ui_ok.known and s.ui_ok.value:
            s.connection = Obs(Connection.ONLINE, s.ui_ok.confidence, now, src)
        # vida e mana
        for name, cfg, mx in (("hp", c.hp_bar, self.hp_max), ("mana", c.mana_bar, self.mana_max)):
            if cfg is None:
                continue
            pct, conf = read_bar(img, cfg)
            if pct is None:
                continue
            s.extra[f"{name}_pct"] = pct
            setattr(s, f"{name}_percent", Obs(pct,conf,now,src,"percentual medido na barra"))
            if mx:   # valor absoluto ESTIMADO a partir do percentual e do máximo do perfil
                setattr(s, name, Obs(int(round(pct * mx / 100)), conf, now, src, "estimado de %"))
                setattr(s, f"{name}_max", Obs(mx, conf, now, "perfil", "máximo configurado"))
        # condições por ícones
        if c.condition_icons:
            conds = set()
            ok = True
            for cname, tcfg in c.condition_icons.items():
                sc = self._template_score(img, tcfg)
                if sc is None:
                    ok = False
                    continue
                if sc >= tcfg.threshold:
                    conds.add(cname)
            if ok:
                s.conditions = Obs(frozenset(conds), 0.9, now, src)
                if "pz" in c.condition_icons:
                    s.in_protection_zone = Obs("pz" in conds, 0.9, now, src)
                if "combate" in c.condition_icons:
                    s.combat_lock = Obs("combate" in conds, 0.9, now, src)
        # criaturas (battle list): nomes por template; posição desconhecida
        creatures = []
        if c.battle_list is not None:
            tpls = {n: self._tpl(f) for n, f in c.battle_list.name_templates.items()}
            tpls = {n: t for n, t in tpls.items() if t is not None}
            for row, hp, name, _conf in battle_rows(img, c.battle_list, tpls):
                creatures.append(Creature(f"bl:{row}", name, False, hp, None, battle_row=row))
        if c.game_view is not None:
            s.extra["creature_tiles"] = game_view_bars(img, c.game_view)
        if c.battle_list is not None:
            s.creatures = Obs(creatures, 0.8, now, src, "battle list")
        # This reader does not classify players, regardless of profile declarations.
        s.extra["players_detectable"] = False
        s.npc_window = Obs.unknown(now, src)
        s.messages = Obs([], 0.5, now, src, "mensagens não lidas da tela")
        from .vision_state import enrich_snapshot
        enrich_snapshot(self, img, s, now)
        return s

    def read(self) -> Snapshot:
        t0 = time.perf_counter()
        img = self.capture()
        self.last_image = img
        s = self.read_image(img)
        self.last_ms = (time.perf_counter() - t0) * 1000
        return s


class FileStatePerception:
    """Lê estado de um JSON (fonte externa). Confiança fixa; arquivo velho = desconhecido."""

    source = "arquivo"

    def __init__(self, path, clock: Clock, max_age_s: float = 1.0, confidence: float = 0.98):
        self.path = Path(path)
        self.clock = clock
        self.max_age = max_age_s
        self.conf = confidence
        self._last_messages_ts = None

    def read(self) -> Snapshot:
        now = self.clock.now()
        s = Snapshot.empty(now, self.source)
        try:
            data = StateFrame.model_validate_json(self.path.read_text(encoding="utf-8"))
            age = time.time() - data.wall_ts
        except Exception as exc:
            s.ui_ok = Obs.unknown(now, self.source, f"arquivo de estado ilegível: {exc}")
            return s
        if age > self.max_age or age < -0.25:
            s.ui_ok = Obs.unknown(now, self.source, "estado desatualizado ou horário no futuro")
            return s
        observed_at = now - max(0.0, age)
        o = lambda v: Obs(v, self.conf, observed_at, self.source) if v is not None else Obs.unknown(now)  # noqa: E731
        for field in ("hp", "hp_max", "mana", "mana_max", "money", "bank", "level", "experience",
                      "supplies", "skills", "stamina_min", "target", "combat_lock", "cooldowns", "dead",
                      "equipment", "fight_mode", "skill_progress", "item_charges", "movement_mode"):
            setattr(s, field, o(getattr(data, field)))
        if data.inventory_complete is False:
            s.supplies = Obs.unknown(now, self.source, "inventário parcial: quantidades totais desconhecidas")
        if data.equipment_complete is False:
            s.equipment = Obs.unknown(now, self.source, "equipamento parcialmente observado")
        s.extra["inventory_complete"] = data.inventory_complete
        s.extra["equipment_complete"] = data.equipment_complete
        if data.pos is not None:
            s.position = o(Position.of(data.pos))
        s.capacity = o(data.cap)
        if data.conditions is not None:
            s.conditions = o(frozenset(data.conditions))
        s.in_protection_zone = o(data.pz)
        if data.online is not None:
            s.connection = o(Connection.ONLINE if data.online else Connection.OFFLINE)
        if data.creatures is not None:
            s.creatures = o([Creature(str(c.id), c.name, c.is_player, c.hp_pct,
                                      Position.of(c.pos) if c.pos is not None else None,
                                      c.attacking_me, c.battle_row) for c in data.creatures])
        if data.corpses is not None:
            s.corpses = o([Corpse(c.ref, Position.of(c.pos), observed_at) for c in data.corpses])
        if data.open_containers is not None:
            s.open_containers = o([ContainerView(c.ref, c.kind, tuple(c.items), c.capacity_slots,
                                                tuple(ItemSlot(sl.index, sl.item, sl.count) for sl in c.slots))
                                   for c in data.open_containers])
        if data.npc_window is not None:
            w = data.npc_window
            s.npc_window = o(NpcWindow(w) if isinstance(w, str)
                             else NpcWindow(w.kind, w.npc, tuple(w.offers)))
        if data.messages is not None:
            fresh_messages = data.wall_ts != self._last_messages_ts
            s.messages = o(data.messages if fresh_messages else [])
            self._last_messages_ts = data.wall_ts
        s.ui_ok = o(data.ui_ok if data.ui_ok is not None else True)
        s.extra["players_detectable"] = data.players_detectable and data.creatures is not None
        if data.walkable_tiles is not None:
            s.extra["walkable_tiles"] = data.walkable_tiles
        if data.blocked_tiles is not None:
            s.extra["blocked_tiles"] = data.blocked_tiles
        return s


class CompositePerception:
    def __init__(self, sources: list, clock: Clock, max_age_s: float = 1.5):
        self.sources = sources
        self.clock = clock
        self.max_age = max_age_s

    def read(self) -> Snapshot:
        now = self.clock.now()
        snaps = [s.read() for s in self.sources]
        out = Snapshot.empty(now, "composta")
        for f in Snapshot.FIELDS:
            best = None
            for sn in snaps:
                o = sn.get(f)
                if o.usable(now, min_conf=0.0, max_age=self.max_age) and (best is None or
                        (o.confidence, o.ts) > (best.confidence, best.ts)):
                    best = o
                    if f == "creatures":
                        out.extra["players_detectable"] = sn.extra.get("players_detectable", False)
            if best is not None:
                setattr(out, f, best)
        for sn in snaps:
            for k, v in sn.extra.items():
                out.extra.setdefault(k, v)
        # ui_ok: falso em qualquer fonte confiável prevalece (segurança)
        for sn in snaps:
            if sn.ui_ok.usable(now, min_conf=0.7, max_age=self.max_age) and sn.ui_ok.value is False:
                out.ui_ok = sn.ui_ok
            # Explicit death/disconnection must not be hidden by a second source's
            # slightly higher confidence in the still-visible game interface.
            if sn.dead.usable(now, min_conf=0.7, max_age=self.max_age) and sn.dead.value is True:
                out.dead = sn.dead
            if sn.connection.usable(now, min_conf=0.7, max_age=self.max_age) and \
                    sn.connection.value == Connection.OFFLINE:
                out.connection = sn.connection
        return out
