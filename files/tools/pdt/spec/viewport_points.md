<!-- owner: user; agent: read-only -->
<!-- 条目格式见 tools/pdt/spec/README.md：不变量一行一条，ID 写在行首粗体里。
     本文件是 **agent 拟的 L0 草稿**（2026-11-02），依 docs/10-文档分层与协作规范.md 与
     templates/L0-参考.md 写成，来源是用户 2026-11-02 的需求与同日修正
     （原文"solid/wireframe 都遮挡"→ 修正为"solid 遮挡、wireframe 全显示"）。
     **落盘到 spec/viewport_points.md 与后续修改都由用户做**；agent 落盘后补
     spec/coverage.md、L1（docs/manual/**）与测试。前缀 PTS = Viewport Points。 -->

# 视口点与点序号 最小规范

> 决定层。细则与例子在 `../docs/manual/operators/viewport_points.md`（待写），
> 实测、坑与历史在 `../docs/2X-视口点与点序号.md`（待写）；那两份不具有推翻本文件的效力。

## 目标

不进入编辑模式也能在 3D 视口里看到"当前几何体"的点、以及每个点的序号，用来检查几何节点 / 修改器的结果。

## 契约

- **触发**：Overlay ▸ Geometry 组里的 `Points`、`Point Numbers` 两个开关，加两个滑条 `Point Size`、`Point Cull Distance`。
- **输入**：活动物体**求值后**的几何（几何节点、修改器已应用；与视口里画出来的那份几何相同），不是原始网格。
- **输出**：屏幕空间的圆点与序号文字。只读：不改场景、不改选择、不写任何数据。
- **持久化**：与其它 Overlay 开关一样存在 .blend 的 3D 视口设置里（每个 3D 视口各一份，默认关）。

## 不变量

- **PTS-1 作用对象**：只画活动物体（active object）的mesh/curve/instances顶点；求值后几何为空时什么都不画。 <!-- wr:id=active-object -->
- **PTS-2 数据源**：点位置与点序号都取求值后的几何体（几何节点 / 修改器之后）；如果有活动 viewer node，优先取它 ；序号是从 0 开始的索引，如果有混合域，从各自的 0 开始标注。与编辑模式不一致时以最终网格为准。 <!-- wr:id=evaluated-geo -->
- **PTS-3 点的大小**：`Point Size` 是屏幕像素直径，范围 1–20 px（默认 4 px，与编辑模式顶点大小相当）；不随距离、缩放、透视/正交变化，改数值时屏幕上的点立刻变大变小。 <!-- wr:id=point-size-pixels -->
- **PTS-4 solid 遮挡**：Solid 且 X-Ray 关闭时，点被几何体表面挡住的部分不画（按点取舍：整颗出现或整颗不出现，含物体自身的背面）。 <!-- wr:id=occluded-in-solid -->
- **PTS-5 wireframe 不遮挡**：Wireframe 下所有点都画，背面也看得到；Solid 打开 X-Ray 时按同一规则不遮挡。 <!-- wr:id=visible-in-wireframe -->
- **PTS-6 序号**：内容是该点的索引（十进制、无前导零）；画在点的屏幕位置旁，偏移与字号固定、不随 `Point Size` 变；要么整串出现、要么整串不出现。 <!-- wr:id=point-numbers -->
- **PTS-7 序号跟着点走**：Solid 下点被完全挡住时它的序号也不出现；点露出（哪怕只露一部分）时序号画。 <!-- wr:id=numbers-follow-occlusion -->
- **PTS-8 两个开关独立**：`Point Numbers` 可以在 `Points` 关闭时单独打开（只画序号、不画点）。 <!-- wr:id=independent-toggles -->
- **PTS-9 摄像机距离剔除**：只画与视口摄像机距离 ≤ `Point Cull Distance` 的点（世界单位，0 = 不剔除；球形半径；点与序号都适用；solid 与 wireframe 一致）。剔除只决定“画不画”，遮挡仍按 PTS-4/5。 <!-- wr:id=cull-distance -->
- **PTS-10 只在 Object Mode**：进入编辑 / 雕刻 / 绘制模式后本 overlay 不画（那些模式有 Blender 自己的点显示）。 <!-- wr:id=object-mode-only -->
- **PTS-11 样式取主题**：点用主题顶点色、序号用主题文字色，不新增颜色设置。 <!-- wr:id=theme-colors -->
- **PTS-12 规模上限**：剔除之后点数 > 1,000,000 时点和序号都不画；> 10,000 时只画点、不画序号（两种都只允许一行提示文字，与 `EVO-6` 同一口径）。 <!-- wr:id=scale-limit -->

## 验收

- 无头：`tools\pdt\tests\test_viewport_points.py` 全绿（属性 / 默认值 / 存盘往返 + 数据源是求值后网格）。
- 真窗口：`tools\pdt\tests\gui_viewport_points.py` 全绿（像素判据：solid 遮挡、wireframe 全显示、大小可调、序号内容与遮挡）。
- 现场：`qa\viewport_points\checklist.md` 逐条通过（人眼）。

## 明确不做

- 不做"所有可见物体"的点——只画活动物体，不改其它物体的显示。
- 不展开实例内部的几何。
- 不做序号避让、自动隐藏重叠、描边或背景块；不做彩色 / 按属性着色的点。
- 不做点击拾取、不做点的选择或编辑（只读显示）。
- 不改编辑模式里 Blender 自己的点与 `Indices` 显示；不新增快捷键。
- 不进渲染 / 导出（只影响视口）。
