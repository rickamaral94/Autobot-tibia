"""Cotações observadas por modo, servidor e mundo; nenhuma ordem é executada."""
from __future__ import annotations

from datetime import datetime, timezone
import math
from pathlib import Path
import sqlite3
import threading
import time

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .catalogue import normalized


class Quote(BaseModel):
    model_config = ConfigDict(extra='forbid')
    item: str = Field(min_length=1,max_length=120)
    venue: str = Field(pattern='^(npc|market)$')
    side: str = Field(pattern='^(buy|sell)$')  # perspectiva do personagem
    price: int = Field(strict=True,ge=0,le=10**15)
    place: str = Field(min_length=1,max_length=120)
    observed_at: float = Field(default_factory=time.time)
    source: str = Field(default='manual',pattern='^(manual|observed_ui)$')

    @field_validator('observed_at')
    @classmethod
    def valid_time(cls, value):
        if not math.isfinite(value) or value<0 or value>time.time()+60:
            raise ValueError('data da cotação inválida ou no futuro')
        return value

    @field_validator('item','place')
    @classmethod
    def not_blank(cls,value):
        if not value.strip():raise ValueError('valor vazio')
        return value.strip()


class QuoteBook:
    def __init__(self,path=None,scope=('sim','simulador','simulador')):
        if path is not None:Path(path).parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(str(path) if path else ':memory:',check_same_thread=False,timeout=.1)
        self.db.row_factory=sqlite3.Row
        self.lock=threading.RLock()
        self.scope=tuple(scope)
        self._signature=None;self._last_observed=-1e9
        with self.db:
            self.db.execute('''CREATE TABLE IF NOT EXISTS quotes(
                mode TEXT, server TEXT, world TEXT, item TEXT, name TEXT, venue TEXT, side TEXT,
                price INTEGER, place TEXT, observed REAL, source TEXT,
                PRIMARY KEY(mode,server,world,item,venue,side,place))''')
            self.db.execute('CREATE INDEX IF NOT EXISTS quote_time ON quotes(observed)')

    def record_many(self,quotes):
        if self.scope[0]=="real" and self.scope[2]=="(não informado)":
            raise ValueError("configure client.server_name com o mundo antes de registrar preços reais")
        if not 1<=len(quotes)<=500:raise ValueError('envie de 1 a 500 cotações')
        rows=[q if isinstance(q,Quote) else Quote.model_validate(q) for q in quotes]
        with self.lock,self.db:
            for q in rows:
                self.db.execute('''INSERT INTO quotes VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(mode,server,world,item,venue,side,place) DO UPDATE SET
                    price=excluded.price, observed=excluded.observed, source=excluded.source, name=excluded.name
                    WHERE excluded.observed>=quotes.observed''',
                    (*self.scope,normalized(q.item),q.item,q.venue,q.side,q.price,q.place,q.observed_at,q.source))
            self.db.execute('DELETE FROM quotes WHERE rowid IN (SELECT rowid FROM quotes ORDER BY observed DESC LIMIT -1 OFFSET 10000)')
        return len(rows)

    def query(self,item,now=None,max_age=3600):
        if len(item)>120 or not 1<=max_age<=604800:raise ValueError('filtro de cotação inválido')
        now=time.time() if now is None else now
        with self.lock:
            rows=self.db.execute('SELECT * FROM quotes WHERE mode=? AND server=? AND world=? AND item=? ORDER BY venue,side,price',(*self.scope,normalized(item))).fetchall()
        result=[]
        for row in rows:
            q=dict(row);q['age_s']=round(max(0,now-q['observed']),1)
            q['stale']=now-q['observed']>max_age
            q['observed_at']=datetime.fromtimestamp(q.pop('observed'),timezone.utc).isoformat()
            result.append(q)
        return {'scope':dict(zip(('mode','server','world'),self.scope)),'quotes':result,
                'advisory_only':True,'max_age_s':max_age,
                'warning':'Cotações podem envelhecer; confirme oferta, quantidade e preço antes de negociar.'}

    def observe(self,ctx):
        if self.scope[0]=="real" and self.scope[2]=="(não informado)":return
        if ctx.now()-self._last_observed<1:return
        snap=ctx.snap
        if snap is None or ctx.health is None or not ctx.health.is_ok('ui') or not ctx.usable(snap.npc_window):return
        window=snap.npc_window.value
        if window.kind!='trade' or not window.npc or not window.offers:return
        signature=(window.npc,window.offers)
        if signature==self._signature and ctx.now()-self._last_observed<60:return
        rows=[]
        for item,buy,sell in window.offers[:250]:
            for side,price in [('buy',buy),('sell',sell)]:
                if price is not None:
                    try:
                        rows.append(Quote(item=item,venue='npc',side=side,price=price,place=window.npc,source='observed_ui'))
                    except ValueError:
                        ctx.once('economy_invalid_offer','Cotação inválida ignorada; confira a leitura da oferta','aviso',60)
        if rows:
            try:
                self.record_many(rows)
            except sqlite3.Error:
                ctx.once('economy_storage','Não foi possível guardar a cotação; confira o armazenamento','aviso',60)
        self._signature,self._last_observed=signature,ctx.now()

    def close(self):
        with self.lock:self.db.close()
