# 异环 · 咖啡机关枪自动砸锤脚本

《异环》都市大亨「店长特供」的“纯用锤子砸客人”刷方斯流程自动化。纯键鼠模拟 + 屏幕画面识别（模板匹配 / 颜色统计），**不读内存、不改游戏文件**。界面风格类似 BetterGI：屏幕左下角常驻半透明日志浮窗，全局热键控制。

> 仅支持 Windows 10/11（64 位），需要 Python 3.10+。

## 它做什么

```
「开始营业」 -> 点左侧锤子（默认 0.5 秒/下） -> 右上角三颗星全亮
-> 点左上角退出图标 -> 结算界面点「领取」 -> 回到「开始营业」-> 下一轮 ...
```

| 热键 | 作用 |
|---|---|
| `F8` | 启动 / 继续（绑定当前前台的游戏窗口；暂停中则恢复） |
| `F9` | 暂停 / 继续 |
| `F7` | 保存带框和分数的调试图到 `debug/` |
| `F10` | 退出脚本 |

- 左下角浮窗：置顶、半透明、**点击穿透、不抢焦点**，实时滚动日志和状态（待机 / 运行中 / 已暂停 / 超时）。
- 切到别的窗口自动挂起（不点击、计时冻结），切回游戏自动继续。
- 任何一步超时会**自动暂停 + 保存标注截图**（`debug/debug_*.png`），不会乱点；处理完按 `F8` 重试当前步骤。
- 日志同时写入 `debug/run.log`，方便排查反馈。

## 界面参考

| 关卡选择（开始营业） | 小游戏进行中 | 三星全亮 | 结算 |
|---|---|---|---|
| ![](shots/raw/01_start_select.png) | ![](shots/raw/02_ingame.png) | ![](shots/raw/03_ingame_full_stars.png) | ![](shots/raw/04_result.png) |

## 快速开始

1. 下载/克隆本仓库，解压到任意英文路径（例如 `D:\nte_hammer`）。
2. 双击 **`setup.bat`**：自动创建 `.venv` 并安装依赖（`opencv-python`、`mss`、`numpy`、`pillow`）。只需做一次。
3. 游戏设置：**无边框窗口 / 窗口化**、放**主显示器**，不要用独占全屏；窗口客户区保持 **2560x1600**（默认模板按此尺寸制作，见下方“其它分辨率”）。
4. 双击 **`start.bat`**（无黑窗启动，会请求管理员权限 UAC → 点“是”）。屏幕左下角出现日志浮窗。
5. 启动《异环》，进「店长特供」→ 3-6，停在能看到「开始营业」的界面。
6. 按 **F8**。浮窗依次滚动：`已绑定窗口「…」` → `第 1 轮：点击「开始营业」` → `锤子已出现` → `三颗星全亮` → `点击左上角退出图标` → `点击结算界面的「claim」` → `第 1 轮完成` → 下一轮……

> 为什么需要管理员权限：游戏往往以管理员权限运行，Windows 会拦截普通权限程序发出的模拟鼠标事件（现象：脚本在跑但鼠标完全不动）。脚本启动时会自己弹 UAC 提权，点“是”即可。若你像作者一样在系统里关闭了 UAC，则不会弹窗，直接以当前权限运行。

## 默认分辨率与其它分辨率

仓库自带的 `tpl/`、`config.json` 基于 **客户区 2560x1600（截图 2559x1599，差 1px 已做容错）**，此分辨率下开箱即用，不需要任何校准。

如果你游戏分辨率不同（1920x1080、2560x1440、3840x2160 等），需要**重新校准**，二选一：

### 方法 A：逐元素手动校准（通用）

```bat
calib.bat add start          :: 关卡选择界面，「开始营业」按钮
calib.bat add hammer         :: 小游戏内，左侧锤子按钮
calib.bat add ingame_exit    :: 小游戏内，左上角退出图标
calib.bat add exit           :: 结算界面，「退出」按钮
calib.bat add claim          :: 结算界面，「领取」按钮
```

每条命令回车后 3 秒内切回游戏窗口（可加 `--delay 5`），在弹出的截图窗口里拖框选中目标、`Enter` 确认。鼠标别悬停在按钮上（悬停高亮会影响模板）。

三颗星不用模板，用“金色像素计数”：在 `config.json` 的 `elements.stars` 里填：

```json
"stars": {
  "type": "gold3",
  "rect": [星星区域 x, y, w, h],
  "bands": [[y1, y2], [y1, y2], [y1, y2]],
  "min_gold": 150
}
```

`rect` 竖条覆盖三行星星；`bands` 是三行星星相对 `rect` 顶部的 y 区间（可先按亮/不亮各截一张图对比差异定位）；`min_gold` 取亮与不亮金色像素数之间的值（实测量级：亮 ≈ 1000，不亮 0）。`calib.bat list` 可查看已校准元素。

### 方法 B：按 4 张截图批量生成（改坐标的脚本）

`precalib.py` 就是用它生成仓库里这套模板的：把 4 张整窗截图按 `shots/raw/` 的命名放好（`01_start_select.png` 关卡选择、`02_ingame.png` 小游戏进行中、`03_ingame_full_stars.png` 三颗星全亮、`04_result.png` 结算界面），改脚本顶部 `ELEMENTS` 和 `STARS_SPEC` 里的坐标，然后 `.venv\Scripts\python.exe precalib.py`，会输出一份交叉验证的匹配矩阵。

## 配置（`config.json`）

| 键 | 说明 |
|---|---|
| `window_size` | 模板对应的窗口客户区尺寸（默认 `[2559, 1599]`） |
| `search_pad` | 模板四周扩的搜索像素，默认 4（容忍截图与实际差几像素） |
| `size_tolerance` | 允许运行时客户区与 `window_size` 的差值，默认 4px |
| `hammer_interval` | 锤子点击间隔秒，默认 `0.5`（半秒一下，别太快） |
| `hammer_hold` | 锤子按下时长秒，默认 `0.012` |
| `exit_choice` | 结算界面点哪个按钮结束本轮：`"claim"`（领取，默认）/ `"exit"`（退出） |
| `elements.<名字>.threshold` | 各元素模板匹配阈值（`start/hammer/ingame_exit` 0.80，`exit/claim` 0.93） |
| `timings` | `click_settle` / `wait_start` / `wait_hammer` / `hammer_gone_grace` / `finish` 各阶段超时与等待 |
| `auto_bind` | 默认 `false`（F8 启动）；设 `true` 则窗口到前台自动开始 |
| `optional_stage` | 若每轮结束关卡选择被重置：校准名为 `stage` 的元素（关卡入口）并把这里填 `"stage"` |
| `park_cursor` | 点开始/退出后把鼠标挪到窗口左下角，避免悬停高亮影响下一轮匹配 |

命令行调试（在仓库目录的终端里，控制台式）：

```bat
hammer.bat --probe           :: 不点击，只实时显示各元素分数和 stars=x/3（调阈值用）
hammer.bat --once            :: 只跑一轮
hammer.bat --click start     :: 点击测试：对某元素点一下，报告匹配分/坐标/点击前后画面差异
hammer.bat --interval 0.8    :: 临时覆盖锤子点击间隔
```

离线自测：`.venv\Scripts\python.exe selftest.py`（用 `shots/raw` 的真实截图模拟游戏跑完整两轮，输出 `SELFTEST PASS`）。

## 工作原理

- **识别**：`mss` 截取游戏窗口客户区指定区域；按钮类用 `cv2.matchTemplate(TM_SQDIFF_NORMED)` 与模板比较（在 rect 四周扩 `search_pad` 像素搜索，容忍几个像素的位移）；星星用右上角三行区域的金色像素计数（B 通道低、R 高、G 中），抗闪烁动画。
- **点击**：`SendInput`（`MOUSEEVENTF_ABSOLUTE` + 左键按下/抬起），点击位置取“本次实际匹配到的中心”。
- **状态机**：`START`（找开始营业并点）→ `HAMMER_WAIT`（等锤子出现）→ `HAMMER`（间隔点锤子，直到三星全亮）→ `FINISH`（点左上角退出图标 → 等结算界面 → 点 `exit_choice` → 等回到关卡选择）→ 下一轮。
- **浮窗**：Win32 Layered Window（`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE`）+ `UpdateLayeredWindow`，Pillow 绘制日志文本，点击穿透不抢焦点。

## 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| 脚本在跑但鼠标完全不动 | 游戏是管理员权限，脚本没提权。重新双击 `start.bat` → UAC 点“是”（或右键→以管理员身份运行） |
| 按 F8 提示“当前前台是桌面/终端/系统界面” | 先把游戏窗口切到前台再按 F8 |
| 按 F8 提示“窗口客户区 WxH 与截图 2559x1599 不一致” | 游戏窗口尺寸与模板不一致。把窗口调回 2560x1600，或按上面“其它分辨率”重新校准 |
| 点「开始营业」后 10 秒超时没看到锤子 | 点开始后若还有确认框，先手动点掉（`timings.wait_hammer` 可调大）；或 `hammer.bat --click start` 看点击是否生效 |
| 结算时「消耗 48」这类数字 | 不影响。模板只截「领取」按钮本体，不读数字，活动调整消耗量不用改任何东西。但**活力不足**时领取可能变灰/弹提示 → 脚本会超时自动暂停，不会乱点 |
| 三星全亮但没触发退出 | 用 `--probe` 看 `stars` 是否 3/3；抖动的话调低 `min_gold`（如 100）或重填 `bands` |
| 某一步超时 | 浮窗有红字原因，`debug/debug_*.png` 是当时的标注截图（绿框=匹配到，红框=没匹配到），`debug/run.log` 有完整日志 |
| 游戏更新 UI 后失效 | 重新校准对应元素即可；脚本不依赖固定游戏版本 |

## 合规与免责声明

- 本项目仅用于学习交流与自动化技术研究，是纯键鼠模拟 + 画面识别，不修改游戏客户端、不读写游戏内存、不拦截或修改网络数据。
- 使用自动化脚本可能违反游戏用户协议，存在被判定违规、封号等风险，使用前请自行评估并承担后果。
- 与游戏厂商及 BetterGI 项目无任何关联；界面风格参考 BetterGI 仅为操作习惯上的致敬。

## 目录

```
start.bat        无黑窗启动（pythonw），日常用这个
hammer.bat       控制台方式启动（调试参数用）
setup.bat        一键创建 .venv 并安装依赖
auto_hammer.py   主脚本（状态机 + 热键 + 浮窗日志）
overlay.py       左下角置顶透明日志浮窗
common.py        截图 / 模板匹配 / Win32 输入封装
precalib.py      由 shots/raw 的 4 张截图生成模板与 config.json
selftest.py      离线自测（真实截图模拟两轮）
calib.py         逐元素手动校准工具（calib.bat 调用）
config.json      配置    tpl/  元素模板    shots/raw/  参考截图
```

## License

[MIT](LICENSE)
