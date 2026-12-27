"""Read the Torment plague map using only the captured game frame."""
from dataclasses import dataclass

import cv2 as cv
import numpy as np

from .vision import best, template


@dataclass(frozen=True)
class PlagueMap:
    x: int
    y: int
    intensity20: bool
    node: bool
    flag: bool


def read_map(v):
    panel = v.find("panel","传送门")
    if not panel:
        return None
    px, py = v.xy(panel)
    ref = template("瘟疫之地-折磨-强度20")
    # Align on the selected green tab, independently confirm Torment.
    left, top = px+162, py+145
    if min(left,top) < 0:
        return None
    score, (dx,dy) = best(v.g[top:top+90,left:left+133],ref[169:231,399:499])
    if score < .88:
        return None
    x, y = left+dx-399, top+dy-169
    if x+48 < 0 or y+90 < 0:
        return None

    def match(x1,y1,x2,y2,threshold=.88):
        return best(v.g[y+y1-3:y+y2+3,x+x1-3:x+x2+3],ref[y1:y2,x1:x2])[0] >= threshold

    if not match(290,111,351,145) or not match(256,271,381,310):
        return None
    intensity = match(293,360,339,395,.93)
    node = match(288,508,345,564) and match(236,575,395,605)
    flag = best(v.g[y+463:y+546,x+279:x+375],
                template("传送门-折磨-第3章")[433:473,335:386])[0] > .87
    # The flag waves. Require its red cloth and the active green node together.
    if not flag and not node and v.raw.ndim==3:
        l,t,r,b=[round(n*v.scale) for n in (x+280,y+470,x+375,y+565)]
        if l>=0 and t>=0 and r<=v.raw.shape[1] and b<=v.raw.shape[0]:
            blue,green,red=cv.split(cv.resize(v.raw[t:b,l:r,:3],(95,95)).astype(np.int16))
            cloth=(red>145)&(red-green>85)&(red-blue>55)
            ring=(green>130)&(green-red>65)&(green-blue>45)
            flag=bool(cloth[5:54,30:95].sum()>220 and ring[44:95,3:68].sum()>260)
    return PlagueMap(x,y,intensity,node,flag)


def chapter(v):
    """Locate the selected third chapter even when neither 3-9 nor 3-10 is active."""
    panel = v.find("panel","传送门")
    if not panel:
        return None
    px,py = v.xy(panel)
    x,y = px-227,py-12
    if x+175<0 or y+90<0:
        return None
    ref = template("传送门-折磨-第3章")
    if best(v.g[y+90:y+240,x+175:x+490],ref[98:232,185:446])[0] >= .90:
        return x,y


def farm_target(v, origin):
    # Require the inactive 3-9 node and label, plus 3-8 at the expected offset.
    x,y = origin
    ref = template("传送门-折磨-第3章")
    score,(dx,dy) = best(v.g[y+345:y+646,x+285:x+465],template("首领战地图")[88:136,30:153])
    if score < .86:
        return None
    cx,cy = x+285+dx+26,y+345+dy+24
    if abs(cx-(x+335))>9:
        return None
    if best(v.g[cy+35:cy+91,cx+5:cx+144],ref[532:570,350:463])[0] < .86:
        return None
    return cx,cy

def pollution(view, info):
    """Read the 500-point bar relative to the selected map, away from text."""
    ref=template("瘟疫之地-折磨-强度20")
    x,y=info.x,info.y
    crop=view.g[y+765:y+807,x+58:x+570]
    if crop.shape!=(42,512) or view.raw.ndim!=3:
        return None
    score,(slash,top)=best(crop,ref[775:797,307:366])
    if score<.82 or not 231<=slash<=266 or not 7<=top<=13:
        return None
    # Normalize with the same origin as the map detector, including fractional DPI.
    raw=view.raw if view.scale==1 else cv.resize(view.raw,None,fx=1/view.scale,fy=1/view.scale)
    bar=raw[y+769:y+803,x+58:x+570,:3]
    blue,green,red=np.median(bar[[2,3,4,29,30,31]],axis=0).T
    purple=(blue-green>26)&(red-green>22)
    gray=(abs(blue-green)<14)&(abs(red-green)<14)&(green>20)&(green<75)
    if purple[1]:
        purple[0]=True
    width=int(purple.sum())
    if not purple[:width].all() or not gray[width+1:].all():
        return None
    estimate=round(width*500/512)
    # Resolve pixel rounding with recognizable counter digits when available.
    if 247<=slash<=251:
        digits=[]
        for offset in (-46,-32,-18):
            region=crop[top:top+22,slash+offset-2:slash+offset+15]
            score,digit=max((best(region,ref[776:796,left:left+13])[0],n)
                            for n,left in ((4,261),(2,288),(5,324),(0,338)))
            if score<.91:
                break
            digits.append(str(digit))
        if len(digits)==3:
            value=int("".join(digits))
            if abs(value-estimate)<=2:
                return value
    return estimate
