<!-- owner: user; agent: read-only -->
<!-- 条目格式见 tools/pdt/spec/README.md：不变量一行一条，ID 写在行首粗体里。
     本文件是 **agent 拟的 L0 草稿**（2026-12-12），来源是用户当日的两句话：
     ① "我想做个 3d viewport 预览渲染时颜色查看工具，显示线性光空间值和经过 OCIO 视窗变换
        之后的值，blender 自己的 image editor 里有个类似的工具可以参考"；
     ② "可以复用 image editor 里的 color picker 工具，像它一样显示颜色值就好了，不需要复制
        之类的功能"。
     前缀 CP = Color Probe。**落盘与后续修改都由用户做**；agent 落盘后补 spec/coverage.md、
     L1（docs/manual/operators/color_probe.md）与两个测试。 -->

# 视口颜色取样（Sample Color）最小规范

> 决定层。细则在 `../docs/manual/operators/color_probe.md`，实测、坑与历史在
> `../docs/31-视口颜色探针.md`；那两份不具有推翻本文件的效力。

## 目标

在 3D 视口里想知道"光标下这个像素到底是多少"：既要**场景线性值**（渲染器写进缓冲的那个数），
也要它经过**当前 OCIO 视窗变换**之后的值。Image Editor 的取色器已经在图片上做了这件事，视口里
没有；补上它，别的都不要。

## 契约

- **入口**：3D 视口里的 `Ctrl+Shift+X`（可关），以及 View 菜单 / 搜索菜单里的 `Sample Color`。
- **操作**：触发后进入模态；鼠标移动即取样、读数跟着光标走；左键**松开**或 `Esc` 结束。
- **读数**：视口底部一条读数条——`X/Y`、`R/G/B`（场景线性）、`Display R/G/B`（视窗变换后）与
  一个色块；内容与 Image Editor 取色器那条**同一套**。
- **只显示**：没有复制、没有历史、没有侧栏面板、没有"应用到某处"。
- **只读**：不写场景、不改选择、不进 undo。

## 不变量

- **CP-1 读的是屏幕上这一帧**：取样的值来自视口**当前显示的那幅图**，不是重新渲染一次、也不是截屏。 <!-- wr:id=viewport-frame -->
- **CP-2 线性值**：`R/G/B` 是该像素的**场景线性**值；超过 1.0 的亮部按原值显示，不裁剪。 <!-- wr:id=scene-linear -->
- **CP-3 显示值**：`Display R/G/B` 是线性值经过当前**视窗变换**（view transform + look + exposure + gamma）之后的值，与 Image Editor 取色器对同一颜色给出的 Display 数一致；不做显示裁剪。 <!-- wr:id=display-value -->
- **CP-4 读数条**：与 Image Editor 取色器同一条（X/Y、R/G/B、Display R/G/B、色块），不另做 UI、不显示额外统计。 <!-- wr:id=image-editor-bar -->
- **CP-5 引擎无关**：EEVEE、Material Preview、Solid、Cycles 下读到的都是画面上的那个颜色；Cycles 的视口是异步渲染，不能因此读到黑。 <!-- wr:id=engine-agnostic -->
- **CP-6 交互**：模态期间只吃鼠标移动与"结束"（左键松开 / `Esc`）；其它按键直通（转、缩放、滚动照常）。 <!-- wr:id=modal-interaction -->
- **CP-7 采样块**：取样块是奇数 `N×N` 像素，平均值在**线性**里算；默认 `1×1`，即光标下那一个像素。 <!-- wr:id=sample-block -->
- **CP-8 只读**：除读数条以外不改变任何可见状态；结束时什么都不留下（不改场景、选择、视窗设置，不进 undo）。 <!-- wr:id=read-only -->
- **CP-9 键位纪律**：`Ctrl+Shift+X` 只写进 addon keyconfig，不写用户 keyconfig；偏好里可关闭，关闭后保留一条未绑定条目供用户自行指定。 <!-- wr:id=keymap-discipline -->
- **CP-10 脚本可读**：最近一次取样可被脚本读到（坐标、线性值、显示值），但 UI 不展示这一通道。 <!-- wr:id=script-readable -->

## 验收

- 无头：`tools\pdt\tests\test_color_probe.py` 全绿（操作符与属性、无视口时拒绝、键位、图标名）。
- 真窗口：`tools\pdt\tests\gui_color_probe.py` 全绿（已知自发光 0.18：线性值、AgX 的 Display 值、
  读数条像素、**Cycles 读到同一个值**、左键结束、键位）。
- 现场：`qa\color_probe\native_eevee.png` / `native_cycles.png` 人眼确认读数条内容。

## 明确不做

- 不做复制到剪贴板、不做历史、不做侧栏面板（用户 2026-12-12 明确："不需要复制之类的功能"）。
- 不做屏幕截屏 + 反解的取样路径（8bit，且线性值只能近似）。
- 不做把颜色写进材质 / 顶点色 / 世界（只是看，不是拾取赋值）。
- 不做直方图、色差、比较、批量统计（除 `N×N` 平均）。
- 不接管其它快捷键；除那条读数条外不加任何视口 UI。
- 不进渲染 / 导出。
