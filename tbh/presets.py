"""Named automation settings; display scale stays local to the monitor."""
from dataclasses import asdict
import json
from .automation import Settings


BUILTINS={
    "日常整理":Settings(store=True,gear=True),
    "低打扰挂机":Settings(store=True,gear=True,smart=True,quiet=True),
    "只开宝箱":Settings(store=False),
    "首领清钥匙":Settings(store=True,gear=True,smart=True,boss=True),
}
CUSTOM="未保存的修改"


def parse_options(options):
    if not isinstance(options,dict):
        raise ValueError("方案内容无效")
    values=options.copy()
    # Old files could disable right-click. Never carry that choice forward.
    legacy=values.pop("all_at_once",True)
    limit=values.setdefault("plague_threshold",-1)
    minutes=values.setdefault("interval",10)
    for key in ("materials","reliquaries","relics","plague","use_warehouse","sanctuary"):
        values.setdefault(key,False)
    if (type(legacy) is not bool or values.keys()!=asdict(Settings()).keys()
            or type(minutes) is not int or not 1<=minutes<=1440
            or type(limit) is not int or not -1<=limit<=499
            or any(type(v) is not bool for k,v in values.items() if k not in ("interval","plague_threshold"))):
        raise ValueError("方案内容无效，请检查开关、污染度及回合间隔")
    return Settings(**values)


def validate(name,options):
    if (not isinstance(name,str) or not name or len(name)>18 or name!=name.strip()
            or not name.isprintable() or name in (*BUILTINS,CUSTOM)):
        raise ValueError("请使用 1～18 个字符的自定义方案名")
    return parse_options(options)


def load_file(path):
    if path.stat().st_size>65536:
        raise ValueError("方案文件过大")
    data=json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data,dict):
        raise ValueError("方案格式无效")
    return data


class Presets:
    def __init__(self,folder,initial):
        self.path=folder/"presets.json"
        self.saved={}
        self.error=""
        try:
            if self.path.exists():
                self.saved={k:validate(k,v) for k,v in load_file(self.path).items()}
            else:
                self.write({"我的日常":initial})
        except (OSError,ValueError,RecursionError) as exc:
            self.error="无法读取方案，已保留原文件 · "+str(exc)

    def write(self,entries):
        if self.error:
            raise ValueError(self.error)
        if len(entries)>40:
            raise ValueError("最多保存 40 个自定义方案")
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k:asdict(v) for k,v in entries.items()},ensure_ascii=False,indent=2),encoding="utf8")
        tmp.replace(self.path)
        self.saved=entries

    def add(self,name,settings):
        validate(name,asdict(settings))
        if name in self.saved:
            raise ValueError("名称已存在，请换一个名称")
        self.write({**self.saved,name:settings})

    def remove(self,name):
        if name not in self.saved:
            raise ValueError("只能删除自定义方案")
        self.write({k:v for k,v in self.saved.items() if k!=name})

    def entries(self):
        return {**self.saved,**BUILTINS}

    def match(self,settings,preferred=None):
        entries=self.entries()
        if entries.get(preferred)==settings:
            return preferred
        return next((k for k,v in entries.items() if v==settings),CUSTOM)

    @staticmethod
    def export(path,name,cfg):
        path.write_text(json.dumps({"name":name,"options":asdict(cfg)},ensure_ascii=False,indent=2),encoding="utf8")

    def import_file(self,path):
        data=load_file(path)
        if set(data)!={"name","options"} or not isinstance(data["name"],str):
            raise ValueError("请选择单个方案的 JSON 文件")
        name=data["name"]
        if name in (*BUILTINS,CUSTOM):
            name="导入-"+name
        cfg=validate(name,data["options"])
        self.add(name,cfg)
        return name
