"""TBH control panel. Live actions require explicit arming for each session."""
import ctypes
import time
import logging
import os
import sys
import json
from dataclasses import asdict
from .scheduler import delay_ms,wake_reason
from .history import History
from .pages import Pages
from .support import Preferences, Recovery
from . import updates
from .panel_help import PanelHelp
from .presets import Presets, parse_options
from datetime import datetime
from types import SimpleNamespace
from .tray import Tray
from logging.handlers import RotatingFileHandler
from math import ceil
import tkinter as tk
from tkinter import filedialog, simpledialog
import customtkinter as ui
import copy
from collections import deque
import win32api
import win32gui
import win32con
from . import controls
from .automation import Engine, Settings, View
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageDraw, ImageTk
import cv2 as cv
import numpy as np
from .vision import analyze, read, advice, IMAGES, template, best
from .vision import detect_scale, SCALE_STEPS, FILL_TYPES, BAG_ONLY, BAG_STORE

OBSERVE_INTERVAL = 5.0
log = logging.getLogger("monitor")
DATA_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "TBH-guaji"
ERROR_DIR = DATA_DIR / "errors"
VERSION="0.15.3"
SCALES=["自动"]+[f"{n}%" for n in SCALE_STEPS]


def preferences(settings=None,scale="100%",profile=None):
    path=DATA_DIR/"settings.json"
    defaults=Settings(store=True,gear=True)
    try:
        if settings is not None:
            DATA_DIR.mkdir(parents=True,exist_ok=True)
            tmp=path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(options=asdict(settings),scale=scale,profile=profile)),encoding="utf8")
            tmp.replace(path)
            return
        data=json.loads(path.read_text(encoding="utf8"))
        options=data["options"]
        if isinstance(options,dict):
            options.setdefault("smart",False)
            options.setdefault("quiet",False)
        if data["scale"] not in SCALES:
            raise ValueError("配置无效")
        return parse_options(options),data["scale"]
    except FileNotFoundError:
        pass
    except (OSError,ValueError,KeyError,TypeError):
        log.warning("无法读写设置",exc_info=True)
    return defaults,"自动"


def save_error(reason, info, items, scale, state):
    """Persist only game renders. The foreground fallback can contain desktop pixels."""
    try:
        ERROR_DIR.mkdir(parents=True, exist_ok=True)
        base = ERROR_DIR / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        notes = [reason, f"状态 {state} · 缩放 {scale:.0%}",
                 "识别 " + ", ".join(i.label for i in items if i.label),
                 "九宫格 " + str([i.value for i in items if i.kind=="cell"])]
        try:
            if info and info.get("mode")=="窗口采集":
                raw = info["raw"]
                hwnd,x,y,w,h = info["window"]
                notes.append("报错原帧 " + info["stamp"])
            else:
                hwnd,x,y,w,h = target()
                raw = window_frame(hwnd,w,h)
                if raw[::8,::8].std()<3:
                    raise RuntimeError("游戏画面为空")
                notes.append("报错后补采游戏窗口")
            mx,my = win32api.GetCursorPos()
            notes.append(f"游戏内鼠标位置 ({mx-x}, {my-y})")
            ok, data = cv.imencode(".png", raw, [cv.IMWRITE_PNG_COMPRESSION, 2])
            if not ok:
                raise RuntimeError("PNG 编码失败")
            base.with_suffix(".png").write_bytes(data.tobytes())
            log.info("报错截图 %s", base.with_suffix(".png"))
        except Exception as exc:
            notes.append(f"截图失败 {exc}")
            log.warning("无法保存游戏截图 %s", exc)
        base.with_suffix(".txt").write_text("\n".join(notes), encoding="utf8")
        log.info("诊断记录 %s", base.with_suffix(".txt"))
    except Exception:
        log.exception("保存诊断记录失败")


def game_handle():
    import win32gui as win
    found = []
    def visit(h, _):
        if win.IsWindowVisible(h) and win.GetWindowText(h).strip().lower()=="taskbarhero":
            found.append(h)
    win.EnumWindows(visit, None)
    if len(found)!=1:
        raise RuntimeError("需要一个已打开的 TaskBarHero 窗口")
    return found[0]


def target():
    import win32gui as win
    h=game_handle()
    if win.IsIconic(h):
        raise controls.Inactive("游戏已最小化 · 等待恢复")
    x,y = win.ClientToScreen(h,(0,0))
    _,_,w,height = win.GetClientRect(h)
    if min(w,height)<60:
        raise RuntimeError("游戏窗口过小")
    return h,x,y,w,height


def price_frame():
    hwnd,_,_,w,h=target()
    return window_frame(hwnd,w,h)


def window_frame(hwnd,w,h):
    import win32gui as win
    import win32ui
    from ctypes import wintypes
    render = ctypes.windll.user32.PrintWindow
    render.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    create = ctypes.windll.gdi32.CreateDCW
    create.restype = wintypes.HDC
    src = win32ui.CreateDCFromHandle(create("DISPLAY",None,None,None))
    mem = src.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    try:
        bitmap.CreateCompatibleBitmap(src,w,h)
        old = mem.SelectObject(bitmap)
        try:
            mem.FillSolidRect((0,0,w,h),0)
            if not render(hwnd,mem.GetSafeHdc(),3):
                raise RuntimeError("窗口没有返回画面")
            data=np.frombuffer(bitmap.GetBitmapBits(True),np.uint8)
            return data.reshape(h,w,4)[:,:,:3].copy()
        finally:
            mem.SelectObject(old)
    finally:
        mem.DeleteDC()
        src.DeleteDC()
        win.DeleteObject(bitmap.GetHandle())


class CaptureFailure(RuntimeError):
    pass


def fetch(path, scale,fast=False,hint=1.0):
    if path:
        frame = read(path)
    else:
        import win32gui as win
        before = target()
        hwnd,x,y,w,h = before
        try:
            frame=window_frame(hwnd,w,h)
            if frame[::8,::8].std()<3:
                raise RuntimeError("窗口画面为空")
            mode="窗口采集"
        except Exception as exc:
            if win.GetForegroundWindow()!=hwnd:
                raise controls.Inactive(f"后台采集失败 · {exc}") from exc
            import mss
            with mss.mss() as capture:
                frame = np.asarray(capture.grab((x,y,x+w,y+h)))[:,:,:3].copy()
            mode="前台采集"
            if win.GetForegroundWindow()!=hwnd:
                raise controls.Inactive("前台已变化，等待下一次采集")
        if target()!=before:
            raise controls.Inactive("窗口已变化 · 重新定位中")
    automatic=scale is None
    if automatic:
        scale=detect_scale(frame,hint)
        if scale is None and not path:
            raise CaptureFailure("未定位菜单开关，等待重新校准或手动选择缩放")
        scale=scale or 1.0
    findings = analyze(frame,scale,fast=fast)
    if automatic and not path and not any(i.kind=="toggle" and i.value for i in findings):
        raise CaptureFailure("缩放未通过战斗区复核，等待重新校准")
    if not path and target()!=before:
        raise controls.Inactive("前台窗口已变化")
    info={"raw":frame,"scale":scale}
    if not path:
        info.update(mode=mode,window=before,stamp=time.strftime("%H:%M:%S"))
    return SimpleNamespace(info=info),findings


def render_preview(info,findings,expected=BAG_ONLY):
    pic=Image.fromarray(cv.cvtColor(info["raw"],cv.COLOR_BGR2RGB))
    if "window" in info:
        pic.info["window"]=info["window"]
    draw = ImageDraw.Draw(pic)
    for i in findings:
        x,y,w,h = i.box
        color = "#38e4c1"
        if i.kind=="cell" and i.value==0:
            color="#a0a9b1"
        if i.kind=="full" or (i.kind=="source" and i.value!=expected) or (i.kind=="cell" and i.value is None):
            color="#ff795e"
        draw.rectangle((x,y,x+w-1,y+h-1),outline=color,width=3)
    return pic


def opening_feedback(window,point,scale,original):
    """Only inspect a small patch of the clicked chest during the opening animation."""
    hwnd,_,_,w,h=window
    x,y=point
    def crop(frame):
        a,b=round(56*scale),round(35*scale)
        patch=frame[max(0,y-b):y+b,max(0,x-a):x+a]
        return cv.resize(cv.cvtColor(patch,cv.COLOR_BGR2GRAY),(112,70))
    prev=crop(original)
    t=template("chest-open-lid")
    peak=0
    for _ in range(7):
        time.sleep(.065)
        if win32gui.GetForegroundWindow()!=hwnd or controls.stop_key():
            break
        img=crop(window_frame(hwnd,w,h))
        score=best(img,t)[0]
        peak=max(peak,score)
        if best(img,template("宝箱-橙色满包")[17:58,15:98])[0]>.84:
            return False
        if score>.78 and np.mean(cv.absdiff(img,prev))>14:
            log.info("检测到开盖动画 %.3f",score)
            return True
    log.info("开盖模板峰值 %.3f",peak)
    return False


def switch_game_window(hwnd):
    ctypes.windll.user32.SwitchToThisWindow(ctypes.c_void_p(hwnd),True)


def settings_from_flags(flags):
    data={k:v.get() for k,v in flags.items()}
    value=data.get("plague_threshold","")
    data["plague_threshold"]=-1 if value=="" else int(value)
    return Settings(**data)


class Session:
    def __init__(self,settings,manual=False,boxes_only=False,*,once=False):
        self.engine=Engine(settings,manual,boxes_only,once=once)
        self.recovery=Recovery()
        self.checkpoint=None
        self.progress=False
        self.retry_until=0
        self.waiting_for_focus=False
        self.focus_requested=None
        self.focus_switched=False
        self.started_at=time.monotonic()
        self.quiet=controls.QuietInput() if settings.quiet and not (manual or boxes_only or once) else None
        self.scale=None
        self.bound=None
        self.cursor=None
        self.waiting=True
        self.feedback=None
        self.settle_until=0.
        self.skips=0
        self.pause_until=0.
        self.pause_length=0.
        self.note="请切回游戏，F8 停止"

    def suspend(self,reason):
        if self.quiet:
            self.quiet.release()
        self.waiting=True
        self.note=str(reason)
        self.pause_until=self.pause_length=0.

    def park_pointer(self,v):
        """Move off the control without sending another click or moving over other apps."""
        hwnd,left,top,width,height=self.bound
        points=[]
        for name in ("英雄","魔方","传送门","仓库"):
            title=v.find("panel",name)
            if title:
                x,y,w,h=title.box
                points.append((x+w//2,y+h//2))
        toggle=v.find("toggle")
        if toggle and toggle.value:
            # Non-interactive ground under the battle, away from chests and map buttons.
            x,y,w,h=toggle.box
            points.extend((x+w//2-round(dx*v.scale),y+h//2+round(185*v.scale))
                          for dx in (250,400))
        for x,y in points:
            if not (0<=x<width and 0<=y<height):
                continue
            dest=(left+x,top+y)
            if dest==self.cursor or win32gui.WindowFromPoint(dest)!=hwnd:
                continue
            controls.ensure_front(self.bound,target)
            if self.quiet:
                self.quiet.check()
            if not self.pointer_ready():
                return False
            win32api.SetCursorPos(dest)
            self.cursor=dest
            if self.quiet:
                self.quiet.own_input()
            self.settle_until=time.monotonic()+.30
            return True
        return False

    def pointer_ready(self,expected=None):
        pos=win32api.GetCursorPos()
        anchor=self.cursor if expected is None else expected
        now=time.monotonic()
        if pos!=anchor or expected is not None:
            if self.quiet:
                self.quiet.release()
            distance=max(abs(a-b) for a,b in zip(pos,anchor))
            self.pause_length=max(self.pause_length,.5 if distance<=8 else 2.)
            self.pause_until=now+self.pause_length
            self.cursor=pos
        if now<self.pause_until:
            self.note="鼠标移动 · 静止后自动继续，F8 停止"
            return False
        self.pause_until=self.pause_length=0.
        return True

    def process(self,pic,items,scale):
        e=self.engine
        window=pic.info["window"]
        if win32gui.GetForegroundWindow()!=window[0]:
            return self.suspend("等待游戏回到前台")
        if not self.bound:
            self.bound=window
            self.scale=scale
            self.cursor=win32api.GetCursorPos()
        if window!=self.bound or scale!=self.scale:
            if window[0]!=self.bound[0]:
                return e.halt("游戏窗口已更换")
            self.bound=window
            self.scale=scale
            return self.suspend("游戏位置或缩放改变，重新定位")
        controls.ensure_front(window,target)
        if self.quiet:
            self.quiet.check()
        if not self.pointer_ready():
            return
        self.waiting=False
        before=copy.deepcopy(e)
        v=View(pic.info["raw"],items,scale)
        # A user may already have hovered the source before the session started.
        source=v.find("source")
        if source and source.value=="来源未知":
            x,y,w,h=source.box
            cx,cy=self.cursor
            if (x<=cx-window[1]<x+w and y<=cy-window[2]<y+h):
                if self.park_pointer(v):
                    self.note="等待来源提示消失，重新识别"
                    return
                if self.pause_until:
                    return
        planned_at=time.monotonic()
        # Preserve pre-decision state, including any input awaiting verification.
        self.checkpoint=before
        a=e.step(v,planned_at)
        self.progress=(before.pending is not None and e.pending is None or
                       e.rounds>before.rounds or e.returned>before.returned or
                       e.message.startswith(("3-10 连刷中","瘟疫之地战斗中")))
        self.note=e.message
        if v.origin and e.grid_waits==2:
            self.park_pointer(v)
        if a:
            self.note="复核 · "+a.label
            return a,before,planned_at

    def commit(self,pic,items,scale,planned):
        a,previous,planned_at=planned
        self.checkpoint=previous
        raw=pic.info["raw"]
        v=View(raw,items,scale)
        if pic.info["window"]!=self.bound or scale!=self.scale:
            self.engine=previous
            return self.suspend("游戏已移动，重新定位")
        controls.ensure_front(self.bound,target)
        if self.quiet:
            self.quiet.check()
        if not self.pointer_ready():
            self.engine=previous
            return
        # Use fresh pixels with the original round clock.
        if copy.deepcopy(previous).step(v,planned_at)!=a:
            self.engine=previous
            if a.key in ("key_tab","key_scroll","sanctuary_enter","dungeon_tab","open","boss","scroll","focus_map","仓库","tab","store","魔方","传送门"):
                self.note="画面变化，重新观察"
                return
            return self.engine.halt("复核时画面发生变化，取消点击")
        try:
            self.cursor=controls.click(self.bound,a,raw,target,self.cursor,self.quiet)
        except controls.PointerMoved as moved:
            self.engine=previous
            self.pointer_ready(moved.expected)
            return
        except controls.FrameChanged:
            self.engine=previous
            if self.skips>=2:
                raise
            self.skips+=1
            self.note="画面变化，重新观察"
            return
        # From here the input has been sent. Never roll it back if parking is interrupted.
        self.checkpoint=None
        self.engine.sent(a,v)
        self.skips=0
        if a.key=="open":
            self.feedback=(self.bound,a.point,scale,raw)
        self.note=self.engine.message
        log.info("%s %s %s",{"scroll":"滚轮","key_scroll":"滚轮"}.get(a.key,"点击"),a.label,a.point)
        # Allow the dropdown to close and the game to process the button release.
        # Keep the pointer over the level until the game consumes the wheel.
        time.sleep({"scroll":.35,"key_scroll":.35,"key_tab":.20,"select":.20}.get(a.key,.05))
        self.park_pointer(v)


def shortcut_session(key,*,use_warehouse=False):
    if key not in (1,2,3,4):
        raise ValueError("未知快捷键")
    cfg=Settings(store=key==2,gear=key==3,jewels=key==4,
                 use_warehouse=use_warehouse and key in (3,4))
    return Session(cfg,manual=key!=1,boxes_only=key==1)


BG="#101115"
PANEL="#1b1d23"
CARD="#2a2d36"
TEXT="#f4f3f0"
SOFT="#a2a7b5"
ACCENT="#64d9b1"
GOLD="#ffbf56"
RED="#ff8587"
FONT="Microsoft YaHei UI"


def running_mode(engine):
    if engine.loot_guard:
        return "持续开箱 · 地图暂停" if engine.loot_guard=="map" else "仅开箱中"
    if engine.sanctuary_active:
        return "资源圣所"
    if engine.boxes_only:
        return "单独开箱中"
    if engine.manual or engine.once:
        return "单轮整理中"
    if engine.plague_phase in ("entering","active","return","check"):
        return "瘟疫之地"
    return "3-10 连刷中" if engine.boss_active else "正在挂机"


def waiting_mode(reason):
    if "键鼠空闲" in reason or "手动操作" in reason:
        return "等待键鼠空闲"
    if "前台" in reason or "最小化" in reason:
        return "等待游戏窗口"
    return "已暂停"


class Monitor:
    def __init__(self,root):
        self.root=root
        ui.set_appearance_mode("dark")
        root.title("TBH  ·  挂机助手  "+VERSION)
        dpi=ctypes.windll.user32.GetDpiForWindow(root.winfo_id())/96 or 1
        sw,sh=root.winfo_screenwidth()/dpi,root.winfo_screenheight()/dpi
        width,height=min(1110,int(sw-40)),min(704,int(sh-85))
        root.geometry(f"{width}x{height}+{max(0,int((sw-width)*dpi/2))}+{max(0,int((sh-height)*dpi/2-25))}")
        root.minsize(990,580)
        root.configure(fg_color=BG)
        self.worker=ThreadPoolExecutor(max_workers=1)
        self.history=History(DATA_DIR)
        self.pages=Pages(root,self.history,price_frame)
        self.support_path=DATA_DIR/"support.json"
        self.prefs=Preferences.load(self.support_path)
        self.release=None
        self.job=None
        self.update_status="未检查更新"
        self.current=self.pic=self.session=self.planned=None
        self.epoch=self.frames=0
        self.live=False
        self.files=sorted(IMAGES.glob("*.png"))
        self.events=deque(maxlen=8)
        self.debug=tk.BooleanVar(value=False)
        self.tray=Tray(root)
        self.preview=None
        saved,scale=preferences()
        self.presets=Presets(DATA_DIR,saved)
        self.loading=False
        try:
            preferred=json.loads((DATA_DIR/"settings.json").read_text(encoding="utf8")).get("profile")
        except (OSError,ValueError,AttributeError):
            preferred=None
        self.profile=tk.StringVar(value=self.presets.match(saved,preferred if isinstance(preferred,str) else None))
        self.scale=tk.StringVar(value=scale)
        self.flags={key:tk.StringVar(value="" if value==-1 else str(value)) if key=="plague_threshold" else (tk.IntVar if key=="interval" else tk.BooleanVar)(value=value)
                    for key,value in asdict(saved).items()}
        for var in [self.scale,*self.flags.values()]:
            var.trace_add("write",self.settings_changed)
        self.labels={}
        self.options=[]

        def frame(parent,color=PANEL,radius=14,**kw):
            return ui.CTkFrame(parent,fg_color=color,corner_radius=radius,**kw)

        def label(parent,text="",size=13,color=TEXT,bold=False,key=None,**kw):
            obj=ui.CTkLabel(parent,text=text,font=(FONT,size,"bold" if bold else "normal"),
                            text_color=color,anchor="w",justify="left",height=size+7,**kw)
            if key:
                self.labels[key]=obj
            return obj

        def button(parent,title,fn,width=90,height=32,bg=CARD,fg=TEXT,hover="#383c47"):
            return ui.CTkButton(parent,text=title,command=fn,width=width,height=height,
                corner_radius=8,fg_color=bg,text_color=fg,hover_color=hover,
                font=(FONT,14 if height>36 else 13,"bold" if height>36 else "normal"))

        head=frame(root,BG)
        head.pack(fill="x",padx=23,pady=(17,15))
        logo=Image.open(IMAGES/"魔方入口.png").convert("RGBA")
        logo.putalpha(Image.eval(logo.convert("L"),lambda v: 0 if v<38 else 255))
        self.logo=ui.CTkImage(logo,size=(37,37))
        ui.CTkLabel(head,image=self.logo,text="").pack(side="left")
        self.icon=ImageTk.PhotoImage(logo)
        root.after(300,lambda:root.iconphoto(True,self.icon))
        label(head,"TBH 挂机助手",20,TEXT,True).pack(side="left",padx=(10,14))
        label(head,"",14,ACCENT,True,"badge",fg_color="#232b2c",corner_radius=7,
              padx=10,pady=3).pack(side="left")
        button(head,"停止   F8",self.stop,96,34,"#39262b",RED,"#552e36").pack(side="right")
        button(head,"定时观察",lambda:self.start(None),94,34).pack(side="right",padx=10)
        self.settings_button=button(head,"设置与更新",self.support,88,34)
        self.settings_button.pack(side="right",padx=(8,0))
        button(head,"收至托盘",self.minimize,90,34).pack(side="right")
        ui.CTkSwitch(head,text="调试预览",font=(FONT,13),width=108,variable=self.debug,
                     command=self.toggle_preview,progress_color=GOLD,button_color=TEXT,
                     switch_width=34,switch_height=18).pack(side="right",padx=13)

        main=frame(root,BG)
        main.pack(expand=True,fill="both",padx=22,pady=(0,18))
        side=frame(main,width=448)
        side.pack(side="right",fill="y",padx=(14,0))
        side.pack_propagate(False)
        self.help=PanelHelp(root)

        def row():
            line=frame(side,radius=0,height=1)
            line.pack(fill="x",padx=18,expand=True)
            return line

        def divider():
            tk.Frame(side,bg="#393c46",height=1).pack(fill="x",padx=18)

        def heading(title,note):
            line=row()
            label(line,title,16,TEXT,True).pack(side="left")
            label(line,note,12,SOFT).pack(side="right")

        def switch(parent,key,title):
            opt=ui.CTkSwitch(parent,text=title,variable=self.flags[key],width=100,
                            font=(FONT,14,"bold"),switch_width=35,switch_height=19,
                            progress_color=GOLD,fg_color="#494d59",button_color=TEXT)
            opt.pack(side="left")
            self.options.append(opt)
            self.help.icon(parent,title).pack(side="left",padx=2)

        title=row()
        label(title,"挂机方案",16,TEXT,True).pack(side="left")
        self.help.icon(title,"挂机方案").pack(side="left",padx=(3,0))
        self.picker=ui.CTkComboBox(title,variable=self.profile,values=list(self.presets.entries()),
                state="readonly",command=self.apply_profile,width=200,height=32,font=(FONT,13),
                fg_color=CARD,border_width=0,button_color=CARD)
        self.picker.pack(side="left",padx=16,expand=True,fill="x")
        self.manage=button(title,"方案管理",self.manage_profiles,94,32)
        self.manage.pack(side="right")
        self.options.append(self.manage)
        divider()
        heading("开箱与整理","先右键全开，满包或清箱后整理")
        storage=row()
        switch(storage,"store","存入材料")
        store_note=label(storage,"",12,SOFT)
        store_note.pack(side="right")

        def explain_storage(*_):
            if self.flags["store"].get() and self.flags["materials"].get():
                text="先存仓库，存入的材料也可能被合成" if self.flags["use_warehouse"].get() else "先存仓库，只合成背包剩余材料"
                store_note.configure(text=text,text_color=GOLD)
            else:
                store_note.configure(text="满包时优先存入材料仓库",text_color=SOFT)

        for key in ("store","materials","use_warehouse"):
            self.flags[key].trace_add("write",explain_storage)
        explain_storage()
        tasks=row()
        label(tasks,"魔方填充",14,TEXT,True).grid(row=0,column=0,sticky="w")
        self.help.icon(tasks,"魔方填充").grid(row=0,column=1,padx=(3,14))
        for i,(key,name,_,_) in enumerate(FILL_TYPES):
            opt=ui.CTkCheckBox(tasks,text=name,variable=self.flags[key],width=96,
                checkbox_width=18,checkbox_height=18,corner_radius=5,border_width=1,
                font=(FONT,14,"bold"),fg_color=GOLD,hover_color="#846331",
                checkmark_color=BG,border_color=SOFT,text_color=TEXT)
            opt.grid(row=i//3,column=2+i%3,sticky="w",padx=3,pady=3)
            self.options.append(opt)
        source_row=row()
        label(source_row,"物品来源",14,TEXT,True).pack(side="left")
        self.help.icon(source_row,"物品来源").pack(side="left",padx=(3,12))
        self.source_buttons={}
        for use_store,title in ((False,BAG_ONLY),(True,BAG_STORE)):
            opt=button(source_row,title,lambda value=use_store:self.flags["use_warehouse"].set(value),109 if use_store else 80,30)
            opt.pack(side="left",padx=2)
            self.source_buttons[use_store]=opt
            self.options.append(opt)
        self.source_note=label(source_row,"",12,SOFT,True)
        self.source_note.pack(side="right")
        self.flags["use_warehouse"].trace_add("write",self.sync_source)
        self.sync_source()
        divider()
        heading("挂机设置","单轮整理不使用以下设置")
        timing=row()
        label(timing,"回合间隔",14,SOFT).pack(side="left")
        self.help.icon(timing,"回合间隔").pack(side="left",padx=(3,10))
        intervals=frame(timing,BG,7)
        intervals.pack(side="right",fill="x",expand=True)
        self.interval_buttons={}
        for minutes in (5,10,20,None):
            opt=button(intervals,f"{minutes} 分钟" if minutes else "自定义",
                       lambda n=minutes:self.choose_interval(n),72,32,BG)
            opt.pack(side="left",fill="x",expand=True,padx=1,pady=2)
            self.interval_buttons[minutes]=opt
            self.options.append(opt)
        self.flags["interval"].trace_add("write",self.sync_interval)
        self.sync_interval()
        modes=row()
        switch(modes,"smart","智能调度")
        quiet=frame(modes,radius=0,width=190,height=28)
        quiet.pack(side="right")
        quiet.pack_propagate(False)
        switch(quiet,"quiet","低打扰")
        divider()
        sanctuary=row()
        switch(sanctuary,"sanctuary","资源圣所")
        label(sanctuary,"独立连刷 · 每场开箱存材料，不合成",13,SOFT).pack(side="right")
        plague=row()
        switch(plague,"plague","瘟疫之地")
        label(plague,"时进入 · 留空不限",13,SOFT).pack(side="right")
        threshold=ui.CTkEntry(plague,width=62,height=28,justify="center",
            textvariable=self.flags["plague_threshold"],validate="key",
            validatecommand=(self.root.register(lambda s: not s or
                (len(s)<=3 and s.isascii() and s.isdigit() and int(s)<=499)),"%P"))
        threshold.pack(side="right",padx=6)
        self.options.append(threshold)
        label(plague,"污染度高于",13,TEXT).pack(side="right")
        boss=row()
        switch(boss,"boss","3-10 首领连刷")
        label(boss,"会用尽可用钥匙",13,"#ffb395").pack(side="right")
        label(row(),"F8 只停止助手，游戏仍可能继续消耗钥匙。",13,SOFT).pack(side="left")
        divider()
        actions=row()
        for manual,title,caption in [(False,"开始挂机","按方案循环执行"),(True,"立即整理一轮","完成即停，不进 3-10")]:
            group=frame(actions,radius=0)
            group.pack(side="left",expand=True)
            colors=(CARD,TEXT,"#383c47") if manual else (GOLD,"#241907","#ffd182")
            btn=button(group,title,lambda once=manual:self.arm(once),164,44,*colors)
            btn.grid(row=0,column=0)
            self.help.icon(group,title).grid(row=0,column=1,padx=(4,0))
            label(group,caption,12,SOFT).grid(row=1,column=0,pady=(5,0))
            if manual:
                self.clean=btn
            else:
                self.go=btn

        self.banner=frame(main)
        self.banner.pack(fill="x",pady=(0,12))
        self.rail=frame(self.banner,ACCENT,3,width=6,height=1)
        self.rail.pack(side="left",fill="y",padx=(10,0),pady=12)
        self.timer_box=frame(self.banner,"transparent")
        label(self.timer_box,"下轮倒计时",12,SOFT,key="clock_title").pack(anchor="e")
        label(self.timer_box,"--:--",25,GOLD,True,"timer").pack(anchor="e")
        self.activity=frame(self.banner,"transparent")
        self.activity.pack(side="left",padx=14,pady=11,fill="x",expand=True)
        label(self.activity,"",23,ACCENT,True,"mode").pack(fill="x")
        label(self.activity,"",14,TEXT,key="status",wraplength=345).pack(fill="x",pady=(3,0))
        label(self.activity,"",12,SOFT,key="stamp").pack(fill="x",pady=(4,0))
        metrics=frame(main)
        metrics.pack(fill="x",pady=(0,12))
        for j,(k,title) in enumerate([("boxes","宝箱待领"),("storage","材料仓库"),("bag","魔方来源"),("grid","合成槽")]):
            metrics.columnconfigure(j,weight=1,uniform="card")
            cell=frame(metrics)
            cell.grid(row=0,column=j,sticky="ew",padx=17,pady=11)
            label(cell,title,12,SOFT).pack(fill="x")
            label(cell,"—",17,TEXT,True,k).pack(fill="x",pady=(2,0))
            if j:
                frame(metrics,CARD,0,width=1,height=36).grid(row=0,column=j,sticky="w")
        stats=frame(main)
        stats.pack(fill="x",pady=(0,12))
        summary_stats=frame(stats,radius=0)
        summary_stats.pack(side="left",padx=16,pady=10,expand=True,fill="x")
        label(summary_stats,"本次运行",15,TEXT,True).pack(anchor="w")
        label(summary_stats,"",12,SOFT,key="details",wraplength=192).pack(anchor="w",pady=(4,0))
        for key,name in [("fused","合成"),("deposits","存入变化 / 尝试"),("opened","开箱")]:
            cell=frame(stats,radius=0)
            cell.pack(side="right",expand=True,padx=8,pady=9)
            label(cell,name,12,SOFT).pack()
            label(cell,"0",18,GOLD,True,key).pack()
        preview=frame(main)
        preview.pack(expand=True,fill="both")
        tools=frame(preview)
        tools.pack(fill="x",padx=15,pady=(12,10))
        label(tools,"运行记录",15,TEXT,True,"section").pack(side="left")
        self.records=frame(preview)
        label(preview,"游戏前台空闲时按 Ctrl + Alt + 数字    1 开箱    2 存材料    3 合装备    4 合饰品",12,SOFT).pack(side="bottom",pady=(0,8))
        self.records.pack(fill="both",expand=True,padx=17,pady=(0,10))
        for i in range(self.events.maxlen):
            row=frame(self.records)
            row.pack(fill="x",pady=4)
            label(row,"",12,SOFT,key=f"time{i}",width=78).pack(side="left")
            label(row,"",13,TEXT,key=f"event{i}").pack(side="left")
        self.dropdown=ui.CTkComboBox(tools,variable=self.scale,width=72,height=29,state="readonly",
            values=SCALES,
            fg_color=CARD,button_color=CARD,border_width=0,command=lambda _:self.start(self.current))
        self.dropdown.pack(side="right")
        for page in ("自动估价","收益统计"):
            button(tools,page,lambda p=page:self.pages.open(p),76,29).pack(side="right",padx=(0,6))
        for text,fn,width in [("›",lambda:self.step(1),25),("‹",lambda:self.step(-1),25),("回放",self.open,46)]:
            button(tools,text,fn,width,29).pack(side="right",padx=(0,5))
        self.canvas=tk.Canvas(preview,bg="#0d0e11",highlightthickness=0,width=1,height=1)
        root.bind("<Unmap>",self.on_minimize,add="+")
        self.canvas.bind("<Configure>",lambda e:self.draw())
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.bind("<F8>",lambda e:self.stop())
        root.bind("<Left>",lambda e:self.step(-1) if not self.session else None)
        root.bind("<Right>",lambda e:self.step(1) if not self.session else None)
        self.start(None)
        self.watch()
        if self.prefs.updates:
            root.after(1500,lambda:self.check_update() if self.prefs.updates else None)

    def support(self):
        import webbrowser
        from .pages import label,button
        w=getattr(self,"support_window",None)
        if w and w.winfo_exists():
            w.deiconify()
            w.lift()
            return
        w=self.support_window=ui.CTkToplevel(self.root,fg_color=BG)
        w.title("TBH · 设置与更新")
        w.geometry("570x630")
        w.minsize(490,460)
        body=ui.CTkScrollableFrame(w,fg_color=BG)
        body.pack(fill="both",expand=True,padx=16,pady=12)
        def title(text):
            label(body,text,17,TEXT,True).pack(anchor="w",pady=(12,5))
        def switch(key,text):
            var=tk.BooleanVar(master=w,value=getattr(self.prefs,key))
            def change():
                setattr(self.prefs,key,var.get())
                try:
                    self.prefs.save(self.support_path)
                except OSError:
                    self.report("设置仅本次生效，无法写入本机配置",RED)
            ui.CTkSwitch(body,text=text,variable=var,command=change,font=(FONT,13),
                         progress_color=ACCENT).pack(anchor="w",pady=4)
        title("状态显示")
        switch("status_strip","任务收至托盘时，在屏幕顶部显示状态和倒计时")
        title("故障恢复")
        switch("recover","任务报错后自动重试")
        row=ui.CTkFrame(body,fg_color="transparent")
        row.pack(anchor="w",fill="x",pady=4)
        label(row,"最多重试").pack(side="left")
        limit=tk.StringVar(master=w,value=str(self.prefs.retry_limit))
        entry=ui.CTkEntry(row,width=82,height=30,textvariable=limit,font=(FONT,14))
        entry.pack(side="left",padx=8)
        label(row,"次").pack(side="left")
        hint=label(row,"0 表示不重试",12)
        hint.pack(side="left",padx=10)
        def save_limit(*_):
            value=limit.get().strip()
            if not (value.isascii() and value.isdecimal() and len(value)<=4):
                hint.configure(text=f"请输入 0–9999，当前 {self.prefs.retry_limit} 次",text_color=RED)
                return
            self.prefs.retry_limit=int(value)
            try:
                self.prefs.save(self.support_path)
                hint.configure(text="已保存" if int(value) else "已保存 · 不重试",text_color=ACCENT)
            except OSError:
                hint.configure(text="仅本次生效",text_color=RED)
        limit.trace_add("write",save_limit)
        label(body,"首次等 2 秒，第二次等 5 秒，之后每次等 10 秒。已点击的操作只核对结果。",12,
              wraplength=410,justify="left").pack(anchor="w")

        title("Windows 桌面通知")
        switch("notify","任务异常停止或连续三轮有宝箱却未能领取")
        switch("keys","3-10 钥匙已耗尽")
        switch("plague","瘟疫之地结束并确认返回 3-9")
        switch("hourly","每小时发送一次本次任务的收益摘要")
        title("版本与更新    v"+VERSION)
        switch("updates","启动时向 GitHub 检查正式版本")
        row=ui.CTkFrame(body,fg_color="transparent")
        row.pack(fill="x",pady=8)
        self.check_btn=button(row,"检查更新",self.check_update)
        self.check_btn.pack(side="left")
        self.download_btn=button(row,"下载并校验",self.download_update)
        self.download_btn.pack(side="left",padx=8)
        button(row,"发布页面",lambda:webbrowser.open(updates.RELEASES)).pack(side="left")
        self.update_label=label(body,"",13,ACCENT,wraplength=430,justify="left")
        self.update_label.pack(anchor="w")
        title("免责声明")
        label(body,"本工具为非官方项目。自动操作会控制鼠标，可能违反游戏规则或影响账号。合成无法撤销，连刷会消耗钥匙。请先锁定珍贵物品，核对物品来源和等级过滤。F8 只停止助手，游戏内战斗可能继续。",13,
              wraplength=430,justify="left").pack(anchor="w",pady=(0,10))
        self.notes=label(body,"",12,wraplength=430,justify="left")
        self.notes.pack(anchor="w")
        self.update_panel()
        w.after(100,w.lift)

    def update_panel(self):
        self.settings_button.configure(text="发现新版" if self.release else "设置与更新")
        if not getattr(self,"support_window",None) or not self.support_window.winfo_exists():
            return
        self.check_btn.configure(state="disabled" if self.job else "normal")
        ready=self.release and self.release.url and not self.job and not self.session
        self.download_btn.configure(state="normal" if ready else "disabled")
        self.update_label.configure(text=self.update_status)
        self.notes.configure(text=("更新说明 · "+self.release.tag+"\n"+self.release.notes) if self.release else "")

    def download_update(self):
        if self.job or self.session or not self.release:
            return
        folder=filedialog.askdirectory(parent=self.support_window,title="选择新版保存目录")
        if folder and not self.session and not self.job:
            self.update_status="正在下载并校验 SHA256…"
            self.job=self.pages.network.submit(updates.download,self.release,folder)
            self.update_panel()
        self.poll_update(True)

    def check_update(self):
        if self.job:
            return
        self.update_status="正在连接 GitHub…"
        self.job=self.pages.network.submit(updates.latest,VERSION)
        self.update_panel()
        self.poll_update(False)

    def poll_update(self,downloading):
        if not self.job.done():
            self.root.after(300,self.poll_update,downloading)
            return
        try:
            result=self.job.result()
            if downloading:
                self.update_status="校验通过。请退出旧版后手动启动 "+str(result)
            else:
                self.release=result
                self.update_status="当前已是最新版本" if not result else "发现新版 "+result.tag
                if result and not result.url:
                    self.update_status+=" · 缺少可校验的安装包，请查看发布页面"
        except Exception as exc:
            self.update_status=("下载失败" if downloading else "检查失败")+" · "+str(exc)[:140]
            log.warning("%s",self.update_status)
        self.job=None
        self.update_panel()

    def notify(self,text):
        try:
            self.tray.notify(text)
        except Exception:
            log.warning("桌面通知失败",exc_info=True)

    def fault(self,reason):
        self.stop(reason)
        if self.prefs.notify and reason!="F8 已停止":
            self.notify("任务停止 · "+reason)

    def retry_capture(self,reason):
        s=self.session
        if reason=="F8 已停止" or not self.prefs.recover:
            return False
        limit=self.prefs.retry_limit
        delay=s.recovery.retry(limit)
        if delay is None:
            return False
        if self.planned:
            s.engine=self.planned[1]
            self.planned=None
        elif s.checkpoint is not None:
            s.engine=s.checkpoint
        s.checkpoint=None
        s.engine.halted=False
        # A restored checkpoint can be just one frame short of timeout.
        # Give each configured retry a fresh observation window.
        s.engine.plague_waits=0
        s.engine.inactive_reads=0
        s.engine.warning=None
        s.suspend(reason)
        self.history.update(s.engine,True)
        if s.engine.state=="rest":
            s.engine.next_probe=0
        s.retry_until=time.monotonic()+delay/1000
        self.show("mode","等待重试",GOLD)
        self.show("clock_title",f"重试 {s.recovery.attempts}/{limit}")
        self.show("timer",f"{delay//1000} 秒")
        self.report(f"重试 {s.recovery.attempts}/{limit} · {reason}",GOLD)
        self.root.after(delay,self.request,self.epoch)
        return True

    def expected_source(self):
        if self.session:
            return self.session.engine.settings.source
        return BAG_STORE if self.flags["use_warehouse"].get() else BAG_ONLY

    def sync_source(self,*_):
        enabled=self.flags["use_warehouse"].get()
        for use_store,opt in self.source_buttons.items():
            active=enabled==use_store
            bg,fg=("#512e32",RED) if use_store else ("#494032",GOLD)
            opt.configure(fg_color=bg if active else BG,text_color=fg if active else SOFT,
                          hover_color=bg if active else CARD)
        self.source_note.configure(text="会消耗仓库物品" if enabled else "合成不可撤销",
                                   text_color=RED if enabled else SOFT)

    def sync_interval(self,*_):
        minutes=self.flags["interval"].get()
        selected=minutes if minutes in self.interval_buttons else None
        for value,opt in self.interval_buttons.items():
            active=value==selected
            opt.configure(fg_color="#494032" if active else BG,
                          text_color=GOLD if active else TEXT,
                          hover_color="#57492f" if active else CARD)
        self.interval_buttons[None].configure(text="自定义" if selected else f"{minutes} 分钟")

    def choose_interval(self,minutes):
        if self.session:
            return
        if minutes is None:
            minutes=simpledialog.askinteger("自定义间隔","每轮结束后休息多少分钟？（1～1440）",
                parent=self.root,initialvalue=self.flags["interval"].get(),minvalue=1,maxvalue=1440)
        if minutes is not None and not self.session:
            self.flags["interval"].set(minutes)

    def settings_changed(self,*_):
        if not self.loading:
            cfg=settings_from_flags(self.flags)
            self.profile.set(self.presets.match(cfg,self.profile.get()))
            preferences(cfg,self.scale.get(),self.profile.get())

    def apply_profile(self,name):
        if self.session or name not in self.presets.entries():
            return
        cfg=self.presets.entries()[name]
        self.loading=True
        try:
            self.profile.set(name)
            for key,value in asdict(cfg).items():
                self.flags[key].set("" if key=="plague_threshold" and value==-1 else value)
        finally:
            self.loading=False
        self.settings_changed()
        self.report("已切换 · "+name+(" · 开始后将消耗全部可用钥匙" if cfg.boss else ""),GOLD if cfg.boss else ACCENT)

    def manage_profiles(self):
        if self.session:
            return
        window=ui.CTkToplevel(self.root,fg_color=BG)
        window.title("挂机方案管理")
        window.geometry("450x290")
        window.resizable(False,False)
        window.transient(self.root)
        window.grab_set()
        def line(text,color=TEXT,size=13):
            obj=ui.CTkLabel(window,text=text,anchor="w",justify="left",wraplength=390,
                            text_color=color,font=(FONT,size))
            obj.pack(fill="x",padx=22,pady=4)
            return obj
        line("当前方案    "+self.profile.get(),ACCENT,17)
        line("保存当前开关和回合间隔。导入后只加入列表，切换方案不会自动执行。窗口缩放始终沿用本机设置。",SOFT)
        entry=ui.CTkEntry(window,placeholder_text="新方案名称",height=34)
        entry.pack(fill="x",padx=22,pady=8)
        entry.focus_set()
        actions=ui.CTkFrame(window,fg_color="transparent")
        actions.pack(fill="x",padx=22,pady=4)
        status=line(self.presets.error or "修改开关不会覆盖已存方案。如需删除，先在主界面选中自定义方案。",SOFT)
        def run(action):
            if self.session:
                return window.destroy()
            cfg=settings_from_flags(self.flags)
            name=self.profile.get()
            try:
                if action=="另存为":
                    name=entry.get().strip()
                    self.presets.add(name,cfg)
                    self.profile.set(name)
                elif action=="删除当前":
                    self.presets.remove(name)
                    self.profile.set(self.presets.match(cfg))
                elif action=="导入":
                    path=filedialog.askopenfilename(parent=window,filetypes=[("方案","*.json")])
                    if not path:
                        return
                    name=self.presets.import_file(Path(path))
                else:
                    path=filedialog.asksaveasfilename(parent=window,defaultextension=".json",
                             initialfile="TBH方案.json",filetypes=[("方案","*.json")])
                    if not path:
                        return
                    self.presets.export(Path(path),name,cfg)
            except (OSError,ValueError,RecursionError) as err:
                status.configure(text=str(err)[:90],text_color=RED)
                return
            self.picker.configure(values=list(self.presets.entries()))
            self.settings_changed()
            window.destroy()
            self.report(action+"完成 · "+name)
        for i,action in enumerate(("另存为","导入","导出","删除当前")):
            btn=ui.CTkButton(actions,text=action,width=94,height=34,fg_color=CARD,
                            text_color=RED if i==3 else TEXT,command=lambda a=action:run(a))
            btn.grid(row=0,column=i,padx=3)
            if i==3 and self.profile.get() not in self.presets.saved:
                btn.configure(state="disabled")

    def on_minimize(self,event):
        if event.widget is self.root and self.root.state()=="iconic":
            self.root.after_idle(self.minimize)

    def minimize(self):
        if self.tray.visible:
            return
        try:
            self.tray.add()
        except Exception:
            log.exception("托盘不可用")
            self.root.deiconify()
            self.report("托盘不可用，已保留窗口",RED)
            return
        self.root.withdraw()
        if self.live:
            self.clear_preview()

    def restore(self):
        self.tray.request_restore=False
        self.tray.remove()
        self.root.deiconify()
        self.root.lift()

    def clear_preview(self):
        self.pic=self.preview=None
        self.canvas.delete("all")

    def show_preview(self):
        self.debug.set(True)
        self.records.pack_forget()
        self.canvas.pack(expand=True,fill="both",padx=14,pady=(0,14))
        self.show("section","调试预览")

    def toggle_preview(self):
        if self.debug.get():
            self.show_preview()
            if self.current:
                self.start(self.current)
            elif self.live and not self.session:
                self.start(None)
        else:
            self.clear_preview()
            self.canvas.pack_forget()
            self.records.pack(fill="both",expand=True,padx=17,pady=(0,10))
            self.show("section","运行记录")

    def show(self,k,text,color=None):
        label=self.labels[k]
        if label.cget("text")!=text or (color and label.cget("text_color")!=color):
            label.configure(text=text,**({"text_color":color} if color else {}))
            if k=="mode":
                bg={ACCENT:"#16352f",RED:"#3a2029",GOLD:"#392e1c"}.get(color,"#1d2b40")
                self.banner.configure(fg_color=bg)
                self.rail.configure(fg_color=color)
                badge="任务已开启" if self.session else "未挂机"
                self.labels["badge"].configure(text=badge,text_color=color,fg_color=bg)
                self.root.title(f"{text}  ·  TBH 挂机助手  {VERSION}")
            if k=="timer":
                if text=="--:--":
                    self.timer_box.pack_forget()
                elif not self.timer_box.winfo_manager():
                    self.timer_box.pack(before=self.activity,side="right",padx=(0,16),pady=12)

    def report(self,text,color=ACCENT):
        self.show("status",text,TEXT if color!=RED else RED)
        if not self.events or self.events[0][1]!=text:
            self.events.appendleft((time.strftime("%H:%M:%S"),text))
            for i,(stamp,event) in enumerate(self.events):
                self.show(f"time{i}",stamp)
                self.show(f"event{i}",event[:36],color if i==0 else SOFT)
            log.info("%s",text)

    def sync_status(self):
        mode=self.labels["mode"].cget("text")
        detail=self.labels["status"].cget("text")
        color=self.labels["mode"].cget("text_color")
        if self.session and self.session.retry_until:
            self.show("clock_title",f"重试 {self.session.recovery.attempts}/{self.prefs.retry_limit}")
            self.show("timer",f"{max(0,ceil(self.session.retry_until-time.monotonic()))} 秒")
        timer=self.labels["timer"].cget("text")
        if timer!="--:--":
            detail=self.labels["clock_title"].cget("text")+"  "+timer
            if mode=="等待下一轮" and self.session and self.session.engine.settings.smart:
                detail+=" · 智能调度"
        if self.tray.visible:
            try:
                self.tray.status(mode,detail,color,bool(self.session and self.prefs.status_strip))
            except (win32gui.error,RuntimeError):
                log.warning("状态提示不可用",exc_info=True)

    def tray_action(self,action):
        if action=="exit":
            self.close()
            return True
        if action in ("show","settings"):
            self.restore()
            if action=="settings":
                self.support()
        elif action=="stop" and self.session:
            self.stop()
        elif action in ("start","once") and not self.session and not controls.stop_key():
            self.arm(action=="once")
        return False

    def watch(self):
        if self.tray.request_menu:
            try:
                action=self.tray.popup(self.session is not None)
            except win32gui.error:
                log.exception("托盘菜单打开失败")
            else:
                if self.tray_action(action):
                    return
        if self.tray.request_restore:
            self.restore()
        if self.session and (self.tray.request_stop or controls.stop_key()):
            self.stop(self.tray.request_stop if isinstance(self.tray.request_stop,str) else "F8 已停止")
        self.tray.request_stop=False
        if self.session:
            s=self.session
            report=s.recovery.report(time.monotonic()-s.started_at,s.engine)
            if report and self.prefs.hourly:
                self.notify(report)
        foreground=win32gui.GetForegroundWindow()
        try:
            available=(not self.session and self.current is None and not controls.stop_key()
                       and foreground and win32gui.GetWindowText(foreground).strip().lower()=="taskbarhero")
        except win32gui.error:
            available=False
        conflicts=self.tray.shortcuts(bool(available))
        if conflicts:
            self.report("快捷键已占用 · Ctrl+Alt+"+", ".join(map(str,conflicts)),GOLD)
        key=self.tray.hotkey
        self.tray.hotkey=None
        if available and key:
            try:
                if target()[0]==foreground:
                    self.tray.shortcuts(False)
                    self.activate(shortcut_session(key,use_warehouse=self.flags["use_warehouse"].get()))
            except (RuntimeError,win32gui.error) as err:
                self.report(str(err),RED)
        self.sync_status()
        self.root.after(50 if self.session else 100,self.watch)

    def close(self):
        self.finish_history()
        if hasattr(self.history,"db"):
            self.history.db.close()
        for pool in (self.pages.network,self.pages.reader,self.pages.pricing):
            pool.shutdown(wait=False,cancel_futures=True)
        self.epoch+=1
        self.session=None
        self.tray.close()
        self.worker.shutdown(wait=False,cancel_futures=True)
        self.root.destroy()

    def step(self,delta):
        idx=self.files.index(self.current) if self.current in self.files else 0
        self.start(self.files[(idx+delta)%len(self.files)])

    def open(self):
        self.stop()
        f=filedialog.askopenfilename(initialdir=IMAGES,filetypes=[("图片","*.png *.jpg *.jpeg *.bmp")])
        if f:
            self.start(Path(f))

    def stop(self,why="已停止 · 保留上次画面"):
        self.finish_history()
        if self.tray.visible or self.root.state()=="iconic":
            self.restore()
        if self.session:
            e=self.session.engine
            if e.plague_phase in ("entering","active"):
                why="请检查瘟疫之地是否仍在战斗 · "+why
            if e.boss_active or (e.pending and e.pending.key=="boss"):
                why="请检查 3-10 是否仍在消耗钥匙 · "+why
        self.show("timer","--:--")
        self.epoch+=1
        self.live=False
        self.session=self.planned=None
        self.update_panel()
        self.show("mode","已停止",RED)
        self.show("stamp","停止时间    "+time.strftime("%H:%M:%S"))
        self.report(why,RED)
        for opt in self.options+[self.go,self.clean]:
            opt.configure(state="normal")
        self.dropdown.configure(state="readonly")
        self.picker.configure(state="readonly")

    def finish_history(self):
        if self.session:
            self.history.update(self.session.engine,finish=True)

    def arm(self,manual):
        cfg=settings_from_flags(self.flags)
        if manual and not (cfg.store or cfg.fill_types):
            return self.activate(shortcut_session(1))
        self.activate(Session(cfg,once=manual))

    def activate(self,session):
        log.info("启动 %s · %s · %s · %s",VERSION,running_mode(session.engine),session.engine.settings,session.engine.types)
        self.minimize()
        if self.tray.visible:
            self.start(None,session)
    def start(self,path,session=None):
        self.finish_history()
        if session:
            engine=session.engine
            mode="单项任务" if engine.manual or engine.boxes_only else self.profile.get()
            self.history.begin(mode+(" · 单轮" if engine.once else ""))
        self.epoch+=1
        self.current=path
        self.session=session
        self.update_panel()
        self.planned=None
        self.feedback=None
        self.live=path is None
        self.last_error=None
        self.clear_preview()
        self.show("timer","--:--")
        if path and not self.debug.get():
            self.show_preview()
        for opt in self.options+[self.go,self.clean]:
            opt.configure(state="disabled" if session else "normal")
        self.dropdown.configure(state="disabled" if session else "readonly")
        self.picker.configure(state="disabled" if session else "readonly")
        if session:
            self.show("mode","正在启动",GOLD)
        else:
            self.show("mode","截图回放" if path else "仅观察 · 未挂机","#91bcff")
        self.show("stamp",path.name if path else "连接游戏中")
        self.report(session.note if session else "正在识别画面…")
        if session:
            for key in ("opened","deposits","fused"):
                self.show(key,"0")
        self.request(self.epoch)

    def pause_input(self,reason):
        s=self.session
        if s.checkpoint is not None:
            s.engine=s.checkpoint
            s.checkpoint=None
        if self.planned and (not s.engine.pending or self.planned[0].key=="reopen"):
            s.engine=self.planned[1]
        self.planned=None
        s.suspend(reason)
        self.history.update(s.engine,True)
        self.show("timer","--:--")
        self.show("mode",waiting_mode(s.note),GOLD)
        self.report(s.note,GOLD)
        self.root.after(500,self.request,self.epoch)

    def rest_status(self):
        self.show("clock_title","下轮倒计时")
        self.show("mode","等待下一轮",GOLD)

    def focus_round(self,s):
        """Activate only the unique game window, then verify on a later Tk tick."""
        hwnd=game_handle()
        requested=s.focus_requested
        switched=s.focus_switched
        s.focus_switched=False
        s.focus_requested=None
        if requested is not None and requested!=hwnd:
            raise RuntimeError("游戏窗口已更换，重新定位")
        minimized=win32gui.IsIconic(hwnd)
        if not minimized and win32gui.GetForegroundWindow()==hwnd:
            return True
        if requested is not None:
            if not switched:
                switch_game_window(hwnd)
                s.focus_requested=hwnd
                s.focus_switched=True
                self.report("改用 Windows 窗口切换，等待确认游戏前台",GOLD)
                self.root.after(1200,self.request,self.epoch)
                return False
            reason="未能切回游戏，请检查游戏窗口"
            e=s.engine
            if e.manual or e.once or e.boxes_only or not self.prefs.recover:
                raise RuntimeError(reason)
            if not self.retry_capture(reason):
                s.recovery.attempts=0
                self.show("mode","等待游戏前台",GOLD)
                self.report("游戏未到前台，30 秒后自动重新切换 · F8 停止",GOLD)
                self.root.after(30000,self.request,self.epoch)
            return False
        if minimized:
            win32gui.PostMessage(hwnd,win32con.WM_SYSCOMMAND,win32con.SC_RESTORE,0)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except win32gui.error:
            # Windows may defer activation while restoring the window.
            log.info("等待 Windows 确认游戏已切回前台")
        s.focus_requested=hwnd
        self.show("mode","正在切回游戏",GOLD)
        self.report("恢复游戏窗口并确认前台" if minimized else "切换到游戏并确认前台",GOLD)
        self.root.after(700 if minimized else 350,self.request,self.epoch)
        return False

    def request(self,epoch):
        if epoch!=self.epoch:
            return
        if self.session and self.session.retry_until:
            self.session.retry_until=0
            self.show("timer","--:--")
            self.show("mode","重新识别",GOLD)
        probing=False
        if self.session and self.session.engine.state=="rest":
            engine=self.session.engine
            now=time.monotonic()
            remaining=ceil(engine.wake_at-now)
            if remaining>0:
                if not self.session.waiting_for_focus:
                    self.rest_status()
                self.show("timer",f"{remaining//60:02d}:{remaining%60:02d}")
                self.history.update(engine)
                if engine.settings.smart is not True or now<engine.next_probe:
                    self.root.after(1000,self.request,epoch)
                    return
                engine.next_probe=now+OBSERVE_INTERVAL
                probing=True
            else:
                self.show("timer","--:--")
                self.session.waiting_for_focus=False
                self.session.note="等待游戏回到前台"
        if self.session and not probing:
            s=self.session
            if not s.bound:
                if controls.stop_key():
                    return self.stop("F8 已停止")
                try:
                    if not s.quiet and not self.focus_round(s):
                        return
                    window=target()
                except controls.Inactive as err:
                    return self.pause_input(err)
                except (RuntimeError,win32gui.error) as err:
                    if not self.retry_capture(str(err)):
                        self.fault(str(err))
                    return
                if win32gui.GetForegroundWindow()!=window[0]:
                    return self.pause_input("等待游戏回到前台 · F8 停止")
            if s.bound and not win32gui.IsWindow(s.bound[0]):
                if not self.retry_capture("游戏窗口已关闭"):
                    self.fault("游戏窗口已关闭")
                return
            if s.bound and win32gui.GetForegroundWindow()!=s.bound[0]:
                return self.pause_input("等待游戏回到前台 · F8 停止")
            if s.quiet:
                try:
                    s.quiet.check()
                except controls.Inactive as err:
                    return self.pause_input(err)
            if s.pause_until and not s.pointer_ready():
                self.show("mode","鼠标接管暂停",GOLD)
                self.report(s.note)
                self.root.after(75,self.request,epoch)
                return
        self.next_check=time.monotonic()+OBSERVE_INTERVAL
        choice=self.scale.get()
        requested=None if choice=="自动" else float(choice[:-1])/100
        self.factor=requested or getattr(self,"factor",1.0)
        hint=self.factor
        fast=probing or (self.session is not None and not self.session.waiting
              and self.session.engine.grid_waits<2
              and not (self.session.engine.pending and self.session.engine.waits==3))
        settle_until=self.session.settle_until if self.session else 0.
        def capture(path,scale,feedback):
            try:
                opened=opening_feedback(*feedback) if feedback else False
                # Observe chest animation immediately, but only classify a settled frame.
                remaining=settle_until-time.monotonic()
                if remaining>0:
                    time.sleep(remaining)
                pic,items=fetch(path,scale,fast,hint)
            except controls.Inactive:
                raise
            except (OSError,RuntimeError,cv.error,win32gui.error) as exc:
                raise CaptureFailure(str(exc)) from exc
            pic.info["opened"]=opened
            pic.info["probe"]=probing
            return pic,items
        feedback=getattr(self.session,"feedback",None)
        if self.session:
            self.session.feedback=None
        task=self.worker.submit(capture,self.current,requested,feedback)
        self.poll(epoch,task)

    def refresh(self,items):
        boxes=[i for i in items if i.kind=="chest"]
        total=sum(i.value or 0 for i in boxes)
        count=str(total)+("+" if any(i.value is None for i in boxes) else "") if boxes else "—"
        if any(i.kind=="full" for i in items):
            count="FULL"
        visible=any(i.kind=="toggle" and i.value for i in items)
        if count=="—" and visible and not any(i.kind=="animation" for i in items):
            count="0"
        self.show("boxes",count+(" 件" if count[0].isdigit() else ""),GOLD if count=="FULL" else ACCENT)
        panels={i.label for i in items if i.kind=="panel"}
        tab=any(i.kind=="storage" and i.label=="材料页" for i in items)
        self.show("storage","已选中" if tab else "其他页" if "仓库" in panels else "未检测到",TEXT if tab else SOFT)
        values={i.kind:i.value for i in items}
        source=values.get("source")
        missing="未识别" if "魔方" in panels else "未打开" if visible else "—"
        self.show("bag",source or missing,(RED if source!=self.expected_source() else ACCENT) if source else SOFT)
        n=values.get("cube")
        self.show("grid",f"{values.get('type','')}  {n} / 9" if n is not None else missing,TEXT if n is not None else SOFT)
        lines=[i.label for i in items if i.kind in ("chest","full","animation")]
        self.show("details","   ".join(lines) or ("暂无待领宝箱" if visible else "等待识别"))
        self.draw()

    def poll(self,epoch,task):
        if epoch!=self.epoch:
            task.cancel()
            return
        if self.session and getattr(self.tray,"request_stop",False)=="状态栏已停止挂机":
            task.cancel()
            self.tray.request_stop=False
            return self.stop("状态栏已停止挂机")
        if not task.done():
            self.root.after(15,self.poll,epoch,task)
            return
        delay=None
        pic,items=None,[]
        try:
            pic,items=task.result()
            self.factor=pic.info.get("scale",self.factor)
            self.last_error=None
            if self.debug.get() and not self.tray.visible:
                self.pic=render_preview(pic.info,items,self.expected_source())
            if self.live:
                self.frames+=1
                info=pic.info
                self.show("stamp",f"{info['mode']}    {info['stamp']}    {self.factor:.0%}    第 {self.frames} 帧")
                log.info("%s #%s %s",info["stamp"],self.frames,", ".join(i.label for i in items if i.label))
            if self.session:
                s=self.session
                e=s.engine
                if any(i.kind=="maintenance" for i in items):
                    if self.planned:
                        s.engine=self.planned[1]
                        self.planned=None
                    return self.fault("服务器维护 · 已停止挂机")
                previous_plague=e.plague_done
                if pic.info.get("probe"):
                    blocked={name for name,until in e.retry_at.items() if until>time.monotonic()}
                    reason=wake_reason(View(info["raw"],items,self.factor),e.settings,e.key_probe,blocked)
                    s.recovery.captured(e)
                    s.waiting_for_focus=bool(reason and s.quiet and win32gui.GetForegroundWindow()!=info["window"][0])
                    if reason and not s.waiting_for_focus:
                        e.wake_at=time.monotonic()
                        self.show("timer","--:--")
                        self.show("mode","准备下一轮",ACCENT)
                        self.report(reason+" · 提前开始下一轮",GOLD)
                    elif reason:
                        self.show("mode","等待游戏窗口",GOLD)
                        self.report(reason+" · 等待游戏回到前台")
                    else:
                        self.rest_status()
                        self.report("智能调度 · 等待掉落")
                    self.refresh(items)
                    self.root.after(100 if reason else 1000,self.request,epoch)
                    return
                s.checkpoint=None
                s.progress=False
                if pic.info.get("opened"):
                    e.saw_open=True
                if self.planned:
                    plan,self.planned=self.planned,None
                    s.commit(pic,items,self.factor,plan)
                    e=s.engine
                else:
                    self.planned=s.process(pic,items,self.factor)
                completed=e.message.startswith(("本轮整理结束","单独开箱结束","背包已满，单独开箱结束"))
                warning=e.warning if isinstance(e.warning,str) else None
                map_error=(e.plague_note if self.planned and self.planned[0].key=="chapter" and
                           self.planned[0].data=="skip" and e.plague_note.startswith("未确认") else None)
                failed=((e.halted and not completed) or (e.state=="rest" and "未确认" in e.message) or
                        e.message.startswith("未确认进入 3-10") or map_error)
                if warning or failed:
                    reason=(warning or map_error or e.message).split(" · 本轮跳过")[0].split(" · 暂缓")[0]
                    if self.retry_capture(reason):
                        return
                    failed_state=e.state
                    if failed and not completed and e.guard_loot(reason) is True:
                        self.planned=None
                        s.note=e.message
                        save_error(reason,info,items,self.factor,failed_state)
                        if self.prefs.notify:
                            self.notify(running_mode(e)+" · "+reason)
                    if not e.halted:
                        s.recovery.attempts=0
                s.checkpoint=None
                if not e.halted and not s.waiting and not self.planned:
                    if s.progress and not warning and not failed and s.recovery.captured(e):
                        self.report("画面已恢复，继续原任务")
                    if e.plague_done!=previous_plague and self.prefs.plague:
                        self.notify("瘟疫之地已结束，已确认返回 3-9")
                if s.waiting and not e.halted and not s.pause_until:
                    return self.pause_input(s.note)
                self.history.update(e,bool(s.pause_until))
                if e.state!="rest":
                    self.show("timer","--:--")
                    if s.note.startswith("等待") and not s.note.startswith("等待反馈"):
                        self.show("mode","等待游戏响应",GOLD)
                    else:
                        self.show("mode",running_mode(e),ACCENT)
                if isinstance(e.warning,str):
                    save_error(e.warning,info,items,self.factor,e.state)
                    self.report(e.warning,GOLD)
                    e.warning=None
                for key in ("opened","fused"):
                    self.show(key,str(getattr(e,key)))
                self.show("deposits",f"{e.store_changes}/{e.deposits}")
                if not s.pause_until and e.state=="rest" and "未确认" in e.message:
                    save_error(e.message,info,items,self.factor,e.state)
                if e.halted:
                    if not e.message.startswith("本轮整理结束") and "单独开箱结束" not in e.message and not e.message.endswith("本轮跳过"):
                        save_error(e.message,info,items,self.factor,e.state)
                    self.refresh(items)
                    if completed:
                        return self.stop(e.message)
                    return self.fault(e.message)
                self.report(s.note,TEXT)
                if self.planned:
                    delay=10
                elif s.pause_until:
                    self.show("mode","鼠标接管暂停",GOLD)
                    delay=150
                elif e.state=="rest":
                    for message in s.recovery.end_round(e,self.prefs):
                        self.notify(message)
                    if s.quiet:
                        s.quiet.restore(s.bound,s.cursor)
                    s.bound=s.cursor=None
                    s.waiting=True
                    s.waiting_for_focus=False
                    self.rest_status()
                    self.show("timer",f"{e.settings.interval:02d}:00")
                    delay=1000
                elif s.feedback:
                    delay=1
                else:
                    delay=delay_ms(e)
            else:
                self.report(advice(items,self.expected_source()))
            self.refresh(items)
        except Exception as err:
            if isinstance(err,controls.Inactive):
                if self.session and self.session.engine.state=="rest" and time.monotonic()<self.session.engine.wake_at:
                    self.report("休息中 · 暂时无法检查掉落，到点继续",GOLD)
                    self.root.after(1000,self.request,epoch)
                    return
                if self.session:
                    return self.pause_input(err)
                self.report(str(err),GOLD)
                self.root.after(5000,self.request,epoch)
                return
            if self.session and self.retry_capture(str(err)):
                return
            if isinstance(err,CaptureFailure) and self.session and self.session.bound:
                s=self.session
                if not (s.engine.once or s.engine.manual or s.engine.boxes_only):
                    if self.planned:
                        s.engine=self.planned[1]
                        self.planned=None
                    s.engine.guard_loot(str(err))
                    s.engine.loot_guard="only"
                    self.show("mode","仅开箱中 · 等待画面",GOLD)
                    self.report("采集失败，5 秒后重新检查宝箱",GOLD)
                    self.root.after(5000,self.request,epoch)
                    return
            log.exception("操作中止")
            if self.live and self.last_error!=str(err):
                self.last_error=str(err)
                save_error(str(err),pic.info if pic else None,items,self.factor,
                           self.session.engine.state if self.session else "观察")
            self.clear_preview()
            self.refresh([])
            self.show("stamp",time.strftime("%H:%M:%S")+" · 采集未完成")
            if self.session:
                return self.fault(str(err))
            self.report(str(err),RED)
        if self.live:
            if delay is None:
                delay=max(0,ceil((self.next_check-time.monotonic())*1000))
            self.root.after(delay,self.request,epoch)

    def draw(self):
        if self.pic is None or not self.debug.get() or self.tray.visible:
            return
        w,h=self.canvas.winfo_width(),self.canvas.winfo_height()
        if min(w,h)<40:
            return
        picture=self.pic
        if "window" in picture.info:
            # Ignore the transparent desktop above the game in the preview only.
            mask=picture.convert("L").point(lambda value: 255 if value>40 else 0)
            # Exclude the FPS counter at the upper left.
            mask.paste(0,(0,0,110,32))
            bounds=mask.getbbox()
            if bounds:
                x,y,r,b=bounds
                picture=picture.crop((max(0,x-8),max(0,y-8),r+8,b+8))
        ratio=min((w-18)/picture.width,(h-18)/picture.height,3)
        size=tuple(max(1,round(v*ratio)) for v in picture.size)
        self.preview=ImageTk.PhotoImage(picture.resize(size,Image.Resampling.NEAREST if ratio>=1 else Image.Resampling.LANCZOS))
        self.canvas.delete("all")
        self.canvas.create_image(w//2,h//2,image=self.preview)


def main():
    log.setLevel(logging.INFO)
    log_dir = DATA_DIR if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1] / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log.addHandler(RotatingFileHandler(log_dir / "monitor.log",
                                      maxBytes=250000,backupCount=1,encoding="utf8"))
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    root=ui.CTk()
    Monitor(root)
    root.mainloop()
