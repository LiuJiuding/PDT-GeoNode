# Viewer State（Houdini 式视口状态：控制组 + 手柄 + 只读提示条 + guide）

> 插件：`pdt_viewer_state` ｜ 操作符：`pdt.viewer_state_session`（搜索名 **PDT Viewer State Session**）
> 快捷键：**没有默认值**，由你自己在 `Preferences → Keymap` 里指定（**VS-1**）
> HUD：3D 视口左上角的**只读提示条**（标题 · 当前控制组 · 快捷键表）——**没有可编辑面板**
> 手柄：视口里的 3D gizmo（跟随节点的 `Rotation` socket）
> guide：状态自己声明的线/环/弧/点/标签，画在 3D 视口里
>
> **规范来源：** `tools/pdt/spec/viewer_state.md`（`VS-1…VS-12`，用户手写、agent 只读）。
> 本页是它的细则展开，编号一一对应；两者冲突时以 L0 为准。
> 每条断言分别在 `tools/pdt/tests/test_viewer_state.py`（无头）与
> `tools/pdt/tests/gui_viewer_state.py`（真窗口）里。
>
> **v2（2026-11-12，用户反馈后的第二版）：** 第一版在视口里放了**可编辑面板**（模式标签、
> 数值框、Snap 开关、重置按钮），用户否掉了它——Houdini 的做法是**用键切换控制组**，
> 视口里只留一条**只读**提示。于是 v2：编辑面板与 `framework/widgets.py` 一起删除，
> 新 API 是 `control_groups()` + `hints()` + `draw_guide()`；鼠标事件**全部**归 3D 手柄，
> 提示条不吃任何输入。控制组、只读提示条、guide 几何、按节点旋转定向手柄是这一版的核心。

这个插件不是"一个手柄"，而是一套**模板库**：写一个新的视口状态（viewer state）= 写一个小类 +
一行 `register_state()`；框架替它画原生的 3D 手柄、排只读提示条、校准拖拽、算吸附、渲染 guide。
插件自带**一个**状态作为参考实现：`Transform Geometry` 节点的 Move / Rotate / Scale。

---

## 打开与手势

1. **启用插件**：`Edit → Preferences → Add-ons`，勾上 **PDT Viewer State**。
2. **自己绑一个键**：`Preferences → Keymap`，搜索 `PDT Viewer State Session`——插件已经放了一条
   **未绑定**条目在 **Node Editor** 键位表里，点开它给它一个键。插件**不会**替你绑键、也不写你的
   键位表（**VS-1**，和拾取器/Node Info 同一条纪律）。
3. 光标停在 **`Transform Geometry` 节点**上，按你绑的键：进入一个**会话**——视口里出现手柄，
   左上角出现提示条。
4. 用 `G` / `R` / `S` 切 Move / Rotate / Scale，拖手柄改值；`Ctrl` 吸附、`Shift` 精调、`Esc` 结束。
5. 会话期间**其它键和鼠标操作照常**：会话操作符只处理 `Esc` 和状态自己声明的快捷键，其余
   **原样放行**（**VS-12**），所以导航、选择、别的节点快捷键、以及 3D 手柄自己的拖拽都不受影响。
6. 提示条是**只读**的：点它、拖它都不会有任何反应（**VS-5**）。

> 不弹的情形：光标不在节点上、节点类型没有对应的 state、state 被用户在首选项里关掉、
> 或那个节点树还没有被任何物体的 `Nodes` 修改器使用。操作符会用状态栏一行字说明原因，
> 不做成静默（**VS-3**）。

---

## 控制组与快捷键（v2 的核心）

一个状态声明若干 **控制组**（`ControlGroup`）：每组是一套手柄 + 一个**纯字母快捷键** +
可选的互斥族（family）+ 可选 guide。提示条把它们印出来，按键切换（**VS-4**）。

| 变换状态的组 | 快捷键 | 手柄 | 族 |
| --- | --- | --- | --- |
| **Move** | `G` | 3 轴箭头 + 3 平面方块 + 1 视平面圆（**7**） | `transform`（互斥） |
| **Rotate** | `R` | 3 轴圆环 + 1 视圆环（**4**） | `transform`（互斥） |
| **Scale** | `S` | 3 轴方块条 + 1 均匀方块（**4**） | `transform`（互斥） |

两种组语义：

* **同一 `family` 的组互斥**（像单选）：按 `R` 就把 `G` 的组隐藏、显示 Rotate 的组；
  互斥族**永远至少有一个成员可见**（把最后一个也关掉会退回族的第一个成员），
  因为"一个手柄都没有"看起来像 bug（VS-4）。
* **没有 family 的组是独立开关**：自己的快捷键切换显示/隐藏，可以多个同时开。这正是复杂节点
  （例如将来的 falloff：**轴控制** + **形状控制** + **guide 类**）要的——轴和形状可以各自开关，
  不必二选一；把它们放进同一个族则变成"按 A / S 切换"。

`state.is_group_visible(id)` / `set_group(id, visible)` / `toggle_group(id)` / `activate_group(id)`
在 `draw_guide`、`on_key` 里都能用。`handles()` 默认就是**可见组的拼起来**，所以只声明
`control_groups()` 的 state 不需要再写 `handles()`。

**组可以整体禁用**（`enabled=False`）：该组的手柄、提示行、快捷键一起消失（**VS-7**）。
内置状态用它表达两件事：某个 socket 被连线驱动（不能写）、或节点 `Mode = Matrix`（没有 T/R/S
socket）。此时提示条第一行会给出原因（`! Every T/R/S socket is linked` /
`! Set Mode to Components to edit T/R/S`）。

**快捷键只用不带修饰键的字母**：`Ctrl`/`Shift`/`Alt` 的组合一律留给 Blender（VS-12）。
状态还可以用 `extra_hints()` 补充自己的提示行（内置状态补的是 `Ctrl Snap`、`Shift Fine`、`Esc Close`）。

---

## 提示条（只读）

提示条画在 3D 视口左上角，避开工具栏与标题条，内容是：

```
Transform Geometry  ·  Move
[G] Move   [R] Rotate   [S] Scale
[M] Orient: Node   [Ctrl] Snap   [Shift] Fine   [Esc] Close
```

* 标题 = 状态的 `title()`；**当前控制组** = `group_label()`；下面是 `hints()` 的
  `(键, 标签)` 行，顺序 = 组声明顺序 + `extra_hints()`（**VS-5**）。
* **只读**：没有命中判定、没有拖拽、没有事件处理。鼠标点/拖提示条会穿透给视口（VS-5）。
* 首选项 `Show Hint Bar` 关掉就不画；`Hint Scale` 缩放整条提示条。
* 长列表在视口高度不够时截断，最后一行显示 `… N more`；标签超宽时截断加省略号。

---

## 手柄、定向与吸附

手柄**只属于当前可见的控制组**；切换组时手柄集合整个换掉（VS-4）。

* **手柄跟随节点的 `Rotation` socket**（**VS-6**，默认 `Node`）：世界方向 = 物体的世界旋转 ×
  节点 `Rotation`。这样"Transform 节点先绕 Z 转 90° 再往上拖 X 箭头"时，箭头也跟着转到世界 Y，
  拖拽写回的是**节点自己的空间**——于是 X 箭头实际会改 `Translation.y`（可能同时改多个分量）。
  **默认档由 state 自己声明**（内置 Transform = `Node`；将来的 state 可以有自己的默认），
  不占用 add-on 首选项。
* **`M` 循环三种手柄朝向**（仅本次会话、不改 state 默认；拖拽中忽略）：
  `Node`（节点本地：物体世界旋转 × 节点 `Rotation`）→ `Object`（物体空间：只跟物体世界旋转）
  → `World`（真世界空间：**既不跟节点也不跟物体**，轴向永远是世界 X/Y/Z）→ 回到 `Node`。
  提示条的 `M` 行显示当前档（`Orient: Node` / `Orient: Object` / `Orient: World`）；
  手柄的摆放方向、平移的轴、旋转的合成轴都跟当前档一致。
* 拖拽写节点 socket：Move → `Translation`、Rotate → `Rotation`（内部弧度）、Scale → `Scale`；
  `Scale` 的 payload 是**比例**（`new = 初值 × (1 + payload)`）。拖拽只 push 一次 undo，
  中途取消（gizmo 的取消/Esc 给 gizmo）回到拖拽开始的值（**VS-8**）。
* **旋转按当前朝向合成**（**VS-8**）：拖动某个环时，绕的是**该环当前显示的世界方向**，
  数学上是 `R' = Rot(R·e_axis, 角度) · R`，**不是**直接加欧拉分量。所以"先绕 X 转 60° 再拖
  Y 环 90°"的结果约为 `Euler(89.85, 30.0, 89.7)°`，而不是 `(60, 90, 0)°`；如果只改
  `Euler.y`，几何会绕未旋转的 Y 轴翻出去。轴环的朝向、读数与 guide 弧都用同一个
  "显示方向"，所以数值和画面一致。
* **连线驱动的 socket 只读**：对应组整体 disabled（VS-7）。
* **吸附**（**VS-9**）：按住 `Ctrl` 吸附到首选项的步长（默认平移 0.1 世界单位 / 旋转 5° /
  缩放 0.1）；平移/缩放对齐**最终值**，旋转对齐**本次角度增量**。松开 `Ctrl` 立即恢复自由拖拽。
* **Shift 精调**：鼠标位移按 **0.1×** 计入（与 Blender 精确模式同语义）。
* **Esc**：结束会话；如果正在拖手柄，`Esc` 给手柄模态先取消这次拖拽（值回滚），会话继续
  （VS-8/VS-12）。
* **没有任何 HUD 鼠标交互**：拖拽只发生在 3D 视口的手柄上。

---

## guide 几何

状态可以实现 `draw_guide(guide)` 在**世界空间**追加 guide 图元；框架每帧重建并渲染：

* 3D 图元（线 / 折线 / 圆环 / 弧 / 点）在 **POST_VIEW** pass 画；
* 文本标签在 **POST_PIXEL** pass 投影到屏幕再画（`Guide.label`）。

内置 `Transform Geometry` 的 guide 是**拖拽辅助**：Move/Scale 拖拽画"从中心到当前方向的线 +
端点 + 读数标签"；Rotate 拖拽画"环 + 楔形弧 + 两条半径线 + 角度标签"；松手全部消失（**VS-12**）。
模板状态演示了**常驻 guide**：一条半径环 + 中心十字 + `r 1.00` 标签，按 `O` 开关（VS-4/VS-11）。

guide 是框架特性而不是某个状态的绘制代码：坐标、颜色、宽度都由状态给，渲染、投影、每帧刷新
由 `interface.py` 负责。默认颜色是 Houdini guide 网常用的橙色 `(1.0, 0.55, 0.1, 1.0)`。
**guide 总是按当前节点值重建**，不存在 Houdini `onParmChange` 那种"guide 过期"问题。

---

## 首选项

`Preferences → Add-ons → PDT Viewer State`

| 分组 | 名字 | 默认 | 作用 |
| --- | --- | --- | --- |
| **Viewport** | `Show Hint Bar` | 开 | 是否画只读提示条 |
| | `Handle Size` | 1.0（0.4–2.5） | 3D 手柄大小（1.0 = 原生变换 gizmo 大小） |
| | `Hint Scale` | 1.0（0.6–2.0） | 提示条整体缩放 |
| **Snapping** | `Translate Step` | 0.1 | 吸附的平移步长（按住 `Ctrl`） |
| | `Rotate Step` | 5.0 | 吸附的旋转步长（**度**） |
| | `Scale Step` | 0.1 | 吸附的缩放步长 |
| **Installed Viewer States** | 每个已注册的 state | 全开 | 勾选框 + 名字 + 它服务的节点类型 + 说明；关掉只是不弹，state 仍注册着 |
| | `Reset Viewer State Settings`（按钮） | — | 恢复所有首选项默认（`Show Hint Bar`、尺寸、吸附步长等）并清空禁用列表；不改各 state 声明的默认朝向 |
| 提醒 | `Assign one shortcut yourself: Preferences > Keymap > PDT Viewer State` | — | 面板底部只有这一句提示（**VS-1**） |

---

## 写一个自己的 viewer state（模板库 API v2）

所有 API 从 `pdt_viewer_state.framework` 导入。一个 state 是 `ViewerState` 子类，
**只回答四个问题**：手柄放哪 / 有哪些控制组 / 提示条印什么 / 拖拽怎么改值；再加可选的 guide。

复制 `scripts/addons_core/pdt_viewer_state/templates/viewer_state.py` 当骨架。下面是
**两个互斥组 + 一个独立开关 + guide 环**的完整形状（将来的 falloff 就这样写）：

```python
from pdt_viewer_state import framework
from pdt_viewer_state.framework.guide import DEFAULT_COLOR
from pdt_viewer_state.framework.handles import ControlGroup, Handle

class MyFalloffState(framework.ViewerState):
    bl_idname = "my_falloff_state"          # 全局唯一，首选项里按它开关
    node_type = "GeometryNodeMyFalloff"     # 或一组节点 bl_idname 的 tuple
    label = "My Falloff"

    def origin(self):                       # 手柄放在哪（世界空间）
        return self.obj.matrix_world @ self.node.inputs["Center"].default_value

    def control_groups(self):
        return [
            # 互斥族：按 A / S 在轴控制与形状控制之间切换
            ControlGroup("axis", "Axis", (Handle("TRANSLATE", "X"),),
                         shortcut="A", family="falloff", visible=True, guide=True),
            ControlGroup("shape", "Shape", (Handle("SCALE", "X"),),
                         shortcut="S", family="falloff", guide=True),
            # 独立开关：不参与family，自己的键开关，可和上面同时开
            ControlGroup("ring", "Guide Ring", (), shortcut="O",
                         visible=True, guide=True),
        ]

    def extra_hints(self):
        return [("Ctrl", "Snap"), ("Shift", "Fine"), ("Esc", "Close")]

    def drag_begin(self, handle):
        ...                                 # 快照初值

    def drag_update(self, handle, payload, tweak):
        ...                                 # payload：轴=世界距离，平面/视平面=世界向量，
                                            # 圆环=弧度，缩放=比例；tweak 含 'SNAP'/'PRECISE'
    def drag_end(self, handle, cancel=False):
        ...                                 # cancel 时恢复 drag_begin 的快照

    def draw_guide(self, guide):
        if not self.guide_visible("ring"):
            return
        center = self.origin()
        guide.circle(center, (0.0, 0.0, 1.0), 1.0, color=DEFAULT_COLOR, width=2.0)
        guide.line(center, center + (1.0, 0.0, 0.0))
        guide.label(center + (0.0, 0.0, 1.0), "radius 1.00")

framework.register_state(MyFalloffState)      # 放进你的 register()
framework.unregister_state(MyFalloffState)    # 放进你的 unregister()
```

`ControlGroup` 字段：`id`（状态内唯一）、`label`（提示条里显示）、`handles`（`Handle` 元组）、
`shortcut`（纯字母；`None` = 无键）、`family`（同族互斥；`None` = 独立开关）、`visible`（非族组
的初始可见性；族取第一个 `visible=True` 的成员，缺省取第一个）、`guide`（是否画
`draw_guide` 里属于它的部分）、`enabled`（False = 整组消失）。它是**不可变 dataclass**。

### 框架模块

| 模块 | 给你什么 |
| --- | --- |
| `framework.state.ViewerState` | 要子类化的类：`origin()`、`orientation()`、`control_groups()`、`hints()`/`extra_hints()`、`draw_guide()`、`drag_*`、`key()`/`on_key()`、组操作 API；`Target` 是"会话绑定了谁"（按名字存，undo 后不会悬空） |
| `framework.handles` | `ControlGroup` + `Handle(kind, axis, label, color, size)` + `translate_handles()` / `rotate_handles()` / `scale_handles()`；kind：`TRANSLATE` / `PLANE` / `VIEW` / `ROTATE` / `SCALE` / `UNIFORM` |
| `framework.guide` | `Guide`：`line()` / `polyline()` / `circle()` / `arc()` / `point()` / `label()`，以及 `DEFAULT_COLOR`；收集在 `.segments/.polylines/.points/.labels`，每帧由 `interface.py` 渲染 |
| `framework.registry` | `register_state()` / `unregister_state()` / `states()` / `state_by_id()` / `state_for_node()` / `enabled_states()` / `is_enabled()`；重复注册同一个类**幂等**，`bl_idname` 或 `node_type` 撞车抛 `RegistryError`（**VS-2**） |
| `framework.interaction` | 通用拖拽数学（轴投影、平面求解、圆环角度、缩放比例、视平面）、`snap_value()` / `snap_vector()` / `snap_active()`、`tweak_from_event()` |
| `framework.hud` | 只读提示条的 `layout()` / `draw()` / `reset()`——不是公共扩展点，state 通过 `hints()` 供内容 |
| `pdt_viewer_state.states.transform` | 内置参考实现：三个互斥组、HUD 提示、按节点旋转定向、拖拽 guide 全在里面 |

一条纪律：**state 只把世界空间的数字映射到自己的值空间**（节点 socket、修改器属性、自定义数据），
不要自己去画 gizmo 或排提示条——那样第二个 state 就得重写一遍这些代码，模板库就没意义了。
guide 则相反：**由 state 声明、框架渲染**，因为 guide 的语义（画什么、匹配哪个轴）只有 state 知道。

---

## 保证（规范性）

每一条都在至少一处测试里有断言；标 `gui_` 的只在真窗口成立，个别条目只有无头半边
（每条末尾的"断言"行写明是哪个文件的哪些检查）。

### VS-1 键位由用户拥有，插件不替你绑键

插件只在**自己的 addon 键位表**的 `Node Editor` 里放**一条 `type = NONE` 的未绑定条目**
（让操作符能在 Keymap 编辑器里被搜到、能被改键），**不写** default / user 键位表；
`unregister()` 只收回自己那一条；重复 `register()` 不叠加。首选项只印一句提醒。

*断言*：`test_viewer_state.py`（注册项恰好一条、`type == NONE`、重复 `register()` 既不新增
keymap 项也不新增 bookkeeping、`binding_is_active()` 对未绑定条目为 False、keymap 源码里没有
`keyconfigs.user`/`keyconfigs.default`、操作符不是 `INTERNAL`、`unregister()`/`register()`
往返仍是一条未绑定的条目）；`gui_viewer_state.py`（真窗口 addon 键位表里恰好一条、类型 `NONE`）。

### VS-2 模板库：注册即装，冲突被拒绝

内置 `Transform Geometry` state 由插件 `register()` 注册；`state_for_node()` 按节点类型找到它；
第三方 state 注册后立即可用、`unregister_state()` 立即摘掉（含一个类声明多个节点类型的情况）；
`bl_idname` 重复、`node_type` 被占用、或注册的不是 `ViewerState` 子类时抛 `RegistryError`
且 registry 保持原样；首选项里的禁用/启用按 state id 生效。

*断言*：`test_viewer_state.py`（内置 state 已注册与查找、无关节点返回 `None`、幂等重复注册、
双节点映射往返、三类冲突各抛 `RegistryError` 且数量不变、禁用列表生效与恢复）；
`gui_viewer_state.py`（插件能被 `addon_utils` 列出/启用——`bl_info` 必须是字面量）。

### VS-3 会话绑定"名字"，目标消失就结束

会话开始时把目标（物体名 / 节点树名 / 节点名）存成**名字**；节点被删除或被 undo 掉之后
`active_state()` 自动结束会话并返回 `None`。目标解析不到、节点类型没有 state、state 被禁用时
**拒绝启动并给一行原因**；会话在 `enter()` 之前先准备好控制组可见性。

*断言*：`test_viewer_state.py`（`begin_for_target()` 成功、`started` 标记、
**组可见性在 enter 之前已准备**、`get_target()` 解析回名字、删除节点后自动结束、不可解析目标
被拒且 reason 非空、无 state 节点给 `"viewer state"` 字样的原因）；`gui_viewer_state.py`
（会话由操作符启动、`state.bl_idname` 正确、HUD 绘制与拖拽后会话仍活着）。

### VS-4 控制组：互斥族 / 独立开关 / 每组的快捷键与手柄

`ControlGroup` 是不可变 dataclass（默认：无手柄、无键、无族、不可见、无 guide、启用）；
同一非空 `family` 的组互斥（激活一个隐藏兄弟），互斥族**永远至少一个成员可见**；无 family 的组
是独立开关；`handles()` 是可见组的拼接；`hints()` 按声明顺序列每个组的快捷键；
`handles()`、`set_group`/`toggle_group`/`activate_group`/`is_group_visible` 对未知 id 返回
None/False 而不抛异常。内置状态：Move 7 / Rotate 4 / Scale 4，`G/R/S`；模板状态：两个互斥组
（A/S）+ 一个独立组（O）。

*断言*：`test_viewer_state.py`（ControlGroup 默认值/不可变/`len()`、Handle id 与轴标志、三个
构造函数、变换状态三组的 id/标签/键/族/guide、初始只显示 Move、`G/R/S` 切换与手柄数量、
互斥族重复按键保持、族最后成员隐藏退回默认、独立组 `O` 开关且不动族、hints 顺序、
未知 id 的安全性、基类空状态）；`gui_viewer_state.py`（真窗口注入 `R`/`S`/`G`：可见组、
手柄数量与提示条组名依次变化）。

### VS-5 提示条是只读的：没有可编辑面板

`framework/widgets.py` 与 `ViewerState` 的 `widgets()/value_get/value_set/value_format/
value_edit_*/widget_changed/modes` **全部删除**；`hud` 只提供 `layout()/draw()/reset()`，
没有命中判定、没有拖拽状态、没有事件处理；`interface` 没有 HUD 事件分发器；
提示条内容 = 标题 + 当前组 + `hints()` 行（顺序固定），受 `Show Hint Bar` 与 `Hint Scale`
控制；同一 `(context, state)` 排版是纯函数。

*断言*：`test_viewer_state.py`（widget API 方法全不存在、`framework.widgets` 模块不存在、
无 `WIDGET_*` 常量、`hud` 无事件/命中相关名字且 `HintBar` 无交互字段、`HintRow` 只有
key/label/chip 宽度、`interface.dispatch` 不存在、`layout()` 纯函数且给出标题/组/全部提示行、
提示条在视口内、`Hint Scale` 缩放、`Show Hint Bar` 关掉时 `draw()` 是 no-op）；
`gui_viewer_state.py`（真实 POST_PIXEL 绘制回调被调用且不抛异常、提示内容与组名正确）。

### VS-6 手柄朝向：`Node`（默认）/ `Object` / `World`

`orientation()` 默认取 state 自己的 `default_orientation`（内置 Transform = `Node`：
物体世界旋转 × 节点 `Rotation`；将来的 state 可以声明别的默认，例如 `Object`/`World`——
朝向是 state 级设置，不再是 add-on 首选项）。
**会话中按 `M` 循环三档：`Node → Object → World → Node`**（只改本次会话、不写 state 默认、拖拽中忽略；
提示条 `M` 行显示当前档）。`World` 是**真世界空间**：轴向固定为世界 X/Y/Z，**既不跟节点
也不跟物体**（旧版叫 `World` 的那一档其实是物体对齐，现在叫 `Object`）。
拖拽沿**显示出来的轴**，写回节点自己的空间：`Node` 档节点绕 Z 转 90° 后拖 X 箭头把距离写进
`Translation.y`；`Object` 档世界位移先转回物体局部再写；`World` 档沿世界轴拖拽会投影成物体
局部分量（物体转了 90° 时世界 X → 本地 -Y）。旋转的合成也跟当前档走：
`Node` 档绕 `R·e_axis`、`Object` 档绕 `e_axis`、`World` 档绕 `M⁻¹·world_axis`（详见"手柄、定向与吸附"节）。
默认档属于 state（`default_orientation`），add-on 首选项里没有朝向开关。

*断言*：`test_viewer_state.py`（默认 orientation 等于两个旋转的复合、state 默认档是 `Node`、
临时子类可声明 `Object` 默认、节点旋转 90° 的 X 箭头写本地 Y、物体旋转 90° 的 X 箭头写
Translation.x、首选项里没有 `orient_by_node`；`M` 三次循环 `NODE→OBJECT→WORLD→NODE` 与提示行、
`Object` 档 orientation 只剩物体旋转、`World` 档 orientation 恒为单位四元数且不随物体旋转、
三种档位的旋转合成轴、`World` 档世界 X 拖拽落到本地 -Y、不改 state 默认、拖拽中 `M` 被忽略、
新会话回到 state 默认）；
`gui_viewer_state.py`（真实按键注入 `M` 三次循环与提示行，真窗口拖拽在节点旋转 0 的确定性
场景里写 `Translation.x`）。

### VS-7 不可编辑的组整体消失，并给可读原因

socket 被连线驱动或节点 `Mode != Components` 时，对应组 `enabled=False`：不出手柄、
不出提示行、快捷键无效、也不能被强制显示；提示条第一行给出原因
（`! Every T/R/S socket is linked` / `! Set Mode to Components to edit T/R/S`）。

*断言*：`test_viewer_state.py`（连线上游后 enabled 标志、可见组、手柄、hints 行、按键、
`set_group` 全部按预期；全连线时提示第一行；`Matrix` 模式三组全禁用、无手柄、提示第一行）。

### VS-8 拖拽写节点 socket，取消可回滚

Move/Rotate/Scale/Uniform 分别写 `Translation`/`Rotation`/`Scale`；Rotate 的 payload 是弧度、
Scale 是比例；**旋转绕的是环当前显示的方向**（`R' = Rot(R·e_axis, 角度)·R`，不是加欧拉分量——
先 X 转 60° 再拖 Y 环会得到约 `(90, 30, 90)°` 而不是 `(60, 90, 0)°`）；
`drag_end(cancel=True)` 恢复整个 socket 的初值；拖拽只 push 一次 undo。

*断言*：`test_viewer_state.py`（`read_components()`、`sockets_ok()`、`group_enabled()`、
四种拖拽的落点与原值保持、取消回滚；**X 旋转后 Y 环拖拽的合成四元数、Euler.y≠90°、X/Z 跟着变**）；
`gui_viewer_state.py`（真窗口拖 X 箭头后 `Translation.x` 变、`.y`/`.z` 不动、`Esc` 结束会话
**不回滚**已改的值）；`qa/viewer_state/probe_compose_rotate.py`（真窗口注入 90° 环上拖拽，
四元数增量轴 = 当前显示 Y、角 ≈90°）。

### VS-9 吸附与精调

吸附步长来自首选项（默认平移 0.1 / 旋转 5° / 缩放 0.1）：平移/缩放对齐**最终值**，
旋转对齐**本次角度增量**；`Ctrl`（`SNAP` tweak）或状态自带开关开启吸附；
`Shift`（`PRECISE`）把鼠标位移按 **0.1×** 计入。RESET 恢复所有吸附默认。

*断言*：`test_viewer_state.py`（`snap_value`/`snap_vector`、零步长、`snap_active`、
`tweak_from_event` 的 Ctrl→SNAP / Shift→PRECISE、50 px 拖拽 = 0.5 vs 0.05、Move 拖拽吸附到
1.4、Rotate 7° 吸附到 5°、`snap_steps()` 三个默认值、RESET 恢复全部默认）。

### VS-10 新增/注册的 state 不会破坏会话（注册表隔离）

> 与 VS-2 同源的会话侧保证：注册期间加入/移除别的 state 不影响正在运行的会话的目标解析；
> 会话结束只清自己的登记，不动注册表。

*断言*：`test_viewer_state.py`（注册临时 state → 启动会话 → 注册表变化后
`get_target()`/`active_state()` 仍解析到原目标，会话结束只清自己的状态、临时 state 仍注册着）。

> 实现说明：会话只持有 `Target`（三个名字）与状态实例，不遍历注册表；这条钉住"模板库热插拔
> 不影响正在跑的会话"。

### VS-11 `Guide` 的收集 API 与退化输入

`Guide` 是框架公开 API（`framework.Guide`）：`line`/`polyline`（可 closed）/`circle`
（segments+1 点、首尾重合）/`arc`（开放弧 + 两条中心→端点半径线）/`point`（带 size）/`label`
（世界坐标 + 文本 + 屏幕偏移 + 颜色），默认颜色是橙色 `(1.0, 0.55, 0.1, 1.0)`；
`clear()`/`is_empty()`；退化输入（单点折线、零半径圆）不产生可见几何。

*断言*：`test_viewer_state.py`（每个图元的收集结构、默认颜色与宽度、circle 首尾重合、
arc 的半径线、label 的文本/偏移、`clear()`、单点折线 no-op、零半径圆无可见范围、
`framework.Guide`/`framework.ControlGroup` 导出）。

### VS-12 拖拽 guide 与输入纪律

拖拽期间状态往 guide 里加几何、框架渲染；松手/取消后 guide 变空。会话只消费 `Esc`、
`G/R/S`（以及状态用 `on_key` 声明的键）；带修饰键的组合与所有鼠标事件**直通**给 Blender
（3D 手柄与视口导航因此照常工作）。`Esc` 在拖拽中先给手柄取消、否则结束会话。

*断言*：`test_viewer_state.py`（拖拽前 guide 空、Move 拖拽 = 1 线 + 1 点 + 1 读数、
Rotate 拖拽 = 圆环 + 弧 + 2 条半径线 + 角度读数、Scale 拖拽、松手后空、基类不画 guide；
模态函数的 `PASS_THROUGH`/`RUNNING_MODAL`/`FINISHED` 返回码与组切换、`Ctrl+R` 直通、
`Esc` 结束、`gizmo.is_dragging()` 空闲为 False）；`gui_viewer_state.py`（真实 POST_VIEW
`Guide.draw_3d` 在拖拽中被调用且不抛异常、松手后 guide 空、`Esc` 结束会话且无残留模态、
编辑值保留）。

---

## 已知边界

1. **没有可编辑视口面板**（用户决定）：所有编辑都在 3D 手柄上；提示条只读（VS-5）。
2. **内置只有一个 state**：`Transform Geometry`。模板库支持任意节点类型，别的节点要自己写 state
   （见上面的 falloff 形状与 `templates/viewer_state.py`）。
3. **节点必须 `Mode = Components`**：`Matrix` 模式下三组全禁用并给提示（VS-7）。
4. **连线驱动的 socket 只读**（VS-7）；插件不会断开你的连线去写值。
5. **快捷键只用纯字母**：`Ctrl/Shift/Alt` 组合留给 Blender（VS-12）。
6. **guide 只在会话期间画**：会话结束 guide 消失；"节点选中就常显的 guide"不在这一版里
   （未来 falloff 需要，见 `../21-ViewerState模板库.md` 的缺口分析）。
7. **会话期间的状态不持久化**：当前可见组、吸附开关是会话内状态；首选项里的尺寸/步长是持久的。
8. **L0 已落盘**：`tools/pdt/spec/viewer_state.md`；编号与措辞以 L0 为准，本页只是细则。

---

## 自己验一遍

命令相对 **Blender 源码检出根目录**（`tools\pdt\` 在它下面）；`$exe` 换成你的
`build_windows_x64_vc17_Release\bin\Release\blender.exe`，或先 `. tools\pdt\pdt_common.ps1`
用 `$PdtBlenderExe`。

```powershell
$exe = '<build>\bin\Release\blender.exe'
# 改完插件必须先同步进 build 目录（测试 import 的是已安装副本；
# -Clean 让"源码删掉的模块"也从 build 副本消失）
. blender\tools\pdt\sync_addons.ps1 -Addon pdt_viewer_state -Clean

# 无头：registry / 控制组 / 按钮组切换 / socket 写入 / 定向 / guide API / 提示条排版 / 偏好
& $exe -b --factory-startup --python-exit-code 1 --python tools\pdt\tests\test_viewer_state.py

# 真窗口：提示条真的被画、G/R/S 真的切组、手柄拖拽 + guide 渲染 + Esc
#   （不加 --factory-startup；建议用免启动画面的隔离配置）
$env:BLENDER_USER_CONFIG = '<workspace>\qa\viewer_state\blender_config'
& $exe --enable-event-simulate --python tools\pdt\tests\gui_viewer_state.py
```

两条测试最后分别打印 `VIEWER_STATE_HEADLESS: N/N checks passed` 与
`GUI_TEST_RESULT: PASS (N checks, 0 failure(s))`；`run_tests.ps1` 的 `-Gui` 段已经接上后者。

真窗口的**截图证据**、原生对照与手柄外观验收在 `qa/viewer_state/`（索引见那里的 `README.md`）。

