"""Read-only TBH screenshot analysis. All boxes are in original image pixels."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "images"

# Settings key, label and icon center in the game's automatic-fill menu.
FILL_TYPES = (
    ("gear", "装备", 113, 103),
    ("materials", "材料", 113, 155),
    ("jewels", "饰品", 113, 207),
    ("reliquaries", "圣物匣", 99, 259),
    ("relics", "圣物", 113, 311),
)


def read(path):
    img = cv.imdecode(np.fromfile(str(path), dtype=np.uint8), cv.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"无法读取图片 {path}")
    return img


@lru_cache(None)
def template(name):
    return cv.cvtColor(read(IMAGES / (name + ".png")), cv.COLOR_BGR2GRAY)


@dataclass(frozen=True)
class Finding:
    kind: str
    label: str
    box: tuple
    score: float
    value: object = None


def best(a, t):
    h, w = t.shape
    if a.shape[0] < h or a.shape[1] < w:
        return 0., (0, 0)
    _, score, _, pos = cv.minMaxLoc(cv.matchTemplate(a, t, cv.TM_CCOEFF_NORMED))
    return score, pos


@lru_cache(None)
def fill_icons():
    menu = template("魔方-自动填充类型")
    icons = {name: menu[y-18:y+18, x-18:x+18] for _, name, x, y in FILL_TYPES}
    # Prefer actual closed-button samples when available.
    icons["装备"] = template("魔方-装备空槽")[561:605,91:132]
    icons["饰品"] = template("魔方-饰品空槽")[564:605,91:131]
    return icons


def fill_type(icon):
    scores = sorted(((best(icon, t)[0], name) for name,t in fill_icons().items()), reverse=True)
    score, name = scores[0]
    if score >= .84 and score - scores[1][0] >= .10:
        return name, score


BAG_ONLY = "仅背包"
BAG_STORE = "背包 + 仓库"


def source(a):
    scores = []
    for name in ("魔方-仅背包", "魔方-背包加仓库"):
        t = template(name)
        # Compare the entire button at the same location, never just the bag.
        resized = cv.resize(a, t.shape[::-1])
        scores.append(best(resized, t)[0])
    if max(scores) >= .83 and abs(scores[0] - scores[1]) >= .18:
        return BAG_ONLY if scores[0] > scores[1] else BAG_STORE
    # Crops without the outer frame: require a centered layout. The bag
    # on the right of a combined button must not qualify as a lone bag.
    h,w = a.shape
    if 108 <= w <= 132 and 43 <= h <= 66:
        matches = []
        for label,pattern in [(BAG_ONLY,template("魔方-仅背包")[11:51,41:87]),
                              (BAG_STORE,template("魔方-背包加仓库")[10:50,13:115])]:
            score,(x,y) = best(a,pattern)
            if (score >= .91 and abs(x+pattern.shape[1]/2-w/2) <= 5
                    and abs(y+pattern.shape[0]/2-h/2) <= 5):
                if label==BAG_ONLY and max(a[8:-8,9:26].std(),a[8:-8,-26:-9].std())>18:
                    continue
                matches.append(label)
        if len(matches)==1:
            return matches[0]
    return "来源未知"


SCALE_STEPS = (60, 75, 80, 90, 100, 110, 125, 150)


def detect_scale(frame, hint=1.0):
    """Search only the bottom-right control, in native screenshot pixels."""
    corner = cv.cvtColor(frame[-510:, -400:], cv.COLOR_BGR2GRAY)
    icon = template("战斗区-菜单开关")
    scores = []
    for percent in sorted(SCALE_STEPS, key=lambda p: abs(p - hint*100)):
        factor = percent/100
        needle = cv.resize(icon, None, fx=factor, fy=factor)
        score, _ = best(corner, needle)
        if score<.80:
            hover=cv.resize(template("菜单悬停"),None,fx=factor,fy=factor)
            score=max(score,best(corner,hover)[0])
        if score > .96:
            return factor
        scores.append((score, factor))
    scores.sort(reverse=True)
    if scores[0][0] >= .80 and scores[0][0]-scores[1][0] >= .035:
        return scores[0][1]
    return None


def material_changed(before, after):
    """Compare aligned material grids. Require stable artwork outside stack labels."""
    if before is None or after is None or before.shape != after.shape:
        return False
    delta = cv.absdiff(before, after)
    # Scrolling shifts the stack labels vertically, but columns stay aligned.
    if np.mean(delta > 35) >= .02:
        return False
    strokes = ((before > 205) != (after > 205)) & (delta > 55)
    mask = np.zeros_like(delta, dtype=bool)
    for x in range(0, 400, 80):
        column=strokes[:,x+14:x+66]
        for y in np.flatnonzero(column.any(axis=1)):
            if np.count_nonzero(column[y:y+23]) >= 12:
                mask[y:y+23,x+14:x+66]=True
    return bool(mask.any() and np.mean(delta[~mask] > 35) < .004)


def analyze(img, scale=1.0, *, fast=False):
    original=img
    if not .4 <= scale <= 2:
        raise ValueError("缩放比例超出范围")
    if scale != 1:
        img = cv.resize(img, None, fx=1/scale, fy=1/scale, interpolation=cv.INTER_LINEAR)
    g = cv.cvtColor(img, cv.COLOR_BGR2GRAY)
    H, W = g.shape
    results = []

    def add(kind, label, x, y, w, h, score, value=None):
        box = tuple(round(n * scale) for n in (x, y, w, h))
        results.append(Finding(kind, label, box, score, value))

    if 1.9 < W/H < 2.6 and 43 <= H <= 70:
        s = source(g)
        if s != "来源未知":
            add("source", s, 0, 0, W, H, 0, s)

    toggle = template("战斗区-菜单开关")
    th, tw = toggle.shape
    # The battle strip stays at the lower right even with all panels hidden.
    left, top = max(0, W-260), max(0, H-320)
    context = False
    score, (u,v) = best(g[top:,left:],toggle)
    if score<.88:
        # The Tab tooltip covers the top of the icon. Locate the combined image.
        score,(u,v)=best(g[top:,left:],template("菜单悬停"))
        u+=73
        v+=21
        if left+u+tw>W or top+v+th>H:
            score=0
    if score >= .88:
        x, y = left+u, top+v
        context = W >= 850 and H >= 750 and x > .7*W and y > .6*H
        add("toggle","菜单开关",x,y,tw,th,score,context)

    # The modal blocks input even when menu icons remain visible behind it.
    notice=template("服务器维护")
    nh,nw=notice.shape
    if H>=nh and W>=nw:
        score,(u,v)=best(cv.pyrDown(g),cv.pyrDown(notice))
        if score>=.65:
            # Refine at native resolution to handle odd pixel offsets.
            left,top=max(0,2*u-4),max(0,2*v-4)
            score,(dx,dy)=best(g[top:2*v+nh+4,left:2*u+nw+4],notice)
            if score>=.76:
                add("maintenance","服务器维护",left+dx,top+dy,nw,nh,score)
                return results

    # Only battle effects follow the toggle. Panels and entries move independently.
    local = fast and context and x>=1800 and y>=1200
    anchor_x,anchor_y=(x,y) if local else (0,0)
    def locate_battle(t):
        if not local:
            return best(g,t)
        left,top,right,bottom=anchor_x-1050,anchor_y-210,W,anchor_y+80
        left,top=max(0,left),max(0,top)
        score,(u,v)=best(g[top:bottom,left:right],t)
        return score,(left+u,top+v)

    for name, key, roi in [
        ("仓库", "仓库面板", (255, 21, 369, 72)),
        ("英雄", "英雄面板", (254, 26, 367, 79)),
        ("传送门", "传送门面板", (224, 12, 407, 68)),
        ("魔方", "魔方-装备空槽", (255, 26, 372, 79)),
    ]:
        x1, y1, x2, y2 = roi
        score, (x, y) = best(g,template(key)[y1:y2, x1:x2])
        if score < .84:
            continue
        add("panel", name, x, y, x2-x1, y2-y1, score)
        if name == "仓库":
            a = template("材料仓库-一键存入")
            for label, t, dx, dy in [
                ("材料页", a[99:160,25:84], -225, 80),
                ("仓库 < 背包", a[780:836,280:510], 30, 761)
            ]:
                left, top = max(0,x+dx-35), max(0,y+dy-35)
                h,w = t.shape
                conf,(u,v) = best(g[top:top+h+70,left:left+w+70],t)
                if conf >= .87:
                    add("storage", label, left+u, top+v, w,h,conf)
        if name != "魔方":
            continue
        ox, oy = x-x1, y-y1
        if ox+65 < 0 or oy+260 < 0 or ox+565 > W or oy+690 > H:
            continue
        # A dropdown covering the grid invalidates the cell readings.
        if best(g[oy+535:oy+630, ox+65:ox+360],
                template("魔方-装备空槽")[569:600, 150:277])[0] < .78:
            continue
        sx, sy = ox+68, oy+628
        s = source(g[sy:sy+61, sx:sx+127])
        add("source", s, sx, sy, 127, 61, 0, s)
        icon = g[oy+538:oy+624, ox+70:ox+150]
        match = fill_type(icon)
        if match:
            typ, conf = match
            add("type", typ, ox+70, oy+538, 80, 86, conf, typ)
        slots = []
        for row in range(3):
            for col in range(3):
                xx, yy = ox+234+80*col, oy+309+80*row
                cell = g[yy-22:yy+22, xx-22:xx+22]
                mu, std = cell.mean(), cell.std()
                # Dark icons can look like empty cells. The Lv. label is
                # independent of the icon and moves slightly in the center.
                level,(dx,dy)=best(g[yy:yy+34,xx-34:xx+2],
                                   template("魔方-装备不足")[314:332,203:228])
                if level>=.68 and 3<=dx<=9 and 6<=dy<=10:
                    v=1
                elif mu<25 and std<12:
                    v=0
                elif mu>45 and std>12:
                    v=1
                else:
                    v=None
                slots.append(v)
                add("cell", "", xx-32, yy-32, 64, 64, 0, v)
        button = img[oy+556:oy+615, ox+375:ox+550].astype(np.int16)
        blue = bool(((button[:,:,0]-button[:,:,2]) > 45).mean() > .35)
        n = None if None in slots else sum(slots)
        status = "格子未知 · 第 "+",".join(str(i+1) for i,s in enumerate(slots) if s is None)+" 格"
        if n is not None:
            status = f"{n}/9"
            if n == 1 and slots[4]:
                status += " · 中心单件，可能是成品"
            elif n == 9 and blue:
                status += " · 合成按钮蓝色"
            elif 0 < n < 9 and not blue:
                status += " · 未填满"
        add("cube", status, ox+367, oy+548, 188, 72, 0, n)

    for name in ("仓库入口", "魔方入口", "传送门入口"):
        t = template(name)
        score,(x,y)=best(g,t)
        if score >= .85:
            add("entry", name, x,y,t.shape[1],t.shape[0],score)

    full = template("宝箱-橙色满包")[17:58,15:98]
    if H >= 41 and W >= 83:
        fx,fy=(anchor_x-1050,anchor_y-210) if local else (0,0)
        m = cv.matchTemplate(g[fy:,fx:], full, cv.TM_CCOEFF_NORMED)
        for _ in range(3):
            _, score, _, (x,y) = cv.minMaxLoc(m)
            if score < .85:
                break
            add("full", "INVEN FULL · 检查背包", x+fx,y+fy,83,41,score)
            m[max(0,y-40):y+41, max(0,x-82):x+83] = -1

    score,(x,y) = locate_battle(template("宝箱-点击后")[1:47,28:88])
    if score >= .86:
        add("animation","开箱特效 · 数量未知",x,y,60,46,score)
    for key, name, dx, dy in [
        ("宝箱-橙色","橙",3,50), ("宝箱-蓝色","蓝",4,53),
        ("宝箱-浅色","浅",1,52), ("宝箱-浅色备用","浅",2,49),
        ("宝箱-瘟疫","瘟疫",4,51), ("宝箱-资源","资源",4,51)
    ]:
        t = template(key)[7:49,28:86]
        score, (x,y) = locate_battle(t)
        if score < .84:
            continue
        if name=="资源":
            # The in-battle progress HUD repeats this icon without a chest card.
            card=g[max(0,y-10):y+76,max(0,x-32):x+93]
            if best(card,template(key)[3:79,4:116])[0]<.78:
                continue
        if any(i.kind in ("animation","full") and abs(i.box[0]/scale-x)<65
               and abs(i.box[1]/scale-y)<46 for i in results):
            continue
        cells = []
        for r in range(2):
            for c in range(5):
                px, py = x+dx+c*14, y+dy+r*12
                patch = g[py-1:py+2, px-1:px+2]
                if patch.size != 9 or patch.std() > 35:
                    cells.append(None)
                else:
                    cells.append(1 if patch.mean()<112 else 0 if patch.mean()>155 else None)
        count = None if None in cells else sum(cells)
        label = name+("宝箱" if name in ("瘟疫","资源") else "色宝箱")
        add("chest", label+" · "+("数量未知" if count is None else f"{count} 件"),
            x,y,68,70,score,count)
    if local and (not any(i.kind=="entry" for i in results)
                  or not any(i.kind=="panel" for i in results)):
        return analyze(original,scale)
    return results


def advice(items,expected=BAG_ONLY):
    if any(i.kind=="maintenance" for i in items):
        return "服务器维护 · 暂不可挂机"
    actual = next((i.value for i in items if i.kind=="source"),None)
    if actual is not None and actual not in (BAG_ONLY,BAG_STORE):
        return "停止合成 · 未识别魔方来源按钮"
    if actual and actual!=expected:
        return f"当前为{actual}，任务目标为{expected}，空槽时切换"
    if (any(i.kind=="toggle" and i.value for i in items)
            and not any(i.kind in ("panel","entry","cube","storage","source") for i in items)):
        return "未检测到面板 · 若菜单已收起，请点击战斗区右下角的菜单开关展开"
    if any(i.kind=="full" for i in items):
        return "检查背包 · 暂不判断是否需要合成"
    if any(i.kind=="animation" for i in items):
        return "等待开箱特效结束"
    if any(i.kind=="cube" for i in items):
        return "核对九宫格 · 不执行填充或合成"
    if any(i.kind=="chest" for i in items):
        return "观察开箱 · 等待数量变化"
    return "等待可识别的游戏画面"
