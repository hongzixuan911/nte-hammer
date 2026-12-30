# -*- coding: utf-8 -*-
"""异环「咖啡机关枪」自动砸锤脚本 - 公共模块（Win32 / 截图 / 模板匹配）"""
import ctypes
import json
import os
import time
from ctypes import wintypes

import cv2
import mss
import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(ROOT, "config.json")
TPL_DIR = os.path.join(ROOT, "tpl")
SHOT_DIR = os.path.join(ROOT, "shots")
DEBUG_DIR = os.path.join(ROOT, "debug")


def enable_dpi_awareness():
    """让本进程按物理像素工作，避免系统缩放(125%/150%)导致坐标错位"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


enable_dpi_awareness()

USER32 = ctypes.WinDLL("user32", use_last_error=True)


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


# ---------------- 按键状态 ----------------
VK_F7, VK_F8, VK_F9, VK_F10 = 0x76, 0x77, 0x78, 0x79


def key_down(vk):
    return bool(USER32.GetAsyncKeyState(vk) & 0x8000)


# ---------------- 窗口 ----------------
def foreground_hwnd():
    return USER32.GetForegroundWindow()


def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    USER32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_title(hwnd):
    n = USER32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(max(1, n + 1))
    USER32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value


def client_rect_on_screen(hwnd):
    """返回窗口客户区在屏幕上的 (x, y, w, h)"""
    rc = RECT()
    USER32.GetClientRect(hwnd, ctypes.byref(rc))
    pt = POINT(0, 0)
    USER32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, rc.right - rc.left, rc.bottom - rc.top


# ---------------- 鼠标输入（SendInput） ----------------
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT)]

    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79


def _send_mouse(flags, dx=0, dy=0):
    inp = INPUT(type=0)
    inp.mi = MOUSEINPUT(dx, dy, 0, flags, 0, 0)
    return bool(USER32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)))


def move_to(x, y):
    vx = USER32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = USER32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = max(1, USER32.GetSystemMetrics(SM_CXVIRTUALSCREEN) - 1)
    vh = max(1, USER32.GetSystemMetrics(SM_CYVIRTUALSCREEN) - 1)
    dx = int(round((x - vx) * 65535.0 / vw))
    dy = int(round((y - vy) * 65535.0 / vh))
    return _send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, dx, dy)


def click(x=None, y=None, hold=0.045, hover=0.025):
    """点击鼠标左键。返回 True=事件已送入系统；False=被系统拦截（常见于游戏以管理员权限运行）"""
    if x is not None:
        if not move_to(x, y):
            return False
        time.sleep(hover)  # 先让光标在目标上停一下，游戏更好识别
    ok = _send_mouse(MOUSEEVENTF_LEFTDOWN)
    time.sleep(hold)
    ok = _send_mouse(MOUSEEVENTF_LEFTUP) and ok
    return ok


# ---------------- 截图 ----------------
class Grabber:
    """按窗口客户区坐标截图。rect 为 (x, y, w, h)，相对客户区左上角；rect=None 截整个客户区"""

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.sct = mss.mss()

    def geometry(self):
        return client_rect_on_screen(self.hwnd)

    def grab(self, rect=None):
        ox, oy, cw, ch = self.geometry()
        if cw <= 0 or ch <= 0:
            return None
        if rect is None:
            rx, ry, rw, rh = 0, 0, cw, ch
        else:
            rx, ry, rw, rh = rect
            rx = max(0, min(int(rx), cw - 1))
            ry = max(0, min(int(ry), ch - 1))
            rw = min(int(rw), cw - rx)
            rh = min(int(rh), ch - ry)
        if rw <= 0 or rh <= 0:
            return None
        frame = np.asarray(self.sct.grab({"left": ox + rx, "top": oy + ry, "width": rw, "height": rh}))
        return np.ascontiguousarray(frame[:, :, :3])


# ---------------- 图像文件（支持中文路径） ----------------
def imread(path):
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite(path, img):
    ext = os.path.splitext(path)[1] or ".png"
    ok, buf = cv2.imencode(ext, img)
    if ok:
        buf.tofile(path)
    return ok


def match_score(cur, tpl):
    """当前画面与模板的相似度 0~1，1 表示完全一致"""
    if cur is None or tpl is None:
        return 0.0
    if cur.shape[0] < tpl.shape[0] or cur.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(cur, tpl, cv2.TM_SQDIFF_NORMED)
    v = float(res.min())
    if v != v:  # nan
        return 0.0
    return max(0.0, min(1.0, 1.0 - v))


def element_tpl_path(name):
    return os.path.join(TPL_DIR, name + ".png")


def load_template(name):
    p = element_tpl_path(name)
    if not os.path.exists(p):
        return None
    return imread(p)


# ---------------- 配置 ----------------
DEFAULT_CONFIG = {
    # 校准时游戏窗口客户区大小，运行时必须一致
    "window_size": None,
    # 元素表：name -> {"rect": [x, y, w, h], "threshold": 0.8}
    # stars 例外：{"type": "gold3", "rect": [...], "bands": [[y1,y2]*3], "min_gold": 150}
    "elements": {},
    # 模板匹配时在 rect 四周各多抓几像素做搜索，容忍截图与实际窗口差 1~N 像素
    "search_pad": 4,
    # 允许实际窗口客户区与截图尺寸相差多少像素（截图 2559x1599 vs 实际 2560x1600）
    "size_tolerance": 4,
    "default_threshold": 0.78,
    "star_threshold": 0.90,
    # 点锤子时相对锤子模板中心的偏移（像素）
    "hammer_offset": [0, 0],
    # 两次锤子点击的间隔（秒）与按下时长：半秒一次，不露馅
    "hammer_interval": 0.5,
    "hammer_hold": 0.012,
    # 可选：若每轮结束选关会重置，需要校准名为 stage 的元素并把这里填 "stage"
    "optional_stage": "",
    "stage_click_interval": 0.6,
    # 结算界面点哪个按钮结束本轮："claim"=领取（拿奖励，默认）/ "exit"=退出（拿不到奖励）
    "exit_choice": "claim",
    # 点开始/退出后把鼠标挪到窗口左下角，避免悬停高亮影响下次模板匹配
    "park_cursor": True,
    # 打开脚本后自动绑定前台游戏窗口（默认关：改成像 BetterGI 那样由 F8 启动）
    "auto_bind": False,
    "timings": {
        "click_settle": 0.25,       # 点开始/退出图标/结算按钮前的最短等待
        "wait_start": 20.0,         # 等待「开始营业」按钮出现的超时
        "wait_hammer": 10.0,        # 点开始后等待锤子出现的超时
        "hammer_gone_grace": 1.0,   # 锤子连续消失多久判定本轮结束
        "finish": 8.0               # 点左上角退出图标后等待结算/回到选关的超时
    },
    "probe_interval": 0.15
}


def _merge(base, extra):
    out = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return _merge(DEFAULT_CONFIG, json.load(f))
        except Exception as e:
            print(f"[警告] 读取 config.json 失败({e})，改用默认配置")
    return _merge(DEFAULT_CONFIG, {})


def save_config(cfg):
    data = {k: v for k, v in cfg.items() if not k.startswith("_") and k in DEFAULT_CONFIG}
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
