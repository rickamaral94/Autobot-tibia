"""Percepção por imagem (sintética), calibração e backend de entrada com controladores falsos."""
import json
import time

import numpy as np
import pytest
from PIL import Image

from autobot.core.commands import Command, Kind, Priority
from autobot.core.types import ManualClock, Obs, Position, Snapshot
from autobot.io.desktop import DesktopInput, FocusGuard, parse_combo
from autobot.perception.calibration import (BarCfg, BattleListCfg, Calibration, ColorSpec, GameViewCfg,
                                            Region, TemplateCfg, battle_rows, game_view_bars,
                                            match_template, read_bar)
from autobot.perception.screen import CompositePerception, FileStatePerception, ScreenPerception

RED = [200, 30, 30]
BLUE = [40, 60, 220]
GREEN = [30, 190, 30]


def base_img(w=320, h=200):
    img = np.full((h, w, 3), 25, dtype=np.uint8)
    # âncora: padrão xadrez em (250,10) 16x16
    for y in range(16):
        for x in range(16):
            img[10 + y, 250 + x] = 230 if (x // 4 + y // 4) % 2 else 40
    return img


def draw_bar(img, x, y, w, h, pct, color):
    n = int(w * pct / 100)
    img[y:y + h, x:x + n] = color
    img[y:y + h, x + n:x + w] = 10


def calib(tmp_path, img):
    Image.fromarray(img[10:26, 250:266]).save(tmp_path / "ancora.png")
    c = Calibration(
        name="teste", resolution=[img.shape[1], img.shape[0]],
        hp_bar=BarCfg(region=Region(x=10, y=10, w=100, h=6), fill=[ColorSpec(rgb=RED)]),
        mana_bar=BarCfg(region=Region(x=10, y=20, w=100, h=6), fill=[ColorSpec(rgb=BLUE)]),
        ui_anchor=TemplateCfg(file="ancora.png", region=Region(x=240, y=0, w=40, h=40), threshold=0.9),
        battle_list=BattleListCfg(region=Region(x=10, y=60, w=120, h=100), row_height=20, max_rows=5,
                                  bar_y=15, bar_x0=10, bar_x1=110, bar_colors=[ColorSpec(rgb=GREEN)]),
    )
    c._base = tmp_path
    return c


def test_read_bar_percentages():
    img = base_img()
    draw_bar(img, 10, 10, 100, 6, 60, RED)
    pct, conf = read_bar(img, BarCfg(region=Region(x=10, y=10, w=100, h=6), fill=[ColorSpec(rgb=RED)]))
    assert pct == pytest.approx(60, abs=1) and conf > 0.9
    draw_bar(img, 10, 10, 100, 6, 0, RED)
    pct, conf = read_bar(img, BarCfg(region=Region(x=10, y=10, w=100, h=6), fill=[ColorSpec(rgb=RED)]))
    assert pct == 0 and conf > 0.9        # zero conhecido, não desconhecido


def test_covered_bar_is_unknown():
    img = base_img()
    img[10:16, 10:110] = [240, 240, 240]   # janela cobrindo a barra
    pct, conf = read_bar(img, BarCfg(region=Region(x=10, y=10, w=100, h=6), fill=[ColorSpec(rgb=RED)]))
    assert pct is None and conf < 0.7


def test_template_match_finds_anchor():
    img = base_img()
    tpl = img[10:26, 250:266].copy()
    score, (x, y) = match_template(img, tpl, Region(x=200, y=0, w=100, h=60))
    assert score > 0.99 and (x, y) == (250, 10)


def test_screen_perception_full_read_and_ui_change(tmp_path):
    img = base_img()
    draw_bar(img, 10, 10, 100, 6, 75, RED)
    draw_bar(img, 10, 20, 100, 6, 40, BLUE)
    for row, pct in ((0, 100), (2, 50)):
        draw_bar(img, 20, 60 + row * 20 + 15, 100, 1, pct, GREEN)
    c = calib(tmp_path, img)
    sp = ScreenPerception(c, lambda: img, ManualClock(1.0), hp_max=400, mana_max=200)
    s = sp.read()
    assert s.ui_ok.value is True
    assert s.extra["hp_pct"] == pytest.approx(75, abs=1)
    assert s.hp.value == 300 and s.hp.note == "estimado de %"
    assert s.mana.value == 80
    assert [cr.ref for cr in s.creatures.value] == ["bl:0", "bl:2"]
    assert s.creatures.value[1].hp_pct == pytest.approx(50, abs=1)
    assert s.position.known is False             # posição não é lida da tela
    assert s.extra["players_detectable"] is False
    # interface mudou (âncora coberta)
    img2 = img.copy()
    img2[0:40, 240:280] = 128
    s2 = ScreenPerception(c, lambda: img2, ManualClock(1.0)).read()
    assert s2.ui_ok.value is False
    # resolução diferente da calibrada
    s3 = ScreenPerception(c, lambda: img[:100], ManualClock(1.0)).read()
    assert s3.ui_ok.value is False and "resolução" in s3.ui_ok.note


def test_game_view_bars_relative_tiles():
    img = np.full((110, 150, 3), 20, dtype=np.uint8)
    cfg = GameViewCfg(region=Region(x=0, y=0, w=150, h=110), tiles_x=15, tiles_y=11,
                      bar_colors=[ColorSpec(rgb=GREEN)], bar_min_len=5, bar_full_len=8)
    img[52, 71:79] = GREEN     # personagem (tile central 7,5)
    img[32, 91:99] = GREEN     # criatura em (9,3) -> (+2,-2)
    found = game_view_bars(img, cfg)
    assert found == [(2, -2, 100.0)]


def test_file_state_and_composite(tmp_path):
    p = tmp_path / "estado.json"
    p.write_text(json.dumps({"wall_ts": time.time(), "hp": 100, "hp_max": 200, "pos": [1, 2, 7],
                             "online": True}))
    clock = ManualClock(5.0)
    fs = FileStatePerception(p, clock)
    s = fs.read()
    assert s.position.value == Position(1, 2, 7) and s.hp.value == 100

    class Low:
        def read(self):
            sn = Snapshot.empty(5.0)
            sn.hp = Obs(150, 0.5, 5.0, "tela")
            sn.ui_ok = Obs(False, 0.9, 5.0, "tela")
            return sn
    comp = CompositePerception([Low(), fs], clock).read()
    assert comp.hp.value == 100                 # maior confiança vence
    assert comp.ui_ok.value is False            # falha de interface prevalece
    p.write_text(json.dumps({"wall_ts": time.time() - 30, "hp": 1}))
    assert not fs.read().hp.known               # arquivo velho -> desconhecido


# ------------------------------------------------------------- entrada
class FakeKb:
    def __init__(self):
        self.events = []

    def press(self, k):
        self.events.append(("down", str(k)))

    def release(self, k):
        self.events.append(("up", str(k)))

    def type(self, t):
        self.events.append(("type", t))


class FakeMouse:
    def __init__(self):
        self.position = (0, 0)
        self.clicks = []

    def click(self, b):
        self.clicks.append((self.position, str(b)))


def test_parse_combo():
    assert parse_combo("Ctrl+Shift+F3") == (["ctrl", "shift"], "f3")


def test_desktop_input_requires_permission_and_focus(tmp_path):
    c = calib(tmp_path, base_img())
    with pytest.raises(PermissionError):
        DesktopInput(c, FocusGuard("Cliente"), automation_allowed=False)
    title = {"v": "Outro App"}
    focus = FocusGuard("^Cliente", title_fn=lambda: title["v"], cache_s=0)
    kb, mouse = FakeKb(), FakeMouse()
    di = DesktopInput(c, focus, automation_allowed=True, controller_factory=lambda: (kb, mouse))
    assert not di.is_target_focused()
    cmd = Command(Kind.PRESS_KEY, Priority.HEAL, "t", "teste", payload={"key": "F1"})
    with pytest.raises(RuntimeError):
        di.send(cmd, Snapshot.empty(0))
    assert kb.events == []
    title["v"] = "Cliente de teste"
    di.send(cmd, Snapshot.empty(0))
    assert ("down", "Key.f1") in kb.events
    di.send(Command(Kind.ATTACK, Priority.COMBAT, "t", "x", payload={"ref": "bl:2"}), Snapshot.empty(0))
    assert mouse.clicks and mouse.clicks[-1][0] == (10 + 60, 60 + 2 * 20 + 10)
    assert not di.supports(Kind.TRADE_BUY)
    assert FocusGuard("").focused() is False     # sem título configurado: nunca envia
