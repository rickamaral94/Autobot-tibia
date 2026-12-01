"""Reabastecimento, venda, depósito e guarda do market.

Regras de segurança:
- compra só itens com preço configurado E conferido na janela do NPC (tolerância);
- respeita orçamento por operação, por sessão, dinheiro e capacidade;
- vende somente itens autorizados e nunca itens protegidos/equipamentos/reservas;
- confirma inventário e saldo após cada transação; divergência = transação
  incompleta -> interrompe o comércio e gera alerta crítico.
"""
from __future__ import annotations

import math
from typing import Optional

from ..core.commands import Command, Kind, Priority
from ..core.proc import Proc, ProcFail, send, wait, wait_until
from ..core.types import Position
from .navigation import follow_route, walk_to
from .inventory import move_items

SRC = "comercio"


# ---------------------------------------------------------------------------
def travel_to(ctx, pos: Position, tolerance: int = 0, source: str = SRC,
              priority: Priority = Priority.TRADE) -> Proc:
    me = ctx.pos()
    if me is None:
        raise ProcFail("posição desconhecida")
    if ctx.in_hunt_area(me) or me.z != pos.z:
        ctx.log.emit(ctx.now(), "navegacao", "Voltando à cidade pela rota conhecida")
        yield from follow_route(ctx, ctx.bundle.routes["to_town"], source, priority)
    me = ctx.pos()
    if me is None or me.z != pos.z:
        raise ProcFail(f"após a rota de retorno o personagem está em {me}, esperado andar {pos.z}")
    yield from walk_to(ctx, pos, tolerance=tolerance, source=source, priority=priority)


def _new_messages(ctx, since: int) -> list:
    try:
        return ctx.messages_since(since)
    except ValueError as exc:
        raise ProcFail(str(exc), critical=True, code="npc_history") from exc


def npc_say(ctx, line: str, npc: str = "", expect_reply: bool = True, transaction: bool = False,
            reserve: int = 0, bank: bool = False) -> Proc:
    cfg = ctx.server.npc
    mark = ctx.message_cursor
    yield from send(ctx, Command(Kind.SAY, Priority.TRADE, SRC, f"falar com NPC: {line}",
                                 payload={"text": line}, non_idempotent=transaction,
                                 on_result=(lambda c,o: ctx.track_transaction(c,o,reserve,bank)) if transaction else None))
    if not expect_reply:
        return []
    def replied():
        return any((not npc or m.startswith(npc)) for m in _new_messages(ctx, mark))
    try:
        yield from wait_until(ctx, replied, cfg.reply_timeout_s, f"NPC não respondeu a '{line}'")
    except ProcFail as failure:
        raise ProcFail(failure.reason, critical=transaction, code="npc_timeout") from failure
    msgs = _new_messages(ctx, mark)
    low = " ".join(msgs).lower()
    for bad in cfg.unexpected_reply_keywords:
        if bad.lower() in low:
            raise ProcFail(f"resposta inesperada do NPC: {msgs}", critical=transaction, code="npc_reply")
    if cfg.expected_reply_keywords and not any(k.lower() in low for k in cfg.expected_reply_keywords):
        raise ProcFail(f"resposta do NPC sem palavras esperadas: {msgs}", critical=transaction, code="npc_reply")
    return msgs


def open_trade(ctx, npc: str) -> Proc:
    s = ctx.server
    if not s.npc.greet:
        raise ProcFail("diálogo de saudação do NPC não configurado no servidor")
    for line in s.npc.greet:
        yield from npc_say(ctx, line, npc)
    if s.trade_method == "trade_window":
        for line in s.npc.open_trade:
            yield from npc_say(ctx, line, npc)
        yield from wait_until(ctx, lambda: _trade_window(ctx) is not None, 3.0,
                              "janela de comércio não abriu")


def _trade_window(ctx):
    w = ctx.snap.npc_window
    if ctx.usable(w) and w.value.kind == "trade":
        return w.value
    return None


def _offer(ctx, item: str):
    w = _trade_window(ctx)
    if w is None:
        return None
    for name, buy, sell in w.offers:
        if name == item:
            return buy, sell
    return None


def _price_ok(ctx, configured: int, seen: Optional[int]) -> bool:
    if seen is None:
        return False
    tol = ctx.profile.trade.price_tolerance_pct / 100.0
    return abs(seen - configured) <= configured * tol


# ---------------------------------------------------------------------------
def plan_purchase(ctx, projected: Optional[dict] = None) -> tuple:
    """Calcula o que comprar. Retorna (plano [(item, qtd, preço)], notas)."""
    p, s, snap = ctx.profile, ctx.server, ctx.snap
    notes = []
    plan = []
    money = snap.money.value if snap.money.known else None
    cap = snap.capacity.value if snap.capacity.known else None
    if money is None or cap is None or not all(ctx.usable(o) for o in (snap.money, snap.capacity, snap.supplies)):
        return [], ["dinheiro/capacidade/inventário desconhecidos: compra suspensa"]
    budget = min(p.trade.budget_per_operation, p.trade.budget_per_session - ctx.bb.spent_session)
    cap_left = cap - p.capacity.min_free
    for item, rule in p.supplies.items():
        if not rule.buy:
            continue
        info = s.items.get(item)
        if info is None or info.buy_price is None or info.buy_price <= 0:
            notes.append(f"{item}: preço de compra não configurado; não comprado")
            continue
        have = snap.supply(item) or 0
        target = rule.desired
        if projected and projected.get(item):
            proj = int(math.ceil(projected[item]))
            if proj > target:
                notes.append(f"{item}: consumo projetado para a próxima rota ({proj}) acima do "
                             f"desejado ({target}); usando projeção")
                target = proj
        need = target - have
        if rule.max_buy_per_trip is not None:
            need = min(need, rule.max_buy_per_trip)
        if need <= 0:
            continue
        price = info.buy_price
        qty = need
        qty = min(qty, max(0, budget) // price, max(0, money) // price)
        if info.weight:
            qty = min(qty, int(max(0.0, cap_left) // info.weight))
        elif info.weight is None:
            notes.append(f"{item}: peso desconhecido; capacidade não pôde ser verificada")
        if qty < need:
            notes.append(f"{item}: comprando {qty}/{need} (limite de orçamento, dinheiro ou capacidade)")
        if qty <= 0:
            continue
        cost = qty * price
        budget -= cost
        money -= cost
        if info.weight:
            cap_left -= qty * info.weight
        plan.append((item, qty, price))
    return plan, notes


def buy_proc(ctx, plan: list) -> Proc:
    if not plan:
        return 0
    s = ctx.server
    if s.trade_method == "none":
        raise ProcFail("método de comércio não configurado para o servidor")
    loc = ctx.profile.locations
    yield from travel_to(ctx, loc.pos("shop"))
    yield from open_trade(ctx, loc.shop_npc)
    total = 0
    for item, qty, price in plan:
        if s.trade_method == "trade_window":
            off = _offer(ctx, item)
            seen = off[0] if off else None
            if not _price_ok(ctx, price, seen):
                ctx.log.alert(ctx.now(), f"Preço de {item} no NPC ({seen}) difere do configurado "
                              f"({price}); item não comprado")
                continue
            price = seen
        remaining_budget = min(ctx.profile.trade.budget_per_operation - total,
                               ctx.profile.trade.budget_per_session - ctx.bb.spent_session)
        if not ctx.health.is_ok("inventory") or not ctx.usable(ctx.snap.money) or \
                qty * price > min(remaining_budget, ctx.snap.money.value):
            raise ProcFail("orçamento/dinheiro/inventário mudou antes da compra", critical=True)
        weight = ctx.item_weight(item)
        if weight is None or qty * weight > ctx.snap.capacity.value - ctx.profile.capacity.min_free:
            raise ProcFail("capacidade/peso não confirmado antes da compra", critical=True)
        before_n = ctx.snap.supply(item) or 0
        before_m = ctx.snap.money.value
        if s.trade_method == "trade_window":
            yield from send(ctx, Command(Kind.TRADE_BUY, Priority.TRADE, SRC, f"comprar {qty}x {item}",
                                         payload={"item": item, "count": qty, "unit_price": price,
                                                  "max_total": remaining_budget},
                                         on_result=lambda c,o, cost=qty*price: ctx.track_transaction(c,o,cost)))
        else:
            if not s.dialogue_buy_template:
                raise ProcFail("dialogue_buy_template não configurado")
            yield from npc_say(ctx, s.dialogue_buy_template.format(count=qty, item=item), loc.shop_npc,
                               transaction=True, reserve=qty*price)
            for line in s.dialogue_confirm:
                yield from npc_say(ctx, line, loc.shop_npc, transaction=True)
        yield from wait_until(ctx, lambda: (ctx.snap.supply(item) or 0) != before_n
                              or ctx.snap.money.value != before_m, 3.0,
                              f"compra de {item} sem efeito observado", critical=True)
        yield from wait(ctx, 0.6)   # estabiliza a leitura
        if not ctx.usable(ctx.snap.money) or not ctx.health.is_ok("inventory"):
            raise ProcFail("saldo/inventário sem leitura confiável após compra; custo permanece reservado", critical=True)
        got = (ctx.snap.supply(item) or 0) - before_n
        paid = before_m - ctx.snap.money.value
        ctx.bb.spent_session += max(0, paid) - (ctx.bb.transaction or {}).get("reserved_cost", 0)
        if ctx.bb.transaction:
            ctx.bb.transaction["accounted"] = True
        total += max(0, paid)
        ctx.log.emit(ctx.now(), "comercio", f"Compra {item}: recebido {got}/{qty}, pago {paid}",
                     item=item, got=got, qty=qty, paid=paid)
        if got != qty or paid != qty * price:
            raise ProcFail(f"transação incompleta em {item}: recebido {got}/{qty}, "
                           f"pago {paid} (esperado {qty * price})", critical=True)
        if ctx.bb.spent_session > ctx.profile.trade.budget_per_session:
            raise ProcFail("orçamento da sessão excedido", critical=True)
        ctx.complete_transaction()
    return total


def sellable(ctx) -> dict:
    snap = ctx.snap
    if not snap.supplies.known:
        return {}
    p = ctx.profile
    protected = p.protected_items() | set(p.supplies)
    if snap.equipment.known:
        protected.update(snap.equipment.value.values())
    manager = getattr(ctx, "equipment_manager", None)
    if manager:
        protected.update(manager.reserved_items())
    return {i: n for i, n in snap.supplies.value.items()
            if i in p.loot.sell and i not in protected and n > 0}


def sell_proc(ctx) -> Proc:
    items = sellable(ctx)
    if not items or not ctx.profile.trade.sell_enabled:
        return 0
    if ctx.server.trade_method != "trade_window":
        raise ProcFail("venda automática implementada apenas via janela de comércio")
    loc = ctx.profile.locations
    yield from travel_to(ctx, loc.pos("shop"))
    if _trade_window(ctx) is None:
        yield from open_trade(ctx, loc.shop_npc)
    earned = 0
    for item, n in items.items():
        if not ctx.health.is_ok("inventory") or not ctx.usable(ctx.snap.money):
            raise ProcFail("saldo/inventário sem leitura confiável antes da venda", critical=True)
        if item in ctx.profile.protected_items():
            continue   # defesa extra
        off = _offer(ctx, item)
        if not off or off[1] is None:
            ctx.log.emit(ctx.now(), "comercio", f"NPC não compra {item}", level="aviso")
            continue
        cfg = ctx.server.items.get(item)
        if cfg and cfg.sell_price is not None and not _price_ok(ctx, cfg.sell_price, off[1]):
            ctx.log.alert(ctx.now(), f"Preço de venda de {item} ({off[1]}) difere do configurado "
                          f"({cfg.sell_price}); não vendido")
            continue
        before_n = ctx.snap.supply(item) or 0
        before_m = ctx.snap.money.value
        yield from send(ctx, Command(Kind.TRADE_SELL, Priority.TRADE, SRC, f"vender {n}x {item}",
                                     payload={"item": item, "count": n, "unit_price": off[1]},
                                     on_result=ctx.track_transaction))
        yield from wait_until(ctx, lambda: (ctx.snap.supply(item) or 0) != before_n, 3.0,
                              f"venda de {item} sem efeito observado", critical=True)
        yield from wait(ctx, 0.6)
        if not ctx.usable(ctx.snap.money) or not ctx.health.is_ok("inventory"):
            raise ProcFail("saldo/inventário sem leitura confiável após venda", critical=True)
        sold = before_n - (ctx.snap.supply(item) or 0)
        got = ctx.snap.money.value - before_m
        earned += got
        ctx.log.emit(ctx.now(), "comercio", f"Venda {item}: {sold}/{n}, recebido {got}")
        if sold != n or got != sold * off[1]:
            raise ProcFail(f"venda incompleta de {item}: {sold}/{n}, recebido {got}", critical=True)
        ctx.complete_transaction()
    yield from send(ctx, Command(Kind.CLOSE_WINDOW, Priority.TRADE, SRC, "fechar comércio", payload={"ref": "trade"}))
    return earned


def depositable(ctx) -> dict:
    snap = ctx.snap
    if not snap.supplies.known:
        return {}
    p = ctx.profile
    protected = p.protected_items()
    if snap.equipment.known:
        protected.update(snap.equipment.value.values())
    manager = getattr(ctx, "equipment_manager", None)
    if manager:
        protected.update(manager.reserved_items())
    out = {}
    for i, n in snap.supplies.value.items():
        if i not in p.loot.deposit or i in protected:
            continue
        keep = p.supplies[i].desired if i in p.supplies else 0
        if n - keep > 0:
            out[i] = n - keep
    return out


def deposit_proc(ctx) -> Proc:
    p = ctx.profile
    items = depositable(ctx) if p.trade.deposit_items else {}
    if items:
        locker = p.locations.pos("depot")
        yield from travel_to(ctx, locker, tolerance=1)

        def depot_open(base, cur):
            return True if any(c.ref == "depot" for c in (cur.open_containers.value or [])) else None
        res = yield from send(ctx, Command(Kind.USE_AT, Priority.TRADE, SRC, "abrir depósito",
                                           payload={"pos": locker}, verify=depot_open,
                                           verify_timeout=2.5, key="deposito:abrir"), retries=1)
        if res.value != "confirmado":
            raise ProcFail("depósito não abriu")
        for item, n in items.items():
            before = ctx.snap.supply(item) or 0
            yield from move_items(ctx, item, n, "backpack", "depot")
            yield from wait(ctx, 0.4)
            after = ctx.snap.supply(item) or 0
            if before - after != n:
                raise ProcFail(f"depósito incompleto de {item}: {before - after}/{n}", critical=True)
            if ctx.metrics is not None:
                ctx.metrics.deposited_value += n * ctx.item_value(item)
            ctx.log.emit(ctx.now(), "comercio", f"Depositado {n}x {item}")
        yield from send(ctx, Command(Kind.CLOSE_WINDOW, Priority.TRADE, SRC, "fechar depósito", payload={"ref": "depot"}))
    if p.trade.deposit_gold:
        lines = ctx.server.npc.bank_deposit_all
        if not lines or not p.locations.bank:
            ctx.once("bank_cfg", "Depósito de ouro ativo, mas banco/diálogo não configurados", "aviso")
        elif p.trade.keep_gold > 0:
            ctx.once("bank_keep", "keep_gold > 0 e só há diálogo 'depositar tudo': ouro não "
                     "depositado", "aviso")
        elif (ctx.snap.money.value or 0) > 0:
            yield from travel_to(ctx, p.locations.pos("bank"), tolerance=0)
            for line in ctx.server.npc.greet:
                yield from npc_say(ctx, line, p.locations.bank_npc)
            before_m, before_b = ctx.snap.money.value, ctx.snap.bank.value
            if not ctx.usable(ctx.snap.bank) or not ctx.usable(ctx.snap.money):
                raise ProcFail("saldo bancário desconhecido antes do depósito", critical=True)
            for line in lines:
                yield from npc_say(ctx, line, p.locations.bank_npc, transaction=True, bank=True)
            yield from wait(ctx, 0.6)
            if not ctx.usable(ctx.snap.bank) or not ctx.usable(ctx.snap.money):
                raise ProcFail("saldos desconhecidos após depósito bancário", critical=True)
            moved = before_m - ctx.snap.money.value
            if moved != before_m or not ctx.usable(ctx.snap.bank) or not ctx.usable(ctx.snap.money):
                raise ProcFail("depósito bancário não confirmado", critical=True)
            if ctx.snap.bank.known and before_b is not None and ctx.snap.bank.value - before_b != moved:
                raise ProcFail("depósito bancário divergente", critical=True)
            ctx.log.emit(ctx.now(), "comercio", f"Ouro depositado no banco: {moved}")
            ctx.complete_transaction()
    return True


# ---------------------------------------------------------------------------
class MarketGuard:
    """Integração com o market: DESLIGADA por padrão. Este componente apenas
    autoriza/recusa ordens segundo limites explícitos; nenhuma ordem é executada
    automaticamente nesta versão."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.spent = 0

    def authorize(self, item: str, unit_price: int, qty: int) -> tuple:
        c = self.cfg
        if not c.enabled:
            return False, "market desligado"
        lim_p = c.max_unit_price.get(item)
        lim_q = c.max_quantity.get(item)
        if lim_p is None or lim_q is None:
            return False, f"sem limites explícitos para {item}"
        if unit_price > lim_p:
            return False, f"preço {unit_price} > limite {lim_p}"
        if qty > lim_q:
            return False, f"quantidade {qty} > limite {lim_q}"
        if self.spent + unit_price * qty > c.max_total:
            return False, "valor total excede o limite"
        return True, "ok"
