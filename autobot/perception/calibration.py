"""Calibração de interface/resolução e leitores de imagem (numpy puro).

Nenhuma cor, posição ou tamanho de elemento do cliente é fixado no código: tudo
vem do arquivo de calibração, criado pelo usuário a partir de capturas da própria
tela (painel > Calibração, ou CLI). Cada leitura retorna (valor, confiança).
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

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


class Point(_M):
    x: int = Field(ge=0)
    y: int = Field(ge=0)


class NumericCfg(_M):
    region: Region
    colors: list[ColorSpec]
    digits: dict[str, str]       # glyph -> PNG; digit crops from the actual client/font
    threshold: float = Field(default=.9, ge=.5, le=1)
    decimal: Literal[".", ","] = "."
    max_value: float = Field(default=1e12, gt=0)
    match_margin: float = Field(default=.02, ge=0, le=1)


class ContainerGridCfg(_M):
    region: Region
    anchor: TemplateCfg
    columns: int = Field(gt=0)
    rows: int = Field(gt=0)
    icon: Region                # relative to each grid cell
    empty_template: str
    item_templates: dict[str, str]
    stackable: list[str] = Field(default_factory=list)
    count: Optional[NumericCfg] = None  # region relative to each cell
    blank_count_is_one: bool = False
    close: Optional[Point] = None
    quantity_dialog: Literal["never", "partial", "always"] = "partial"
    kind: Optional[Literal["backpack", "corpse", "depot"]] = None
    match_margin: float = Field(default=.02, ge=0, le=1)

    @model_validator(mode="after")
    def valid_grid(self):
        if self.region.w % self.columns or self.region.h % self.rows:
            raise ValueError("região deve ser divisível pelo número de linhas/colunas")
        shape = (self.region.h // self.rows, self.region.w // self.columns)
        if not self.icon.inside(shape) or (self.count and not self.count.region.inside(shape)):
            raise ValueError("ícone/quantidade fora da célula do recipiente")
        return self

    def center(self, index: int) -> Point:
        if not 0 <= index < self.columns * self.rows:
            raise ValueError("slot fora da grade calibrada")
        return Point(x=int(self.region.x + (index % self.columns + .5) * self.region.w / self.columns),
                     y=int(self.region.y + (index // self.columns + .5) * self.region.h / self.rows))


class QuantityDialogCfg(_M):
    anchor: TemplateCfg
    field: Point
    confirm: Point
    readback: NumericCfg


class TradeItemCfg(_M):
    select: Point
    selected: TemplateCfg
    price: NumericCfg


class TradeActionCfg(_M):
    anchor: TemplateCfg
    tab: Optional[Point] = None
    quantity: Point
    quantity_readback: NumericCfg
    confirm: Point
    items: dict[str, TradeItemCfg]


class OfferReadCfg(_M):
    item_anchor: TemplateCfg
    buy_price: Optional[NumericCfg] = None
    sell_price: Optional[NumericCfg] = None


class NpcReadCfg(_M):
    anchor: TemplateCfg
    kind: Literal["dialogue", "trade", "depot"]
    npc: Optional[str] = None
    offers: dict[str, OfferReadCfg] = Field(default_factory=dict)


class ModeBinding(_M):
    hotkey: Optional[str] = None
    point: Optional[Point] = None
    anchor: Optional[TemplateCfg] = None

    @model_validator(mode="after")
    def actionable(self):
        if bool(self.hotkey) == bool(self.point):
            raise ValueError("modo exige hotkey ou ponto, exclusivamente")
        return self


class EquipmentSlotCfg(_M):
    point: Point
    anchor: TemplateCfg


class EquipmentReadCfg(_M):
    region: Region
    empty_template: str
    item_templates: dict[str, str]
    match_margin: float = Field(default=.02, ge=0, le=1)


class DesktopInputCfg(_M):
    say_open_key: Optional[str] = None     # tecla para focar o chat (se necessário)
    say_send_key: str = "enter"
    step_keys: dict[str, str] = Field(default_factory=lambda: {
        "0,-1": "up", "0,1": "down", "-1,0": "left", "1,0": "right"})
    key_hold_s: float = 0.03
    stop_attack_key: Optional[str] = None
    logout_key: Optional[str] = None
    use_at_button: Literal["left", "right"] = "right"  # legacy/custom clients
    use_at_modifier: Optional[Literal["ctrl", "shift", "alt"]] = None
    ui_settle_s: float = Field(default=.15, ge=0, le=2)


class Calibration(_M):
    name: str
    client_preset: Literal["custom", "tibia_official"] = "custom"
    auto_detect: bool = False              # habilitado por padrão no preset oficial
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
    scalar_fields: dict[str, NumericCfg] = Field(default_factory=dict)
    position_fields: Optional[list[NumericCfg]] = None   # x,y,z, if displayed by client
    container_grids: dict[str, ContainerGridCfg] = Field(default_factory=dict)
    inventory_complete: bool = False   # true only if grids cover all carried items/containers
    quantity_dialog: Optional[QuantityDialogCfg] = None
    trade_buy: Optional[TradeActionCfg] = None
    trade_sell: Optional[TradeActionCfg] = None
    trade_close: Optional[Point] = None
    npc_reads: list[NpcReadCfg] = Field(default_factory=list)
    message_templates: dict[str, TemplateCfg] = Field(default_factory=dict)
    equipment_slots: dict[str, EquipmentSlotCfg] = Field(default_factory=dict)
    equipment_reads: dict[str, EquipmentReadCfg] = Field(default_factory=dict)
    equipment_complete: bool = False
    fight_modes: dict[str, ModeBinding] = Field(default_factory=dict)
    fight_mode_reads: dict[str, TemplateCfg] = Field(default_factory=dict)
    movement_modes: dict[str, ModeBinding] = Field(default_factory=dict)
    movement_mode_reads: dict[str, TemplateCfg] = Field(default_factory=dict)
    tool_hotkeys: dict[str, str] = Field(default_factory=dict)
    skill_fields: dict[str, NumericCfg] = Field(default_factory=dict)
    skill_progress_fields: dict[str, NumericCfg] = Field(default_factory=dict)
    charge_fields: dict[str, NumericCfg] = Field(default_factory=dict)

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
    raw_a, raw_b = a[..., :3], b[..., :3]
    a = raw_a.astype(np.float32).ravel()
    b = raw_b.astype(np.float32).ravel()
    a -= a.mean()
    b -= b.mean()
    den = np.sqrt((a * a).sum() * (b * b).sum())
    if den < 1e-6:
        return 1.0 if np.allclose(raw_a, raw_b, atol=2) else 0.0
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
    # Process strips instead of materializing H*W*template_area float arrays.
    # A wide search remains CPU-intensive; calibration should restrict the region.
    best_score, iy, ix = -1.0, 0, 0
    for y0 in range(0, H-th+1, 16*stride):
        y1 = min(H-th+1, y0+16*stride)
        win = np.lib.stride_tricks.sliding_window_view(g[y0:y1+th-1], (th, tw))[::stride, ::stride]
        sums = win.sum(axis=(-1,-2))
        squares = np.einsum("ijxy,ijxy->ij", win, win)
        num = np.einsum("ijxy,xy->ij", win, t)
        den = np.sqrt(np.maximum(0, squares-sums*sums/(th*tw))) * tn
        score = np.where(den > 1e-6, num/np.maximum(den, 1e-6), 0.0)
        cy, cx = np.unravel_index(int(np.argmax(score)), score.shape)
        if float(score[cy,cx]) > best_score:
            best_score, iy, ix = float(score[cy,cx]), y0//stride+cy, cx
    ox = (region.x if region else 0) + ix * stride
    oy = (region.y if region else 0) + iy * stride
    return best_score, (ox, oy)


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
