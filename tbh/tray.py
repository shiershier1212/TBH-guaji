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
        self.visible=False
        self.temporary=False
        self.hotkey=None
        self.registered=set()
        self.enabled=False
        self.restarted=gui.RegisterWindowMessage("TaskbarCreated")
        wc=gui.WNDCLASS()
        wc.hInstance=win32api.GetModuleHandle(None)
        wc.lpszClassName=f"TBHTray{id(self)}"
        wc.lpfnWndProc=self.dispatch
        self.cls=gui.RegisterClass(wc)
        self.hwnd=gui.CreateWindow(self.cls,"",0,0,0,0,0,0,0,wc.hInstance,None)

    def dispatch(self,hwnd,msg,w,l):
        if msg==c.WM_HOTKEY and w in self.registered:
            self.hotkey=w
            return 0
        if msg==self.callback and l in (c.WM_LBUTTONUP,c.WM_RBUTTONUP,c.WM_USER+5):
            self.request_restore=True
            return 0
        if msg==self.restarted and self.visible:
            self.visible=False
            self.request_restore=True
        return gui.DefWindowProc(hwnd,msg,w,l)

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
        gui.Shell_NotifyIcon(gui.NIM_ADD,(self.hwnd,1,flags,self.callback,icon,"TBH 挂机助手 · 点击恢复 · F8 停止"))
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
