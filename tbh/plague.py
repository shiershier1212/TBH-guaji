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
    level: str
    width: int


def meter(gray, color):
    """Check /500, the numerator and the purple bar. Never round 449 up."""
    reference = template("瘟疫之地-折磨-强度20")
    unknown = ("unknown", -1)
    if gray.shape != (34, 512) or color.shape != (34, 512, 3):
        return unknown
    score, (slash, top) = best(gray, reference[775:797, 307:366])
    if score < .84 or not 232 <= slash <= 265 or not 3 <= top <= 8:
        return unknown
    # The two narrow strips avoid the white counter and its purple outline.
    b, g, r = np.median(color[[2, 3, 4, 29, 30, 31]], axis=0).T
    purple = (b-g > 26) & (r-g > 22)
    # Text can overlap the center. Estimate the edge outside that region.
    if purple[198] and not purple[314]:
        return "low", 250
    width = int(np.count_nonzero(purple))
    if width > 310:
        width = 314 + int(np.count_nonzero(purple[314:]))
    if width and (not purple[1:max(1,width-3)].all() or purple[width+3:].any()):
        return unknown

    def digit(offset, left):
        region = gray[:, slash+offset-2:slash+offset+16]
        return best(region, reference[776:796, left:left+13])[0]

    if width <= 2:
        # Require exactly one zero before the slash, not merely an empty bar.
        if (digit(-18,338) >= .84
                and not (gray[7:26,slash-40:slash-21] > 160).any()
                and np.max(np.abs(b[20:180]-g[20:180])) < 13):
            return "empty", 0
        return unknown
    if width < 459:
        return "low", width
    if not 247 <= slash <= 251:
        return unknown
    if width >= 509 and digit(-46,324) >= .82 and min(digit(-32,338),digit(-18,338)) >= .82:
        return "ready", width
    if digit(-46,261) < .82:
        return unknown
    if digit(-32,275) >= .84:
        return ("low", width) if width <= 461 else unknown
    if width < 471 and digit(-32,324) < .82:
        return unknown
    if width >= 459 and 35 <= (gray[6:28,slash-18:slash-5] > 165).sum() <= 185:
        return "ready", width
    return unknown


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
    level,width = "unknown",-1
    if match(270,720,360,754) and v.raw.ndim == 3:
        box = [round(n*v.scale) for n in (x+58,y+769,x+570,y+803)]
        a,b,c,d = box
        if d <= v.raw.shape[0] and c <= v.raw.shape[1]:
            color = cv.resize(v.raw[b:d,a:c,:3],(512,34))
            level,width = meter(v.g[y+769:y+803,x+58:x+570],color)
    return PlagueMap(x,y,intensity,node,flag,level,width)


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
