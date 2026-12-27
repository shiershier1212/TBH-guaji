"""Foreground mouse executor. Only the live controller calls this module."""
import time
import cv2 as cv
import numpy as np
import win32api as api
import win32con as con
import win32gui as gui


class FrameChanged(RuntimeError):
    pass


class Inactive(RuntimeError):
    """The game cannot currently receive input."""


class PointerMoved(RuntimeError):
    """Raised only before a button or wheel event has been sent."""
    def __init__(self, expected):
        self.expected=expected
        super().__init__("鼠标移动，暂缓操作")


def stop_key():
    return bool(api.GetAsyncKeyState(con.VK_F8) & 0x8000)


class QuietInput:
    """Keep only Windows' last input timestamp, never key values or text."""
    def __init__(self):
        self.release()

    def release(self):
        self.stamp=None
        self.origin=None

    def check(self):
        stamp=api.GetLastInputInfo()
        if self.stamp is not None and self.stamp!=stamp:
            self.release()
        if self.stamp is None:
            idle=(api.GetTickCount()-stamp)&0xffffffff
            if idle<30000:
                raise Inactive(f"低打扰 · 等待键鼠空闲 {(30999-idle)//1000} 秒")
            self.origin=api.GetCursorPos()
            self.stamp=stamp

    def own_input(self):
        self.stamp=api.GetLastInputInfo()

    def restore(self,window,cursor):
        try:
            if (self.origin is not None and self.origin!=cursor and window
                    and gui.GetForegroundWindow()==window[0] and not stop_key()
                    and api.GetCursorPos()==cursor and api.GetLastInputInfo()==self.stamp):
                api.SetCursorPos(self.origin)
        finally:
            self.release()


def ensure_front(window, target, point=None):
    h,x,y,w,height=window
    if gui.GetForegroundWindow()!=h:
        raise Inactive("等待游戏回到前台")
    if target()!=window:
        raise Inactive("游戏窗口已移动，等待重新定位")
    if stop_key():
        raise RuntimeError("F8 已停止")
    if any(api.GetAsyncKeyState(k)&0x8000 for k in (1,2,4,16,17,18)):
        raise Inactive("等待手动操作结束")
    if point is not None:
        a,b=point
        if not (0<=a<w and 0<=b<height and gui.WindowFromPoint((x+a,y+b))==h):
            raise RuntimeError("点击区域被遮挡或在游戏外")


def click(window, action, frame, target, initial, quiet=None):
    import mss
    ensure_front(window,target)
    hwnd,x,y,w,h=window
    a,b=action.point
    if not (15<=a<w-15 and 12<=b<h-12):
        raise RuntimeError("点击区域在窗口外")
    dest=(x+a,y+b)
    # Compare the visible desktop with the window render just before sending input.
    with mss.mss() as capture:
        visible=np.asarray(capture.grab((dest[0]-15,dest[1]-12,dest[0]+15,dest[1]+12)))[:,:,:3]
    expected=frame[b-12:b+12,a-15:a+15]
    if expected.shape!=visible.shape or np.mean(cv.absdiff(expected,visible))>18:
        raise FrameChanged("窗口与屏幕不一致，未点击")
    if api.GetCursorPos()!=initial:
        raise PointerMoved(initial)
    if quiet:
        quiet.check()
    api.SetCursorPos(dest)
    if quiet:
        quiet.own_input()
    # Unity's transparent overlay only accepts mouse hits after hover.
    for _ in range(12):
        time.sleep(.04)
        if stop_key():
            raise RuntimeError("F8 已停止")
        if api.GetCursorPos()!=dest:
            raise PointerMoved(dest)
        if gui.WindowFromPoint(dest)==hwnd:
            break
    if action.key in ("boss","scroll","key_scroll"):
        # Let the map receive hover before sending wheel input.
        time.sleep(.20)
    ensure_front(window,target,action.point)
    if api.GetCursorPos()!=dest:
        raise PointerMoved(dest)
    if quiet:
        quiet.check()
    if action.key in ("scroll","key_scroll"):
        downward=action.key=="key_scroll"
        for tick in range(4 if downward else (action.data or 1)):
            if tick:
                time.sleep(.18)
                ensure_front(window,target,action.point)
                if api.GetCursorPos()!=dest:
                    raise PointerMoved(dest)
                if quiet:
                    quiet.check()
            api.mouse_event(con.MOUSEEVENTF_WHEEL,0,0,-120 if downward else 120,0)
            if quiet:
                quiet.own_input()
        return dest
    down,up=((con.MOUSEEVENTF_RIGHTDOWN,con.MOUSEEVENTF_RIGHTUP) if action.right
             else (con.MOUSEEVENTF_LEFTDOWN,con.MOUSEEVENTF_LEFTUP))
    try:
        api.mouse_event(down,0,0)
        time.sleep(.035)
    finally:
        api.mouse_event(up,0,0)
    if quiet:
        quiet.own_input()
    return dest
