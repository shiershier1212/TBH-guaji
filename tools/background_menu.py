"""Test the menu or warehouse toggle. Never move the physical pointer."""
import ctypes
import time
import win32con as c
import win32gui as g
import win32api as api
from tbh import app
from tbh import controls

def run(warehouse=False):
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    window=app.target()
    hwnd,x,y,w,h=window
    front=g.GetForegroundWindow()
    pointer=api.GetCursorPos()
    print("game, foreground, pointer",hwnd,front,pointer)
    def check():
        if (front==hwnd or g.GetForegroundWindow()!=front or app.target()!=window
            or api.GetCursorPos()!=pointer or controls.stop_key() or api.GetAsyncKeyState(1)&32768):
            raise RuntimeError("Focus, cursor or window changed, or input detected")
    def observe():
        check()
        items=app.analyze(app.window_frame(hwnd,w,h),1)
        t=next(i for i in items if (i.label=="仓库入口" if warehouse else i.kind=="toggle" and i.value))
        a,b,u,v=t.box
        panels=[i.label for i in items if i.kind=="panel"]
        print(time.strftime("%H:%M:%S"),panels,api.GetCursorPos(),g.GetForegroundWindow())
        return panels,api.MAKELONG(a+u//2,b+v//2)
    initial,point=observe()
    if not initial or (warehouse and "仓库" not in initial): return
    print("client point",point&65535,point>>16)
    for mode in ("PostMessage","SendMessageTimeout"):
        def send(msg,buttons):
            if mode=="PostMessage":
                g.PostMessage(hwnd,msg,buttons,point)
            else:
                g.SendMessageTimeout(hwnd,msg,buttons,point,c.SMTO_ABORTIFHUNG,500)
        def toggle():
            check()
            send(c.WM_MOUSEMOVE,0)
            time.sleep(.22)
            check()
            try:
                send(c.WM_LBUTTONDOWN,c.MK_LBUTTON)
                time.sleep(.12)
            finally:
                send(c.WM_LBUTTONUP,0)
            time.sleep(.55)
        print(mode)
        toggle()
        panels,pos=observe()
        time.sleep(.65)
        confirmed,pos2=observe()
        if pos!=point or pos2!=point or confirmed!=panels: return
        if panels==([n for n in initial if n!="仓库"] if warehouse else []):
            print("collapsed, restoring")
            toggle()
            print("restored",observe()[0]==initial)
            return
        if panels!=initial: return
        print("no menu change")
if __name__=="__main__":
    run()
