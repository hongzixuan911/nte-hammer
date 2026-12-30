# -*- coding: utf-8 -*-
"""异环「咖啡机关枪」自动砸锤脚本（BetterGI 风格：左下角日志浮窗 + 热键控制）

用法（桌面双击 异环自动砸锤.bat）：
  1. 双击启动（会请求管理员权限，点“是”），屏幕左下角出现日志浮窗
  2. 想先停着就按 F9（暂停）
  3. 打开游戏，进到 3-6「开始营业」界面
  4. 按 F8 启动：点开始营业 -> 半秒一下点锤子 -> 三星全亮 -> 左上角退出 -> 结算点「领取」 -> 下一轮

热键：
  F8   启动 / 继续（未绑定时绑定当前前台游戏窗口；已暂停则恢复）
  F9   暂停 / 继续
  F7   保存带标注的调试图到 debug/，并在浮窗/控制台打印各元素分数
  F10  退出脚本

命令行（调试用，走 hammer.bat 控制台窗口）：
  hammer.bat --probe          不点击，只实时显示各元素分数
  hammer.bat --once           只跑一轮
  hammer.bat --click start    点击测试：点一下指定元素并报告是否生效
  hammer.bat --interval 0.05  覆盖锤子点击间隔
"""
import argparse
import ctypes
import os
import sys
import time

import cv2
import numpy as np

import common as C

BANNER = """
============================================================
  异环 · 咖啡机关枪 自动砸锤脚本
  开始营业 -> 锤子(0.5s/下) -> 三星全亮 -> 左上角退出 -> 结算点领取
  F8 启动/继续   F9 暂停   F7 调试图   F10 退出
============================================================
"""

STATE_DESC = {
    "START": "等待「开始营业」按钮",
    "HAMMER_WAIT": "等待小游戏里出现锤子",
    "HAMMER": "狂点锤子中",
    "FINISH": "收尾：退出图标 -> 结算退出",
}

REQUIRED = ("start", "hammer", "ingame_exit")
LOG_PATH = os.path.join(C.DEBUG_DIR, "run.log")

GREEN = (120, 220, 120)
AMBER = (255, 196, 80)
RED = (255, 110, 110)
BLUE = (170, 210, 255)
GREY = (225, 225, 225)


def write_logfile(line):
    try:
        os.makedirs(C.DEBUG_DIR, exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 2_000_000:
            os.replace(LOG_PATH, LOG_PATH + ".old")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    """用 UAC 以管理员身份重新启动自己；返回 True 表示已拉起新进程（本进程应退出）"""
    try:
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            w = exe[:-len("python.exe")] + "pythonw.exe"
            if os.path.exists(w):
                exe = w
        params = '"{}"'.format(os.path.abspath(__file__))
        for a in sys.argv[1:]:
            params += ' "{}"'.format(a)
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params,
                                                  os.path.dirname(os.path.abspath(__file__)), 1)
        return int(ret) > 32
    except Exception:
        return False


class Bot:
    def __init__(self, args):
        self.args = args
        self.cfg = C.load_config()
        self.pad = int(self.cfg.get("search_pad", 4))
        self.size_tol = int(self.cfg.get("size_tolerance", 4))
        self._last = {}          # name -> (score, cx, cy, ts)
        self.thr = {}
        self.items = {}          # name -> (rect, tpl)
        self.stars_spec = None   # gold3 星星区域规格
        self.exit_choice = "exit"
        self.armed = False
        self.hwnd = None
        self.grabber = None
        self.paused = True       # 启动后先待机，按 F8 才开始
        self.pause_at = time.time()
        self.focus_lost = False
        self.focus_at = 0.0
        self.quit = False
        self.finished = False
        self.k_prev = {k: False for k in ("F7", "F8", "F9", "F10")}
        self.state = "START"
        self.state_t = time.time()
        self.stage_clicked = False
        self.miss = 0
        self.rounds_done = 0
        self.round_start = 0.0
        self.round_times = []
        self.retry_on_resume = False
        self.last_xy = None
        self.finish_exit_done = False
        self.finish_t = 0.0
        self.result_clicked = False
        self.overlay = None
        self.use_overlay = True
        self.debug_mode = bool(getattr(args, "probe", False) or getattr(args, "click", None))

        missing = []
        for name, el in self.cfg["elements"].items():
            if el.get("type") == "gold3":
                if name == "stars":
                    self.stars_spec = el
                continue
            rect = el.get("rect")
            tpl = C.load_template(name)
            if not rect or len(rect) != 4 or tpl is None:
                if name in REQUIRED:
                    missing.append(name)
                continue
            w, h = int(rect[2]), int(rect[3])
            if tpl.shape[1] != w or tpl.shape[0] != h:
                print(f"[警告] 元素 {name} 的模板尺寸 {tpl.shape[1]}x{tpl.shape[0]} 与 rect {w}x{h} 不一致，按模板尺寸截取")
            self.items[name] = ((int(rect[0]), int(rect[1]), tpl.shape[1], tpl.shape[0]), tpl)
            self.thr[name] = float(el.get("threshold", self.cfg["default_threshold"]))
        if self.stars_spec is None:
            missing.append("stars")

        self.exit_choice = self.cfg.get("exit_choice", "exit")
        if self.exit_choice not in self.items:
            alt = next((n for n in ("exit", "claim") if n in self.items), None)
            if alt is None:
                missing.append("exit")
            else:
                print(f"[警告] exit_choice={self.exit_choice} 未校准，改用 [{alt}]")
                self.exit_choice = alt

        if missing:
            raise SystemExit("缺少必须校准的元素: " + ", ".join(missing) +
                             "\n请先运行 calib.bat 或 precalib.py 生成模板")

    # ---------------- 日志 / 浮窗 ----------------
    def log(self, msg, color=None):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        try:
            print(line, flush=True)
        except Exception:
            pass
        write_logfile(line)
        if self.overlay is not None:
            self.overlay.log(msg, color or GREY, ts=True)

    def set_status(self, text, color=GREEN):
        if self.overlay is not None:
            self.overlay.set_status(text, color)

    def pump_overlay(self):
        if self.overlay is not None:
            self.overlay.pump()

    # ---------------- 检测 ----------------
    def locate(self, name):
        """在 rect 四周各扩 search_pad 像素区域内搜索模板，返回 (相似度, 匹配中心 x, 匹配中心 y)，坐标为窗口客户区坐标"""
        rect, tpl = self.items[name]
        x, y, w, h = rect
        pad = self.pad
        cur = self.grabber.grab((x - pad, y - pad, w + 2 * pad, h + 2 * pad))
        cx, cy = x + w / 2.0, y + h / 2.0
        if cur is None or cur.shape[0] < tpl.shape[0] or cur.shape[1] < tpl.shape[1]:
            return 0.0, cx, cy
        res = cv2.matchTemplate(cur, tpl, cv2.TM_SQDIFF_NORMED)
        v, _, (mx, my), _ = cv2.minMaxLoc(res)
        v = float(v)
        if v != v:  # nan
            return 0.0, cx, cy
        score = max(0.0, min(1.0, 1.0 - v))
        gx = max(0, x - pad)
        gy = max(0, y - pad)
        return score, gx + mx + tpl.shape[1] / 2.0, gy + my + tpl.shape[0] / 2.0

    def score(self, name):
        s, cx, cy = self.locate(name)
        self._last[name] = (s, cx, cy, time.time())
        return s

    def star_counts(self):
        """三行星星各自的金色像素数"""
        spec = self.stars_spec
        if not spec:
            return [0, 0, 0]
        cur = self.grabber.grab(tuple(spec["rect"]))
        if cur is None:
            return [0] * len(spec.get("bands", []))
        b = cur[:, :, 0].astype("int32")
        g = cur[:, :, 1].astype("int32")
        r = cur[:, :, 2].astype("int32")
        gold = (r > 170) & (g > 110) & ((r - b) > 90)
        out = []
        for y1, y2 in spec.get("bands", []):
            out.append(int(gold[int(y1):int(y2)].sum()))
        return out

    def stars_lit(self):
        cnt = self.star_counts()
        need = int(self.stars_spec.get("min_gold", 150)) if self.stars_spec else 10 ** 9
        return bool(cnt) and all(c >= need for c in cnt)

    # ---------------- 鼠标 ----------------
    def click_el(self, name):
        """点击元素：优先点最近一次模板匹配到的实际位置（能自动跟随 1~N 像素的位移），否则点 rect 中心"""
        cache = self._last.get(name)
        if cache and time.time() - cache[3] < 0.8:
            cx, cy = cache[1], cache[2]
        else:
            _, cx, cy = self.locate(name)
        if name == "hammer":
            off = self.cfg.get("hammer_offset") or [0, 0]
            cx += off[0]
            cy += off[1]
        ox, oy, _, _ = self.grabber.geometry()
        x, y = int(round(ox + cx)), int(round(oy + cy))
        if name == "hammer":
            hold = float(self.cfg.get("hammer_hold", 0.012))
            hover = 0.003
            post = 0.0
        else:
            hold = 0.05
            hover = 0.03
            post = 0.06
        if self.last_xy == (x, y):
            ok = C.click(None, None, hold=hold)
        else:
            ok = C.click(x, y, hold=hold, hover=hover)
            self.last_xy = (x, y)
        if not ok:
            raise RuntimeError("模拟鼠标事件被系统拦截了。通常是游戏以管理员权限运行，"
                               "请右键「异环自动砸锤.bat」→ 以管理员身份运行")
        if post:
            time.sleep(post)  # 等游戏消化这次点击再挪走光标

    def park_cursor(self):
        if not self.cfg.get("park_cursor", True) or self.grabber is None:
            return
        ox, oy, cw, ch = self.grabber.geometry()
        if cw > 0 and ch > 0:
            C.move_to(ox + 6, oy + ch - 6)
            self.last_xy = None

    def goto(self, state):
        self.state = state
        self.state_t = time.time()
        if state == "START":
            self.stage_clicked = False
        elif state == "HAMMER":
            self.miss = 0
        elif state == "FINISH":
            self.finish_exit_done = False
            self.result_clicked = False
            self.finish_t = self.state_t
        print(f"  -> {STATE_DESC[state]}", flush=True)
        self.set_status(f"运行中 · {STATE_DESC[state]}", GREEN)

    # ---------------- 热键 ----------------
    def poll_hotkeys(self):
        self.pump_overlay()
        cur = {"F7": C.key_down(C.VK_F7), "F8": C.key_down(C.VK_F8),
               "F9": C.key_down(C.VK_F9), "F10": C.key_down(C.VK_F10)}
        edge = {k: (cur[k] and not self.k_prev[k]) for k in cur}
        self.k_prev = cur
        if edge["F10"]:
            print("F10 退出", flush=True)
            self.quit = True
            return
        if self.debug_mode:
            if edge["F9"]:
                print("F9 退出", flush=True)
                self.quit = True
                return
            if edge["F8"] and not self.armed:
                self.arm()
            if edge["F7"] and self.armed:
                print()
                self.debug_dump()
            return
        if edge["F8"]:
            self.on_f8()
        if edge["F9"]:
            self.on_f9()
        if edge["F7"] and self.armed:
            print()
            self.debug_dump()

    def on_f8(self):
        if not self.armed:
            self.arm()
        elif self.paused:
            self._resume()
        else:
            self.log("已经在运行中（暂停按 F9）", BLUE)

    def on_f9(self):
        if not self.armed:
            self.paused = True
            self.set_status("已暂停 · 到「开始营业」界面按 F8 启动", AMBER)
            self.log("已暂停。进游戏到 3-6「开始营业」界面后按 F8 启动", AMBER)
            return
        if self.paused:
            self._resume()
        else:
            self._pause("已暂停（按 F8 或 F9 继续）")

    def _pause(self, msg):
        self.paused = True
        self.pause_at = time.time()
        self.set_status("已暂停 · 按 F8/F9 继续", AMBER)
        self.log(msg, AMBER)

    def _resume(self):
        self.paused = False
        now = time.time()
        if self.retry_on_resume:
            self.state_t = now
            self.retry_on_resume = False
        else:
            self.state_t += now - self.pause_at
        self.set_status(f"运行中 · {STATE_DESC.get(self.state, '')}", GREEN)
        self.log("继续运行", GREEN)

    # ---------------- 绑定 / 超时 / 调试 ----------------
    def arm(self, hwnd=None):
        if hwnd is None:
            hwnd = C.foreground_hwnd()
        try:
            cls = C.window_class(hwnd)
        except Exception:
            cls = ""
        if cls in self.BAD_CLASSES:
            self.log("当前前台是桌面/终端/系统界面，不是游戏窗口。切到游戏窗口后再按 F8", RED)
            return False
        ox, oy, w, h = C.client_rect_on_screen(hwnd)
        if w <= 0 or h <= 0:
            self.log("当前前台窗口没有有效客户区，请先切到游戏窗口再按 F8", RED)
            return False
        ws = self.cfg.get("window_size")
        if ws and (abs(w - ws[0]) > self.size_tol or abs(h - ws[1]) > self.size_tol):
            self.log(f"前台窗口 {w}x{h} 与截图 {ws[0]}x{ws[1]} 不一致（不是游戏窗口？）请切到游戏窗口再按 F8", RED)
            return False
        self.hwnd = hwnd
        self.grabber = C.Grabber(hwnd)
        self.armed = True
        self.paused = False
        self.retry_on_resume = False
        self.state = "START"
        self.state_t = time.time()
        self.stage_clicked = False
        self.focus_lost = False
        try:
            title = C.window_title(hwnd)
        except Exception:
            title = ""
        self.log(f"已绑定窗口「{title[:26]}」({w}x{h})，开始循环", GREEN)
        self.set_status(f"运行中 · {STATE_DESC['START']}", GREEN)
        return True

    BAD_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow",
                   "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                   "Windows.UI.Core.CoreWindow", "MultitaskingViewFrame", "ForegroundStaging"}

    def try_auto_bind(self):
        """auto_bind 打开时：前台窗口客户区尺寸与截图一致（且不是终端/桌面）就自动绑定"""
        hwnd = C.foreground_hwnd()
        if not hwnd:
            return
        ws = self.cfg.get("window_size")
        if not ws:
            return
        try:
            if C.window_class(hwnd) in self.BAD_CLASSES:
                return
            ox, oy, w, h = C.client_rect_on_screen(hwnd)
        except Exception:
            return
        if abs(w - ws[0]) <= self.size_tol and abs(h - ws[1]) <= self.size_tol:
            self.arm(hwnd)

    def timeout_state(self, msg):
        print(flush=True)
        self.log("[超时] " + msg, RED)
        self.debug_dump()
        self.paused = True
        self.pause_at = time.time()
        self.retry_on_resume = True
        self.set_status("已暂停(超时) · 看日志后按 F8 重试", RED)
        self.log("已自动暂停。处理完后按 F8 重试当前步骤，或按 F10 退出", AMBER)

    def debug_dump(self):
        try:
            img = self.grabber.grab()
        except Exception as e:
            self.log(f"抓图失败: {e}", RED)
            return
        if img is None:
            self.log("抓图失败（窗口无效）", RED)
            return
        os.makedirs(C.DEBUG_DIR, exist_ok=True)
        vis = img.copy()
        parts = []
        for name, (rect, tpl) in self.items.items():
            x, y, w, h = rect
            s = self.score(name)
            ok = s >= self.thr.get(name, 0.0)
            col = (0, 220, 0) if ok else (0, 0, 255)
            cv2.rectangle(vis, (x, y), (x + w - 1, y + h - 1), col, 2)
            label = f"{name}:{s:.2f}/{self.thr.get(name, 0.0):.2f}"
            ty = max(16, y - 6)
            cv2.putText(vis, label, (x, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(vis, label, (x, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 1, cv2.LINE_AA)
            parts.append(f"{name}={s:.3f}(阈值{self.thr.get(name, 0.0):.2f})")
        if self.stars_spec:
            spec = self.stars_spec
            x, y, w, h = spec["rect"]
            cnt = self.star_counts()
            need = int(spec.get("min_gold", 150))
            lit = self.stars_lit()
            col = (0, 220, 0) if lit else (0, 0, 255)
            cv2.rectangle(vis, (x, y), (x + w - 1, y + h - 1), col, 2)
            for (y1, y2) in spec["bands"]:
                yy1 = max(0, min(vis.shape[0] - 1, y + int(y1)))
                yy2 = max(0, min(vis.shape[0] - 1, y + int(y2)))
                cv2.rectangle(vis, (x + 2, yy1), (x + w - 3, yy2), (255, 200, 0), 1)
            label = "stars gold=" + "/".join(str(c) for c in cnt) + f" need>={need}"
            lx = max(5, x - 420)
            ly = max(22, y - 6)
            cv2.putText(vis, label, (lx, ly), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(vis, label, (lx, ly), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 1, cv2.LINE_AA)
            parts.append("stars_gold=" + "/".join(str(c) for c in cnt) + f"(min{need})")
        p = os.path.join(C.DEBUG_DIR, time.strftime("debug_%Y%m%d_%H%M%S") + ".png")
        C.imwrite(p, vis)
        try:
            print("[调试] " + "  ".join(parts), flush=True)
            print(f"[调试] 标注截图: {p}", flush=True)
        except Exception:
            pass
        write_logfile("[调试] " + "  ".join(parts))
        if self.overlay is not None:
            self.overlay.log("调试图: " + os.path.basename(p), BLUE)

    # ---------------- 状态机 ----------------
    def tick(self, now, loop_t0):
        el = now - self.state_t
        tim = self.cfg["timings"]

        if self.state == "START":
            stage = self.cfg.get("optional_stage") or ""
            if stage and stage in self.items and not self.stage_clicked and el > 0.4 \
                    and self.score(stage) >= self.thr.get(stage, self.cfg["default_threshold"]):
                self.click_el(stage)
                self.log(f"点击关卡 [{stage}]")
                self.stage_clicked = True
                self.state_t = now
                time.sleep(float(self.cfg.get("stage_click_interval", 0.6)))
                return
            if self.score("start") >= self.thr["start"]:
                sc = self._last.get("start", (0.0,))[0]
                self.round_start = now
                self.click_el("start")
                self.park_cursor()
                self.log(f"第 {self.rounds_done + 1} 轮：点击「开始营业」(匹配 {sc:.2f})")
                self.goto("HAMMER_WAIT")
                return
            if el > float(tim["wait_start"]):
                self.timeout_state(f"{tim['wait_start']}s 内没找到「开始营业」按钮(start 模板)。"
                                   "确认：停在关卡选择界面、分辨率/窗口大小与截图一致。")

        elif self.state == "HAMMER_WAIT":
            if self.score("hammer") >= self.thr["hammer"]:
                self.log("锤子已出现，开始狂点")
                self.goto("HAMMER")
                return
            if el > float(tim["wait_hammer"]):
                self.timeout_state(f"点击开始后 {tim['wait_hammer']}s 内没看到锤子(hammer 模板)。"
                                   "确认：点「开始营业」后是否还需要再点一次确认。")

        elif self.state == "HAMMER":
            if self.stars_lit():
                cnt = self.star_counts()
                self.log(f"三颗星全亮（本轮 {now - self.round_start:.1f}s，gold={'/'.join(map(str, cnt))}），准备点左上角退出")
                self.goto("FINISH")
                return
            if self.score("hammer") >= self.thr["hammer"]:
                self.miss = 0
                self.click_el("hammer")
            else:
                self.miss += 1
                iv = max(float(self.cfg["hammer_interval"]), 0.02)
                if self.miss * iv >= float(tim["hammer_gone_grace"]):
                    # 锤子消失了：可能已经进入结算/回到选关，逐一判断
                    if self.stars_lit():
                        self.log("锤子消失，但三颗星已亮 -> 收尾")
                        self.goto("FINISH")
                    elif self.score(self.exit_choice) >= self.thr[self.exit_choice]:
                        self.log("锤子消失且出现结算「退出」-> 收尾")
                        self.goto("FINISH")
                        self.finish_exit_done = True
                        self.finish_t = now
                    elif self.score("start") >= self.thr["start"]:
                        self.log("锤子消失且已回到关卡选择界面 -> 本轮结束")
                        self._round_done(now)
                    else:
                        self.timeout_state("锤子按钮从小游戏里消失了，结算/选关界面也都没出现。")
                    return
            iv = float(self.cfg["hammer_interval"])
            spent = time.perf_counter() - loop_t0
            if spent < iv:
                time.sleep(iv - spent)

        elif self.state == "FINISH":
            if not self.finish_exit_done:
                if el < float(tim["click_settle"]):
                    return
                if self.score("ingame_exit") >= self.thr["ingame_exit"]:
                    self.click_el("ingame_exit")
                    self.park_cursor()
                    self.log("点击左上角退出图标")
                    self.finish_exit_done = True
                    self.finish_t = now
                    return
                # 已经不在游戏内（游戏自己结算了/已退回选关）
                if self.score(self.exit_choice) >= self.thr[self.exit_choice]:
                    self.finish_exit_done = True
                    self.finish_t = now
                    return
                if self.score("start") >= self.thr["start"]:
                    self.log("已回到关卡选择界面")
                    self._round_done(now)
                    return
                if el > 3.0:
                    self.timeout_state("找不到左上角退出图标(ingame_exit)，也没看到结算/选关界面。")
                return

            if now - self.finish_t < 0.35:
                return
            if "confirm" in self.items and self.score("confirm") >= self.thr.get("confirm", 0.8):
                self.click_el("confirm")
                self.log("点击后续按钮 [confirm]")
                self.finish_t = now
                return
            if self.score("start") >= self.thr["start"]:
                self.log("已回到关卡选择界面")
                self._round_done(now)
                return
            if not self.result_clicked and self.score(self.exit_choice) >= self.thr[self.exit_choice]:
                self.click_el(self.exit_choice)
                self.park_cursor()
                self.log(f"点击结算界面的「{self.exit_choice}」")
                self.result_clicked = True
                self.finish_t = now
                return
            if now - self.finish_t > float(tim["finish"]):
                self.timeout_state("点了左上角退出图标后，既没等到结算界面的「退出/领取」按钮，"
                                   "也没回到「开始营业」界面。")

    def _round_done(self, now):
        dt = now - self.round_start
        self.rounds_done += 1
        self.round_times.append(dt)
        self.log(f"第 {self.rounds_done} 轮完成，用时 {dt:.1f}s（累计 {self.rounds_done} 轮）", GREEN)
        if self.args.once:
            self.finished = True
            self.quit = True
            return
        self.goto("START")

    # ---------------- 主循环 ----------------
    def run(self):
        print(BANNER)
        print("已加载: " + ", ".join(f"{k}({self.thr[k]:.2f})" for k in self.items)
              + f" + stars(gold3, min_gold={self.stars_spec.get('min_gold')})")
        if self.use_overlay:
            try:
                from overlay import Overlay
                self.overlay = Overlay()
            except Exception as e:
                print("浮窗不可用（仅控制台/日志文件）：", e)
                self.overlay = None
        self.set_status("待机 · 到「开始营业」界面按 F8 启动", AMBER)
        self.log("脚本已就绪：进 3-6 到「开始营业」界面按 F8 启动；F9 暂停；F7 调试图；F10 退出", BLUE)
        if not is_admin():
            self.log("提示：未以管理员身份运行。若游戏是管理员权限，点击会被系统拦截——请以管理员身份运行", AMBER)
        while not self.quit:
            self.poll_hotkeys()
            if self.quit:
                break
            if not self.armed:
                if self.cfg.get("auto_bind", False):
                    self.try_auto_bind()
                time.sleep(0.02)
                continue
            if self.paused:
                time.sleep(0.02)
                continue
            now = time.time()
            if C.foreground_hwnd() != self.hwnd:
                if not self.focus_lost:
                    self.focus_lost = True
                    self.focus_at = now
                    self.log("游戏窗口不在前台，暂时挂起（切回游戏窗口自动继续）", AMBER)
                    self.set_status("挂起中 · 游戏窗口不在前台", AMBER)
                time.sleep(0.05)
                continue
            if self.focus_lost:
                self.focus_lost = False
                self.state_t += now - self.focus_at
                self.log("回到游戏窗口，继续", GREEN)
                self.set_status(f"运行中 · {STATE_DESC.get(self.state, '')}", GREEN)
            loop_t0 = time.perf_counter()
            pre_state = self.state
            try:
                self.tick(now, loop_t0)
            except Exception as e:  # 不让意外异常直接崩掉，停住并提示
                self.timeout_state(f"运行异常: {type(e).__name__}: {e}")
            if pre_state != "HAMMER":
                time.sleep(0.02)  # 等待类状态限速，避免空转吃 CPU
        if self.overlay is not None:
            self.overlay.close()
        if self.finished and self.round_times:
            avg = sum(self.round_times) / len(self.round_times)
            print(f"\n完成 {self.rounds_done} 轮，平均每轮 {avg:.1f}s。")


def run_probe(bot):
    print(BANNER)
    print("探测模式（不会点击）：切到游戏窗口按 F8 绑定；F7 存调试图，F9 退出。\n")
    interval = float(bot.cfg.get("probe_interval", 0.15))
    line_len = 0
    while not bot.quit:
        bot.poll_hotkeys()
        if bot.quit:
            break
        if not bot.armed:
            time.sleep(0.03)
            continue
        if C.foreground_hwnd() != bot.hwnd:
            if not bot.focus_lost:
                bot.focus_lost = True
                print("\n游戏窗口不在前台，暂停显示（切回游戏自动继续）")
            time.sleep(0.05)
            continue
        if bot.focus_lost:
            bot.focus_lost = False
        parts = []
        for name in bot.items:
            parts.append(f"{name}={bot.score(name):.2f}")
        if bot.stars_spec:
            cnt = bot.star_counts()
            need = int(bot.stars_spec.get("min_gold", 150))
            lit = "3/3" if bot.stars_lit() else f"{sum(1 for c in cnt if c >= need)}/3"
            parts.append(f"stars={lit}")
        line = "  ".join(parts) + f"   [{STATE_DESC.get(bot.state, '')}]"
        pad = max(0, line_len - len(line))
        sys.stdout.write("\r" + line + " " * pad)
        sys.stdout.flush()
        line_len = len(line)
        time.sleep(interval)


def run_clicktest(bot, name):
    """点击测试：绑定窗口后对某个元素点一下，报告是否生效、画面是否变化"""
    if name not in bot.items:
        raise SystemExit(f"没有元素 [{name}]，可选: {', '.join(bot.items)}")
    print(BANNER)
    print(f"点击测试：切到游戏窗口按 F8 绑定后会对 [{name}] 点一下（约 1.5 秒后结束）。\n")
    while not bot.quit and not bot.armed:
        bot.poll_hotkeys()
        time.sleep(0.03)
    if bot.quit:
        return
    time.sleep(0.7)
    s, cx, cy = bot.locate(name)
    ox, oy, _, _ = bot.grabber.geometry()
    print(f"[测试] {name} 匹配分数={s:.3f}（阈值 {bot.thr.get(name)}）  窗口内坐标=({cx:.0f},{cy:.0f})  屏幕坐标=({ox + cx:.0f},{oy + cy:.0f})")
    os.makedirs(C.DEBUG_DIR, exist_ok=True)
    before = bot.grabber.grab()
    C.imwrite(os.path.join(C.DEBUG_DIR, "clicktest_before.png"), before)
    ok = C.click(int(round(ox + cx)), int(round(oy + cy)), hold=0.05, hover=0.03)
    print(f"[测试] SendInput 调用: {'成功送入' if ok else '被系统拦截（需要管理员权限运行）'}")
    time.sleep(1.6)
    after = bot.grabber.grab()
    C.imwrite(os.path.join(C.DEBUG_DIR, "clicktest_after.png"), after)
    if after is not None and before is not None and after.shape == before.shape:
        diff = float(np.mean(np.abs(after.astype("int16") - before.astype("int16"))))
        print(f"[测试] 点击后画面平均差异={diff:.2f}（大于 0.5 说明画面变了、点击生效；约等于 0 说明没反应）")
    print("[测试] 点击后各元素分数：")
    for nm in bot.items:
        print(f"    {nm:<12} {bot.score(nm):.2f}  (阈值 {bot.thr.get(nm)})")
    if bot.stars_spec:
        print(f"    stars        gold={bot.star_counts()}")
    print("[测试] 前后截图已存到 debug/clicktest_before.png、debug/clicktest_after.png")


def main():
    try:
        if sys.stdout is None:  # pythonw 启动时无控制台
            sys.stdout = open(os.devnull, "w", encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        if sys.stderr is None:
            os.makedirs(C.DEBUG_DIR, exist_ok=True)
            sys.stderr = open(os.path.join(C.DEBUG_DIR, "stderr.log"), "a", encoding="utf-8", errors="replace")
    except Exception:
        pass

    p = argparse.ArgumentParser(description="异环咖啡机关枪 自动砸锤脚本")
    p.add_argument("--probe", action="store_true", help="探测模式：只显示匹配分数，不点击")
    p.add_argument("--once", action="store_true", help="只跑一轮")
    p.add_argument("--click", default=None, metavar="元素名", help="点击测试：对指定元素点一下并报告结果，如 --click start")
    p.add_argument("--interval", type=float, default=None, help="锤子点击间隔（秒），覆盖配置")
    args = p.parse_args()

    # 开机自提权：没有管理员权限就弹 UAC 重新拉起自己（BetterGI 也是管理员跑）
    if not is_admin() and not os.environ.get("NTE_NO_ELEVATE"):
        if relaunch_as_admin():
            return

    bot = Bot(args)
    if args.interval is not None:
        bot.cfg["hammer_interval"] = args.interval
    try:
        if args.click:
            run_clicktest(bot, args.click)
        elif args.probe:
            run_probe(bot)
        else:
            bot.run()
    except KeyboardInterrupt:
        print("\n已中断")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        import traceback
        tb = traceback.format_exc()
        try:
            os.makedirs(C.DEBUG_DIR, exist_ok=True)
            with open(os.path.join(C.DEBUG_DIR, "startup_error.log"), "a", encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n{tb}\n")
        except Exception:
            pass
        try:
            ctypes.windll.user32.MessageBoxW(None, "脚本启动失败：\n" + tb[-800:], "异环自动砸锤", 0x10)
        except Exception:
            pass
        raise
