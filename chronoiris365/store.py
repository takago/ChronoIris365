from __future__ import annotations
import contextlib, json, sqlite3, time, logging
from pathlib import Path
import math
from array import array

SCHEMA='''
CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY, source TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL, created REAL NOT NULL, scene TEXT NOT NULL, changes TEXT NOT NULL, detail TEXT NOT NULL, model TEXT NOT NULL, profile TEXT NOT NULL, latency REAL NOT NULL, kind TEXT NOT NULL DEFAULT 'live');
CREATE INDEX IF NOT EXISTS obs_time ON observations(source,end,start);
CREATE TABLE IF NOT EXISTS media(id INTEGER PRIMARY KEY, source TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL UNIQUE, bytes INTEGER NOT NULL, protected INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS media_time ON media(source,start,end);
CREATE TABLE IF NOT EXISTS gaps(id INTEGER PRIMARY KEY, source TEXT NOT NULL,start REAL NOT NULL,end REAL NOT NULL,kind TEXT NOT NULL,reason TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS gaps_time ON gaps(source,start,end);
CREATE TABLE IF NOT EXISTS checks(source TEXT PRIMARY KEY, checked REAL, observation_id INTEGER, state TEXT);
CREATE TABLE IF NOT EXISTS estimates(id INTEGER PRIMARY KEY,source TEXT NOT NULL,start REAL NOT NULL,end REAL NOT NULL,observation_id INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS estimate_time ON estimates(source,start,end);
CREATE TABLE IF NOT EXISTS embeddings(obs_id INTEGER NOT NULL, model TEXT NOT NULL, vec BLOB NOT NULL, PRIMARY KEY(obs_id,model));
'''
class Store:
    def __init__(self,root):
        self.root=Path(root); self.root.mkdir(parents=True,exist_ok=True); self.path=self.root/'memory.sqlite3'; self.media_root=self.root/'media'; self.media_root.mkdir(exist_ok=True)
        with self.db() as c:
            c.execute('PRAGMA journal_mode=WAL'); c.executescript(SCHEMA)
            c.execute('CREATE TABLE IF NOT EXISTS id_sequence (name TEXT PRIMARY KEY, value INTEGER NOT NULL)')
            for name in ('observations','media'):
                c.execute(f'INSERT INTO id_sequence SELECT ?,COALESCE(MAX(id),0) FROM {name} WHERE 1 ON CONFLICT(name) DO UPDATE SET value=MAX(value,excluded.value)',(name,))
            try: c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS obs_fts USING fts5(text, tokenize='trigram')"); self.fts=True
            except sqlite3.OperationalError: self.fts=False
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=15); c.row_factory=sqlite3.Row; c.execute('PRAGMA busy_timeout=15000')
        try:
            yield c; c.commit()
        except: c.rollback(); raise
        finally: c.close()
    def next_id(self,c,name):
        return c.execute("UPDATE id_sequence SET value=value+1 WHERE name=? RETURNING value",(name,)).fetchone()[0]
    def observation(self,source,start,end,detail,model,profile,latency,kind='live'):
        scene=str(detail.get('current_scene','')); changes=str(detail.get('changes','')); raw=json.dumps(detail,ensure_ascii=False)
        with self.db() as c:
            oid=self.next_id(c,'observations'); c.execute('INSERT INTO observations(id,source,start,end,created,scene,changes,detail,model,profile,latency,kind) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(oid,source,start,end,time.time(),scene,changes,raw,model,json.dumps(profile,ensure_ascii=False),latency,kind))
            if self.fts: c.execute('INSERT INTO obs_fts(rowid,text) VALUES(?,?)',(oid,scene+' '+changes+' '+raw))
            if kind=='live': c.execute('INSERT INTO checks VALUES(?,?,?,?) ON CONFLICT(source) DO UPDATE SET checked=MAX(checks.checked,excluded.checked),observation_id=excluded.observation_id,state=CASE WHEN excluded.checked>=checks.checked THEN excluded.state ELSE checks.state END',(source,end,oid,'recognized'))
        return oid
    def check(self,source,ts,state,max_gap=0):
        with self.db() as c:
            prev=c.execute('SELECT * FROM checks WHERE source=?',(source,)).fetchone()
            if state=='unchanged_estimate' and prev and prev['observation_id'] and prev['state'] in ('recognized','unchanged_estimate') and 0<ts-prev['checked']<=max_gap:
                last=c.execute('SELECT * FROM estimates WHERE source=? ORDER BY end DESC LIMIT 1',(source,)).fetchone()
                if last and last['observation_id']==prev['observation_id'] and abs(last['end']-prev['checked'])<.001:c.execute('UPDATE estimates SET end=? WHERE id=?',(ts,last['id']))
                else:c.execute('INSERT INTO estimates(source,start,end,observation_id) VALUES(?,?,?,?)',(source,prev['checked'],ts,prev['observation_id']))
            c.execute('INSERT INTO checks VALUES(?,?,NULL,?) ON CONFLICT(source) DO UPDATE SET checked=MAX(checks.checked,excluded.checked),state=CASE WHEN excluded.checked>=checks.checked THEN excluded.state ELSE checks.state END',(source,ts,state))
    def estimates(self,source,start,end):
        with self.db() as c:
            return [dict(r) for r in c.execute('SELECT e.*,o.scene,o.end AS observed_end FROM estimates e JOIN observations o ON e.observation_id=o.id WHERE e.source=? AND e.end>? AND e.start<? ORDER BY e.start LIMIT 1000',(source,start,end))]
    def current(self,source):
        with self.db() as c:
            r=c.execute('SELECT * FROM checks WHERE source=?',(source,)).fetchone()
            if not r:return None
            result=dict(r); o=c.execute('SELECT * FROM observations WHERE id=?',(r['observation_id'],)).fetchone(); result['observation']=self.obs(o) if o else None; return result
    @staticmethod
    def obs(r):
        d=dict(r); d['detail']=json.loads(d['detail']); d['profile']=json.loads(d['profile']); return d
    @staticmethod
    def scope(allowed, column='source'):
        if allowed is None:return '',()
        ids=sorted(allowed)
        if not ids:return ' AND 0',()
        # JSON1 is available in the supported SQLite builds; avoids parameter limits.
        return f' AND {column} IN (SELECT value FROM json_each(?))',(json.dumps(ids),)
    def observations(self,source=None,start=0,end=1e15,limit=100,allowed=None):
        extra,params=self.scope(allowed)
        with self.db() as c:
            rows=c.execute('SELECT * FROM observations WHERE end>? AND start<? AND (? IS NULL OR source=?)'+extra+' ORDER BY end DESC LIMIT ?',(start,end,source,source,*params,limit)).fetchall()
        return [self.obs(r) for r in rows]
    def at(self,source,ts):
        with self.db() as c:
            rows=c.execute('SELECT * FROM observations WHERE source=? AND start<=? AND end>=? ORDER BY CASE kind WHEN \'live\' THEN 0 ELSE 1 END, ABS(end-?) LIMIT 10',(source,ts,ts,ts)).fetchall()
        return [self.obs(r) for r in rows]
    def gap(self,source,start,end,kind,reason):
        if end<=start:return
        with self.db() as c: c.execute('INSERT INTO gaps(source,start,end,kind,reason) VALUES(?,?,?,?,?)',(source,start,end,kind,reason[:500]))
    def gaps(self,source,start,end,limit=1000):
        with self.db() as c: return [dict(r) for r in c.execute('SELECT * FROM gaps WHERE source=? AND end>? AND start<? ORDER BY start LIMIT ?',(source,start,end,limit))]
    def add_media(self,source,start,end,kind,path):
        p=Path(path); rel=p.relative_to(self.root).as_posix()
        with self.db() as c:
            i=self.next_id(c,'media'); c.execute('INSERT INTO media(id,source,start,end,kind,path,bytes) VALUES(?,?,?,?,?,?,?)',(i,source,start,end,kind,rel,p.stat().st_size)); return i
    def media(self,source,start,end,limit=1000):
        with self.db() as c: return [dict(r) for r in c.execute('SELECT * FROM media WHERE source=? AND end>? AND start<? ORDER BY start LIMIT ?',(source,start,end,limit))]
    def media_id(self,i):
        with self.db() as c:
            r=c.execute('SELECT * FROM media WHERE id=?',(i,)).fetchone(); return dict(r) if r else None
    def protect(self,source,start,end,protect):
        with self.db() as c: return c.execute('UPDATE media SET protected=? WHERE source=? AND end>? AND start<?',(int(protect),source,start,end)).rowcount
    def known_sources(self):
        with self.db() as c:return [r[0] for r in c.execute('SELECT source FROM media UNION SELECT source FROM observations UNION SELECT source FROM gaps UNION SELECT source FROM checks UNION SELECT source FROM estimates')]
    def size(self):
        with self.db() as c: return c.execute('SELECT COALESCE(SUM(bytes),0) FROM media').fetchone()[0]
    def prune(self,days,cap,free):
        import shutil
        total=self.size(); now=time.time(); removed=0
        while True:
            with self.db() as c:
                c.execute('BEGIN IMMEDIATE')
                total=c.execute('SELECT COALESCE(SUM(bytes),0) FROM media').fetchone()[0]
                r=c.execute('SELECT * FROM media WHERE protected=0 ORDER BY end LIMIT 1').fetchone()
                if not r:break
                if not ((days and r['end']<now-days*86400) or (cap and total>cap*1e9) or (free and shutil.disk_usage(self.root).free<free*1e9)):break
                try: (self.root/r['path']).unlink(missing_ok=True)
                except OSError:break
                c.execute('DELETE FROM media WHERE id=?',(r['id'],)); c.execute('INSERT INTO gaps(source,start,end,kind,reason) VALUES(?,?,?,?,?)',(r['source'],r['start'],r['end'],'archive','retention')); total-=r['bytes']; removed+=1
            if removed>=500:break
        return removed
    def storage_summary(self):
        import shutil
        with self.db() as c:
            media=[dict(r) for r in c.execute('SELECT source,kind,COUNT(*) AS count,SUM(bytes) AS bytes,SUM(protected!=0) AS protected FROM media GROUP BY source,kind')]
            observations=[dict(r) for r in c.execute('SELECT source,COUNT(*) AS count FROM observations GROUP BY source')]
        db_bytes=0
        for p in self.root.glob('memory.sqlite3*'):
            try:db_bytes+=p.stat().st_size
            except FileNotFoundError:pass
        return {'media':media,'observations':observations,'database_bytes':db_bytes,'disk_free_bytes':shutil.disk_usage(self.root).free}
    def delete_records(self,sources,start,end,include_memory=False,include_protected=False,media_id=None,execute=False,complete=False):
        # Whole records overlapping a range are selected; clips are never split.
        where='source IN (SELECT value FROM json_each(?)) AND end>? AND start<?'
        args=(json.dumps(sources),start,end)
        mw=where+(' AND id=?' if media_id is not None else '')
        ma=(*args,media_id) if media_id is not None else args
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            protected=c.execute('SELECT COUNT(*) FROM media WHERE '+mw+' AND protected!=0',ma).fetchone()[0]
            if not include_protected:mw+=' AND protected=0'
            rows=c.execute('SELECT * FROM media WHERE '+mw,ma).fetchall()
            n=c.execute('SELECT COUNT(*) FROM observations WHERE '+where,args).fetchone()[0] if include_memory else 0
            result={'media_count':len(rows),'bytes':sum(r['bytes'] for r in rows),'observation_count':n,'protected_count':protected,'failed':[]}
            if not execute:return result
            if complete and protected and not include_protected:raise ValueError('Protected media must be explicitly included for complete deletion')
            for r in rows:
                try:
                    path=self.root/r['path']
                    if not path.resolve().is_relative_to(self.media_root.resolve()):raise OSError('Media path outside archive')
                    path.unlink(missing_ok=True)
                except OSError:
                    result['failed'].append(r['id']);continue
                c.execute('DELETE FROM media WHERE id=?',(r['id'],))
            if result['failed']:
                result['media_count']-=len(result['failed']); result['bytes']=sum(r['bytes'] for r in rows if r['id'] not in result['failed']);result['observation_count']=0
                return result
            if include_memory:
                ids='SELECT id FROM observations WHERE '+where
                if self.fts:c.execute('DELETE FROM obs_fts WHERE rowid IN ('+ids+')',args)
                c.execute('DELETE FROM embeddings WHERE obs_id IN ('+ids+')',args)
                c.execute('DELETE FROM estimates WHERE observation_id IN ('+ids+') OR ('+where+')',(*args,*args))
                c.execute('DELETE FROM checks WHERE observation_id IN ('+ids+') OR (source IN (SELECT value FROM json_each(?)) AND checked>=? AND checked<?)',(*args,*args))
                c.execute('DELETE FROM observations WHERE '+where,args)
                c.execute('DELETE FROM gaps WHERE '+where,args)
                if complete:c.execute('DELETE FROM checks WHERE source IN (SELECT value FROM json_each(?))',(args[0],))
            return result
    def pending_embeddings(self,model,limit=16):
        with self.db() as c: return [dict(r) for r in c.execute('SELECT o.id,o.scene,o.changes,o.detail FROM observations o LEFT JOIN embeddings e ON o.id=e.obs_id AND e.model=? WHERE e.obs_id IS NULL ORDER BY o.id LIMIT ?',(model,limit))]
    def put_embedding(self,oid,model,vec):
        arr=array("f",vec); norm=math.sqrt(sum(x*x for x in arr))
        if not math.isfinite(norm) or norm==0: raise ValueError('invalid embedding')
        with self.db() as c: c.execute('INSERT OR REPLACE INTO embeddings SELECT id,?,? FROM observations WHERE id=?',(model,array("f",(x/norm for x in arr)).tobytes(),oid))
    def embedding_counts(self,model):
        with self.db() as c:
            total,indexed=c.execute('SELECT COUNT(*),COUNT(e.obs_id) FROM observations o LEFT JOIN embeddings e ON o.id=e.obs_id AND e.model=?',(model,)).fetchone()
        return {'total':total,'indexed':indexed,'pending':total-indexed}
    def clear_embeddings(self,model):
        with self.db() as c:return c.execute('DELETE FROM embeddings WHERE model=?',(model,)).rowcount
    def search(self,q,source,start,end,limit,vector=None,model=None,allowed=None,mode='hybrid',min_similarity=None):
        # Reciprocal rank fusion. SQLite trigram works for Japanese without spaces.
        ranks={}; lexical_ranks={}; semantic_ranks={}; similarities={}; sqlfilter='o.end>? AND o.start<? AND (? IS NULL OR o.source=?)'; params=(start,end,source,source)
        extra,scope_params=self.scope(allowed,'o.source');sqlfilter+=extra;params+=scope_params
        with self.db() as c:
            lex=[]
            if mode!='semantic' and self.fts and len(q)>=3:
                terms=[t for t in q.split() if len(t)>=3] or [q]
                expr=' OR '.join('"'+t.replace('"','""')+'"' for t in terms[:12])
                try: lex=[r[0] for r in c.execute('SELECT o.id FROM obs_fts JOIN observations o ON o.id=obs_fts.rowid WHERE obs_fts MATCH ? AND '+sqlfilter+' ORDER BY bm25(obs_fts) LIMIT 200',(expr,*params))]
                except sqlite3.OperationalError: pass
            if mode!='semantic' and not lex:
                lex=[r[0] for r in c.execute('SELECT o.id FROM observations o WHERE '+sqlfilter+' AND instr(lower(o.detail),lower(?))>0 ORDER BY o.end DESC LIMIT 200',(*params,q))]
            for i,oid in enumerate(lex):lexical_ranks[oid]=i+1;ranks[oid]=1/(60+i+1)
            if vector is not None and mode!='lexical':
                import heapq
                v=array("f",vector); norm=math.sqrt(sum(x*x for x in v))
                if math.isfinite(norm) and norm>0:
                    v=[x/norm for x in v]; heap=[]
                    cur=c.execute('SELECT e.obs_id,e.vec FROM embeddings e JOIN observations o ON o.id=e.obs_id WHERE e.model=? AND '+sqlfilter,(model,*params))
                    while batch:=cur.fetchmany(512):
                        for r in batch:
                            a=array('f'); a.frombytes(r['vec'])
                            if len(a)!=len(v):continue
                            score=max(-1.,min(1.,sum(x*y for x,y in zip(a,v))));oid=r['obs_id']
                            if oid in lexical_ranks:similarities[oid]=score
                            if min_similarity is not None and score<min_similarity:continue
                            item=(score,oid)
                            if len(heap)<200:heapq.heappush(heap,item)
                            elif item>heap[0]:heapq.heapreplace(heap,item)
                    for i,(score,oid) in enumerate(sorted(heap,reverse=True)):
                        semantic_ranks[oid]=i+1;similarities[oid]=score;ranks[oid]=ranks.get(oid,0)+1/(60+i+1)
            if min_similarity is not None:
                ranks={oid:score for oid,score in ranks.items() if oid in similarities and similarities[oid]>=min_similarity}
            out=[]
            for oid in sorted(ranks,key=ranks.get,reverse=True)[:limit]:
                r=c.execute('SELECT * FROM observations WHERE id=?',(oid,)).fetchone(); out.append({**self.obs(r),'score':ranks[oid],'semantic_score':similarities.get(oid),'lexical_rank':lexical_ranks.get(oid),'semantic_rank':semantic_ranks.get(oid),'lexical_score':1/(60+lexical_ranks[oid]) if oid in lexical_ranks else None})
            return out
