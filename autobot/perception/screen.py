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

import json
import time
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from ..core.types import (Clock, Connection, Creature, NpcWindow, Obs, Position, Snapshot)
from .calibration import Calibration, battle_rows, game_view_bars, load_png, match_template, read_bar


def mss_capture(region=None) -> Callable[[], np.ndarray]:
    """Captura de tela via mss (sem hooks no processo do jogo)."""
    import mss  # dependência opcional
    sct = mss.mss()

    def grab() -> np.ndarray:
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
        res = c.resolution
        if list(img.shape[1::-1]) != list(res):
            s.ui_ok = Obs(False, 1.0, now, src, f"resolução {img.shape[1]}x{img.shape[0]} != "
                          f"calibrada {res[0]}x{res[1]}")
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
                creatures.append(Creature(f"bl:{row}", name, False, hp, None))
        if c.game_view is not None:
            s.extra["creature_tiles"] = game_view_bars(img, c.game_view)
        if c.battle_list is not None:
            s.creatures = Obs(creatures, 0.8, now, src, "battle list")
        s.extra["players_detectable"] = c.players_detectable
        s.npc_window = Obs.unknown(now, src)
        s.messages = Obs([], 0.5, now, src, "mensagens não lidas da tela")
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

    def __init__(self, path, clock: Clock, max_age_s: float = 1.0, confidence: float = 0.95):
        self.path = Path(path)
        self.clock = clock
        self.max_age = max_age_s
        self.conf = confidence

    def read(self) -> Snapshot:
        now = self.clock.now()
        s = Snapshot.empty(now, self.source)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            age = time.time() - float(data.get("wall_ts", 0))
        except Exception as exc:
            s.ui_ok = Obs.unknown(now, self.source, f"arquivo de estado ilegível: {exc}")
            return s
        if age > self.max_age:
            return s
        o = lambda v: Obs(v, self.conf, now, self.source) if v is not None else Obs.unknown(now)  # noqa: E731
        s.hp, s.hp_max = o(data.get("hp")), o(data.get("hp_max"))
        s.mana, s.mana_max = o(data.get("mana")), o(data.get("mana_max"))
        if data.get("pos"):
            s.position = o(Position.of(data["pos"]))
        s.capacity = o(data.get("cap"))
        s.level, s.experience = o(data.get("level")), o(data.get("experience"))
        s.money = o(data.get("money"))
        s.supplies = o(data.get("supplies"))
        s.skills = o(data.get("skills"))
        s.stamina_min = o(data.get("stamina_min"))
        s.target = o(data.get("target"))
        if "conditions" in data:
            s.conditions = o(frozenset(data["conditions"]))
        s.in_protection_zone = o(data.get("pz"))
        s.combat_lock = o(data.get("combat_lock"))
        if "online" in data:
            s.connection = o(Connection.ONLINE if data["online"] else Connection.OFFLINE)
        s.dead = o(data.get("dead"))
        if "creatures" in data:
            s.creatures = o([Creature(str(c.get("id")), c.get("name"), bool(c.get("is_player")),
                                      c.get("hp_pct"), Position.of(c["pos"]) if c.get("pos") else None)
                             for c in data["creatures"]])
        if "npc_window" in data:
            s.npc_window = o(NpcWindow(data["npc_window"] or "none"))
        s.messages = o(data.get("messages", []))
        s.ui_ok = o(True)
        s.extra["players_detectable"] = bool(data.get("players_detectable", "creatures" in data))
        return s


class CompositePerception:
    def __init__(self, sources: list, clock: Clock):
        self.sources = sources
        self.clock = clock

    def read(self) -> Snapshot:
        now = self.clock.now()
        snaps = [s.read() for s in self.sources]
        out = Snapshot.empty(now, "composta")
        for f in Snapshot.FIELDS:
            best = None
            for sn in snaps:
                o = sn.get(f)
                if o.known and (best is None or o.confidence > best.confidence):
                    best = o
            if best is not None:
                setattr(out, f, best)
        for sn in snaps:
            for k, v in sn.extra.items():
                out.extra.setdefault(k, v)
        # ui_ok: falso em qualquer fonte confiável prevalece (segurança)
        for sn in snaps:
            if sn.ui_ok.known and sn.ui_ok.value is False:
                out.ui_ok = sn.ui_ok
        return out
