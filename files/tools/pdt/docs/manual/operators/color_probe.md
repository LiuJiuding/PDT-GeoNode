# 视口颜色取样（Sample Color）

> **规范（L1）。** 本文的每一节对应 L0 `../spec/color_probe.md` 的一条不变量（`CP-1…CP-10`）；
> 验收由 `tools/pdt/tests/test_color_probe.py`（无头）与 `tools/pdt/tests/gui_color_probe.py`
> （真窗口）钉住。改行为 = 改本文 + 改测试 + 改实现。
>
> 这个工具是**原生**的：算子 `view3d.color_probe`，读像素与画读数条都用 Blender 自己的代码
> （`ED_image_draw_info`），**没有** Python 侧的取样/绘制。插件只负责 `Ctrl+Shift+X`。

## 1 它是什么

3D 视口里读光标下那个像素的颜色：**场景线性值**（渲染器缓冲里的数）与它经过**当前 OCIO 视窗
变换**之后的**显示值**，显示方式与 Image Editor 的取色器一致——底部一条读数条，带色块。

## 2 怎么用

| 操作 | 结果 |
| --- | --- |
| 3D 视口里 `Ctrl+Shift+X` | 进入取样模态（也可以从 `View` 菜单或搜索菜单的 `Sample Color` 进入） |
| 移动鼠标 | 读数跟着光标走 |
| 左键**松开** / `Esc` | 结束，读数条消失 |
| 鼠标右键 / 滚轮 / 中键 | 直通：结束之外的按键不做特殊处理，视口导航照常 |

## 3 逐条细则

### CP-1 读的是屏幕上这一帧

取样读的是视口**当前显示的那一幅图**（区域的视口渲染结果），不重新渲染、不截屏。因此：

* 改材质/灯光之后，下一次移动鼠标就反映出来（不需要等一次重渲染）；
* 画面里有什么就读什么——包括"降噪前"的 Cycles 画面；
* 读数是**这一帧**的；画面还在收敛时它会跟着收敛。

### CP-2 线性值

`R/G/B` 是场景线性值，`> 1.0` 的亮部照原值显示（不做显示裁剪），所以"过曝多少"看得见。
精度来自视口渲染缓冲本身（半浮点，约三位有效数字），不是 8bit。

### CP-3 显示值

`Display R/G/B` 是线性值经过当前视窗设置（view transform + look + exposure + gamma）之后的值，
与 Image Editor 取色器给出的 Display 数**同一套**（都不做显示裁剪）。改视窗变换后，下一次移动
鼠标立刻看到新值。

### CP-4 读数条

与 Image Editor 取色器同一条：`X/Y`、`R:… G:… B:…`（线性）、`Display R:… G:… B:…`、
`H/S/V/L` 与色块。不另做 UI、不加历史/复制按钮/侧栏面板。

### CP-5 引擎无关

EEVEE、Material Preview、Solid、Cycles 都读到画面上的那个颜色。Cycles 的视口是**异步**渲染的：
任何"重新渲染一次再看结果"的做法都会读到黑（实测：离屏绘制与 `render.opengl` 都只拿到背景），
所以取样必须读视口自己的渲染结果。

### CP-6 交互

模态期间只处理鼠标移动与"结束"（左键松开 / `Esc`），其余事件直通。结束时读数条立即消失，
不留下任何覆盖物。

### CP-7 采样块

取样块是奇数 `N×N` 像素（算子属性 `size`，1–33），平均值在**线性**里算；默认 `1×1`，
即光标正下方那一个像素。UI 里没有这个开关——需要时用脚本调 `bpy.ops.view3d.color_probe(size=…)`。

### CP-8 只读

不写场景、不改选择、不改视窗设置、不进 undo。除了那条读数条（模态期间）之外不留任何状态。

### CP-9 键位纪律

`Ctrl+Shift+X` 只加进 **addon keyconfig**，不碰用户 keyconfig。偏好 `Default Shortcut` 可关闭；
关闭后条目仍在（未绑定），用户可在 Preferences ▸ Keymap ▸ 3D View ▸ PDT Color Probe 里接手。
算子本身在 View 菜单与搜索菜单里始终可用。

### CP-10 脚本可读

最近一次取样写在 WindowManager 的 ID 属性 `pdt_color_probe` 下：`ok`、`x`、`y`、`size`、
`linear_r/g/b`、`display_r/g/b`。这是给脚本与测试的通道，UI 不显示它。

```python
props = bpy.context.window_manager["pdt_color_probe"]
```

## 4 限制

* 线性值是**视口渲染的结果**：Solid / Material Preview 下读到的是 Workbench / 工作室 HDRI 的
  结果，不是 BSDF 的解析值（这与"你在画面上看到什么"一致）。
* 读数条出现在视口底部，会盖住那一小条画面；模态结束后消失。
* 不做复制、历史、侧栏面板、拾取赋值——这些都写在 L0 的"明确不做"里。
