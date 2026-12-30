# -*- coding: utf-8 -*-
"""离线自测：用 shots/raw 里的 4 张真实截图模拟游戏界面，跑完整状态机（不会动真实鼠标）

验证内容：真实模板/阈值在真实截图上的匹配、点击坐标落在预期按钮内、
“开始营业 -> 锤子 -> 三星 -> 左上角退出 -> 结算退出 -> 回选关”整条链路。

运行： .venv\\Scripts\\python.exe selftest.py
"""
import argparse
import os
import sys
import threading

import numpy as np

import common as C

RAW = os.path.join(C.SHOT_DIR, "raw")
N_HITS = 6  # 模拟点几下锤子后三星全亮


class Sim:
    """模拟真实窗口 2560x1600，而截图是 2559x1599：把截图放到画布 (1,1) 处，
    相当于所有界面元素都比模板坐标偏 (+1, +1)，用来验证 search_pad 的容错。"""

    SHIFT = 1

    def __init__(self, cfg):
        self.cfg = cfg
        self.frames = {n: C.imread(os.path.join(RAW, n)) for n in
                       ("01_start_select.png", "02_ingame.png", "03_ingame_full_stars.png", "04_result.png")}
        self.els = cfg["elements"]
        sw, sh = cfg["window_size"]
        self.W, self.H = sw + self.SHIFT, sh + self.SHIFT
        self.phase = "SELECT"
        self.hits = 0
        self.rounds = 0
        self.last_mouse = (0, 0)
        self._canvas = {}

    def frame(self):
        if self.phase == "SELECT":
            name = "01_start_select.png"
        elif self.phase == "RESULT":
            name = "04_result.png"
        else:
            name = "03_ingame_full_stars.png" if self.hits >= N_HITS else "02_ingame.png"
        if name not in self._canvas:
            s = self.SHIFT
            canvas = np.zeros((self.H, self.W, 3), np.uint8)
            canvas[s:s + self.frames[name].shape[0], s:s + self.frames[name].shape[1]] = self.frames[name]
            self._canvas[name] = canvas
        return self._canvas[name]

    def render(self, rect=None):
        img = self.frame()
        if rect is None:
            return img
        x, y, w, h = [int(v) for v in rect]
        x = max(0, x); y = max(0, y)
        return img[y:y + h, x:x + w]

    @staticmethod
    def inside(rect, x, y):
        rx, ry, rw, rh = rect
        return rx <= x < rx + rw and ry <= y < ry + rh

    def on_click(self, x, y):
        el = self.els
        if self.phase == "SELECT" and self.inside(el["start"]["rect"], x, y):
            self.phase = "GAME"
            self.hits = 0
        elif self.phase == "GAME":
            if self.inside(el["hammer"]["rect"], x, y):
                self.hits += 1
            elif self.inside(el["ingame_exit"]["rect"], x, y):
                self.phase = "RESULT"
        elif self.phase == "RESULT" and (self.inside(el["exit"]["rect"], x, y)
                                         or self.inside(el["claim"]["rect"], x, y)):
            self.phase = "SELECT"
            self.rounds += 1


def main():
    import auto_hammer
    cfg = C.load_config()
    sim = Sim(cfg)

    state = {"f8": 0}

    def fake_key_down(vk):
        if vk == C.VK_F8:
            state["f8"] += 1
            return state["f8"] == 1
        if vk == C.VK_F10:
            if sim.rounds < 2:
                return False
            state["f10"] = state.get("f10", 0) + 1
            return state["f10"] >= 40  # 给脚本留时间识别“已回到选关界面”
        return False

    def fake_move(x, y):
        sim.last_mouse = (x, y)
        return True

    def fake_click(x=None, y=None, hold=0.008, hover=0.0):
        if x is None:
            x, y = sim.last_mouse
        sim.last_mouse = (x, y)
        sim.on_click(int(x), int(y))
        return True

    class FakeGrabber:
        def __init__(self, hwnd):
            pass

        def geometry(self):
            return (0, 0, sim.W, sim.H)

        def grab(self, rect=None):
            return sim.render(rect)

    C.foreground_hwnd = lambda: 1
    C.client_rect_on_screen = lambda hwnd: (0, 0, sim.W, sim.H)
    C.key_down = fake_key_down
    C.click = fake_click
    C.move_to = fake_move
    C.Grabber = FakeGrabber

    args = argparse.Namespace(probe=False, once=False, interval=None, click=None)
    bot = auto_hammer.Bot(args)
    bot.use_overlay = False
    bot.cfg["hammer_interval"] = 0.01  # 缩一点点击间隔让测试快些
    t = threading.Thread(target=bot.run, daemon=True)
    t.start()
    t.join(40)
    assert not t.is_alive(), "状态机没有在 40s 内结束（可能卡在暂停/超时）"

    print(f"[check] 脚本完成轮数={bot.rounds_done} 模拟完成轮数={sim.rounds} "
          f"每轮用时={[round(x, 2) for x in bot.round_times]}")
    assert bot.rounds_done == 2 and sim.rounds == 2
    assert sim.hits >= N_HITS
    print("SELFTEST PASS")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
