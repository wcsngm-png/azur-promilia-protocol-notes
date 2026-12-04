# 10 · 客户端流程类：从 IL2CPP metadata 里挖出来的方法名

这一篇记录一次**部分成功**的挖掘：拿到了 `LoadSceneTask` 的全部方法名，
但**没能**定位到方法指针（RVA），所以还不能反汇编。

写下来是因为前面的部分（metadata 解析）是可复用的，后面的坑也值得别人绕开。

---

## 1. 数据集

```
global-metadata.dat  54,806,748 字节  sanity=0xFAB11BAF  version=31
GameAssembly.dll    307,507,816 字节  ImageBase=0x180000000
```

PE 段布局（这是 v31 的实测结果）：

```
.text    RVA 0x001000    size 0x1582A64    ← 托管代码
il2cpp   RVA 0x1584000   size 0xBF59E44    ← 元数据/字符串
.rdata   RVA 0xD4DE000   size 0x33DF1C0
.data    RVA 0x108BE000  size 0xF332C4
.pdata / .fptable / .reloc
```

## 2. 两个非标准的结构体大小

IL2CPP metadata 的结构体大小**随版本变化**，而且这个构建和常见文档不一致。
建议不要照抄常量，用"能不能解出合理的名字"来反推。

| 结构 | 常见值（v24） | **本构建 v31 实测** | 校验方式 |
|---|---|---|---|
| `Il2CppTypeDefinition` | 92 | **88** | 段大小 4,634,080 ÷ 88 = 52,660 整除；解出的名字是 `<Module>` / `<>f__AnonymousType0\`2` … |
| `Il2CppMethodDefinition` | 32 | **36** | 段大小 15,673,284 ÷ 36 = 435,369 整除；解出的方法名合理 |

**反推动作**：从段大小找出能整除的候选值，再拿"第一个记录的名字应该是 `<Module>`"
和"方法名不该是 `Assembly-CSharp` 这种程序集名"两条来筛。用 92 会一路错位，
表现为解出 `yMonoScriptTypes_v1` / `ttings` 这种被截断的字符串——这是漂移的典型症状。

## 3. `Il2CppTypeDefinition`（v31，88 字节）字段偏移

```
+0   nameIndex          +4   namespaceIndex     +8   byvalTypeIndex
+12  byrefTypeIndex     +16  declaringTypeIndex +20  parentIndex
+24  elementTypeIndex   +28  genericContainerIndex
+32  flags              +36  fieldStart         +40  methodStart
+44  eventStart         +48  propertyStart      +52  nestedTypesStart
+56  interfacesStart    +60  vtableStart        +64  interfaceOffsetsStart
+68  method_count(u16)  +70  property_count     +72  field_count
+74  event_count        +76  nested_type_count  +78  vtable_count
+80  interfaces_count   +82  interface_offsets_count
+84  token (u32)
```

## 4. 挖到的东西

```
类型: Azur.Gameplay.Flows.LoadSceneTask   (typedef token 0x02006076)
methodStart = 193694        method_count = 9

目录                                  推断作用
-------                               --------
OnStart                               任务开始
LoadScene                             开始加载场景（日志里出现 3 次）
GetChangeSceneTransitionType          决定传给 WorldSceneManager.StartFlow 的转场类型
OnUpdate                              每帧推进
GetTaskProgress                       ← 日志里的「加载进度 0.1106936」来自这里
IsTaskComplete                        ← 完成判定，卡住的就是这个
OvertimeLog                           ← 日志里的「已用时 20.096s!」来自这里
ResetTask
OnEnd
```

方法名是**确凿的**（直接从 metadata 解出）。

### 这组名字说明了什么

`GetTaskProgress` 与 `IsTaskComplete` 是两个独立方法，说明：

* 进度是**主动计算**出来的，不是外部设置的一个变量；
* 是否完成由 `IsTaskComplete` 单独判定；
* 两者可以不一致 —— 我们观测到的「进度停在 11.06936% 且时间在走」正是这种形状。

`OvertimeLog` 独立存在，说明超时只是一个**日志方法**，它不负责推进流程。
这解释了为什么超时后客户端只是重连，而不是跳到下一步。

## 5. 卡住的地方：方法指针没找到

要把方法名变成可反汇编的 RVA，需要 `Il2CppCodeRegistration` →
`Il2CppCodeGenModule.methodPointers[]`。我尝试了一个简化办法：

> 在 `.rdata` / `.data` / `il2cpp` 段里扫描"连续 8 字节值都落在代码区间内"的长数组，
> 认为那就是 `methodPointers`。

扫到 41 个候选，最长的一个 679,912 项，`[193694]` 指向 `0x18872B7D0`。
但**验证失败**：

```
OnStart     0x18872B7D0
ResetTask   0x18872B7D0   ← 和 OnStart 同一个地址
LoadScene   0x18872BCD0
OnEnd       0x18872BCD0   ← 和 LoadScene 同一个地址
```

九个互不相同的方法里出现两组重复地址，而且 **200,000 个指针 100% 落在 `il2cpp` 段**
（真正的代码在 `.text`）。结论：那个数组不是 `methodPointers`，是别的指针表。

### 下一步该怎么走（留给后来者）

1. 正规做法是解析 `Il2CppCodeRegistration` 与 `Il2CppCodeGenModule`：
   先定位 `s_Il2CppCodegenRegistration`（由 `il2cpp_init` 附近的全局变量引用），
   再按 `methodPointersCount` / `methodPointers` 读数组；
2. 校验信号：解出来的指针**应当绝大多数落在 `.text`**，且**互不重复**；
3. 如果 `methodPointers` 是 per-assembly 的，需要先用 `images` 段算出
   `Assembly-CSharp` 的 `typeStart/typeCount`，再换算成本地方法下标。

## 6. 公开可用的一致性检查（不依赖 DLL）

即便拿不到 RVA，这一段也能交叉验证：

```python
# v31 type definition 88 字节；第一个记录必须是 <Module>
assert T_SZ % 88 == 0
# v31 method definition 36 字节
assert M_SZ % 36 == 0
```

另外：**段大小能否整除，是判断结构体大小最可靠的信号**，
比"照抄别人的常量"稳得多。

## 7. 续：把方法指针真找到了（`Il2CppCodeGenModule`）

上一节的简化扫描失败了，改用正规路径后成功。全过程如下，可复现。

### 7.1 定位 `Il2CppCodeGenModule`

二进制里 `"Assembly-CSharp.dll\0"` 只出现 **一次**（file off `0xDA77048`，
RVA `0xDA78048`，VA `0x18DA78048`）。再全库搜索"指向这个 VA 的 8 字节指针"，
也只命中 **一次**：file off `0xDA76FC0`。那个位置就是
`Il2CppCodeGenModule` 的 `moduleName` 字段。

```
+0   moduleName          0x18DA78048   -> "Assembly-CSharp.dll"
+8   methodPointerCount  0x37E65       = 229,477
+16  methodPointers      0x190A12160   <- 数组在 .data 段
+24  adjustorThunkCount  0x4863        = 18,531
+32  adjustorThunks      0x1909C9B30
+40  invokerIndices      0x18D920F50
```

### 7.2 下标换算：数组下标 = 全局方法下标

一开始我按 `<Module>` 类型的 `methodStart` 去减，结果 `<Module>` 的这个字段解出来是 `-1`
（v31 里该字段的偏移和文档不一致），于是错算成 `local = global + 1`，
导致所有方法名**整体错位一格**。

错位是怎么被发现的：按错位读出来的 "`GetTaskProgress`" 反汇编只有 4 条指令，
返回 `bool`（`comiss` + `setae`），而 "`OnUpdate`" 反而返回一个 `float`。
**语义和名字对不上，就是错位的信号。**

修正后：**数组下标直接等于全局方法下标**（本 image 从 0 开始，无需偏移）。

### 7.3 校验：靠"连续初始化标志"

九个方法体的开头都是同一套 IL2CPP 类初始化模板：

```
cmp byte ptr [GUARD],0
jne short ...
... call il2cpp_class_init ...
mov byte ptr [GUARD],1
```

而九个方法的 `GUARD` 地址**正好是连续的 9 个字节**：

```
OnStart                       [0x1914F6E1B]
LoadScene                     [0x1914F6E1C]
GetChangeSceneTransitionType  [0x1914F6E1D]
OnUpdate                      [0x1914F6E1E]
GetTaskProgress               [0x1914F6E1F]
IsTaskComplete                [0x1914F6E20]
OvertimeLog                   [0x1914F6E21]
ResetTask                     [0x1914F6E22]
OnEnd                         [0x1914F6E23]
```

这是"这 9 个指针确实是同一个类的 9 个方法、且顺序正确"的**强证据**。
以后再遇到同类问题，这个校验手段比"看起来像"可靠得多。

### 7.4 最终地址与反汇编结论

| 方法 | VA | 反汇编结论 |
|---|---|---|
| `OnStart` | `0x184CE03D0` | — |
| `LoadScene` | `0x184CDF6B0` | 360 条指令，读 `[this+0x28]`，内部大量回调比较；**不写** `+0x30` |
| `GetChangeSceneTransitionType` | `0x184CDF3E0` | — |
| **`OnUpdate`** | `0x184CE0510` | **空函数**（只有类初始化模板 + `ret`） |
| **`GetTaskProgress`** | `0x184CDF450` | `movss xmm0,[rcx+0x30] / ret` → **直接返回 `this+0x30` 的 float** |
| **`IsTaskComplete`** | `0x184CDF650` | `movss xmm0,[rcx+0x30]; comiss xmm0,[0x18D4EBB08]; setae al` → **`progress >= 1.0f`** |
| `OvertimeLog` | `0x184CE06B0` | 读 `this+0x30`，再读单例 `[0x1910B13D8]→+0xB8` 的 `int@+0x3C` 与 `float@+0x40`，调 `0x1879453B0` 格式化 |
| `ResetTask` / `OnEnd` | `0x184CE07E0` / `0x184CDFF30` | — |

常量 `0x18D4EBB08 = 1.0f`，紧邻的 `0x18D4EBB0C = 100.0f`。

## 8. 这三个结论改变了我们对卡点的判断

1. **完成条件就是 `progress >= 1.0f`** —— 不是"等某条服务器消息"，也不是某个布尔标志。
   客户端在这一步等的**只是一个进度数字**。

2. **`OnUpdate` 是空的** —— `LoadSceneTask` 自己**不计算**进度，也不推进它。
   说明 `this+0x30` 是由**外部**写的。

3. **`LoadScene` 与 `OnStart` 都不写 `+0x30`** —— 进度由别处的"加载聚合器"喂进来。

而 `OvertimeLog` 读的那个 `int@+0x3C` / `float@+0x40`，
和客户端日志里打出的这一对完全对应：

```
[UpdateSource.UpdateCount]:16,  [UpdateSource.updatePercent]:1
   ^^ int@+0x3C = 16            ^^ float@+0x40 = 1
```

**所以真正的卡点是：客户端注册了 16 个 update source，完成 1 个，聚合进度停在 0.1106936，
永远到不了 1.0。** 这不是 `LoadSceneTask` 的问题，是它上游那个聚合器的问题。

### 下一步该往哪查

去反汇编 `Lens.Framework.UpdateSource` / 那个 `+0xB8` 单例，
找出 16 个 source 是怎么注册、谁负责把 `updatePercent` 推向 1。
本文档给出的方法（`CodeGenModule` 定位 + 连续 GUARD 校验）可以直接复用。

---

## 9. 附：`UpdateSource` 的尝试与一个失败的方法论

目标是列出 `Lens.Framework.UpdateSource` 里那 16 个"更新源"分别是什么。

### 9.1 达到的进度

```
类型: Lens.Framework.UpdateSource   type#47003
所属 image: #38 AzurFramework.dll   typeStart=46921 typeCount=146
methodStart = 396165   method_count = 16
Il2CppCodeGenModule: file off 0xDACABE0  count=1396  methodPointers=0x190BF3EB0
```

16 个方法名（metadata 里顺序正确）：

```
get_mono  get_TotalUpdateCount  get_updatePercent  set_updatePercent
add/remove_m_lateFixedUpdateEventHandler
add/remove_lateFixedUpdateEventHandler
RegisterManualUpdateBridge  Initialize  OnDestroy
ForEachIndependentPreUpdateDelegate  ForEachIndependentUpdateDelegate
ForEachUpdateDelegate  ForEachAfterLastUpdateDelegate  AddIndependentPreUpdate
```

### 9.2 失败点：下标换算

`LoadSceneTask` 那次能算出正确下标，是因为它属于 `Assembly-CSharp.dll`（image#0，
`typeStart=0`），全局方法下标恰好就是模块内下标。

`AzurFramework.dll` 是 image#38，必须减去该 image 的方法起点。而
`typeDefs[typeStart].methodStart` 解出来是 **-1**（该字段在 v31 里的偏移与文档不一致），
导致只能在一个区间里穷举。

### 9.3 试过但没有用的判据

| 判据 | 结果 |
|---|---|
| 16 个指针都在 `.text` 且互不重复 | **不具区分度**，几百个偏移都满足 |
| 16 个方法的类初始化 GUARD 字节连续 | **不具区分度**，392 个偏移满足 |
| GUARD 连续 **且** 左右两侧属于别的类 | **0 个满足** —— 判据本身是错的 |
| 语义匹配（get/set 读写同一字段） | 466 个候选，仍然不收敛 |

**为什么"左右两侧属于别的类"是错的**：IL2CPP 的类初始化标志字节是
**按类型顺序全局连续分配**的，所以"本类第一个方法的 GUARD - 1"必然是
"上一个类型最后一个方法的 GUARD"，两边天然连续。这个判据永远不成立。

> 教训：GUARD 连续只能证明"这是一段连续的方法"，**不能**证明"这是某个类的全部方法"。
> 定位类边界需要别的锚点（`typeInfoPointers`、`Il2CppMetadataRegistration`，
> 或者从调用方反查）。

### 9.4 一个更根本的怀疑

`get_TotalUpdateCount` 读的是 `this+0xB0` 一个计数字段；`updatePercent` 也是同类属性。
而 `AddIndependentPreUpdate` / `RegisterManualUpdateBridge` 接收的是**委托**。

也就是说，这 16 个"更新源"很可能是**匿名委托的注册**，
**没有名字可列**——即使把 `Initialize` 读穿，拿到的也只是一串委托对象，
无法直接回答"缺的是哪一个"。

### 9.5 因此建议换个问法

不要去问"16 个源分别是什么"，而是问：

> **谁在写 `updatePercent`？**（谁把已完成数 / 总数算出来并 set 进去）

找到那个 setter 的**调用方**，才知道是哪个子系统没有把"完成"报上来。
这比继续在 `UpdateSource` 里拆委托有希望。

而在那之前，更划算的是把问题**发出去**——现在的问法已经足够精确：
客户端 `UpdateSource` 注册 16 个源、只完成 1 个、
`LoadSceneTask` 的完成条件是 `progress >= 1.0`，进度恒定 0.1106936。
