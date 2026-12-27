"""Windows notification icon. Tk dispatches messages on the UI thread."""
import ctypes
from ctypes import wintypes
import win32api
import win32con as c
import win32gui as gui

register=ctypes.windll.user32.RegisterHotKey
register.argtypes=(wintypes.HWND,ctypes.c_int,wintypes.UINT,wintypes.UINT)
unregister=ctypes.windll.user32.UnregisterHotKey
unregister.argtypes=(wintypes.HWND,ctypes.c_int)


class Tray:
    callback=c.WM_APP+17

    def __init__(self,root):
        self.root=root
        self.request_restore=False
        self.request_menu=False
        self.request_stop=False
        self.visible=False
        self.temporary=False
        self.hotkey=None
        self.registered=set()
        self.enabled=False
        self.strip=None
        self.stop_button=None
        self.last_status=None
        self.restarted=gui.RegisterWindowMessage("TaskbarCreated")
        wc=gui.WNDCLASS()
        wc.hInstance=win32api.GetModuleHandle(None)
        wc.lpszClassName=f"TBHTray{id(self)}"
        wc.lpfnWndProc=self.dispatch
        self.cls=gui.RegisterClass(wc)
        self.hwnd=gui.CreateWindow(self.cls,"",0,0,0,0,0,0,0,wc.hInstance,None)

    def dispatch(self,hwnd,msg,w,l):
        if hwnd==self.stop_button:
            if msg==c.WM_MOUSEACTIVATE:
                return c.MA_NOACTIVATE
            if msg==c.WM_SETCURSOR:
                gui.SetCursor(gui.LoadCursor(0,c.IDC_HAND))
                return 1
            if msg==c.WM_LBUTTONUP:
                self.request_stop="状态栏已停止挂机"
                return 0
        if hwnd in (self.strip,self.stop_button) and msg==c.WM_PAINT:
            dc,paint=gui.BeginPaint(hwnd)
            try:
                self.paint_status(dc,gui.GetClientRect(hwnd),hwnd==self.stop_button)
            finally:
                gui.EndPaint(hwnd,paint)
            return 0
        if msg==c.WM_TIMER and hwnd==self.hwnd and w==1:
            if win32api.GetAsyncKeyState(c.VK_F8)&0x8000:
                self.request_stop=True
                gui.SendMessage(hwnd,c.WM_CANCELMODE,0,0)
            return 0
        if msg==c.WM_HOTKEY and w in self.registered:
            self.hotkey=w
            return 0
        if msg==self.callback and l==c.WM_RBUTTONUP:
            self.request_menu=True
            return 0
        if msg==self.callback and l in (c.WM_LBUTTONUP,c.WM_USER+5):
            self.request_restore=True
            return 0
        if msg==self.restarted and self.visible:
            self.visible=False
            self.request_restore=True
        return gui.DefWindowProc(hwnd,msg,w,l)

    def popup(self,running):
        self.request_menu=False
        if not (self.visible or self.temporary):
            return
        entries=[
            ("show","打开主窗口",True),
            None,
            ("start","开始挂机",not running),
            ("once","整理一轮",not running),
            ("stop","停止任务\tF8",running),
            None,
            ("settings","设置与更新",True),
            ("exit","退出助手",True),
        ]
        menu=gui.CreatePopupMenu()
        commands={}
        try:
            for index,item in enumerate(entries,1):
                if item is None:
                    gui.AppendMenu(menu,c.MF_SEPARATOR,0,"")
                    continue
                action,title,enabled=item
                gui.AppendMenu(menu,c.MF_STRING if enabled else c.MF_GRAYED,index,title)
                if enabled:
                    commands[index]=action
            x,y=gui.GetCursorPos()
            try:
                gui.SetForegroundWindow(self.hwnd)
            except gui.error:
                pass
            flags=c.TPM_RIGHTBUTTON|c.TPM_RETURNCMD|c.TPM_NONOTIFY
            # The native menu runs a nested Windows loop, blocking Tk polling.
            if running:
                ctypes.windll.user32.SetTimer(wintypes.HWND(self.hwnd),1,50,None)
            selected=gui.TrackPopupMenu(menu,flags,x,y,0,self.hwnd,None)
            return commands.get(selected)
        finally:
            if running:
                ctypes.windll.user32.KillTimer(wintypes.HWND(self.hwnd),1)
            gui.DestroyMenu(menu)
            gui.PostMessage(self.hwnd,c.WM_NULL,0,0)

    def paint_status(self,dc,rect,button=False):
        title,detail,color,_=self.last_status
        _,_,width,height=rect
        unit=height/(32 if button else 44)
        accent=win32api.RGB(*bytes.fromhex(color[1:]))
        fills=[(rect,win32api.RGB(22,25,32)),((0,0,int(5*unit),height),accent)]
        if button:
            fills=[(rect,win32api.RGB(166,43,53))]
        for bounds,rgb in fills:
            brush=gui.CreateSolidBrush(rgb)
            try:
                gui.FillRect(dc,bounds,brush)
            finally:
                gui.DeleteObject(brush)
        gui.SetBkMode(dc,c.TRANSPARENT)
        lines=[
            (title,16,145,18,700,accent),
            (detail,150,376,14,400,win32api.RGB(244,243,240)),
        ]
        if button:
            lines=[("停止  F8",0,width/unit,14,700,win32api.RGB(255,255,255))]
        for value,left,right,size,weight,rgb in lines:
            spec=gui.LOGFONT()
            spec.lfFaceName="Microsoft YaHei UI"
            spec.lfHeight=-round(size*unit)
            spec.lfWeight=weight
            font=gui.CreateFontIndirect(spec)
            old=gui.SelectObject(dc,font)
            try:
                gui.SetTextColor(dc,rgb)
                gui.DrawText(dc,value,-1,(round(left*unit),0,round(right*unit),height),
                             c.DT_VCENTER|c.DT_SINGLELINE|c.DT_END_ELLIPSIS|c.DT_NOPREFIX|(c.DT_CENTER if button else 0))
            finally:
                gui.SelectObject(dc,old)
                gui.DeleteObject(font)

    def status(self,title,detail,color,overlay):
        state=title,detail,color,overlay
        if not self.visible or state==self.last_status:
            return
        self.last_status=state
        tip=f"TBH · {title} · {detail}"[:62]
        gui.Shell_NotifyIcon(gui.NIM_MODIFY,(self.hwnd,1,gui.NIF_TIP,self.callback,0,tip))
        if not overlay:
            self.hide_status()
            return
        if not self.strip:
            left,top,right,_=win32api.GetMonitorInfo(win32api.MonitorFromPoint((0,0)))["Work"]
            scale=ctypes.windll.user32.GetDpiForSystem()/96
            width=round(480*scale)
            flags=c.WS_EX_TOPMOST|c.WS_EX_TOOLWINDOW|c.WS_EX_LAYERED|c.WS_EX_TRANSPARENT|c.WS_EX_NOACTIVATE
            self.strip=gui.CreateWindowEx(flags,self.cls,"",c.WS_POPUP,(left+right-width)//2,
                        top+8,width,round(44*scale),0,0,win32api.GetModuleHandle(None),None)
            gui.SetLayeredWindowAttributes(self.strip,0,245,c.LWA_ALPHA)
            # Keep the text click-through. Only the owned button accepts input.
            self.stop_button=gui.CreateWindowEx(flags & ~(c.WS_EX_TRANSPARENT|c.WS_EX_LAYERED),
                        self.cls,"停止",c.WS_POPUP,(left+right-width)//2+round(384*scale),
                        top+8+round(6*scale),round(88*scale),round(32*scale),
                        self.strip,0,win32api.GetModuleHandle(None),None)
            gui.ShowWindow(self.strip,c.SW_SHOWNOACTIVATE)
            gui.ShowWindow(self.stop_button,c.SW_SHOWNOACTIVATE)
        gui.InvalidateRect(self.strip,None,False)

    def hide_status(self):
        if self.stop_button:
            gui.DestroyWindow(self.stop_button)
            self.stop_button=None
        if self.strip:
            gui.DestroyWindow(self.strip)
            self.strip=None

    def shortcuts(self,enabled):
        if enabled==self.enabled:
            return []
        self.enabled=enabled
        self.hotkey=None
        if enabled:
            # MOD_NOREPEAT prevents holding the chord from repeating a task.
            for n in range(1,5):
                if register(self.hwnd,n,0x4000|c.MOD_CONTROL|c.MOD_ALT,ord("0")+n):
                    self.registered.add(n)
            return sorted(set(range(1,5))-self.registered)
        for n in self.registered:
            unregister(self.hwnd,n)
        self.registered.clear()
        return []

    def add(self):
        if self.temporary:
            self.temporary=False
            self.visible=True
            return
        parent=gui.GetParent(self.root.winfo_id())
        icon=gui.SendMessage(parent,c.WM_GETICON,c.ICON_SMALL,0) or gui.LoadIcon(0,c.IDI_APPLICATION)
        flags=gui.NIF_ICON|gui.NIF_MESSAGE|gui.NIF_TIP
        gui.Shell_NotifyIcon(gui.NIM_ADD,(self.hwnd,1,flags,self.callback,icon,"TBH 挂机助手 · 左键打开 · 右键菜单"))
        self.visible=True

    def notify(self,text):
        if not self.visible and not self.temporary:
            self.add()
            self.visible=False
            self.temporary=True
            self.root.after(20000,self.expire)
        gui.Shell_NotifyIcon(gui.NIM_MODIFY,(self.hwnd,1,gui.NIF_INFO,self.callback,
                            0,"",text[:180],10000,"TBH 挂机助手",gui.NIIF_WARNING))

    def expire(self):
        if self.temporary:
            self.remove()

    def remove(self):
        self.request_menu=False
        self.hide_status()
        self.last_status=None
        if self.visible or self.temporary:
            self.temporary=False
            self.visible=False
            try:
                gui.Shell_NotifyIcon(gui.NIM_DELETE,(self.hwnd,1))
            except gui.error:
                pass

    def close(self):
        self.shortcuts(False)
        self.remove()
        gui.DestroyWindow(self.hwnd)
        gui.UnregisterClass(self.cls,win32api.GetModuleHandle(None))
