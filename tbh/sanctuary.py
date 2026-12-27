"""Relative portal and warehouse checks for the right-hand resource dungeon."""
import cv2 as cv
from .vision import best, template


def portal(view):
    panel = view.find("panel", "传送门")
    if not panel:
        return None
    px, py = view.xy(panel)
    left, top = px + 250, py + 120
    area = view.g[top:top+120, left:left+170]
    ref = template("传送门-资源圣所")
    score, (u,v) = best(area, ref[183:245,505:613])
    if score < .88:
        score, (u,v) = best(area, template("传送门-折磨-第3章")[180:220,508:610])
        if score >= .89:
            return "tab", (left+u+51, top+v+20)
        return None
    x,y = left+u-505,top+v-183
    if x+260<0 or y+290<0:
        return None
    area = view.g[y+421:y+545,x+390:x+530]
    if best(area,template("资源圣所-悬停"))[0]>.87:
        return "hover",(x+459,y+498)
    if best(view.g[y+286:y+355,x+260:x+380],ref[300:344,270:372])[0]<.86:
        return None
    point = x+459,y+498
    if best(area,ref[426:530,395:520])[0]>.89:
        return "node",point
    return None


def warehouse(view):
    """Return a navigation step or evidence for the second celestial key only."""
    panel=view.find("panel","仓库")
    if not panel:
        return "open",None
    x,y=view.xy(panel)
    x,y=x-250,y-6
    if x < -5 or y < -2:
        return "unknown",None
    x,y=max(x,0),max(y,0)
    a=view.g[y:y+734,x:x+608]
    if a.shape!=(734,608):
        return "unknown",None
    ref=template("仓库-天界钥匙")
    if best(a[78:163,16:101],ref[88:155,26:90])[0]<.84:
        return "bag",(x+58,y+121)
    if best(a[233:290,145:480],ref[241:283,160:460])[0]<.85:
        return "souls",(x+550,y+199)
    score,(u,v)=best(a[290:732,32:176],ref[652:717,53:160])
    if score<.87:
        return "scroll",(x+300,y+495)
    left,top=32+u+207,290+v-4
    tile=a[top:top+72,left:left+72]
    if tile.shape!=(72,72):
        return "unknown",None
    # Ignore neighbouring stacks, the white border and the quantity itself.
    score=best(tile[:46,:],ref[652:690,272:328])[0]
    if score<.77:
        return "unknown",None
    digits=tile[43:64,19:67]
    stats=cv.connectedComponentsWithStats((digits>195).astype("uint8"))[2][1:]
    if any(39<=u+w<=44 and 4<=w<=15 and 14<=h<=20 and area>=22
           for u,v,w,h,area in stats):
        return "available",None
    return "empty",None
