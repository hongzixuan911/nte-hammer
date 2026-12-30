# -*- coding: utf-8 -*-
"""由 4 张原始截图生成模板与 config.json（一次性预处理脚本，可重复运行）

原始截图放在 shots/raw/ 下：
  01_start_select.png   关卡选择界面（含「开始营业」按钮）
  02_ingame.png 小游戏进行中（含左侧锤子按钮、左上角退出图标、未点亮的星星）
  03_ingame_full_stars.png       小游戏进行中且三颗星全部点亮
  04_result.png       结算界面（含「退出」「领取」按钮）

坐标基于 2559x1599 的窗口客户区截图。
"""
import os
import sys

import cv2
import numpy as np

import common as C

RAW = os.path.join(C.SHOT_DIR, "raw")

# 元素模板区域: name -> (源截图, (x, y, w, h))
ELEMENTS = {
    # 「开始营业」按钮（关卡选择界面右下）
    "start": ("01_start_select.png", (2113, 1371, 358, 98)),
    # 小游戏左侧的锤子按钮（含光圈）
    "hammer": ("02_ingame.png", (48, 670, 192, 190)),
    # 小游戏左上角的退出图标（点了之后进入结算界面）
    "ingame_exit": ("02_ingame.png", (22, 20, 80, 88)),
    # 结算界面的「退出」按钮（不额外消耗活力，结束本轮）
    "exit": ("04_result.png", (825, 1155, 376, 85)),
    # 结算界面的「领取」按钮（默认不用；把 config 的 exit_choice 改成 claim 才会点）
    "claim": ("04_result.png", (1349, 1155, 392, 85)),
}

THRESHOLDS = {
    "start": 0.80,
    "hammer": 0.80,
    "ingame_exit": 0.80,
    # 选关界面空白处的浅色块与“退出”模板能有 ~0.89 的相似度，阈值必须抬高
    "exit": 0.93,
    "claim": 0.93,
}

# 三颗星用“金色像素计数”识别，比模板匹配抗闪烁动画
STARS_SPEC = {
    "type": "gold3",
    "rect": [2405, 214, 65, 234],
    "bands": [[10, 52], [95, 137], [181, 223]],  # 相对 rect 顶部的 y 区间（三行星星）
    "min_gold": 150,                              # 每个区间金色像素 >= 该值算点亮（实测亮~1000，不亮~0）
}


def load_raw(name):
    img = C.imread(os.path.join(RAW, name))
    if img is None:
        raise SystemExit(f"找不到原始截图: {os.path.join(RAW, name)}")
    return img


def gold_counts(img, spec):
    x, y, w, h = spec["rect"]
    reg = img[y:y + h, x:x + w].astype(int)
    b, g, r = reg[:, :, 0], reg[:, :, 1], reg[:, :, 2]
    gold = (r > 170) & (g > 110) & ((r - b) > 90)
    return [int(gold[y1:y2].sum()) for (y1, y2) in spec["bands"]]


def main():
    os.makedirs(C.TPL_DIR, exist_ok=True)
    cfg = C.load_config()
    cfg["elements"] = {}
    cfg["window_size"] = None

    for name, (src, (x, y, w, h)) in ELEMENTS.items():
        img = load_raw(src)
        H, W = img.shape[:2]
        if cfg["window_size"] is None:
            cfg["window_size"] = [W, H]
        elif cfg["window_size"] != [W, H]:
            raise SystemExit(f"截图尺寸不一致: {src} 是 {W}x{H}, 期望 {cfg['window_size']}")
        C.imwrite(C.element_tpl_path(name), img[y:y + h, x:x + w])
        cfg["elements"][name] = {"rect": [x, y, w, h], "threshold": THRESHOLDS[name]}
        print(f"[tpl] {name:<12} 来自 {src} rect=({x},{y},{w},{h})")

    x, y, w, h = STARS_SPEC["rect"]
    cfg["elements"]["stars"] = {
        "type": "gold3",
        "rect": [x, y, w, h],
        "bands": STARS_SPEC["bands"],
        "min_gold": STARS_SPEC["min_gold"],
        "threshold": 0.90,
    }
    print(f"[tpl] stars        gold3 rect=({x},{y},{w},{h}) bands={STARS_SPEC['bands']} min_gold={STARS_SPEC['min_gold']}")

    cfg["exit_choice"] = "claim"   # 结算界面点「领取」才能拿到奖励
    cfg["hammer_interval"] = 0.5   # 锤子半秒点一次，别太快
    cfg["hammer_hold"] = 0.012
    cfg["auto_bind"] = False       # BetterGI 风格：由 F8 启动，不自动绑定
    C.save_config(cfg)

    # ---------- 自检：用 4 张截图交叉验证 ----------
    tpls = {n: C.load_template(n) for n in ELEMENTS}
    shots = {n: load_raw(n) for n in ["01_start_select.png", "02_ingame.png", "03_ingame_full_stars.png", "04_result.png"]}
    print("\n匹配矩阵（行=截图状态，列=元素）:")
    header = " " * 14 + "".join(f"{n:>12}" for n in list(ELEMENTS) + ["stars(亮/3)"])
    print(header)
    for sname, img in shots.items():
        row = f"{sname:<14}"
        for ename, el in cfg["elements"].items():
            x, y, w, h = el["rect"]
            if el.get("type") == "gold3":
                cnt = gold_counts(img, el)
                lit = sum(1 for c in cnt if c >= el["min_gold"])
                row += f"{('%d/3' % lit):>12}"
            else:
                cur = img[y:y + h, x:x + w]
                # 模板可能大于等于/小于区域，match_score 直接比较
                row += f"{C.match_score(cur, tpls[ename]):>12.3f}"
        print(row)
    print("\n期望: 各元素在自己来源截图上接近 1.0；stars 在 03_ingame_full_stars.png 为 3/3，其余为 0/3")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
