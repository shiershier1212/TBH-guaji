"""Machine-local preferences, independent of exported gameplay presets."""
from dataclasses import dataclass, asdict
import json


@dataclass
class Preferences:
    recover: bool = True
    notify: bool = True
    keys: bool = False
    plague: bool = False
    hourly: bool = False
    updates: bool = True
    status_strip: bool = True
    retry_limit: int = 3

    @classmethod
    def load(cls, path):
        try:
            raw = json.loads(path.read_text(encoding="utf8"))
            if isinstance(raw, dict):
                prefs=cls()
                for key,default in asdict(prefs).items():
                    value=raw.get(key)
                    if type(value) is type(default) and (key!="retry_limit" or 0<=value<=9999):
                        setattr(prefs,key,value)
                return prefs
        except (OSError, ValueError):
            pass
        return cls()

    def save(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self)), encoding="utf8")
        tmp.replace(path)


class Recovery:
    delays = (2000, 5000, 10000)

    def __init__(self):
        self.attempts = 0
        self.keys_empty = False
        self.stalled = 0
        self.opened = 0
        self.next_report = 3600
        self.last_counts = (0,0,0)

    def report(self, seconds, engine):
        if seconds < self.next_report:
            return None
        self.next_report = seconds+3600
        counts = (engine.opened,engine.estimated,engine.returned)
        opened,items,groups = (v-old for v,old in zip(counts,self.last_counts))
        self.last_counts = counts
        return f"近一小时 · 开箱 {opened} 次，估算领取 {items} 件，合成回包 {groups} 组"

    def retry(self, limit=3):
        if self.attempts >= limit:
            return None
        delay = self.delays[min(self.attempts,len(self.delays)-1)]
        self.attempts += 1
        return delay

    def captured(self, engine):
        if self.attempts:
            engine.recoveries += 1
            self.attempts = 0
            return True
        return False

    def end_round(self, engine, prefs):
        empty = "钥匙已耗尽" in engine.message
        skipped = bool(engine.skipped.intersection({"橙", "蓝", "浅", "瘟", "资"}))
        self.stalled = self.stalled+1 if skipped and self.opened == engine.opened else 0
        self.opened = engine.opened
        warnings = []
        if self.stalled == 3 and prefs.notify:
            warnings.append("连续三轮宝箱识别或领取失败，请检查画面")
        if empty and not self.keys_empty and prefs.keys:
            warnings.append("3-10 钥匙已耗尽")
        self.keys_empty = empty
        return warnings
