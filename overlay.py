# -*- coding: utf-8 -*-
"""左下角置顶透明日志浮窗（类似 BetterGI 的屏上日志）：点击穿透、不抢焦点、始终置顶

用 Win32 Layered Window + UpdateLayeredWindow 绘制（Pillow 画好再贴上去）。
"""
import ctypes
import time
from ctypes import wintypes

import numpy as np
from PIL import Image, ImageDraw, ImageFont

USER32 = ctypes.WinDLL("user32", use_last_error=True)
GDI32 = ctypes.WinDLL("gdi32", use_last_error=True)
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
ULW_ALPHA = 2
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
DIB_RGB_COLORS = 0
PM_REMOVE = 1


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HICON)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", wintypes.POINT)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


# ---- 64 位下声明好原型，避免句柄被截断 ----
USER32.CreateWindowExW.restype = wintypes.HWND
USER32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
USER32.DefWindowProcW.restype = LRESULT
USER32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
USER32.UpdateLayeredWindow.restype = wintypes.BOOL
USER32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                       ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
                                       ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                       ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
USER32.GetDC.restype = wintypes.HDC
USER32.GetDC.argtypes = [wintypes.HWND]
USER32.PeekMessageW.restype = wintypes.BOOL
USER32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
USER32.DispatchMessageW.restype = LRESULT
USER32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
USER32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
GDI32.CreateCompatibleDC.restype = wintypes.HDC
GDI32.CreateCompatibleDC.argtypes = [wintypes.HDC]
GDI32.CreateDIBSection.restype = wintypes.HBITMAP
GDI32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
GDI32.SelectObject.restype = wintypes.HGDIOBJ
GDI32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
KERNEL32.GetModuleHandleW.restype = wintypes.HMODULE
KERNEL32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]


def _pick_font():
    for p in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf"):
        import os
        if os.path.exists(p):
            return p
    return None


class Overlay:
    def __init__(self, width=720, height=248, margin=12, max_lines=8):
        self.W, self.H = width, height
        self.margin = margin
        self.max_lines = max_lines
        self.lines = []                       # [(text, (r,g,b))]
        self.status = ("待机", (255, 196, 80))
        fp = _pick_font()
        if fp:
            self.font = ImageFont.truetype(fp, 18)
            self.small = ImageFont.truetype(fp, 15)
        else:
            self.font = ImageFont.load_default()
            self.small = self.font
        self._dirty = True
        self._last_render = 0.0
        self._proc = WNDPROC(self._wndproc)
        self._create_window()
        self._init_dib()
        self.render()

    # ---------- Win32 ----------
    def _wndproc(self, hwnd, msg, wp, lp):
        if msg == 0x0002:  # WM_DESTROY
            USER32.PostQuitMessage(0)
            return 0
        return USER32.DefWindowProcW(hwnd, msg, wp, lp)

    def _create_window(self):
        hinst = KERNEL32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = "NteHammerOverlayWnd"
        USER32.RegisterClassExW(ctypes.byref(wc))
        sw = USER32.GetSystemMetrics(0)
        sh = USER32.GetSystemMetrics(1)
        self.x = self.margin
        self.y = sh - self.H - self.margin
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self.hwnd = USER32.CreateWindowExW(ex, "NteHammerOverlayWnd", "NTE Hammer Overlay",
                                           WS_POPUP, self.x, self.y, self.W, self.H, None, None, hinst, None)
        USER32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        USER32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def _init_dib(self):
        self._screen_dc = USER32.GetDC(None)
        self._mem_dc = GDI32.CreateCompatibleDC(self._screen_dc)
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = self.W
        bmi.biHeight = -self.H          # 负数 = 自上而下
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0           # BI_RGB
        self._bits = ctypes.c_void_p()
        self._hbmp = GDI32.CreateDIBSection(self._mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                            ctypes.byref(self._bits), None, 0)
        GDI32.SelectObject(self._mem_dc, self._hbmp)

    # ---------- 对外接口 ----------
    def set_status(self, text, color=(120, 220, 120)):
        self.status = (text, color)
        self._dirty = True

    def log(self, text, color=(235, 235, 235), ts=True):
        line = (f"[{time.strftime('%H:%M:%S')}] " if ts else "") + str(text)
        line = self._fit(line, self.W - 32, self.small)
        self.lines.append((line, color))
        if len(self.lines) > 60:
            self.lines = self.lines[-60:]
        self._dirty = True

    def pump(self):
        """在主循环里反复调用：抽消息 + 刷新绘制（最多 ~12fps）"""
        msg = MSG()
        while USER32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
            USER32.TranslateMessage(ctypes.byref(msg))
            USER32.DispatchMessageW(ctypes.byref(msg))
        if self._dirty and time.time() - self._last_render > 0.08:
            self.render()

    def close(self):
        try:
            if self.hwnd:
                USER32.DestroyWindow(self.hwnd)
                self.hwnd = None
        except Exception:
            pass

    # ---------- 绘制 ----------
    def _fit(self, text, max_w, font):
        try:
            if font.getlength(text) <= max_w:
                return text
            while len(text) > 1 and font.getlength(text + "…") > max_w:
                text = text[:-1]
            return text + "…"
        except Exception:
            return text[:60]

    def render(self):
        self._last_render = time.time()
        self._dirty = False
        img = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, self.W - 1, self.H - 1], radius=14, fill=(14, 16, 20, 200),
                            outline=(95, 110, 130, 180), width=1)
        st_text, st_col = self.status
        d.ellipse([14, 14, 27, 27], fill=st_col + (255,))
        title = self._fit("异环自动砸锤  |  " + st_text, self.W - 470, self.font)
        d.text((35, 9), title, font=self.font, fill=(242, 242, 242, 255))
        hint = "F8 开始/继续  F9 暂停  F7 调试图  F10 退出"
        d.text((self.W - 352, 12), hint, font=self.small, fill=(150, 162, 178, 235))
        d.line([12, 42, self.W - 12, 42], fill=(80, 92, 108, 160), width=1)
        lines = self.lines[-self.max_lines:]
        y = 50
        for text, col in lines:
            d.text((16, y), text, font=self.small, fill=col + (245,))
            y += 23
        arr = np.asarray(img, dtype=np.float32)
        a = arr[..., 3:4] / 255.0
        out = np.empty((self.H, self.W, 4), dtype=np.uint8)
        out[..., :3] = np.clip(arr[..., :3] * a, 0, 255).astype(np.uint8)
        out[..., 3] = arr[..., 3].astype(np.uint8)
        bgra = np.ascontiguousarray(out[..., [2, 1, 0, 3]])
        ctypes.memmove(self._bits, bgra.tobytes(), bgra.nbytes)
        pt_dst = wintypes.POINT(self.x, self.y)
        sz = wintypes.SIZE(self.W, self.H)
        pt_src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        USER32.UpdateLayeredWindow(self.hwnd, self._screen_dc, ctypes.byref(pt_dst), ctypes.byref(sz),
                                   self._mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)


if __name__ == "__main__":
    # 单独试跑浮窗
    ov = Overlay()
    ov.set_status("浮窗自检", (120, 220, 120))
    ov.log("这是一条测试日志：左下角浮窗显示正常。")
    ov.log("按 Ctrl+C 结束", (255, 200, 100))
    t0 = time.time()
    try:
        while time.time() - t0 < 5:
            ov.pump()
            time.sleep(0.02)
    finally:
        ov.close()
