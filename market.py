"""Public Steam Community Market only. No login, cookies or trades."""
import json
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import time

APP="3678970"
BASE="https://steamcommunity.com/market/"


def link(query="",item=""):
    if item:
        return BASE+"listings/"+APP+"/"+quote(item,safe="")
    return BASE+"search/?"+urlencode(dict(appid=APP,q=query))


def parse(data):
    if not isinstance(data,dict) or not data.get("success") or not isinstance(data.get("results"),list):
        raise ValueError("Steam 返回格式异常")
    rows=[]
    for hit in data["results"][:10]:
        if not isinstance(hit,dict):
            continue
        asset=hit.get("asset_description") or {}
        if str(asset.get("appid"))!=APP:
            continue
        key=hit.get("hash_name") or asset.get("market_hash_name")
        if not isinstance(key,str) or not key:
            continue
        name=hit.get("name") or asset.get("name") or key
        price=hit.get("sell_price_text") or "暂无报价"
        rows.append((str(name),str(price),str(hit.get("sell_listings","—")),link(item=key)))
    if data["results"] and not rows:
        raise ValueError("未能核对游戏或物品信息")
    return rows


class Market:
    def __init__(self):
        self.cache={}
        self.next_request=0

    def search(self,query):
        query=query.strip()
        if len(query)>100:
            raise ValueError("关键词请控制在 100 字以内")
        now=time.monotonic()
        cached=self.cache.get(query)
        if cached and now-cached[0]<300:
            return cached[1],cached[2]+" · 缓存"
        if now<self.next_request:
            raise ValueError(f"请在 {int(self.next_request-now)+1} 秒后再查")
        self.next_request=now+3
        url=BASE+"search/render/?"+urlencode(dict(appid=APP,query=query,norender=1,
                start=0,count=10,l="schinese",currency=23,sort_column="popular",sort_dir="desc"))
        cached_rows=None
        try:
            with urlopen(Request(url,headers={"User-Agent":"TBH-Assistant/0.10","Accept":"application/json"}),timeout=8) as response:
                cached_rows=parse(json.loads(response.read(1000000)))
        except HTTPError as exc:
            exc.close()
            if exc.code==429:
                self.next_request=time.monotonic()+60
                message="Steam 请求受限，请稍后重试"
            else:
                message=f"Steam 返回 HTTP {exc.code}"
        except (ValueError,TypeError,AttributeError):
            message="Steam 返回的数据无法验证"
        except OSError:
            message="无法连接 Steam 市场"
        if cached_rows is None:
            if cached:
                return cached[1],message+" · 旧缓存 "+cached[2]
            raise RuntimeError(message+"，可尝试打开官方市场")
        stamp=time.strftime("%m-%d %H:%M:%S")
        if len(self.cache)>=64:
            self.cache.pop(next(iter(self.cache)))
        self.cache[query]=(time.monotonic(),cached_rows,stamp)
        return cached_rows,stamp
