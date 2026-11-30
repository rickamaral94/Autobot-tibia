"""Calibrated numeric glyphs and inventory grids. No invented quantities/prices."""
from __future__ import annotations

from collections import Counter

import numpy as np
from PIL import Image

from ..core.types import ContainerView, ItemSlot, NpcWindow, Obs, Position
from .calibration import color_mask, ncc


def trim(mask):
    ys, xs = np.where(mask)
    return mask[ys.min():ys.max()+1, xs.min():xs.max()+1] if len(xs) else None


def unique_template(matches, margin):
    """Return a single winner only when the runner-up is sufficiently different."""
    ordered = sorted(matches, key=lambda pair: pair[0], reverse=True)
    if not ordered:
        return None
    if len(ordered) > 1 and (ordered[0][0] <= ordered[1][0] or
                            ordered[0][0] - ordered[1][0] < margin):
        return None
    return ordered[0]


def container_kind(name, cfg):
    if cfg.kind is not None:
        return cfg.kind
    if name == "corpse" or name.startswith("corpse:"):
        return "corpse"
    if name == "depot" or name.startswith("depot:"):
        return "depot"
    return "backpack"


def read_number(img, cfg, loader):
    if not cfg.region.inside(img.shape):
        return None, 0.0
    mask = color_mask(cfg.region.crop(img), cfg.colors)
    active = mask.any(axis=0)
    runs, begin = [], None
    for x, on in enumerate([*active, False]):
        if on and begin is None:
            begin = x
        elif not on and begin is not None:
            runs.append(trim(mask[:, begin:x]))
            begin = None
    if not runs:
        return None, 0.0
    templates = {}
    for glyph, file in cfg.digits.items():
        if glyph not in "0123456789.," or len(glyph) != 1:
            continue
        im = loader(file)
        if im is not None:
            t = trim(color_mask(im, cfg.colors))
            if t is not None:
                templates[glyph] = t
    result, scores = [], []
    for segment in runs:
        matches = []
        for glyph, tpl in templates.items():
            # Aspect ratio matters: resizing a narrow "1" to "0" must not match.
            ratio = (segment.shape[1] / segment.shape[0]) / (tpl.shape[1] / tpl.shape[0])
            if not .75 <= ratio <= 1.33:
                continue
            scaled = np.asarray(Image.fromarray(segment.astype(np.uint8)*255).resize(
                (tpl.shape[1], tpl.shape[0]), Image.Resampling.NEAREST)) > 0
            union = (scaled | tpl).sum()
            match = float((scaled & tpl).sum() / union) if union else 0
            matches.append((match, glyph))
        winner = unique_template(matches, cfg.match_margin)
        if winner is None or winner[0] < cfg.threshold:
            return None, 0.0
        score, glyph = winner
        result.append(glyph)
        scores.append(score)
    text = "".join(result)
    if any(g in text for g in ".," if g != cfg.decimal) or text.count(cfg.decimal) > 1:
        return None, 0.0
    try:
        value = float(text.replace(cfg.decimal, "."))
    except ValueError:
        return None, 0.0
    return (value, min(scores)) if 0 <= value <= cfg.max_value else (None, 0.0)


def read_container(img, name, cfg, loader, template_score):
    if not cfg.region.inside(img.shape) or not template_score(img, cfg.anchor):
        return None
    empty = loader(cfg.empty_template)
    templates = {item: loader(file) for item, file in cfg.item_templates.items()}
    if empty is None or any(t is None for t in templates.values()):
        return None
    slots, items = [], Counter()
    cell_w, cell_h = cfg.region.w // cfg.columns, cfg.region.h // cfg.rows
    for i in range(cfg.rows * cfg.columns):
        x, y = cfg.region.x + i % cfg.columns * cell_w, cfg.region.y + i // cfg.columns * cell_h
        cell = img[y:y+cell_h, x:x+cell_w]
        if not cfg.icon.inside(cell.shape):
            return None
        icon = cfg.icon.crop(cell)
        def score(tpl):
            return ncc(icon, tpl) if icon.shape == tpl.shape else -1
        matches = [(score(empty), None), *((score(t), item) for item, t in templates.items())]
        winner = unique_template(matches, cfg.match_margin)
        if winner is None:
            return None
        confidence, item = winner
        if confidence < (.98 if item is None else .95):
            return None  # ambiguous/unknown slots never become empty or a guessed item
        if item is None:
            continue
        count = 1
        if item in cfg.stackable:
            if cfg.count is None:
                return None
            value, confidence = read_number(cell, cfg.count, loader)
            if value is None and cfg.blank_count_is_one and \
                    not color_mask(cfg.count.region.crop(cell), cfg.count.colors).any():
                value = 1
            if value is None or value < 1 or int(value) != value:
                return None
            count = int(value)
        items[item] += count
        slots.append(ItemSlot(i, item, count))
    kind = container_kind(name, cfg)
    return ContainerView(name, kind, tuple(items.items()), cfg.rows*cfg.columns, tuple(slots))


def enrich_snapshot(reader, img, snap, now):
    c, src = reader.calib, reader.source
    def matched(image, cfg):
        score = reader._template_score(image, cfg)
        return score is not None and score >= cfg.threshold
    for field, cfg in c.scalar_fields.items():
        if field not in {"hp", "hp_max", "mana", "mana_max", "capacity", "money", "bank", "level",
                         "experience", "stamina_min"}:
            continue
        number, confidence = read_number(img, cfg, reader._tpl)
        if number is not None and (field == "capacity" or number.is_integer()):
            setattr(snap, field, Obs(number if field == "capacity" else int(number), confidence, now, src))
    if c.position_fields is not None and len(c.position_fields) == 3:
        values = [read_number(img, cfg, reader._tpl) for cfg in c.position_fields]
        if all(v is not None and v.is_integer() for v, _ in values):
            snap.position = Obs(Position(*(int(v) for v, _ in values)), min(conf for _, conf in values), now, src)
    containers, visible_backpacks, all_backpacks_known = [], 0, True
    for name, cfg in c.container_grids.items():
        is_backpack = container_kind(name, cfg) == "backpack"
        if is_backpack:
            visible_backpacks += 1
        cont = read_container(img, name, cfg, reader._tpl, matched)
        if cont is not None:
            containers.append(cont)
        elif is_backpack:
            all_backpacks_known = False
    if c.container_grids:
        snap.open_containers = Obs(containers, .95, now, src)
        if c.inventory_complete and visible_backpacks and all_backpacks_known:
            totals = Counter()
            for cont in containers:
                if cont.kind == "backpack":
                    totals.update(dict(cont.items))
            snap.supplies = Obs(dict(totals), .95, now, src)
    for cfg in c.npc_reads:
        if not matched(img, cfg.anchor):
            continue
        offers = []
        for item, row in cfg.offers.items():
            if not matched(img, row.item_anchor):
                continue
            buy = read_number(img, row.buy_price, reader._tpl)[0] if row.buy_price else None
            sell = read_number(img, row.sell_price, reader._tpl)[0] if row.sell_price else None
            offers.append((item, int(buy) if buy is not None and buy.is_integer() else None,
                           int(sell) if sell is not None and sell.is_integer() else None))
        snap.npc_window = Obs(NpcWindow(cfg.kind, cfg.npc, tuple(offers)), .95, now, src)
        break
    if c.message_templates:
        active = {text for text, cfg in c.message_templates.items() if matched(img, cfg)}
        snap.messages = Obs(sorted(active - reader._active_messages), .95, now, src)
        reader._active_messages = active
    for fields, destination in ((c.skill_fields,"skills"), (c.skill_progress_fields,"skill_progress"),
                                (c.charge_fields,"item_charges")):
        if fields:
            values, confidence = {}, 1.0
            for key, cfg in fields.items():
                value, conf = read_number(img, cfg, reader._tpl)
                if value is None or (destination != "skill_progress" and not value.is_integer()) \
                        or (destination == "skill_progress" and value > 100):
                    break
                values[key] = value if destination == "skill_progress" else int(value)
                confidence = min(confidence, conf)
            else:
                setattr(snap, destination, Obs(values, confidence, now, src))
    modes = [mode for mode,cfg in c.fight_mode_reads.items() if matched(img,cfg)]
    if len(modes) == 1 and modes[0] in ("defensive","balanced","offensive"):
        snap.fight_mode = Obs(modes[0], .95, now, src)
    movement = [mode for mode,cfg in c.movement_mode_reads.items() if matched(img,cfg)]
    if len(movement)==1 and movement[0] in ("stand","chase"):
        snap.movement_mode=Obs(movement[0],.95,now,src)
    if c.equipment_complete and c.equipment_reads:
        equipped = {}
        for slot, cfg in c.equipment_reads.items():
            if not cfg.region.inside(img.shape):
                break
            crop = cfg.region.crop(img)
            empty = reader._tpl(cfg.empty_template)
            choices = [(ncc(crop,tpl),item) for item,file in cfg.item_templates.items()
                       if (tpl:=reader._tpl(file)) is not None and tpl.shape==crop.shape]
            if empty is not None and empty.shape == crop.shape:
                choices.append((ncc(crop,empty), None))
            winner = unique_template(choices, cfg.match_margin)
            if winner is None or winner[0] < (.98 if winner[1] is None else .95):
                break
            equipped[slot] = winner[1] or ""
        else:
            snap.equipment = Obs(equipped,.95,now,src)
