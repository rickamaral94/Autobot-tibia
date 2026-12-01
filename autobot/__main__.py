"""Linha de comando: python -m autobot <comando> ..."""
from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = ROOT / "profiles" / "characters" / "sim_cavaleiro.yaml"
OFFICIAL_PROFILE = ROOT / "profiles" / "characters" / "tibia_oficial.yaml"


def cmd_painel(a):
    from .app import BotApp
    from .ui.server import PanelServer
    profile = a.perfil or (OFFICIAL_PROFILE if a.modo == "real" else DEFAULT_PROFILE)
    app = BotApp(profile, mode=a.modo, calibration_path=a.calibracao, state_file=a.estado,
                 sim_speed=a.velocidade, seed=a.seed)
    srv = PanelServer(app, port=a.porta)
    url = f"http://127.0.0.1:{a.porta}/"
    print(f"Painel em {url}  (Ctrl+C para sair)")
    if a.modo == "real":
        print("Modo real: inicia em MODO OBSERVAÇÃO. Desative-o no painel somente após validar "
              "as leituras no seu cliente/servidor de teste.")
    if not a.sem_navegador:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.shutdown()


def cmd_simular(a):
    from .sim.harness import SimHarness
    h = SimHarness(a.perfil, seed=a.seed, observe=a.observacao, log_path=a.log)
    h.start()
    h.run(a.minutos * 60)
    st = h.ctrl.status()
    w = h.world
    print("Estados visitados:", " -> ".join(h.states_seen))
    print("Estado final:", st["estado"], "—", st["motivo"])
    print("Métricas:", json.dumps(st["metricas"], ensure_ascii=False, indent=1))
    print("Sugestões:", *st["sugestoes"], sep="\n - ")
    print(f"Mundo simulado: vivo={not w.dead} abates={w.stats.kills} incidentes_pvp={w.stats.pvp_incidents} "
          f"exaustões={w.stats.exhausted} dinheiro={w.money} depósito={w.depot}")
    alerts = h.log.alerts(20)
    if alerts:
        print("Alertas:")
        for r in alerts:
            print(f"  t={r['t']} [{r['level']}] {r['msg']}")
    return 0 if not w.dead else 2


def cmd_validar(a):
    from .config.loader import ConfigError, load_bundle
    try:
        b = load_bundle(a.perfil)
    except ConfigError as exc:
        print("ERRO:", exc)
        return 1
    print(f"Perfil '{b.profile.name}' ({b.profile.vocation}, nível {b.profile.level}) válido.")
    print(f"Servidor: {b.server.name} · automation_allowed (informativo): {b.server.automation_allowed} · "
          f"cliente: {b.server.client.model_dump()}")
    for w in b.warnings:
        print("AVISO:", w)
    return 0


def cmd_ambiente(a):
    from .app import environment_report
    print(json.dumps(environment_report(), ensure_ascii=False, indent=1))
    return 0


def cmd_calibrar(a):
    import numpy as np
    from PIL import Image
    from .core.types import ManualClock
    from .perception.calibration import Calibration
    from .perception.screen import ScreenPerception
    c = Calibration.load(a.calibracao)
    img = np.asarray(Image.open(a.imagem).convert("RGB"))
    s = ScreenPerception(c, lambda: img, ManualClock(0), a.hp_max, a.mana_max).read()
    out = {f: s.get(f).to_dict() for f in ("ui_ok", "connection", "dead", "hp", "mana", "creatures",
                                           "conditions")}
    out["extra"] = s.extra
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


def cmd_capturar(a):
    from PIL import Image
    from .perception.screen import mss_capture
    img = mss_capture()()
    Image.fromarray(img).save(a.saida)
    print("Captura salva em", a.saida, f"({img.shape[1]}x{img.shape[0]})")
    return 0


def cmd_replay(a):
    from .config.loader import load_bundle
    from .core.recording import replay
    result = replay(a.arquivo, load_bundle(a.perfil))
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


def cmd_conhecimento(a):
    from .knowledge import catalogue
    c=catalogue()
    result=c.summary() if a.resumo else c.search(a.categoria,a.busca,a.limite,a.offset)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="autobot", description="Robô modular (simulador + cliente real)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("painel", help="abre o painel de controle local")
    s.add_argument("--perfil", help="perfil do personagem; padrão: Tibia oficial no modo real, simulador no modo sim")
    s.add_argument("--modo", choices=["sim", "real"], default="sim")
    s.add_argument("--calibracao")
    s.add_argument("--estado", help="arquivo JSON de estado (fonte externa opcional)")
    s.add_argument("--porta", type=int, default=8765)
    s.add_argument("--velocidade", type=float, default=1.0, help="multiplicador de tempo do simulador")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--sem-navegador", action="store_true")
    s.set_defaults(fn=cmd_painel)
    s = sub.add_parser("simular", help="roda o simulador sem interface e imprime o resumo")
    s.add_argument("--perfil", default=str(DEFAULT_PROFILE))
    s.add_argument("--minutos", type=float, default=30)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--observacao", action="store_true")
    s.add_argument("--log", help="arquivo JSONL de registro")
    s.set_defaults(fn=cmd_simular)
    s = sub.add_parser("validar", help="valida perfil, servidor e rotas")
    s.add_argument("--perfil", default=str(DEFAULT_PROFILE))
    s.set_defaults(fn=cmd_validar)
    s = sub.add_parser("ambiente", help="mostra SO, Python e dependências opcionais")
    s.set_defaults(fn=cmd_ambiente)
    s = sub.add_parser("calibrar", help="testa uma calibração contra uma captura de tela")
    s.add_argument("--calibracao", required=True)
    s.add_argument("--imagem", required=True)
    s.add_argument("--hp-max", type=int)
    s.add_argument("--mana-max", type=int)
    s.set_defaults(fn=cmd_calibrar)
    s = sub.add_parser("capturar", help="salva uma captura de tela (PNG) para calibração")
    s.add_argument("--saida", default="captura.png")
    s.set_defaults(fn=cmd_capturar)
    s = sub.add_parser("replay", help="reproduz observações gravadas sem enviar entrada ao sistema")
    s.add_argument("--arquivo", required=True)
    s.add_argument("--perfil", default=str(DEFAULT_PROFILE))
    s.set_defaults(fn=cmd_replay)
    s = sub.add_parser("conhecimento", help="consulta a base offline do Tibia")
    s.add_argument("--resumo",action="store_true")
    s.add_argument("--categoria",choices=["items","equipment","potions","creatures","hunts","imbuements","proficiency","markers"],default="items")
    s.add_argument("--busca",default="")
    s.add_argument("--limite",type=int,default=20)
    s.add_argument("--offset",type=int,default=0)
    s.set_defaults(fn=cmd_conhecimento)
    a = p.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
