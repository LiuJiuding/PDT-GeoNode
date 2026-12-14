# PDT Wrangle 语言与函数参考

> **L1 速查页。** 权威是 [`spec/pdt_wrangle.md`](../../../spec/pdt_wrangle.md)（L0，用户手写，只读）；
> 语义讲解、`Run Over` 九档、通道面板与 `Code` 框行为见
> [`../nodes/pdt_wrangle.md`](../nodes/pdt_wrangle.md)；实测、性能与踩过的坑见
> [`14-Wrangle节点实施记录.md`](../../14-Wrangle节点实施记录.md)（L2，无规范效力）。
>
> **签名与代码同源**：本页每个签名逐字取自 `Code` 框补全与签名提示用的那张表
> （`pdt_wrangle_suggest.hh`），`tools/pdt/tests/test_wrangle_completion.py` 断言它们全部出现在本页；
> 函数名单由 `tools/pdt/tests/wrangle_engine_selftest.cpp` 与编译器**双向**核对（编译器认识的每个函数都在表里，
> 表里每个名字都能编译）。加或改一个函数 = 引擎 + 那张表 + 本页 + 测试，一起改。

本页共 **79 个函数**：数学 39、显式索引读 12、写入与拓扑 6、通道 6、旋转与矩阵 16。

## 约定

| 项 | 规则 |
| --- | --- |
| 类型 | `float`、`int`、`vector`（3 个 float）、`quat`（4 个 float，**w 在前**）、`matrix`（4×4，16 个 float，四个列向量） |
| 精度 | 全部 `float32`（`numeric-model`）；`int` 只作**静态**类型与 `i@` 属性 |
| 逐分量 | 数学函数对 `vector` 逐分量作用（该行另有说明的除外） |
| 参数顺序 | 与 Houdini VEX 一致；旋转/矩阵那一族与 **Blender 对应函数节点**的插座顺序一致（按钮在前） |
| 字面量要求 | `geo` / `domain` / `pointdomain` / 属性名 / 通道名 / 按钮词都必须是**字面量**；`index` 与 value 可以是表达式 |
| 篇幅 | `Code` 是 String socket，**上限 1023 字节**（约 25 行）；空代码或只有注释 = 直通（`code-passthrough`） |

## 属性操作符

| 写法 | 含义 |
| --- | --- |
| `f@name` / `i@name` / `v@name` / `q@name` / `m@name` | float / int / vector / quat / matrix 属性；**读写都可以**，类型前缀必须有（`at-write`） |
| `@name`（裸名） | **编译错误**（读也不行）：编译期看不到几何，猜不出类型。只有 `@P` / `@elemnum` / `@numelem` 可以不带前缀 |
| `@P` | `position` 的别名（`position-alias`）。`Edges` / `Faces` / `Splines` / `Detail` 上没有；`Face Corners` 上只读；`Instances` 上是实例平移（读写都行） |
| `@elemnum` / `@numelem` | 当前元素序号 / 本次求值开始时的元素总数（只读整数，`element-numbering`）；`@ptnum` / `@primnum` **不存在** |
| `@opinput1_name` … | **不支持**（L0 的"明确不做"）；跨流读用显式索引函数并把 `geo` 写 `1…3` |

## 类型与属性存储

代码类型只有五种；它们与 Blender 属性存储类型的对应关系是 L0 `at-write` / `at-read` / `type-conversion`：

| 代码类型 | 声明 | 能绑定的存储类型 | 转换 |
| --- | --- | --- | --- |
| `float` | `float x = 0;` | `FLOAT` / `INT` / `BOOLEAN` | `float` / `int` 互转；`BOOLEAN` 按 0 / 1 读写 |
| `int` | `int i = 0;` | 同上 | 同上；`float → int` 截断 |
| `vector` | `vector v = {0, 0, 0};` | `FLOAT_VECTOR` / `FLOAT2` | `FLOAT2` 当 vector：第三分量读作 0、写回时丢弃 |
| `quat` | `quat q;`（默认单位旋转） | `QUATERNION` | **不转换**（与 `matrix` 也互不相干） |
| `matrix` | `matrix m;`（默认单位阵） | `FLOAT4X4` | **不转换** |

其它存储类型（`FLOAT_COLOR`、`INT2`、`INT4`…）**绑不上**：节点报错并列出支持的类型，
输出空几何（`code-error-output`）。同一段代码里同一个属性只能有一种类型（`one-type-per-attribute`）。

## 通道

| 签名 | 读哪种通道 |
| --- | --- |
| `float chf(string name)` | `Float`（也读 `Int` 通道，按类型转换） |
| `int chi(string name)` | `Int`（也读 `Float` 通道，截断） |
| `vector chv(string name)` | `Vector`（也读标量通道：得到 `{值, 0, 0}`） |
| `quat chq(string name)` | `Rotation` |
| `matrix chm(string name)` | `Matrix` |
| `float chramp(string name, float value)` | 把本节点通道 `name` 上接着的 `Float Curve` 当曲线查表（`channel-ramp`） |

* `name` 必须是**字符串字面量**、区分大小写、按精确匹配；没有分量路径（`"offset.y"` 不是"offset 的 y"）。
* `chf`…`chm` 与 `chramp` 都只读；**读不到就是 0**（`channel-missing-zero`），类型不合也是 0（`channel-type-mismatch`）。
* 通道是**整条流共用的一个值**，不是逐元素数据；`Selection` 不影响它，`Detail` 档也能读。
* `chramp`：`value` 逐元素；曲线来源可以是同一棵树里的 `Float Curve`（中间可以有 `Reroute`），
  没接 / 来源不对 / 名字不存在 → 返回 `0` 且每次求值报一条警告；`x` 超出曲线范围取端点值。

## 数学函数（39）

一元族（同一签名，逐分量作用于 `vector`）：

```c
float sin(float x)
float cos(float x)
float tan(float x)
float asin(float x)
float acos(float x)
float atan(float x)
float sqrt(float x)
float exp(float x)
float log(float x)
float log10(float x)
float abs(float x)
float floor(float x)
float ceil(float x)
float round(float x)
float trunc(float x)
float fract(float x)
float sign(float x)
float radians(float degrees)
float degrees(float radians)
```

其余：

| 签名 | 说明 |
| --- | --- |
| `float atan2(float y, float x)` | 双参数反正切（弧度） |
| `float pow(float base, float exponent)` | 幂 |
| `float min(float a, float b)` | 较小者；也接受 `vector`（标量广播） |
| `float max(float a, float b)` | 较大者；也接受 `vector` |
| `float step(float edge, float x)` | `x < edge` 得 0，否则 1；也接受 `vector` |
| `float lerp(float a, float b, float t)` | 线性插值；两端要么都是标量、要么都是 vector（`t` 可标量） |
| `float clamp(float x, float lo, float hi)` | 夹到区间；也接受 `vector` |
| `float smoothstep(float e0, float e1, float x)` | 平滑阶跃；edges 可标量（广播），`x` 为 vector 时逐分量 |
| `float fit(float x, float oldmin, float oldmax, float newmin, float newmax)` | 线性重映射（标量） |
| `float length(vector v)` | 向量长度 |
| `float lensq(vector v)` | 长度的平方 |
| `float distance(vector a, vector b)` | 两点距离 |
| `float dot(vector a, vector b)` | 点积 |
| `vector cross(vector a, vector b)` | 叉积 |
| `vector normalize(vector v)` | 单位化（零向量给 `{0,0,0}`） |
| `float rand(float seed)` | 确定性伪随机，0…1 |
| `float noise(float x)` | 确定性值噪声，-1…1；也接受 `vector` |
| `float float(x)` | 转成 float |
| `int int(x)` | 转成 int（截断） |
| `vector vector(float x, float y, float z)` | 拼一个 vector；`vector(x)` 等于 `{x, 0, 0}` |

没有梯度/导数、没有邻接查询（`Du`、`neighbours()`、`pcopen()` 都不存在，L0 明确不做）。
`noise()` / `rand()` 只保证确定性，**数值与 Houdini 不同**（`numeric-model`）。

## 显式索引读（12）

```c
float fpoint(int geo, string domain, string name, int index)
int ipoint(int geo, string domain, string name, int index)
vector vpoint(int geo, string domain, string name, int index)
quat qpoint(int geo, string domain, string name, int index)
matrix mpoint(int geo, string domain, string name, int index)
float fprim(int geo, string domain, string name, int index)
int iprim(int geo, string domain, string name, int index)
vector vprim(int geo, string domain, string name, int index)
quat qprim(int geo, string domain, string name, int index)
matrix mprim(int geo, string domain, string name, int index)
int npoints(int geo, string domain)
int nprimitives(int geo, string domain)
```

`domain` 按**表类**取词（写错或用了另一类的词都是编译错误）：

| 表类 | 函数 | `domain` 取值 |
| --- | --- | --- |
| point 表 | `fpoint` … `mpoint`、`npoints` | `"mesh"` / `"curve"` / `"pointcloud"` / `"instance"` |
| prim 表 | `fprim` … `mprim`、`nprimitives` | `"mesh"`（面）/ `"curve"`（样条） |

* `geo` 是字面量 `0`…`3`：`0` = 本流，`1`…`3` = `Input 1`…`Input 3`。**返回类型与域由函数名决定**，与 `Run Over` 无关（`point-read-domain` / `prim-read-domain`）。
* 读的是**冻结的输入视图**：本次代码建/删的元素与写入看不到。
* 读不到一律 **0**、不创建任何东西（`indexed-read-silent`）：组件不在流里、属性不存在、序号越界（含负数）、读本次新建的元素。
* 报错的是（`indexed-read-error`）：`geo` 非 `0…3`、`domain` 不在该表类词表里、属性存在但存储类型与代码用的类型不兼容。
* `npoints` / `nprimitives` 报**本次求值开始时**那张表的大小（本次新建的不算进去，本次删掉的照旧算）。
* `Run Over = Detail` 时 `@` 不可用，显式索引读是**唯一**能读几何的途径。

## 写入与拓扑（6）

```c
void setpointattrib(int geo, string domain, string name, int index, value)
void setprimattrib(int geo, string domain, string name, int index, value)
int addpoint(int geo, string domain, vector pos)
int addprim(int geo, string domain, string pointdomain, int p0, int p1, ...)
int removepoint(int geo, string domain, int index)
int removeprim(int geo, string domain, int index)
```

* 第一个参数 `geo` **只接受字面量 `0`**（只能改输入 0 这条流，`indexed-write-error`）；其它值编译错误。
* `setpointattrib` / `setprimattrib`（`set-point-attrib` / `set-prim-attrib`）：`name` 不存在就**创建**，
  类型由 `value` 决定；已存在时**保持其存储类型**（按类型转换写入）。序号越界、组件不在流里、
  `value` 与已有类型不合都是**静默丢弃**（`indexed-write-silent`）。
* `addpoint`（`add-point`）：`domain` ∈ `{"mesh", "pointcloud"}`；组件不在流里就**新建**。
  返回新点号，可以直接喂给下一次写。
* `addprim`（`add-prim`）：`domain` ∈ `{"mesh"（面）, "curve"（样条）}`，
  `pointdomain` ∈ `{"mesh", "curve", "pointcloud", "instance"}`。
  `domain` 与 `pointdomain` **都是 `"mesh"`** 时直接**引用**那些顶点（不新建点）；
  其它组合**复制**来源点（位置 + 点域属性），目标点表会增长。
  下限：`"mesh"` ≥ 3 个点、`"curve"` ≥ 1 个点，少于下限是编译/节点错误。
* `removepoint` / `removeprim`（`remove-point` / `remove-prim`）：`geo` 非 0、`domain` 不在词表 → 报错；
  组件不在流里、序号越界 → **静默**。
  `removepoint` 的 `domain` ∈ `{"mesh", "curve", "pointcloud", "instance"}`：网格连带删引用它的边和面；
  曲线只删所属样条里的这一个控制点（样条剩 0 点时一并删掉）。
  `removeprim` 的 `domain` ∈ `{"mesh", "curve"}`：网格照 `Delete Geometry` 的 *Face* + *All* 级联。
* **有序并行**（`ordered-parallelism`）：写入按元素序号合并；新元素编号按"源元素序号 → 元素内调用顺序"确定；
  写刚创建的元素有效；新元素不参与本次迭代。详见节点页。

## 旋转与矩阵（16）

这两类值不是新数据类型：`quat` 就是 Blender 的 `QUATERNION`（`math::Quaternion`，w 在前），
`matrix` 就是 `FLOAT4X4`（16 个 float，四个列向量）。它们**没有隐式转换**，
`+ - * /` 也不接受它们；唯一的例外是 `matrix * vector`（含最后一列的平移）。

每个函数对应一个 **Blender 函数节点**，参数顺序 = 该节点的插座顺序（按钮在前）。

| 签名 | 对应节点 | 说明 |
| --- | --- | --- |
| `quat quaternion(float w, float x, float y, float z)` | Quaternion to Rotation | 由四个分量拼一个旋转；默认 `(1,0,0,0)` |
| `quat axis_angle_rotation(vector axis, float angle)` | Axis Angle to Rotation | 轴 + 弧度；轴长为 0 → 单位旋转 |
| `quat euler_rotation(vector euler)` | Euler to Rotation | XYZ 欧拉角（弧度） |
| `quat rotate_rotation(string space, quat base, quat by)` | Rotate Rotation | `space` ∈ `{"global","local"}`；global = `by × base`，local = `base × by` |
| `vector rotate_vector(vector v, quat r)` | Rotate Vector | 只转方向，不带平移 |
| `vector to_euler(quat r)` | Rotation to Euler | 转回 XYZ 欧拉角（弧度） |
| `void to_axis_angle(quat r, vector &axis, float &angle)` | Rotation to Axis Angle | **出参**：轴与角（弧度） |
| `quat axes_rotation(string primary_axis, string secondary_axis, vector primary, vector secondary)` | Axes to Rotation | 轴字 ∈ `{"x","y","z"}`；主轴精确、副轴尽力 |
| `quat invert_rotation(quat r)` | Invert Rotation | 反向旋转 |
| `quat align_rotation_to_vector(string axis, string pivot, quat rotation, float factor, vector v)` | Align Rotation To Vector | `axis` ∈ `{"x","y","z"}`、`pivot` ∈ `{"auto","x","y","z"}` |
| `matrix combine_transform(vector translation, quat rotation, vector scale)` | Combine Transform | 合成 4×4；`M * v = t + R·S·v` |
| `matrix matrix_multiply(matrix a, matrix b)` | Multiply Matrices | 按该节点相乘；**后一个参数先作用**（`a(b(v))`） |
| `matrix invert_matrix(matrix m)` | Invert Matrix | 不可逆时给单位阵，不报错、不出 NaN |
| `matrix transpose_matrix(matrix m)` | Transpose Matrix | `(row, column)` 与 `(column, row)` 互换 |
| `float matrix_determinant(matrix m)` | Matrix Determinant | 行列式 |
| `void separate_transform(matrix m, vector &translation, quat &rotation, vector &scale)` | Separate Transform | **出参**：t、r、s，顺序照节点输出 |

* **出参写法**是 C 风格的 `&name`：`&` 后面只能是**前面声明过的变量**或整个 `@属性`（不能是分量、不能是字面量）。
  出参这一格不当作输入值，函数签名决定它写回什么。
* **矩阵下标**：`m[row][column]`（先行后列，与纸面写法一致），存储是**列主序**，所以条目偏移是
  `row + column * 4`。平移在**最后一列**：`m[0][3]`、`m[1][3]`、`m[2][3]`。
  单独写 `m[i]` 取的是**第 i 列**（前三个分量，一个 vector，与 `float4x4[i]` 一致）。
* `matrix_multiply` 的方向容易看反：它的结果按 Blender 节点的约定相乘，**写在后面的那个先作用**
  （已实测：`matrix_multiply(t, s)` 先把 `s` 作用上）。

## 控制流与语法

| 类别 | 写法 |
| --- | --- |
| 声明 | `float x = 1.0;`、`int i = 3;`、`vector n = {0, 1, 0};`、`quat q;`、`matrix m;`（可不给初值） |
| 赋值 | `=` `+=` `-=` `*=` `/=` `%=`；自增自减 `i++` / `i--` |
| 分量 | `v.x/.y/.z`（也可 `.r/.g/.b`）、`v[0..2]`；`q.w/.x/.y/.z`、`q[0..3]`；`m[row][column]`、`m[i]`（第 i 列） |
| 字面量 | `{1, 2, 3}`（1～3 个分量，缺的补 0） |
| 运算 | `+ - * / %`、一元 `-`、`!`、`< <= > >= == !=`、`&& \|\|`；向量与标量混算逐分量 |
| 控制流 | `if` / `else` / `for` / 块 `{}`；`//` 与 `/* */` 注释 |
| 转型 | `float(x)`、`int(x)`、`vector(x)` / `vector(a, b, c)`；`quat` / `matrix` **不能**转型 |
| 内置常量 | 没有（需要时写字面值） |

`min` / `max` / `clamp` 接受向量与标量混用（标量广播）；`lerp` 的两端要么都是标量、要么都是向量。

## 不支持

* 字符串、数组、自定义函数、`printf` / `warning` / `error`（没有输出通道）。
* `point()` / `prim()` / `vertex()` / `detail()` 这些 Houdini 取名：本节点用 `fpoint` / `fprim` 系列。
* 邻接与几何查询：`neighbours()`、`pcopen()`、`nearpoints()`（`WR-18` 明确不做）。
* `@opinput<n>_<name>` 跨流读取；读别的输入用显式索引函数的 `geo = 1…3`。
* `@P` 在 `Edges` / `Faces` / `Splines` 上不存在；`Detail` 档用任何 `@` 都是编译错误（那里没有逐元素上下文）。
* 写入别的几何流（第一个参数不是字面量 `0`）。
* 通道写入、在代码里新建通道（**运行期**；节点按钮 `Create From Code` 是界面扫代码建通道，不算）、
  字符串通道（`chs`）。

## 判据索引

| 主题 | 断言 |
| --- | --- |
| 函数名单（与编译器双向核对）、签名结构、参数个数、`domain` 参数 | `tools/pdt/tests/wrangle_engine_selftest.cpp`（`code-completion` 段） |
| 本页每个签名都在补全表里、表里每个签名都在本页 | `tools/pdt/tests/test_wrangle_completion.py` |
| 语言、类型检查、错误信息、数学函数 | `tools/pdt/tests/wrangle_engine_selftest.cpp` |
| 逐元素语义、域与编号、`@P` 规则、显式索引读写、拓扑、并行合并 | `tools/pdt/tests/test_pdt_wrangle.py`（`E-*`） |
| 通道（含 `chramp`） | `tools/pdt/tests/test_pdt_wrangle.py`（`E-91`…`E-119`）、`wrangle_engine_selftest.cpp` |
| 旋转与矩阵的数值与出参 | `tools/pdt/tests/wrangle_engine_selftest.cpp`、`tools/pdt/tests/test_pdt_wrangle.py`（`E-98`…`E-114`） |
