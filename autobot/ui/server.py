from __future__ import annotations
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from urllib.parse import urlparse,parse_qs
from ..economy import recipe_plan

class PanelServer:
    def __init__(self,app,host='127.0.0.1',port=0):
        if host not in ('127.0.0.1','localhost'):raise ValueError('painel disponível somente no computador local')
        self.app=app;self.token=secrets.token_urlsafe(32);panel=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def send(self,status,data,ctype='application/json; charset=utf-8'):
                raw=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
                self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
            def valid_host(self):
                return self.headers.get('Host') in (f'127.0.0.1:{panel.httpd.server_address[1]}',f'localhost:{panel.httpd.server_address[1]}')
            def do_GET(self):
                if not self.valid_host():self.send(403,{'error':'host inválido'});return
                try:panel.get(self)
                except (ValueError,KeyError,TypeError) as exc:self.send(400,{'error':str(exc)})
                except Exception as exc:self.send(500,{'error':str(exc)[:500]})
            def do_POST(self):
                if not self.valid_host():self.send(403,{'error':'host inválido'});return
                if self.headers.get('X-Token')!=panel.token:self.send(403,{'error':'token inválido'});return
                try:
                    origin=self.headers.get('Origin')
                    if origin and origin not in (f'http://127.0.0.1:{panel.httpd.server_address[1]}',f'http://localhost:{panel.httpd.server_address[1]}'):raise ValueError('origem inválida')
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=65536:raise ValueError('corpo inválido')
                    body=json.loads(self.rfile.read(size));panel.post(self,body)
                except (ValueError,KeyError,TypeError) as exc:self.send(400,{'error':str(exc)[:1500]})
                except Exception as exc:self.send(500,{'error':str(exc)[:500]})
        self.httpd=ThreadingHTTPServer((host,port),Handler);self.httpd.daemon_threads=True;self.httpd.block_on_close=False
    @property
    def url(self):return f'http://127.0.0.1:{self.httpd.server_address[1]}/'
    def get(self,h):
        u=urlparse(h.path);q=parse_qs(u.query)
        if u.path=='/':
            html=(Path(__file__).parent/'static/index.html').read_text(encoding='utf-8').replace('__TOKEN_JSON__',json.dumps(self.token))
            h.send(200,html.encode(),'text/html; charset=utf-8');return
        if h.headers.get('X-Token')!=self.token:h.send(403,{'error':'token inválido'});return
        a=self.app
        if u.path=='/api/status':h.send(200,a.status())
        elif u.path=='/api/settings':h.send(200,a.settings.model_dump())
        elif u.path=='/api/knowledge':h.send(200,a.knowledge.search(q.get('kind',['items'])[0],q.get('q',[''])[0],q.get('limit',[30])[0],q.get('offset',[0])[0]))
        elif u.path=='/api/manifest':h.send(200,a.knowledge.manifest)
        elif u.path=='/api/atlas':h.send(200,{'zones':a.knowledge.zones,'source_date':a.knowledge.manifest['source_date']})
        elif u.path=='/api/logs':h.send(200,{'events':a.agent.logs.search(q.get('q',[''])[0],q.get('limit',[200])[0],q.get('before',[None])[0])})
        elif u.path=='/api/frame':
            p=a.directory/'frames/latest.png'
            if not p.exists():h.send(404,{'error':'sem captura'});return
            h.send(200,p.read_bytes(),'image/png')
        elif u.path=='/api/report':
            if not a.agent.report:h.send(404,{'error':'relatório ainda não disponível'});return
            h.send(200,a.agent.report.read_bytes(),'application/zip')
        else:h.send(404,{'error':'rota não encontrada'})
    def post(self,h,body):
        if not isinstance(body,dict):raise ValueError('objeto JSON obrigatório')
        path=urlparse(h.path).path;a=self.app
        if path=='/api/settings':h.send(200,a.configure(body))
        elif path=='/api/control':
            command=body.get('action')
            if command in ('start','test','capture'):result=a.agent.start({'start':'continuous','test':'test','capture':'capture'}[command])
            elif command=='stop':result=a.agent.stop()
            elif command=='emergency':result=a.agent.stop('Parada de emergência pelo painel.',True)
            elif command=='check_model':result=a.agent.client_factory(a.settings.model).check()
            elif command=='download_model':result=a.agent.pull()
            elif command=='acknowledge_operation':
                with a.agent.lock:a.agent._idle();a.agent.journal.acknowledge()
                a.agent.event('operation_manual_review','Operação conferida manualmente no painel.');result=a.status()
            elif command=='acknowledge_sale':
                with a.agent.lock:a.agent._idle();a.agent.sale_journal.acknowledge()
                a.agent.event('sale_manual_review','Quantidade e prata conferidas manualmente no jogo; registro pendente encerrado.');result=a.status()
            else:raise ValueError('comando desconhecido')
            h.send(200,result)
        elif path=='/api/route':h.send(200,{'route':a.knowledge.route(str(body.get('start','')),str(body.get('end','')),a.settings.allowed_zones)})
        elif path=='/api/prices':h.send(200,a.market.prices(body.get('items',[]),a.settings.server))
        elif path=='/api/recipe':h.send(200,recipe_plan(a.knowledge,body.get('item_id'),body.get('quantity',1),body.get('return_rate',0),body.get('station_fee'),body.get('recipe_index',0)))
        else:h.send(404,{'error':'rota não encontrada'})
    def serve_forever(self):self.httpd.serve_forever(poll_interval=.2)
    def shutdown(self):self.app.shutdown();self.httpd.shutdown();self.httpd.server_close()
