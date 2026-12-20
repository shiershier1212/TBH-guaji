"""Local per-session, per-calendar-day counters. Never store game screenshots."""
from datetime import datetime, timedelta
import logging
import sqlite3
import time
from uuid import uuid4

COUNTERS=("opened","estimated","orange_opens","returned","store_changes",
          "deposits","boss_entries","rounds")
BASE=COUNTERS+("elapsed","paused")
EXTRA=("recoveries","plague_done",
          "gear_groups","materials_groups","jewels_groups","reliquaries_groups","relics_groups")
COUNTERS+=EXTRA
FIELDS=COUNTERS+("elapsed","paused")
log=logging.getLogger("monitor")


class History:
    def __init__(self,folder):
        self.path=folder/"history.sqlite3"
        self.current=None
        self.active=False
        self.error=""
        try:
            folder.mkdir(parents=True,exist_ok=True)
            self.db=sqlite3.connect(self.path,timeout=.1)
            self.db.row_factory=sqlite3.Row
            self.db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT, day TEXT, started TEXT, "+
                            ", ".join(f+" INTEGER" for f in BASE)+", PRIMARY KEY(id,day))")
            # Keep runs compatible with older EXEs that insert rows by position.
            self.db.execute("CREATE TABLE IF NOT EXISTS details (id TEXT, day TEXT, profile TEXT, "+
                            ", ".join(f+" INTEGER" for f in EXTRA)+", PRIMARY KEY(id,day))")
            row=self.db.execute("SELECT id FROM runs ORDER BY started DESC LIMIT 1").fetchone()
            self.current=row[0] if row else None
        except (OSError,sqlite3.Error) as exc:
            self.error=str(exc)
            log.warning("统计不可用 %s",exc)

    def begin(self,profile="未分类"):
        self.profile=profile
        self.current=uuid4().hex
        self.active=True
        self.started=datetime.now().isoformat()
        self.last=self.flushed=time.monotonic()
        self.previous=(0,)*len(COUNTERS)
        self.pausing=False
        self.buffer={}

    def update(self,engine,paused=False,finish=False):
        if not self.active or self.error:
            return
        now=time.monotonic()
        end=datetime.now()
        # Attribute elapsed time across midnight, and actions to their feedback day.
        cursor=end-timedelta(seconds=max(0,now-self.last))
        today=end.date().isoformat()
        while cursor<end:
            limit=min(end,datetime.combine(cursor.date()+timedelta(days=1),datetime.min.time()))
            row=self.buffer.setdefault(cursor.date().isoformat(),[0]*len(FIELDS))
            duration=(limit-cursor).total_seconds()
            row[-2]+=duration
            if self.pausing:
                row[-1]+=duration
            cursor=limit
        self.last=now
        self.pausing=paused
        row=self.buffer.setdefault(today,[0]*len(FIELDS))
        counts=tuple(getattr(engine,k) for k in COUNTERS)
        changed=counts!=self.previous
        for i,(value,old) in enumerate(zip(counts,self.previous)):
            row[i]+=max(0,value-old)
        self.previous=counts
        if finish or changed or now-self.flushed>=30:
            self.flush()
        if finish:
            self.active=False

    def flush(self):
        if self.error or not self.active:
            return
        try:
            with self.db:
                for day,values in self.buffer.items():
                    counts=dict(zip(FIELDS,values))
                    for table,fields,meta in (("runs",BASE,self.started),("details",EXTRA,self.profile)):
                        placeholders=",".join("?" for _ in range(len(fields)+3))
                        increments=",".join(f"{k}={k}+excluded.{k}" for k in fields)
                        self.db.execute(f"INSERT INTO {table} VALUES ({placeholders}) "
                                        f"ON CONFLICT(id,day) DO UPDATE SET {increments}",
                                        (self.current,day,meta,*(counts[k] for k in fields)))
            self.buffer.clear()
            self.flushed=time.monotonic()
        except sqlite3.Error as exc:
            self.error=str(exc)
            log.warning("统计写入失败 %s",exc)

    def query(self,scope):
        self.flush()
        if self.error:
            raise RuntimeError(self.error)
        today=datetime.now().date()
        where,args={"本次":("WHERE id=?",(self.current,)),
                    "今日":("WHERE day=?",(today.isoformat(),)),
                    "近七天":("WHERE day BETWEEN ? AND ?",((today-timedelta(days=6)).isoformat(),today.isoformat())),
                    "累计":("",())}[scope]
        sql=", ".join(f"COALESCE(SUM({k}),0) AS {k}" for k in FIELDS)
        source=f"runs LEFT JOIN details USING(id,day) {where}"
        return sql,source,args

    def summary(self,scope):
        sql,source,args=self.query(scope)
        total=dict(self.db.execute(f"SELECT {sql} FROM {source}",args).fetchone())
        days=self.db.execute(f"SELECT day,{sql} FROM {source} GROUP BY day ORDER BY day DESC LIMIT 7",args)
        return total,list(days)

    def profiles(self,scope):
        sql,source,args=self.query(scope)
        return list(self.db.execute(f"SELECT COALESCE(profile,'旧版记录') AS name,{sql} "
                                    f"FROM {source} GROUP BY profile ORDER BY elapsed DESC",args))
