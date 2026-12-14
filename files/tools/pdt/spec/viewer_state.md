<!-- owner: user; agent: read-only -->
<!-- 条目格式见同目录 README.md：不变量一行一条，ID 写在行首粗体里。
agent 只在回复里提建议，不直接改。 -->

# Viewer State 模板库 最小规范

> 决定层。细则与例子在 `../docs/manual/operators/viewer_state.md`（`VS-1…VS-12`），
> 实测、坑与 falloff 缺口分析在 `../docs/21-ViewerState模板库.md`；两者都不具有推翻本文件的效力。
>
> 范围：模板库本身 + 自带的一个 `Transform Geometry` 参考状态。
> 将来的 falloff 节点会有自己的 L0，本文件只规定它必须能复用到的框架能力。

## 目标

Houdini viewer-state 式体验：光标停在节点上、按用户自己绑的键，就能在视口里用原生外观的手柄编辑这个节点；复杂节点可以同时有多套手柄（坐标轴 / 形状 / guide），用键切换显示；写一个新的 viewer state = 写一个小类 + 一行注册，不需要改框架。

## 契约

- **触发**：Node Editor 中光标停在有对应 state 的节点上，按用户自己绑定的快捷键，进入一个会话；`Esc` 结束。
- **输入**：当前编辑的节点树、光标下的节点、节点 socket 的当前值、用户首选项与键位。
- **输出**：写入节点 socket（或 state 自己声明的数据）；视口里显示 3D 手柄、只读提示条、可选 guide 几何。
- **持久化**：不写文件；不断开/不改节点连接；用户首选项与 state 注册表写入偏好设置。撤销栈：一次拖拽一次撤销。
- **配置**：首选项提供手柄尺寸、提示条开关与缩放、吸附步长、已安装 state 的启用/禁用。

## 不变量

- **VS-1** 键位由用户拥有：插件只新增一条未绑定的 Node Editor 键位条目，不写默认键位表、不写用户键位表，`unregister()` 不动用户已绑的键；提醒文案固定为 “Assign one shortcut yourself: Preferences > Keymap > PDT Viewer State”。 <!-- wr:id=shortcut-ownership -->
- **VS-2** 模板库即装即用：新 state 只需声明 `bl_idname`、`node_type` 与行为并注册；`bl_idname` 或 `node_type` 冲突必须拒绝（抛错、不静默覆盖），同一个类重复注册是幂等的；已注册 state 可以在首选项里启用/禁用，不需要重载插件。 <!-- wr:id=registry-install -->
- **VS-3** 会话绑定"名字"：触发时固定物体/节点树/节点；目标消失、节点被删、切换编辑的树、或用户 `Esc`，会话立即结束且不残留模态；触发失败（光标不在节点、节点无 state、state 被禁用、节点树没被任何物体使用）必须在状态栏给出可读原因，不做成静默。 <!-- wr:id=session-binding -->
- **VS-4** 控制组：state 声明若干手柄组，每组有 id、显示名、手柄、可选快捷键；同一 `family` 的组互斥（至多一个可见，例如 Move/Rotate/Scale = G/R/S），无 `family` 的组独立开关（例如坐标轴组 + 形状组 + guide 组可同时显示）；切换键是不带修饰键的纯字母键，由 state 声明；禁用/不可编辑的组不显示手柄、不列提示行、不响应快捷键。复杂节点（多套独立手柄 + guide）必须由这套声明表达，不需要为它改框架。 <!-- wr:id=control-groups -->
- **VS-5** 提示条只读：视口里只提供只读提示条（state 标题、当前控制组、快捷键清单），不提供任何可编辑的视口面板（没有数字框、滑条、按钮、列表、标签页）；鼠标点/拖提示条必须无反应、事件穿透给视口；提示条可关闭；位置避让视口工具列与左上角信息文字。 <!-- wr:id=hint-bar-readonly -->
- **VS-6** 手柄外观与朝向：外观与尺寸贴近 Blender 原生变换 gizmo（轴色、hover 高亮、命中带、屏幕恒定尺寸），尺寸受首选项缩放；会话中允许 state 用快捷键循环 Node/Object/World 三档朝向；切换只作用于本次会话、不写首选项；节点的 `Rotation` 改变时手柄同帧跟随。 <!-- wr:id=handle-orientation -->
- **VS-7** 不可编辑的组整体消失并给原因：节点 `Mode ≠ Components`、socket 被上游连线、节点类型没有对应 state 等情形，相关组整体禁用（无手柄、无提示行、快捷键无效），并给一行可读提示；插件不断开连线、不写入。 <!-- wr:id=disabled-groups -->
- **VS-8** 拖拽语义：拖拽写对应 socket（Move→`Translation`、Rotate→`Rotation`，界面显示度、存储弧度、Scale→`Scale`），并按节点的本地坐标换算世界位移；一次拖拽落一次撤销；中途取消（`Esc`/右键）恢复到拖拽开始的值，正常松手保留新值。 <!-- wr:id=drag-write-undo -->
- **VS-9** 吸附与精调：`Ctrl` 吸附到首选项步长（默认平移 0.1 世界单位 / 旋转 5° / 缩放 0.1，可改），`Shift` 精调为 1/10；`Ctrl/Shift/Alt` 组合键不等于 state 快捷键，保留给 Blender。 <!-- wr:id=snapping-precision -->
- **VS-10** 注册表隔离：会话运行期间注册/移除别的 state，不改变当前会话的目标、状态实例与可见手柄；会话结束后新注册的 state 仍可用。 <!-- wr:id=registry-isolation -->
- **VS-11** Guide 契约：state 可以声明 guide 几何（线、折线、圆环、弧、点、标签），guide 只在会话期间由会话绘制；拖拽时可用于解释当前操作（轴线、环、楔形弧、读数标签），松手消失；guide 的绘制失败或退化输入（NaN、零半径、坏颜色等）不得影响视口、会话或节点值；guide 不可拾取，不参与选择。 <!-- wr:id=guide-lifecycle -->
- **VS-12** 输入纪律：会话期间插件只消费三样东西——`Esc`、state 声明的控制组快捷键、3D 手柄上的拖拽；其余键与鼠标操作（导航、选择、其他快捷键、点击空白）全部原样放行，不吞、不改。 <!-- wr:id=input-passthrough -->

## 验收

- 无头：`tools\pdt\tests\test_viewer_state.py` 全绿（覆盖注册表、控制组、提示行、朝向、socket 读写、取消回滚、吸附、guide 收集、键位纪律、首选项）。
- 真窗口：`tools\pdt\tests\gui_viewer_state.py` 全绿，且必须在用户配置下跑（`run_tests.ps1 -Gui`）：会话触发、G/R/S 切组、手柄拖拽写 socket、拖拽中 guide 真被绘制、`Esc` 收尾且不留模态。
- 规范：`python tools\pdt\pdt_spec.py check --strict` 0 警告；本文件每个条目在 `spec/coverage.md` 有对应行。
- 现场：`qa\viewer_state\` 的截图与探针 PASS（提示条避让、三组手柄、节点旋转 90° 跟随、falloff 式 guide 演示、拖拽读数）。

## 明确不做

- 不做可编辑的视口面板（用户已否决第一版）：没有数字框/滑条/开关/标签页，所有编辑都在 3D 手柄上；提示条永不响应鼠标。
- 不做常显 guide：guide 只存在于会话期间（不等同于 Houdini 的 `sopguide` 常显；常显要另立节点级预览机制，不在本规范内）。
- 不做自定义手柄形状/named knob/arc 把手，也不做 `angle`（平面 atan2）与 `screen`（视线正对时的退化兜底）拖拽模式；这些留给将来的 falloff 扩展，本规范只承诺现有的轴/平面/环/缩放手柄。
- 不做逐元素或多实例手柄（per-point / per-instance handles）。
- 不做 guide 拾取（guide 只是显示，拾取一律走手柄）。
- 不做节点参数面板，也不做 Houdini HDA 式打包/热重载。
- 不替用户绑键、不写用户的 keyconfig、不改用户文件。
- 不保证亮色主题的观感（配色按深色主题调，亮色主题只做对比度兜底）。
