"""Painel local (HTTP somente em 127.0.0.1) com API JSON.

Escolha: servidor da biblioteca padrão + página única em JS puro, sem dependências
extras e funcionando em Windows/Linux/macOS. Toda requisição que altera estado
exige o token de sessão gerado na inicialização (proteção contra outros sites).
"""
from __future__ import annotations

import base64
import io
import json
import re
import secrets
import shutil
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

from ..config.loader import ConfigError, load_bundle, read_yaml, validate_bundle
from ..config.models import CharacterProfile, Route, ServerProfile
from ..modules.navigation import RouteRecorder
from ..runtime import RuntimeBusy
from .capture import CalibrationCapture

STATIC = Path(__file__).resolve().parent / "static"


def _json_default(o):
    if hasattr(o, "to_dict"):
        return o.to_dict()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    if hasattr(o, "value"):
        return o.value
    return str(o)


class PanelServer:
    def __init__(self, app, host: str = "127.0.0.1", port: int = 8765, capture_provider=None, visual_service=None):
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("o painel só pode escutar em 127.0.0.1")
        self.app = app
        self.token = secrets.token_urlsafe(24)
        self._capture_provider = capture_provider
        self.capture = CalibrationCapture(self._capture_frame)
        from ..visual.native_screenshots import CaptureOptions,default_folder
        self._capture_options_path=app.log_dir/'visual'/'capture-options.json'
        self.capture_options=CaptureOptions(directory=default_folder())
        if self._capture_options_path.exists():
            try:self.capture_options=CaptureOptions.model_validate_json(self._capture_options_path.read_text(encoding='utf-8'))
            except (ValueError,OSError):pass
        from ..visual.service import VisualService
        self.visual = visual_service or VisualService(self._visual_desktop, app.log_dir / 'visual', self._visual_metadata,client_factory=self._visual_client)
        app.visual_agent = self.visual
        panel = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):   # silencioso
                pass

            def _send(self, code, body, ctype="application/json; charset=utf-8"):
                data = body if isinstance(body, bytes) else json.dumps(
                    body, ensure_ascii=False, default=_json_default).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                try:
                    panel.handle_get(self)
                except RuntimeBusy as exc:
                    self._send(503, {"erro": str(exc)})
                except ValueError as exc:
                    self._send(400, {"erro": str(exc)})
                except Exception as exc:
                    self._send(500, {"erro": str(exc)})

            def do_POST(self):
                if self.headers.get("X-Token") != panel.token:
                    self._send(403, {"erro": "token inválido"})
                    return
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                    panel.handle_post(self, body)
                except RuntimeBusy as exc:
                    self._send(503, {"erro": str(exc)})
                except (ConfigError, ValueError, PermissionError) as exc:
                    self._send(400, {"erro": str(exc)})
                except Exception as exc:
                    self._send(500, {"erro": repr(exc)})

        self.httpd = ThreadingHTTPServer((host, port), Handler)

    # ------------------------------------------------------------------
    def handle_get(self, h):
        url = urlparse(h.path)
        q = parse_qs(url.query)
        app = self.app
        if url.path in ("/", "/index.html"):
            html = (STATIC / "index.html").read_text(encoding="utf-8")
            h._send(200, html.replace("__TOKEN__", self.token).encode("utf-8"), "text/html; charset=utf-8")
        elif url.path == "/api/status":
            h._send(200, app.status())
        elif url.path == "/api/log":
            n = max(1, min(1000, int(q.get("n", ["300"])[0])))
            cat = q.get("cat", [None])[0] or None
            h._send(200, app.ctrl.log.recent(n, cat))
        elif url.path in ("/api/logs", "/api/logs/export"):
            before = q.get("before", [None])[0]
            filters = dict(limit=int(q.get("limit", ["200"])[0]),
                before=int(before) if before is not None else None,
                category=q.get("cat", [None])[0], level=q.get("level", [None])[0],
                text=q.get("text", [None])[0], current_session=q.get("session", [""])[0] == "current")
            page = app.log_query(**filters)
            if url.path.endswith("/export"):
                page.update(format="autobot.logs.v1", mode=app.mode, profile=app.bundle.profile.name)
            h._send(200, page)
        elif url.path in ("/api/learning", "/api/learning/export"):
            report = app.learning_report()
            report["format"] = "autobot.feedback.v1"
            h._send(200, report)
        elif url.path == "/api/knowledge/summary":
            h._send(200, app.ctrl.ctx.knowledge.summary())
        elif url.path == "/api/knowledge":
            h._send(200, app.knowledge_query(q.get("kind",["items"])[0],q.get("text",[""])[0],
                int(q.get("limit",["30"])[0]),int(q.get("offset",["0"])[0])))
        elif url.path == "/api/knowledge/nearby":
            h._send(200, app.ctrl.ctx.knowledge.nearby(int(q.get("x",["0"])[0]),int(q.get("y",["0"])[0]),
                int(q.get("z",["7"])[0]),int(q.get("radius",["100"])[0])))
        elif url.path == "/api/knowledge/map.png":
            h._send(200, app.ctrl.ctx.knowledge.map_png(int(q.get("x",["0"])[0]),int(q.get("y",["0"])[0]),
                int(q.get("z",["7"])[0]),int(q.get("size",["256"])[0])), "image/png")
        elif url.path == "/api/economy":
            h._send(200, app.economy_query(q.get("item",[""])[0],int(q.get("max_age",["3600"])[0])))
        elif url.path == "/api/profile":
            p = app.profile_path
            data = app.bundle.profile.model_dump(mode="json")
            h._send(200, {"path": str(p), "yaml": p.read_text(encoding="utf-8"), "data": data,
                          "warnings": app.bundle.warnings,
                          "server_path": str(app.bundle.server_path),
                          "server_yaml": Path(app.bundle.server_path).read_text(encoding="utf-8")})
        elif url.path == "/api/routes":
            out = {}
            for lname, path in app.bundle.route_paths.items():
                out[lname] = {"path": str(path), "route": read_yaml(path)}
            h._send(200, out)
        elif url.path == "/api/calibration":
            from ..config.client_presets import official_calibration
            cp = app.calibration_path
            data = read_yaml(Path(cp)) if cp and Path(cp).exists() else None
            h._send(200, {"path": cp, "data": data,
                         "default_data": official_calibration().model_dump(mode="json", exclude_none=True),
                         "tem_imagem": self.screenshot is not None})
        elif url.path == '/api/visual/options':
            if h.headers.get('X-Token') != self.token:
                h._send(403,{'erro':'token inválido'});return
            h._send(200,{'data':self.capture_options.model_dump(),'native_key':'insert'})
        elif url.path == '/api/visual/status':
            h._send(200,self.visual.status())
        elif url.path == '/api/visual/report':
            if h.headers.get('X-Token') != self.token:
                h._send(403,{'erro':'token inválido'});return
            h._send(200,self.visual.read_report(q.get('id',[None])[0]),'application/zip')
        elif url.path == "/api/client-reference":
            from ..config.client_presets import official_reference
            h._send(200, official_reference())
        elif url.path == "/api/calibration/capture/status":
            h._send(200, self.capture.status(q.get("id",[None])[0]))
        elif url.path == "/api/calibration/image":
            image = self.capture.read_image(q.get("id",[None])[0])
            if image is None:
                h._send(404, {"erro": "nenhuma imagem"})
            else:
                h._send(200, image, "image/png")
        elif url.path == "/api/environment":
            from ..app import environment_report
            rep = environment_report()
            rep["cliente_configurado"] = app.bundle.server.client.model_dump()
            rep["automation_allowed_informativo"] = app.bundle.server.automation_allowed
            rep["exige_autorizacao_no_perfil"] = False
            h._send(200, rep)
        else:
            h._send(404, {"erro": "não encontrado"})

    def handle_post(self, h, body):
        app = self.app
        path = urlparse(h.path).path
        if path == "/api/control":
            if self.capture_options.game=='albion' and body.get('action') in ('start','resume'):
                raise ValueError('Albion: use o teste visual de deslocamento; o controlador de caça do Tibia não foi adaptado')
            h._send(200, {"estado": app.control(body.get("action", ""))})
        elif path == '/api/visual/options':
            from ..visual.native_screenshots import CaptureOptions
            options=CaptureOptions.model_validate(body)
            if options.source=='tibia_screenshots':options.directory=str(options.checked_folder())
            if not app.lock.acquire(timeout=.25):raise RuntimeBusy('painel ocupado')
            try:
                if self.visual.status()['active']:raise RuntimeBusy('pare a sessão visual antes de trocar a fonte de imagem')
                self._capture_options_path.parent.mkdir(parents=True,exist_ok=True)
                temp=self._capture_options_path.with_suffix('.tmp')
                temp.write_text(options.model_dump_json(indent=2),encoding='utf-8')
                temp.replace(self._capture_options_path)
                self.capture_options=options
            finally:app.lock.release()
            h._send(200,{'data':options.model_dump(),'native_key':'insert'})
        elif path == '/api/visual/check':
            h._send(200,self.visual.check(body.get('model','qwen3-vl:2b-instruct')))
        elif path == '/api/visual/pull':
            h._send(202,self.visual.pull(body.get('model','qwen3-vl:2b-instruct')))
        elif path == '/api/visual/stop':
            h._send(200,self.visual.stop())
        elif path in ('/api/visual/start','/api/visual/session','/api/visual/capture'):
            if app.mode != 'real':raise ValueError('abra Cliente real para testar a IA visual')
            if not app.lock.acquire(timeout=.25):raise RuntimeBusy('painel em reinicialização')
            try:
                if not app.ctrl.arbiter.enabled or app.ctrl.pause_kind == 'critico' or app.ctrl.progress_guard.confirmed or app.ctrl.state.value == 'ENCERRADO' or app.ctrl.arbiter.latched_reason or app.runtime.error or app.runtime.watchdog.tripped:
                    raise ValueError('falha de execução; use Reiniciar antes do teste visual')
                if app.ctrl.ctx.bb.transaction_interrupted or app.ctrl.ctx.bb.transaction or app.ctrl.arbiter.pending_mutations():
                    raise ValueError('confira a transação pendente antes de mudar para IA visual')
                app.control('pause')
                self.visual.stop()
                if path != '/api/visual/capture':app.runtime.call(app.ctrl.set_observe,False)
                if path == '/api/visual/capture':
                    result=self.visual.start_capture(app.bundle.profile.safety.startup_delay_s)
                elif path == '/api/visual/session' and self.capture_options.game=='tibia':
                    result=self.visual.start_session(app.bundle,app.ctrl.arbiter.backend,app.ctrl,
                        body.get('goal','Executar a sessão configurada do Autobot.'),body.get('model','qwen3-vl:2b-instruct'),
                        legacy_read=lambda:app.runtime.call(app.ctrl.perception.read))
                else:
                    result=self.visual.start(body.get('goal','Faça um pequeno deslocamento seguro no cenário.'),
                                             body.get('model','qwen3-vl:2b-instruct'))
            finally:app.lock.release()
            h._send(202,result)
        elif path == "/api/economy/quotes":
            h._send(200, {"recorded":app.record_quotes(body.get("quotes",[]))})
        elif path == "/api/profile/validate":
            res = self._validate_profile(body)
            res.pop("_text")
            h._send(200, res)
        elif path == "/api/profile/save":
            self._require_idle()
            res = self._validate_profile(body)
            text = res.pop("_text")
            self._backup(app.profile_path)
            app.profile_path.write_text(text, encoding="utf-8")
            app.build()
            h._send(200, {"ok": True, "warnings": app.bundle.warnings})
        elif path == "/api/server/save":
            self._require_idle()
            data = yaml.safe_load(body["yaml"])
            ServerProfile.model_validate(data)
            sp = Path(app.bundle.server_path)
            self._backup(sp)
            sp.write_text(body["yaml"], encoding="utf-8")
            app.build()
            h._send(200, {"ok": True})
        elif path == "/api/routes/save":
            self._require_idle()
            lname = body["logical"]
            route = Route.model_validate(body["route"])
            target = app.bundle.route_paths[lname]
            # valida contra zonas proibidas antes de gravar
            import copy
            b = copy.deepcopy(app.bundle)
            b.routes[lname] = route
            validate_bundle(b)
            self._backup(target)
            target.write_text(yaml.safe_dump(route.model_dump(exclude_none=True), allow_unicode=True,
                                             sort_keys=False), encoding="utf-8")
            app.build()
            h._send(200, {"ok": True})
        elif path == "/api/record":
            act = body.get("action")
            with app.runtime.lock:
                if act == "start":
                    app.recorder = RouteRecorder(body.get("name", "gravada"), int(body.get("min_step", 4)))
                    app.recorder.observe(app.ctrl.ctx.pos())
                elif act == "add" and app.recorder is not None:
                    app.recorder.add(body["waypoint"])
                elif act == "stop":
                    rec = app.recorder.to_route() if app.recorder else None
                    app.recorder = None
                    h._send(200, {"route": rec})
                    return
            h._send(200, {"route": app.recorder.to_route() if app.recorder else None})
        elif path == "/api/calibration/upload":
            raw = base64.b64decode(body["png_base64"].split(",")[-1])
            self.screenshot = self._to_png(raw)
            h._send(200, {"ok": True})
        elif path == "/api/calibration/capture":
            if app.mode == "sim" and self._capture_provider is None:
                raise ValueError("captura de tela indisponível no modo simulador; envie uma imagem")
            h._send(202, self.capture.start())
        elif path == "/api/calibration/capture/cancel":
            h._send(200, self.capture.cancel(body.get("id")))
        elif path == "/api/calibration/auto":
            h._send(200, self._calib_auto(body))
        elif path == "/api/calibration/test":
            h._send(200, self._calib_test(body["yaml"]))
        elif path == "/api/calibration/save":
            self._require_idle()
            from ..perception.calibration import Calibration
            data = yaml.safe_load(body["yaml"])
            Calibration.model_validate(data)
            cp = Path(app.calibration_path or "calibration/calibracao.yaml")
            cp.parent.mkdir(parents=True, exist_ok=True)
            if cp.exists():
                self._backup(cp)
            cp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
            app.calibration_path = str(cp)
            h._send(200, {"ok": True, "path": str(cp)})
        elif path == "/api/calibration/template":
            from PIL import Image
            if self.screenshot is None:
                raise ValueError("nenhuma imagem carregada")
            r = body["region"]
            name = Path(body["file"]).name
            if not name.endswith(".png"):
                raise ValueError("arquivo do template deve ser .png")
            cp = Path(app.calibration_path or "calibration/calibracao.yaml")
            out = cp.parent / name
            out.parent.mkdir(parents=True, exist_ok=True)
            img = Image.open(io.BytesIO(self.screenshot)).convert("RGB")
            img.crop((r["x"], r["y"], r["x"] + r["w"], r["y"] + r["h"])).save(out)
            h._send(200, {"ok": True, "file": name})
        else:
            h._send(404, {"erro": "não encontrado"})

    @property
    def screenshot(self):
        with self.capture.lock:
            return self.capture.image

    @screenshot.setter
    def screenshot(self, value):
        self.capture.set_image(value)

    def _visual_desktop(self):
        from ..visual.desktop import WindowDesktop
        app=self.app
        def parent_ok():
            return bool(app.runtime and not app.runtime.error and not app.runtime.watchdog.tripped
                        and app.ctrl.arbiter.enabled and not app.ctrl._stop_requested and not self.visual.cancel.is_set()
                        and app.ctrl.state.value == 'PAUSADO' and app.ctrl.pause_kind != 'critico'
                        and not app.ctrl.progress_guard.confirmed)
        folder=self.capture_options.checked_folder() if self.capture_options.source=='tibia_screenshots' else None
        import hashlib
        identity=hashlib.sha256(str(folder).casefold().encode()).hexdigest()[:24] if folder else 'windows'
        state_path=app.log_dir/'visual'/'native-ownership'/(identity+'.json')
        albion=self.capture_options.game=='albion'
        pattern=r'(?i)^Albion Online(?: Client)?$' if albion else app.bundle.profile.safety.client_window_title
        return WindowDesktop(pattern,parent_ok,
                             require_character_title=not albion and app.bundle.server.client.interface_preset=='tibia_official',native_folder=folder,
                             native_state_path=state_path,cleanup_previous=self.capture_options.cleanup_previous,navigation_button=self.capture_options.movement_button if albion else 'left')

    def _visual_client(self,model):
        from ..visual.ollama import OllamaClient
        o=self.capture_options
        return OllamaClient(model,game=o.game,movement_button=o.movement_button if o.game=='albion' else 'left')

    def _visual_metadata(self):
        from ..app import environment_report
        p=self.app.bundle.profile
        return {'environment':environment_report(),'capture_options':self.capture_options.model_dump(),'legacy_mode':p.session.mode,
                'healing_rules':len(p.healing),'attack_rules':len(p.attacks),
                'route_waypoints':{k:len(v.waypoints) for k,v in self.app.bundle.routes.items()},
                'game':self.capture_options.game,
                'scope':'navigation_test_only' if self.capture_options.game=='albion' else 'tibia_controller_and_navigation',
                'window_regex':r'(?i)^Albion Online(?: Client)?$' if self.capture_options.game=='albion' else p.safety.client_window_title,
                'controller_state':self.app.ctrl.state.value}

    def _capture_frame(self):
        if self._capture_provider is not None:
            return self._capture_provider()
        from ..io.desktop import active_window_title
        from ..perception.screen import mss_capture
        from PIL import Image
        before = active_window_title()
        img = mss_capture()()
        after = active_window_title()
        buf = io.BytesIO()
        Image.fromarray(img).save(buf, "PNG")
        title = before if before == after else None
        pattern = self.app.bundle.profile.safety.client_window_title
        return {"png":buf.getvalue(), "window_title":title, "title_changed":before != after,
                "configured_title_regex":pattern,
                "focus_matches":bool(re.search(pattern,title)) if pattern and title else None,
                "exact_title_regex":"^"+re.escape(title)+"$" if title else None}

    # ------------------------------------------------------------------
    def _require_idle(self):
        st = self.app.ctrl.state.value
        if st not in ("PAUSADO", "ENCERRADO"):
            raise ValueError(f"pause ou pare o robô antes de alterar a configuração (estado: {st})")

    @staticmethod
    def _backup(path: Path):
        path = Path(path)
        if path.exists():
            shutil.copy2(path, path.with_suffix(path.suffix + f".bak{int(time.time())}"))

    def _validate_profile(self, body) -> dict:
        app = self.app
        if "data" in body:
            text = yaml.safe_dump(body["data"], allow_unicode=True, sort_keys=False)
        else:
            text = body["yaml"]
        data = yaml.safe_load(text)
        CharacterProfile.model_validate(data)
        tmp = app.profile_path.with_name(app.profile_path.stem + ".validando.yaml")
        tmp.write_text(text, encoding="utf-8")
        try:
            b = load_bundle(tmp)
        finally:
            tmp.unlink(missing_ok=True)
        return {"ok": True, "warnings": b.warnings, "_text": text}

    @staticmethod
    def _to_png(raw: bytes) -> bytes:
        from PIL import Image
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    def _calib_auto(self, body):
        import hashlib
        import numpy as np
        from PIL import Image
        from ..perception.autocalibration import detect
        from ..perception.calibration import Calibration
        with self.capture.lock:
            raw = self.capture.image
            metadata = self.capture.status()
        if raw is None:
            raise ValueError("carregue ou capture uma imagem primeiro")
        if metadata.get('source') == 'live' and (metadata.get('focus_matches') is not True or metadata.get('title_changed')):
            raise ValueError("Captura sem foco confirmado no cliente configurado. Confira o título da janela no perfil.")
        previous = Calibration.model_validate(yaml.safe_load(body['yaml'])) if body.get('yaml') else None
        img = np.asarray(Image.open(io.BytesIO(raw)).convert('RGB'))
        result = detect(img, previous)
        c = result.calibration
        cp = Path(self.app.calibration_path or "calibration/calibracao.yaml")
        name = 'auto-anchor-' + hashlib.sha256(result.anchor.tobytes()).hexdigest()[:16] + '.png'
        c.ui_anchor.file = name
        cp.parent.mkdir(parents=True,exist_ok=True)
        Image.fromarray(result.anchor).save(cp.parent/name)
        return {'data':c.model_dump(mode='json',exclude_none=True),
                'percentages':result.percentages, 'maxima':result.maxima,
                'source':metadata.get('source','imported'),
                'reference_only':metadata.get('source') != 'live',
                'note':'Regiões, cores e moldura reconhecidas. Máximos são sugestões até confirmação na leitura ao vivo.'}

    def _calib_test(self, text: str) -> dict:
        import numpy as np
        from PIL import Image
        from ..core.types import ManualClock
        from ..perception.calibration import Calibration
        from ..perception.screen import ScreenPerception
        if self.screenshot is None:
            raise ValueError("carregue ou capture uma imagem primeiro")
        c = Calibration.model_validate(yaml.safe_load(text))
        cp = Path(self.app.calibration_path or "calibration/calibracao.yaml")
        c._base = cp.parent.resolve()
        img = np.asarray(Image.open(io.BytesIO(self.screenshot)).convert("RGB"))
        v = self.app.bundle.profile.vitals
        sp = ScreenPerception(c, lambda: img, ManualClock(0), v.hp_max, v.mana_max)
        t0 = time.perf_counter()
        s = sp.read()
        ms = (time.perf_counter() - t0) * 1000
        out = {f: s.get(f).to_dict() for f in ("hp", "mana", "ui_ok", "connection", "dead", "creatures",
                                               "conditions", "in_protection_zone", "combat_lock", "hp_percent", "mana_percent")}
        out["extra"] = s.extra
        pct = lambda k: None if s.extra.get(k) is None else round(s.extra[k], 1)  # noqa: E731
        out = {"resumo": {"vida_pct": pct("hp_pct"), "mana_pct": pct("mana_pct"),
                          "interface_ok": s.ui_ok.value, "conexao": s.connection.value,
                          "linhas_battle_list": len(s.creatures.value or []),
                          "barras_na_tela_de_jogo": len(s.extra.get("creature_tiles", []))},
               **out}
        from ..perception.validator import PerceptionValidator
        health = PerceptionValidator(self.app.bundle.profile.safety.min_confidence,
                                     self.app.bundle.profile.safety.max_observation_age_s).check(s,0)
        out["diagnostico"] = health.to_dict()
        pending = []
        if c.ui_anchor is None or not (c._base / c.ui_anchor.file).is_file():
            pending.append("Defina ui_anchor e recorte um template de um elemento fixo da interface.")
        for name,label in (("hp_bar","vida"),("mana_bar","mana")):
            cfg = getattr(c,name)
            if cfg is None or not cfg.fill:
                pending.append(f"Defina a região e amostre a cor da barra de {label}.")
        if not v.hp_max or not v.mana_max:
            pending.append("Máximos absolutos desconhecidos: regras puramente percentuais podem usar as barras; ações com custo absoluto aguardam OCR ou valores do perfil.")
        if not self.app.bundle.profile.healing:
            pending.append("Nenhuma regra de cura/mana configurada. O perfil inicial não executa ações só por abrir o jogo.")
        out["pendencias"] = pending
        out["image_source"] = self.capture.status().get("source", "imported")
        out["reference_only"] = out["image_source"] != "live"
        if out["reference_only"]:
            pending.insert(0,"Teste de imagem importada: não comprova captura nem conexão ao vivo.")
        out["tempo_ms"] = round(ms, 1)
        return out

    def serve_forever(self):
        self.httpd.serve_forever()

    def shutdown(self):
        self.visual.close()
        self.capture.close()
        self.httpd.shutdown()
