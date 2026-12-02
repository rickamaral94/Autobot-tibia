from __future__ import annotations
import json
from pathlib import Path
import sqlite3
import threading
import time

class EventStore:
    def __init__(self,path,retention=100000):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.path,check_same_thread=False);self.lock=threading.RLock();self.retention=retention
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,created REAL,session TEXT,kind TEXT,note TEXT,data TEXT)');self.db.commit()
    def emit(self,session,kind,note='',**data):
        with self.lock:
            self.db.execute('INSERT INTO events(created,session,kind,note,data) VALUES(?,?,?,?,?)',(time.time(),session,kind,str(note)[:1500],json.dumps(data,ensure_ascii=False)))
            self.db.execute('DELETE FROM events WHERE id<=(SELECT COALESCE(MAX(id),0)-? FROM events)',(self.retention,));self.db.commit()
    def search(self,q='',limit=200,before=None,session=None):
        clauses=['(note LIKE ? OR kind LIKE ?)'];params=['%'+q[:200]+'%']*2
        if before is not None:clauses.append('id<?');params.append(int(before))
        if session is not None:clauses.append('session=?');params.append(session)
        with self.lock:rows=self.db.execute('SELECT id,created,session,kind,note,data FROM events WHERE '+' AND '.join(clauses)+' ORDER BY id DESC LIMIT ?',params+[min(500,max(1,int(limit)))]).fetchall()
        return [{'id':r[0],'created':r[1],'session':r[2],'kind':r[3],'note':r[4],'data':json.loads(r[5])} for r in rows]
    def close(self):
        with self.lock:self.db.close()
