# -*- coding: utf-8 -*-
"""校准工具：从游戏窗口截取元素模板（tpl/<name>.png）并把区域写入 config.json

常用命令（在 nte_hammer 目录下）：
  calib.bat shot [名字]                 倒计时 3 秒后截取当前前台窗口，存到 shots/<名字>.png
  calib.bat add <名字> [--shot 名字] [--delay 3] [--thr 0.8]
                                        拖框选元素并保存模板；--shot 表示从已有截图里选
  calib.bat list                        查看已校准元素
  calib.bat thr <名字> <数值>           修改某元素阈值
  calib.bat remove <名字>               删除元素
"""
import argparse
import json
import os
import sys
import time

import cv2

import common as C


def countdown(sec):
    sec = int(max(0, sec))
    for i in range(sec, 0, -1):
        print(f"\r  {i} 秒内请切换到游戏窗口...  ", end="", flush=True)
        time.sleep(1)
    if sec:
        print("\r" + " " * 40 + "\r", end="")


def capture_foreground():
    hwnd = C.foreground_hwnd()
    ox, oy, w, h = C.client_rect_on_screen(hwnd)
    if w <= 0 or h <= 0:
        raise RuntimeError("前台窗口没有有效的客户区，请确认已经切到游戏窗口")
    g = C.Grabber(hwnd)
    img = g.grab()
    if img is None:
        raise RuntimeError("截图失败")
    print(f"已截取前台窗口客户区: {w}x{h} @ 屏幕({ox},{oy})")
    return img, (w, h)


def select_region(img, name=""):
    """在缩放的窗口里拖拽框选，返回 (x, y, w, h)，取消返回 None"""
    h, w = img.shape[:2]
    sw = C.USER32.GetSystemMetrics(0)
    sh = C.USER32.GetSystemMetrics(1)
    max_w, max_h = int(sw * 0.86), int(sh * 0.82)
    scale = min(1.0, max_w / w, max_h / h)

    win = "select region"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win, max(320, int(w * scale)), max(240, int(h * scale)))
    try:
        cv2.setWindowProperty(win, cv2.WND_PROP_TOPMOST, 1)
    except Exception:
        pass

    st = {"a": None, "b": None, "down": False}

    def on_mouse(ev, x, y, flags, _):
        x = max(0, min(int(x), w - 1))
        y = max(0, min(int(y), h - 1))
        if ev == cv2.EVENT_LBUTTONDOWN:
            st["a"] = (x, y)
            st["b"] = (x, y)
            st["down"] = True
        elif ev == cv2.EVENT_MOUSEMOVE and st["down"]:
            st["b"] = (x, y)
        elif ev == cv2.EVENT_LBUTTONUP and st["down"]:
            st["b"] = (x, y)
            st["down"] = False

    cv2.setMouseCallback(win, on_mouse)
    print("在弹出的窗口里拖拽框选；Enter/空格 = 确认，R = 重选，Esc = 取消")

    title = f"[{name}] drag to select | ENTER=OK  R=redo  ESC=cancel"
    dirty = True
    while True:
        if dirty or st["down"]:
            view = img.copy()
            if st["a"] and st["b"]:
                x1, y1 = st["a"]
                x2, y2 = st["b"]
                thick = max(2, w // 500)
                cv2.rectangle(view, (x1, y1), (x2, y2), (0, 255, 0), thick)
                bw, bh = abs(x2 - x1), abs(y2 - y1)
                ty = max(18, min(y1, y2) - 8)
                cv2.putText(view, f"{bw}x{bh}", (min(x1, x2), ty), cv2.FONT_HERSHEY_SIMPLEX,
                            0.7, (0, 0, 0), 4, cv2.LINE_AA)
                cv2.putText(view, f"{bw}x{bh}", (min(x1, x2), ty), cv2.FONT_HERSHEY_SIMPLEX,
                            0.7, (0, 255, 0), 2, cv2.LINE_AA)
            cv2.putText(view, title, (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(view, title, (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2, cv2.LINE_AA)
            cv2.imshow(win, view)
            dirty = False
        k = cv2.waitKey(20) & 0xFF
        if k in (13, 10, 32):
            break
        if k in (ord("r"), ord("R")):
            st["a"] = st["b"] = None
            st["down"] = False
            dirty = True
        elif k == 27:
            cv2.destroyWindow(win)
            return None

    try:
        cv2.destroyWindow(win)
        cv2.waitKey(1)
    except Exception:
        pass
    if not st["a"] or not st["b"]:
        return None
    x1 = max(0, min(st["a"][0], st["b"][0]))
    y1 = max(0, min(st["a"][1], st["b"][1]))
    x2 = min(w, max(st["a"][0], st["b"][0]))
    y2 = min(h, max(st["a"][1], st["b"][1]))
    if x2 - x1 < 4 or y2 - y1 < 4:
        print("框选区域太小，已取消")
        return None
    return x1, y1, x2 - x1, y2 - y1


# ---------------- 子命令 ----------------
def cmd_shot(args):
    os.makedirs(C.SHOT_DIR, exist_ok=True)
    name = args.name or time.strftime("shot_%Y%m%d_%H%M%S")
    countdown(args.delay)
    img, (w, h) = capture_foreground()
    C.imwrite(os.path.join(C.SHOT_DIR, name + ".png"), img)
    with open(os.path.join(C.SHOT_DIR, name + ".json"), "w", encoding="utf-8") as f:
        json.dump({"w": w, "h": h}, f)
    print(f"已保存 shots/{name}.png  ({w}x{h})")


def cmd_add(args):
    size = None
    if args.shot:
        base = args.shot[:-4] if args.shot.lower().endswith(".png") else args.shot
        png = os.path.join(C.SHOT_DIR, base + ".png")
        meta = os.path.join(C.SHOT_DIR, base + ".json")
        if not os.path.exists(png):
            raise SystemExit(f"找不到截图: {png}")
        img = C.imread(png)
        if os.path.exists(meta):
            with open(meta, "r", encoding="utf-8") as f:
                m = json.load(f)
                size = (m["w"], m["h"])
        else:
            size = (img.shape[1], img.shape[0])
    else:
        countdown(args.delay)
        img, size = capture_foreground()

    rect = select_region(img, args.name)
    if not rect:
        print("已取消，未保存")
        return
    x, y, w, h = rect
    os.makedirs(C.TPL_DIR, exist_ok=True)
    C.imwrite(C.element_tpl_path(args.name), img[y:y + h, x:x + w])

    cfg = C.load_config()
    old = cfg["elements"].get(args.name, {})
    if args.thr is not None:
        thr = args.thr
    elif "threshold" in old:
        thr = old["threshold"]
    else:
        thr = cfg["star_threshold"] if args.name == "stars" else cfg["default_threshold"]
    cfg["elements"][args.name] = {"rect": [x, y, w, h], "threshold": round(float(thr), 3)}

    ws = cfg.get("window_size")
    if not ws:
        cfg["window_size"] = [size[0], size[1]]
    elif list(ws) != [size[0], size[1]]:
        print(f"[注意] 本次截图尺寸 {size[0]}x{size[1]} 与已记录的窗口尺寸 {ws[0]}x{ws[1]} 不一致，已更新为本次尺寸")
        cfg["window_size"] = [size[0], size[1]]
    C.save_config(cfg)
    print(f"已保存元素 [{args.name}]: rect=({x}, {y}, {w}, {h})  阈值={thr:.2f}  模板=tpl/{args.name}.png")


def cmd_list(_args):
    cfg = C.load_config()
    print(f"窗口尺寸: {cfg.get('window_size')}")
    els = cfg["elements"]
    if not els:
        print("尚未校准任何元素")
        return
    print(f"{'名字':<12}{'rect(x,y,w,h)':<26}{'阈值':<8}{'模板'}")
    for name, el in els.items():
        tpl = C.element_tpl_path(name)
        ok = os.path.exists(tpl)
        print(f"{name:<12}{str(el.get('rect')):<26}{el.get('threshold', 0):<8.2f}{'tpl/%s.png' % name if ok else '(缺失)'}")


def cmd_thr(args):
    cfg = C.load_config()
    if args.name not in cfg["elements"]:
        raise SystemExit(f"没有名为 {args.name} 的元素")
    cfg["elements"][args.name]["threshold"] = round(float(args.value), 3)
    C.save_config(cfg)
    print(f"[{args.name}] 阈值 = {args.value:.2f}")


def cmd_remove(args):
    cfg = C.load_config()
    if args.name not in cfg["elements"]:
        raise SystemExit(f"没有名为 {args.name} 的元素")
    cfg["elements"].pop(args.name)
    C.save_config(cfg)
    p = C.element_tpl_path(args.name)
    if os.path.exists(p):
        os.remove(p)
    print(f"已删除元素 [{args.name}]")


def main():
    p = argparse.ArgumentParser(description="异环自动砸锤 - 元素校准工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("shot", help="倒计时后截取当前前台窗口")
    s.add_argument("name", nargs="?", default=None)
    s.add_argument("--delay", type=float, default=3.0)
    s.set_defaults(func=cmd_shot)

    a = sub.add_parser("add", help="框选元素并保存模板")
    a.add_argument("name")
    a.add_argument("--shot", default=None, help="从 shots/<名字>.png 里选，不再实时截图")
    a.add_argument("--delay", type=float, default=3.0)
    a.add_argument("--thr", type=float, default=None)
    a.set_defaults(func=cmd_add)

    l = sub.add_parser("list", help="列出已校准元素")
    l.set_defaults(func=cmd_list)

    t = sub.add_parser("thr", help="修改阈值")
    t.add_argument("name")
    t.add_argument("value", type=float)
    t.set_defaults(func=cmd_thr)

    r = sub.add_parser("remove", help="删除元素")
    r.add_argument("name")
    r.set_defaults(func=cmd_remove)

    args = p.parse_args()
    try:
        args.func(args)
    except RuntimeError as e:
        raise SystemExit(f"错误: {e}")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
