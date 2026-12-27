"""Public Steam Community Market only. No login, cookies or trades."""
import json
import re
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


def parse_page(html,query):
    # Steam embeds the same market results used to render the visible price table.
    script=re.search(r"""<script\b[^>]*\bid=["']valve-ssr-data["'][^>]*>(.*?)</script>""",html,re.S)
    if not script:
        raise ValueError("未找到市场数据")
    context=json.loads(script[1])["renderContext"]["queryData"]
    data=json.loads(context) if isinstance(context,str) else context
    for entry in data["queries"]:
        key=entry.get("queryKey")
        if not isinstance(key,list) or len(key)<2 or key[0]!="market_search":
            continue
        params=key[1]
        if str(params.get("appid"))!=APP or params.get("strQuery","")!=query:
            continue
        page=entry["state"]["data"]["pages"][0]
        if page["eResult"]!=1 or page["start"]!=0 or (not page["results"] and page["total_count"]!=0):
            raise ValueError("市场结果不完整")
        return parse(page)
    raise ValueError("市场游戏或关键词不匹配")


def parse(data):
    if not isinstance(data,dict) or data.get("eResult")!=1 or not isinstance(data.get("results"),list):
        raise ValueError("Steam 返回格式异常")
    rows=[]
    for hit in data["results"][:10]:
        if not isinstance(hit,dict):
            continue
        asset=hit.get("asset_description") or {}
        if str(asset.get("appid"))!=APP:
            continue
        key=hit.get("strHash") or asset.get("market_hash_name")
        if not isinstance(key,str) or not key:
            continue
        name=hit.get("name") or asset.get("name") or key
        count=hit.get("cSellOrders")
        price=hit.get("strMinSellSubtotal") if count!=0 else None
        rows.append((str(name),str(price or "暂无报价"),str(count if count is not None else "—"),link(item=key)))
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
        url=link(query)+"&l=schinese"
        cached_rows=None
        try:
            with urlopen(Request(url,headers={"User-Agent":"TBH-Assistant","Accept":"text/html"}),timeout=15) as response:
                cached_rows=parse_page(response.read(12*1024*1024).decode("utf8"),query)
        except HTTPError as exc:
            exc.close()
            if exc.code==429:
                self.next_request=time.monotonic()+60
                message="Steam 请求受限，请稍后重试"
            else:
                message=f"Steam 返回 HTTP {exc.code}"
        except (ValueError,TypeError,AttributeError,KeyError,IndexError):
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
