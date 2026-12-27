"""Read visible decoration stacks without sending any game input."""
import json
import math
import time
from datetime import datetime
from functools import lru_cache
from urllib.request import Request, urlopen

import cv2 as cv
import numpy as np
from .vision import IMAGES, best, detect_scale, read, template

URL = "https://api.tbhindex.com/api/items"
# Grade strip BGR, then verified slot order. Missing columns stay unpriced.
GRADES = (
    ("普通", (102,102,102), "小红宝石/Minor Ruby|小蓝宝石/Minor Sapphire|小黄玉/Minor Topaz|小绿宝石/Minor Emerald|小紫晶/Minor Amethyst"),
    ("罕见", (43,136,70), "黑曜石碎片/Obsidian Shard|珊瑚碎片/Coral Piece|翡翠石/Jade Stone|琥珀宝石/Amber Gem"),
    ("稀有", (154,94,49), "红宝石/Ruby|蓝宝石/Sapphire|黄玉/Topaz|祖母绿/Emerald|紫水晶/Amethyst"),
    ("传奇", (15,79,151), "水晶石英/Crystal Quartz|珍珠/Pearl|绿松石/Turquoise|石榴石/Garnet"),
    ("不朽", (49,49,153), "钻石/Diamond|蛋白石/Opal|青金石/Lapis Lazuli|黑珍珠/Black Pearl"),
    ("至宝", (155,61,124), "奥术水晶/Arcane Crystal|神秘黄玉/Mystic Topaz|附魔红宝石/Enchanted Ruby|星光蓝宝石/Starlight Sapphire"),
    ("超凡", (94,53,174), "虚空蛋白石/Void Opal|星辰钻石/Astral Diamond|幽灵祖母绿/Phantom Emerald|暮光紫水晶/Twilight Amethyst"),
    ("天界", (169,150,87), "天界珍珠/Celestial Pearl|龙晶石/Dragonite Crystal"),
    ("神圣", (90,140,168), "虚空水晶/Void Crystal|深渊珍珠/Abyssal Pearl"),
    ("宇宙", (34,21,28), "以太宝石/Ethereal Gem|混沌钻石/Chaos Diamond"),
)
SHAPES = (
    (0xc2c6c686c6c6,0xc2c2c6c6c6c6,0xc2c2c6c6c6c6,0xc2c2c6c6c6c6,0xc2c2c6c6c6c6),
    (0xe2818181a1b1,0xe3f1f1757456,0xe3f1f1747456,0xe3f1f175545e),
    (0xf4a4b4b0b9d9,0xf4a6a4a5b9d9,0xf4a4b4b1b9db,0xf4a4b4b5b9d9,0xf4a4b4b5b9d9),
    (0xcc4c0c1c0c06,0xe0e0e0e0e4e4,0xc4626434b8b8,0xc4626434b8b8),
    (0x8ca9abaac2c0,0x84c2c6e7e4e4,0xb0868ecede5a,0xc68686868686),
    (0x20646565292b,0x20646565292b,0x2432ba99d9c9,0xe8d8f8fcf868),
    (0x8c8686c6c6c6,0xb8a2a525d5d7,0xb8b898989898,0xb8b898989898),
    (0x8aaaa2b2b6b6,0x8414164ed2d3),
    (0xa292d35b2929,0xb2ba9b595949),
    (0xe0a2b290d0d0,0xc6eae2b590d0),
)


def fingerprint(tile):
    # Compare adjacent intensities above the count label.
    small=cv.resize(cv.cvtColor(tile,cv.COLOR_BGR2GRAY),(9,6),interpolation=cv.INTER_AREA)
    return int.from_bytes(np.packbits(small[:,1:]>small[:,:-1]),'big')


def glyph(mask):
    return cv.resize(mask.astype("float32"), (12,17), interpolation=cv.INTER_LINEAR)


@lru_cache(None)
def digits():
    ref=read(IMAGES/"仓库面板.png").min(axis=2)>175
    boxes={1:(224,561,6),2:(477,465,10),3:(237,561,11),5:(304,561,10),
           6:(557,561,10),7:(316,561,11),8:(397,561,11),9:(477,561,11)}
    result={k:glyph(ref[y:y+17,x:x+w]) for k,(x,y,w) in boxes.items()}
    for key,lines,width in [(4,[28,28,60,124,108,204,396,396,780,1548,1548,4095,4095,12,12,12,12],12),
                            (0,[120,252,454,390,391,903,899,899,903,391,390,462,252,120],10)]:
        result[key]=glyph(np.array([[int(c) for c in format(v,f"0{width}b")] for v in lines]))
    return result


def quantity(patch):
    mask=(patch.min(axis=2)>175).astype("uint8")
    _,labels,stats,_=cv.connectedComponentsWithStats(mask)
    found=[]
    for i,(x,y,w,h,area) in enumerate(stats[1:],1):
        if not (1<=y<=5 and 14<=h<=19 and 5<=w<=14):
            continue
        char=glyph(labels[y:y+h,x:x+w]==i)
        scores=sorted((float(np.mean(abs(char-t))),d) for d,t in digits().items() if (w<=8)==(d==1))
        score,d=scores[0]
        if score>.22 or len(scores)>1 and scores[1][0]-score<.025:
            return None
        found.append((x+w,d))
    found.sort()
    if not found or not 52<=found[-1][0]<=58 or not found[0][1]:
        return None
    if any(not 10<=b[0]-a[0]<=18 for a,b in zip(found,found[1:])):
        return None
    # Reject a partial number when an earlier character failed segmentation.
    if found[0][0]>=20 and mask[5:18,found[0][0]-19:found[0][0]-13].sum()>14:
        return None
    return int("".join(str(d) for _,d in found))


def scan(frame):
    scale=detect_scale(frame) or 1
    if scale!=1:
        frame=cv.resize(frame,None,fx=1/scale,fy=1/scale)
    gray=cv.cvtColor(frame,cv.COLOR_BGR2GRAY)
    ref=template("仓库面板")
    score,(u,v)=best(gray,ref[255:299,161:469])
    x=u+60
    if score<.88 or x<175 or x+350>gray.shape[1] or v+495>gray.shape[0]:
        return None
    # Locate the lower edge of each grade strip, including a cropped top row.
    strip=frame[v+52:v+495,x-71:x-69].mean(axis=1)
    rows=[]
    for grade,(name,color,items) in enumerate(GRADES):
        hits=np.max(abs(strip-color),axis=1)<10
        ends=np.flatnonzero((np.diff(np.r_[False,hits,False].astype(int))==-1))
        for end in ends:
            if end<43 or end==len(strip) or not hits[end-40:end].all():
                continue
            y=v+52+end-36
            for col in range(5):
                cx=x+80*col
                tile=frame[y-6:y+8,cx-24:cx+24]
                count=quantity(frame[y+7:y+32,cx-30:cx+30])
                if count is None and tile.max()<220 and tile.min()>0:
                    continue
                title,key=f"第 {col+1} 格",""
                if col<len(SHAPES[grade]) and (fingerprint(tile)^SHAPES[grade][col]).bit_count()<=10:
                    title,key=items.split("|")[col].split("/")
                rows.append((name,title,key,count))
            break
    return rows


def parse_quotes(raw):
    prices={}
    for row in json.loads(raw)["items"]:
        value=row.get("lowest_sell_order")
        key=row.get("market_hash_name")
        if not key or type(value) not in (float,int) or not math.isfinite(value) or value<=0:
            continue
        try:
            stamp=datetime.fromisoformat(row["orderbook_updated_at"].replace("Z","+00:00")).astimezone()
        except (KeyError,ValueError,AttributeError):
            continue
        prices[key]=(round(value*100),stamp.strftime("%m-%d %H:%M"))
    if not prices:
        raise ValueError("暂无可用报价")
    return prices


def quotes(folder):
    path=folder/"orderbook.json"
    cached=None
    try:
        cached=parse_quotes(path.read_bytes())
        if 0<=time.time()-path.stat().st_mtime<300:
            return cached,"缓存"
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        pass
    try:
        req=Request(URL,headers={"User-Agent":"TBH-guaji/0.15.0","Accept":"application/json"})
        with urlopen(req,timeout=10) as response:
            raw=response.read(8_000_000)
        fresh=parse_quotes(raw)
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        if cached:
            return cached,"联网失败，使用旧缓存"
        raise RuntimeError("行情暂时不可用，请稍后重试") from exc
    try:
        tmp=path.with_suffix(".tmp")
        tmp.write_bytes(raw)
        tmp.replace(path)
    except OSError:
        pass
    return fresh,"已联网"
