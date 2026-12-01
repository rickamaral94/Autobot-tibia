"""Detecção conservadora de barras retangulares, sem coordenadas fixas ou OCR externo."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import os
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .calibration import BarCfg, Calibration, ColorSpec, Region, TemplateCfg, read_bar, color_mask


@dataclass
class Detection:
    calibration: Calibration
    anchor: np.ndarray
    percentages: dict
    maxima: dict


def _runs(row):
    edges = np.diff(np.r_[False, row, False].astype(np.int8))
    return zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))


def _candidates(img, kind):
    px = img[..., :3].astype(np.int16)
    r, g, b = px.transpose(2, 0, 1)
    if kind == 'hp':
        colored = ((g > 75) & (g > r * 1.35) & (g > b * 1.25)) | \
                  ((r > 100) & (r > b * 1.5) & ((r > g * 1.35) | (g > 85)))
    else:
        colored = (b > 75) & (b > r * 1.35) & (b > g * 1.2)
    dark = (px.max(axis=2) <= 65) & (np.ptp(px, axis=2) <= 12)
    minimum = max(60, img.shape[1] // 30)
    rows = []
    # Ignora o texto central: bordas internas horizontais têm linhas sem números.
    for y in np.flatnonzero(colored.sum(axis=1) >= minimum):
        segments = list(_runs(colored[y]))
        merged = []
        for a, b in segments:
            if merged and a - merged[-1][1] <= max(12, img.shape[1] // 25):
                merged[-1] = (merged[-1][0], b)
            else:
                merged.append((a, b))
        for x0, x1 in merged:
            if x1 - x0 < minimum:
                continue
            end = x1
            while end < img.shape[1] and (dark[y, end] or colored[y, end]):
                end += 1
            if end - x0 > img.shape[1] * .85:
                continue
            rows.append((int(y), int(x0), int(end)))
    # Agrupa linhas alinhadas; uma borda isolada ou linha de mapa não é uma barra.
    groups = []
    for y, x0, x1 in rows:
        group = next((a for a in reversed(groups[-40:]) if y == a[-1][0] + 1
                      and abs(x0 - a[-1][1]) <= 3 and abs(x1 - a[-1][2]) <= 10), None)
        if group is None:
            groups.append([(y, x0, x1)])
        else:
            group.append((y, x0, x1))
    out = []
    for group in groups:
        if not 2 <= len(group) <= 24:
            continue
        y = group[0][0]
        x0, x1 = max(a[1] for a in group), min(a[2] for a in group)
        if x1 - x0 < len(group) * 8:
            continue
        region = Region(x=x0, y=y, w=x1-x0, h=2)
        crop = region.crop(img)
        mask = colored[y:y+region.h, x0:x1]
        values, counts = np.unique(crop[mask] // 16 * 16 + 8, axis=0, return_counts=True)
        palette = values[np.argsort(counts)[-8:]]
        cfg = BarCfg(region=region, fill=[ColorSpec(rgb=c.tolist(), tol=24) for c in palette],
                     min_classified=.85)
        columns = color_mask(crop, cfg.fill).mean(axis=0) >= .5
        starts = [a for a,b in _runs(columns) if b-a >= minimum and a <= 12]
        if not starts:
            continue
        offset = int(starts[0])
        cfg.region = Region(x=region.x+offset,y=region.y,w=region.w-offset,h=region.h)
        pct, conf = read_bar(img, cfg)
        if pct is not None and conf >= .9 and pct >= 3:
            out.append((cfg, pct))
    return out


def _compatible(hp, mana):
    a, b = hp.region, mana.region
    horizontal = abs(a.y-b.y) <= 5 and abs(a.h-b.h) <= 4 and \
                 0 <= b.x-(a.x+a.w) <= 40 and .7 <= a.w/b.w <= 1.4
    vertical = abs(a.x-b.x) <= 5 and .8 <= a.w/b.w <= 1.25 and \
               a.y+a.h <= b.y <= a.y+a.h+40
    return horizontal or vertical


def detect(img, previous=None):
    """Retorna uma calibração mínima nova; nunca reaproveita coordenadas de outra escala."""
    problem = capture_quality(img)
    if problem:
        raise ValueError(problem)
    hp, mana = _candidates(img, 'hp'), _candidates(img, 'mana')
    pairs = [(a, b) for a in hp for b in mana if _compatible(a[0], b[0])]
    # Linhas da mesma barra (separadas pelo texto) são equivalentes geometricamente.
    unique = {}
    for a, b in pairs:
        key = (a[0].region.x//4, a[0].region.y//24, b[0].region.x//4, b[0].region.y//24)
        unique.setdefault(key, (a, b))
    if len(unique) != 1:
        raise ValueError('Barras de vida e mana não identificadas com confiança' +
                         (' (mais de um par possível).' if unique else '. Deixe as duas barras retangulares visíveis.'))
    (hp, hp_pct), (mana, mana_pct) = next(iter(unique.values()))
    # A moldura imediatamente acima do início da barra não inclui números/percentuais.
    r = hp.region
    if r.y < 2 or r.x < 2:
        raise ValueError('Moldura da barra fora da imagem; capture a interface completa.')
    anchor_region = Region(x=r.x-2, y=r.y-2, w=min(32,r.w), h=2)
    anchor = anchor_region.crop(img).copy()
    if float(anchor.std()) < 3:
        raise ValueError('Moldura sem detalhe suficiente para reconhecer a interface.')
    from ..config.client_presets import official_calibration
    c = official_calibration()
    if previous:
        c.name, c.input = previous.name, previous.input.model_copy(deep=True)
    c.resolution = list(img.shape[1::-1])
    c.hp_bar, c.mana_bar = hp, mana
    c.ui_anchor = TemplateCfg(file='auto-ui-anchor.png', region=anchor_region, threshold=.95)
    maxima = {}
    for name, bar, pct in (('hp',hp,hp_pct), ('mana',mana,mana_pct)):
        result = read_fraction(img, bar.region)
        if result and abs(100*result[0]/result[1] - pct) <= 4:
            maxima[name+'_max'] = result[1]
    return Detection(c, anchor, {'hp': hp_pct, 'mana': mana_pct}, maxima)


def _trim(mask):
    ys, xs = np.where(mask)
    return mask[ys.min():ys.max()+1, xs.min():xs.max()+1] if len(xs) else None


def _normalized(mask):
    mask = _trim(mask)
    if mask is None:
        return np.zeros((18,12), bool)
    return np.asarray(Image.fromarray(mask).resize((12,18),Image.Resampling.NEAREST), dtype=bool)


@lru_cache(maxsize=1)
def _glyphs():
    # Fontes locais do Windows + fallback do Pillow: funciona no EXE sem instalar OCR.
    root = Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'Fonts'
    paths = [root/n for n in ('verdanab.ttf','verdana.ttf','arialbd.ttf','arial.ttf','tahomabd.ttf','timesbd.ttf','georgiab.ttf')]
    paths += [Path('/usr/share/fonts/truetype/liberation2')/n for n in
              ('LiberationSans-Bold.ttf','LiberationSerif-Bold.ttf')]
    fonts = [ImageFont.load_default(size=size) for size in (10,11,12,13,14)]
    for path in paths:
        if path.is_file():
            fonts.extend(ImageFont.truetype(str(path), size) for size in (10,11,12,13,14,16))
    out = []
    for font in fonts:
        for char in '0123456789/':
            im = Image.new('L',(40,32)); ImageDraw.Draw(im).text((3,0),char,font=font,fill=255)
            mask = np.asarray(im)>125
            cropped = _trim(mask)
            if cropped is not None:
                out.append((char, _normalized(cropped), cropped.shape[1]/cropped.shape[0]))
    return out


def read_fraction(img, bar):
    """OCR restrito a atual/máximo em texto claro. Ambiguidade = desconhecido."""
    y0, y1 = max(0,bar.y-4), min(img.shape[0],bar.y+bar.h+18)
    crop = img[y0:y1, bar.x:bar.x+bar.w, :3]
    mask = (crop.min(axis=2)>150) & (crop.max(axis=2)-crop.min(axis=2)<65)
    text = ''
    for x0,x1 in _runs(mask.any(axis=0)):
        glyph = _trim(mask[:,x0:x1])
        if glyph is None or not 5 <= glyph.shape[0] <= 24:
            continue
        normalized = _normalized(glyph)
        scores = {}
        for char,template,ratio in _glyphs():
            # Mantém a proporção: evita que uma haste seja lida como outro dígito.
            score = float((normalized == template).mean()) - .15*abs(glyph.shape[1]/glyph.shape[0]-ratio)
            scores[char] = max(score,scores.get(char,0))
        ranked = sorted(scores,key=scores.get,reverse=True)
        if scores[ranked[0]] < .84 or scores[ranked[0]]-scores[ranked[1]] < .025:
            return None
        text += ranked[0]
    if not re.fullmatch(r'[0-9]{1,7}/[0-9]{1,7}',text):
        return None
    current, maximum = map(int,text.split('/'))
    return (current,maximum) if 0 <= current <= maximum and maximum > 0 else None


from .screen import ScreenPerception, capture_quality


class AutoScreenPerception(ScreenPerception):
    """Calibra na primeira imagem real com foco confirmado; tentativas limitadas a 0,5 Hz."""

    def __init__(self, *args, focus_check=lambda: False, **kwargs):
        super().__init__(*args, **kwargs)
        self.focus_check = focus_check
        self._frame_focused = None
        self._auto_last = -1e9
        self._auto_note = ''
        self._auto_pending = not (self.calib.hp_bar and self.calib.mana_bar and self.calib.ui_anchor
                                  and self._tpl(self.calib.ui_anchor.file) is not None)
        self._max_candidates = {}

    def read(self):
        import time
        started = time.perf_counter()
        before = self.focus_check()
        img = self.capture()
        self.last_image = img
        self._frame_focused = before and self.focus_check()
        try:
            return self.read_image(img)
        finally:
            self._frame_focused = None
            self.last_ms = (time.perf_counter()-started)*1000

    def read_image(self, img, now=None):
        now = self.clock.now() if now is None else now
        enabled = self.calib.auto_detect and self.calib.client_preset == 'tibia_official'
        needed = self._auto_pending or self.calib.resolution != list(img.shape[1::-1])
        if enabled and (needed or not self.hp_max or not self.mana_max) and now-self._auto_last >= 2:
            self._auto_last = now
            focused = self.focus_check() if self._frame_focused is None else self._frame_focused
            if not focused:
                self._auto_note = 'Calibração automática aguardando o Tibia em primeiro plano e o título configurado.'
            else:
                try:
                    d = detect(img, self.calib)
                    if needed:
                        # DesktopInput compartilha este objeto: elimina também pontos antigos de outra escala.
                        for key in type(self.calib).model_fields:
                            setattr(self.calib,key,getattr(d.calibration,key))
                        self._tpl_cache.clear()
                        self._tpl_cache[self.calib.ui_anchor.file] = d.anchor
                        self._auto_pending = False
                    for key, value in d.maxima.items():
                        if getattr(self,key) is None and self._max_candidates.get(key) == value:
                            setattr(self,key,value)
                        self._max_candidates[key] = value
                    self._auto_note = 'Barras e moldura reconhecidas automaticamente.'
                    if not self.hp_max or not self.mana_max:
                        self._auto_note += ' Máximos ainda desconhecidos: OCR inconclusivo ou aguardando confirmação.'
                except ValueError as exc:
                    self._auto_note = str(exc)
        snap = super().read_image(img, now)
        if enabled:
            snap.extra['auto_calibration'] = self._auto_note
            if self._auto_pending or self.calib.resolution != list(img.shape[1::-1]):
                from ..core.types import Obs
                snap.ui_ok = Obs(None,0,now,self.source,self._auto_note or 'Aguardando calibração automática.')
            elif snap.ui_ok.value is not True:
                self._auto_pending = True
        return snap
