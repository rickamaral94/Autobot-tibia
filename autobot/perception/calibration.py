"""Calibração de interface/resolução e leitores de imagem (numpy puro).

Nenhuma cor, posição ou tamanho de elemento do cliente é fixado no código: tudo
vem do arquivo de calibração, criado pelo usuário a partir de capturas da própria
tela (painel > Calibração, ou CLI). Cada leitura retorna (valor, confiança).
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ..config.loader import read_yaml, write_yaml


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Region(_M):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)

    def crop(self, img: np.ndarray) -> np.ndarray:
        return img[self.y:self.y + self.h, self.x:self.x + self.w]

    def inside(self, shape) -> bool:
        return self.x >= 0 and self.y >= 0 and self.x + self.w <= shape[1] and self.y + self.h <= shape[0]


class ColorSpec(_M):
    rgb: list[int]
    tol: int = 40


class BarCfg(_M):
    region: Region
    fill: list[ColorSpec]                  # cores da parte cheia (amostradas pelo usuário)
    empty: list[ColorSpec] = Field(default_factory=list)   # cores da parte vazia
    direction: Literal["ltr", "rtl"] = "ltr"
    min_classified: float = 0.7            # fração mínima de pixels reconhecidos


class TemplateCfg(_M):
    file: str                              # PNG relativo ao arquivo de calibração
    region: Optional[Region] = None        # onde procurar (None = imagem toda)
    threshold: float = 0.9


class BattleListCfg(_M):
    region: Region
    row_height: int
    max_rows: int = 10
    bar_y: int                             # deslocamento vertical da barra dentro da linha
    bar_x0: int
    bar_x1: int
    bar_colors: list[ColorSpec]
    name_region: Optional[Region] = None   # relativo à linha
    name_templates: dict[str, str] = Field(default_factory=dict)  # nome -> PNG
    name_threshold: float = 0.9
    min_bar_pixels: int = 2


class GameViewCfg(_M):
    region: Region
    tiles_x: int                           # confirmar no cliente (visível na calibração)
    tiles_y: int
    bar_colors: list[ColorSpec]
    bar_min_len: int = 6
    bar_full_len: Optional[int] = None     # comprimento (px) da barra cheia; None = vida desconhecida
    bar_to_tile_dy: int = 0                # deslocamento barra -> centro do tile (px)


class MinimapCfg(_M):
    region: Region
    pixels_per_tile: float


class DesktopInputCfg(_M):
    say_open_key: Optional[str] = None     # tecla para focar o chat (se necessário)
    say_send_key: str = "enter"
    step_keys: dict[str, str] = Field(default_factory=lambda: {
        "0,-1": "up", "0,1": "down", "-1,0": "left", "1,0": "right"})
    key_hold_s: float = 0.03


class Calibration(_M):
    name: str
    resolution: list[int]                  # [largura, altura] da captura
    capture_region: Optional[Region] = None
    hp_bar: Optional[BarCfg] = None
    mana_bar: Optional[BarCfg] = None
    ui_anchor: Optional[TemplateCfg] = None      # elemento estável da interface
    liveness_region: Optional[Region] = None     # animated region; never a static bar
    liveness_timeout_s: float = Field(default=10.0, gt=0)
    login_screen: Optional[TemplateCfg] = None
    death_dialog: Optional[TemplateCfg] = None
    condition_icons: dict[str, TemplateCfg] = Field(default_factory=dict)
    battle_list: Optional[BattleListCfg] = None
    game_view: Optional[GameViewCfg] = None
    minimap: Optional[MinimapCfg] = None
    players_detectable: bool = False       # True só se a leitura distingue jogadores
    input: DesktopInputCfg = Field(default_factory=DesktopInputCfg)
    verified: bool = False

    @classmethod
    def load(cls, path) -> "Calibration":
        c = cls.model_validate(read_yaml(Path(path)))
        c._base = Path(path).resolve().parent
        return c

    def save(self, path) -> None:
        write_yaml(Path(path), self.model_dump(exclude_none=True))

    def base_dir(self) -> Path:
        return getattr(self, "_base", Path("."))


# ===========================================================================
# Leitores
# ===========================================================================
def color_mask(img: np.ndarray, colors: list) -> np.ndarray:
    if img.size == 0 or not colors:
        return np.zeros(img.shape[:2], dtype=bool)
    px = img[..., :3].astype(np.int16)
    m = np.zeros(img.shape[:2], dtype=bool)
    for c in colors:
        ref = np.array(c.rgb[:3], dtype=np.int16)
        m |= np.max(np.abs(px - ref), axis=-1) <= c.tol
    return m


def read_bar(img: np.ndarray, cfg: BarCfg) -> tuple:
    """Retorna (percentual | None, confiança)."""
    if not cfg.region.inside(img.shape):
        return None, 0.0
    crop = cfg.region.crop(img)
    fill = color_mask(crop, cfg.fill)
    known = fill | color_mask(crop, cfg.empty) if cfg.empty else fill | _dark(crop)
    classified = known.mean() if known.size else 0.0
    if classified < cfg.min_classified:
        return None, float(classified)
    cols = fill.mean(axis=0) >= 0.5
    if cfg.direction == "rtl":
        cols = cols[::-1]
    w = len(cols)
    n = int(cols.sum())
    # barra contínua a partir da esquerda: colunas cheias fora do prefixo indicam ruído
    prefix = 0
    while prefix < w and cols[prefix]:
        prefix += 1
    noise = n - prefix
    conf = float(classified) * (1.0 - noise / max(1, w))
    return 100.0 * prefix / max(1, w), max(0.0, conf)


def _dark(crop: np.ndarray, level: int = 60) -> np.ndarray:
    return crop[..., :3].max(axis=-1) <= level


def ncc(a: np.ndarray, b: np.ndarray) -> float:
    """Correlação cruzada normalizada entre duas imagens do mesmo tamanho."""
    a = a[..., :3].astype(np.float32).ravel()
    b = b[..., :3].astype(np.float32).ravel()
    a -= a.mean()
    b -= b.mean()
    den = np.sqrt((a * a).sum() * (b * b).sum())
    if den < 1e-6:
        return 1.0 if np.allclose(a, b) else 0.0
    return float((a * b).sum() / den)


def match_template(img: np.ndarray, tpl: np.ndarray, region: Optional[Region] = None,
                   stride: int = 1) -> tuple:
    """Procura `tpl` em `img` (ou na região). Retorna (score, (x, y))."""
    hay = region.crop(img) if region else img
    th, tw = tpl.shape[:2]
    H, W = hay.shape[:2]
    if th > H or tw > W:
        return 0.0, (0, 0)
    if (th, tw) == (H, W):
        return ncc(hay, tpl), (region.x if region else 0, region.y if region else 0)
    g = hay[..., :3].mean(axis=-1).astype(np.float32)
    t = tpl[..., :3].mean(axis=-1).astype(np.float32)
    t = t - t.mean()
    tn = np.sqrt((t * t).sum()) or 1.0
    win = np.lib.stride_tricks.sliding_window_view(g, (th, tw))[::stride, ::stride]
    wm = win.mean(axis=(-1, -2), keepdims=True)
    wc = win - wm
    num = (wc * t).sum(axis=(-1, -2))
    den = np.sqrt((wc * wc).sum(axis=(-1, -2))) * tn
    score = np.where(den > 1e-6, num / np.maximum(den, 1e-6), 0.0)
    iy, ix = np.unravel_index(int(np.argmax(score)), score.shape)
    ox = (region.x if region else 0) + ix * stride
    oy = (region.y if region else 0) + iy * stride
    return float(score[iy, ix]), (ox, oy)


def load_png(path: Path) -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"))


def battle_rows(img: np.ndarray, cfg: BattleListCfg, templates: dict) -> list:
    """Retorna [(linha, hp_pct, nome|None, conf_nome)] para linhas ocupadas."""
    out = []
    for i in range(cfg.max_rows):
        y = cfg.region.y + i * cfg.row_height + cfg.bar_y
        if y >= img.shape[0] or y >= cfg.region.y + cfg.region.h:
            break
        band = img[y:y + 1, cfg.region.x + cfg.bar_x0:cfg.region.x + cfg.bar_x1]
        m = color_mask(band, cfg.bar_colors)[0]
        if m.sum() < cfg.min_bar_pixels:
            continue
        filled = 0
        while filled < len(m) and m[filled]:
            filled += 1
        hp = 100.0 * filled / max(1, len(m))
        name, conf = None, 0.0
        if cfg.name_region is not None and templates:
            r = cfg.name_region
            row = img[cfg.region.y + i * cfg.row_height + r.y:cfg.region.y + i * cfg.row_height + r.y + r.h,
                      cfg.region.x + r.x:cfg.region.x + r.x + r.w]
            for nm, tpl in templates.items():
                s, _ = match_template(row, tpl)
                if s > conf:
                    name, conf = nm, s
            if conf < cfg.name_threshold:
                name = None
        out.append((i, hp, name, conf))
    return out


def game_view_bars(img: np.ndarray, cfg: GameViewCfg) -> list:
    """Detecta barras de vida de criaturas na tela de jogo.
    Retorna [(dx_tile, dy_tile, hp_pct)] relativos ao tile central (personagem)."""
    crop = cfg.region.crop(img)
    m = color_mask(crop, cfg.bar_colors)
    tw = cfg.region.w / cfg.tiles_x
    th = cfg.region.h / cfg.tiles_y
    cx, cy = cfg.tiles_x // 2, cfg.tiles_y // 2
    found = {}
    for y in range(m.shape[0]):
        row = m[y]
        x = 0
        while x < len(row):
            if row[x]:
                x0 = x
                while x < len(row) and row[x]:
                    x += 1
                if x - x0 >= cfg.bar_min_len:
                    tx = int((x0 + tw / 2) // tw)
                    ty = int((y + cfg.bar_to_tile_dy) // th)
                    key = (tx - cx, ty - cy)
                    if key not in found:
                        found[key] = (min(100.0, 100.0 * (x - x0) / cfg.bar_full_len)
                                      if cfg.bar_full_len else None)
            x += 1
    found.pop((0, 0), None)    # a barra do próprio personagem
    return [(dx, dy, hp) for (dx, dy), hp in found.items()]
