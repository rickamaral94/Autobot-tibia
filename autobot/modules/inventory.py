"""Confirmed, chunked moves; unknown results are never retried automatically."""
from ..core.commands import Command, Kind, Priority
from ..core.proc import ProcFail, send


def container_count(snapshot, ref, item):
    if not snapshot.open_containers.known:
        return None
    for view in snapshot.open_containers.value:
        if view.ref == ref:
            return dict(view.items).get(item, 0)
    return None


def movement_confirmed(ctx, base, cur, src, dst, item, quantity):
    b, c = container_count(base, src, item), container_count(cur, src, item)
    bd, cd = container_count(base, dst, item), container_count(cur, dst, item)
    if b is None or c is None or b-c != quantity:
        return None
    if bd is not None and cd is not None and cd-bd == quantity:
        return True
    info = ctx.server.items.get(item)
    if dst == "backpack" and info and info.category == "moeda" and info.value \
            and base.money.known and cur.money.known and cur.money.value-base.money.value == quantity*info.value:
        return True
    return None


def move_items(ctx, item, quantity, src, dst, source="comercio", priority=Priority.TRADE):
    remaining = quantity
    while remaining > 0:
        snap = ctx.snap
        if not snap.open_containers.known:
            raise ProcFail("recipientes desconhecidos antes do movimento", critical=True)
        view = next((c for c in snap.open_containers.value if c.ref == src), None)
        available = container_count(snap, src, item)
        destination = container_count(snap, dst, item)
        if view is None or available is None or available < remaining or destination is None:
            raise ProcFail("origem/destino ou quantidade não confirmados", critical=True)
        chunk = remaining
        if view.slots:
            chunk = min(chunk, max((sl.count for sl in view.slots if sl.item == item), default=0))
        if chunk <= 0:
            raise ProcFail("nenhum slot de origem confirmado", critical=True)

        def confirmed(base, cur, chunk=chunk):
            return movement_confirmed(ctx, base, cur, src, dst, item, chunk)

        yield from send(ctx, Command(Kind.MOVE_ITEM, priority, source, f"mover {chunk}x {item}",
            payload={"item": item, "count": chunk, "src": src, "dst": dst},
            verify=confirmed, verify_timeout=2, key=f"move:{src}:{dst}:{item}"))
        remaining -= chunk
    return quantity
