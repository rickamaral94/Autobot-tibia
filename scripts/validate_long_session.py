"""Ensaio acelerado e reproduzível; dados fictícios, sem teclado/mouse reais.

Uso: python scripts/validate_long_session.py --hours 24 --seeds 1 7 42 --workload steady
O orçamento é ampliado explicitamente só nesta cópia do perfil de simulação.
Uma pausa/falha reprova o ensaio; nunca é ignorada ou retomada automaticamente.
"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autobot.core.controller import State
from autobot.sim.harness import SimHarness
from autobot.sim.scenario import steady_scenario


def validate(hours, seed, budget, workload="standard"):
    h = SimHarness(seed=seed, scenario=steady_scenario() if workload == "steady" else None)
    h.bundle.profile.session.max_duration_min = hours * 60
    h.bundle.profile.trade.budget_per_session = budget
    start = time.monotonic()
    h.start()
    h.run(hours * 3600 + 300, until=lambda x: x.ctrl.state == State.PAUSADO)
    w, ctrl = h.world, h.ctrl
    result = {
        "seed": seed, "requested_hours": hours, "budget": budget, "workload": workload,
        "simulated_seconds": round(w.t, 1), "elapsed_seconds": round(time.monotonic() - start, 2),
        "state": ctrl.state.value, "reason": ctrl.reason,
        "dead": w.dead, "pvp_incidents": w.stats.pvp_incidents,
        "logged_out": w.logged_out, "kills": w.stats.kills,
        "end_reason": ctrl.ctx.bb.end_reason,
        "spent": ctrl.ctx.bb.spent_session, "money": w.money, "bank": w.bank,
        "depot": dict(w.depot), "picked": dict(ctrl.looting.picked),
        "message_cursor": ctrl.ctx.message_cursor,
        "retained": {"messages": len(ctrl.ctx.messages), "history": len(ctrl.history),
                     "kills": len(ctrl.ctx.bb.kills), "corpse_ids": len(ctrl.looting.seen),
                     "command_keys": len(ctrl.arbiter._key_last_seen)},
        "metrics": ctrl.metrics.per_hour(),
        "protected_items_preserved": all(w.inventory.get(item, 0) == 1 for item in
                                          ("anel_missao_sim", "espada_sim")),
    }
    result["passed"] = (ctrl.state == State.ENCERRADO and w.logged_out and not w.dead
        and w.stats.pvp_incidents == 0 and w.t >= hours * 3600 and w.stats.kills > 0
        and ctrl.ctx.bb.spent_session <= budget and result["protected_items_preserved"]
        and not ctrl.progress_guard.confirmed and bool(w.depot)
        and result["retained"]["messages"] <= h.bundle.profile.autonomy.message_history_limit
        and all(result["retained"][k] <= 300 for k in ("history", "kills")))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--seeds", type=int, nargs="+", default=[1, 7, 42])
    p.add_argument("--budget", type=int, default=100000)
    p.add_argument("--output", type=Path)
    p.add_argument("--workload", choices=("standard", "steady"), default="standard",
                   help="standard mantém a carga legada; steady usa três spawns com os mesmos atributos")
    args = p.parse_args()
    if args.hours <= 0 or args.budget <= 0:
        p.error("hours e budget devem ser positivos")
    results = []
    for seed in args.seeds:
        result = validate(args.hours, seed, args.budget, args.workload)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps({"simulation_only": True, "results": results},
                ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
