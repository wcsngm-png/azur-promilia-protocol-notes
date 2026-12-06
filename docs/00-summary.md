# 00 · 项目总览与进度汇总

> 这是唯一一份"读到就能接手"的文档。其它文档是分主题细节，本文是全景 + 状态 + 踩过的坑。
> 最后更新：2026-12-05 夜（玩家实体创建突破的一轮）。

---

## 1. 一句话现状

**协议层、登录、场景加载、玩家实体创建——全部打通。角色已经能站在场景里：**
**模型、UI、血条、小地图、编队全部正常显示。**

现在的唯一卡点是「脚下没有地形」：`SafePosition:Birth` 向下探测不到地面，
角色掉虚空 → 场景反复重载 → 最终连接失效。

根因方向：`9105 WorldMapPointSync` 下发的出生点列表不对（现在只发 `[100]`，而进的是地图 102，
正确应是 `10201/10203/...`），客户端的 `SafePosition:Birth` 因此找不到合法落地点。
另外还缺 `CSProtoTaskSync` / `CampaignInfoSync` / `TrialDatas` / `PlayableSync` 等消息族。
详见 `docs/12-world-entry-guid-rootcause.md` 第 6 节。

### 2026-12-05 的决定性发现：hero guid 被写死成 1000

对比官方成功进世界的 `Player.log` 与我们的日志，发现官方有而我们没有的调用：

```
官方: LoadFormation -> CreateFormationEntity -> CreateAvatarHero -> OnHeroEntityCreated
      -> CheckFormationReady -> SetMainControl      OK

我们: LoadFormation -> CheckFormationReady -> SetMainControl   (中间没有创建)
```

根因：`playerpack.py` 的 `HERO_SHAPE` 默认 `legacy`，把 guid 写死成 `GUID_BASE = 1000`。
真实公式是 `guid = (1<<56) | (conf_id<<32) | account_id`，差 14 个数量级。
客户端拿 1000 查不到英雄模型，就不建实体，整条链断掉。



**协议层全部打通；把新号放进序章场景 102 之后，客户端成功完成了场景加载
（SceneReady / DuringTransition / CutWorld 全部出现）。
现在卡在下一个层次：主控英雄实体没有生成（CreateMyPlayer=0），
调用栈已定位到 `FormationComponent:SetMainControl → ESetMainControl 事件 handler 内部抛错`。
五次尝试的对照见 docs/11 第 10 节。**

### 突破前后的对照

| | 进 100（主城大世界） | 进 102（序章） |
|---|---|---|
| SceneReady | 0 | **1** |
| DuringTransition | 0 | **6** |
| 加载进度 0.1106936 | 每次都有 | **消失** |
| LoadSceneTask 超时 | 有 | **无** |
| 其它错误 | 一堆 | 只剩 2 类 |

**根因：`game` 表里 `INIT_SWITCHSCENE_ID = 102`、`OPEN_PRELUDE_TASK = 1`，
新号本该进序章，我们却一直强行塞进主城大世界 100。** 客户端一边按序章状态走、
一边收到主城数据，冲突后既不报错也不推进——正好是"零错误、进度不动"的形状。

在此之前的所有报文调整（`cmd`、`area_id`、`objs`、`9132`、`11055`、进场批次条数）
**全都是对的，只是在一张不该进的地图上试**。

## 2. 目标与客户端

| 项 | 值 |
|---|---|
| 客户端 | P3_CN_OB1.0-Client-PC-Release_51.139 |
| 引擎 | Unity 2022.3.62f3 + IL2CPP |
| ZoneId | 22 |
| 传输 | **KCP over UDP 2001** |
| metadata | v31，54,806,748 字节，sanity 0xFAB11BAF |
| GameAssembly.dll | 307,507,816 字节，ImageBase 0x180000000 |

## 3. 链路全景

| 环节 | 状态 |
|---|---|
| UDP 2001 + KCP | 通 |
| 25 字节帧头 / 弱混淆 / Gate GCM | 通 |
| X25519 + HKDF 握手 | 通 |
| 1001 / 5014 / 5011 / 5015 / 5001 | 通 |
| 进场批次（19 条，顺序对齐官服） | 通 |
| **场景加载** | **通（须进 102）** |
| 主控英雄实体 | **未生成** |
| 编队 / 战斗 | 未验证 |

## 4. 关键结论：新号必须进序章

```
world_city[100]  type=1   playModule=MainCity   artScene(推断) unity_forestfield_art
world_city[102]  type=11  playModule=Interim    artScene=unity_dragonbornruin_art
world_borthpos[10201] mainPoint=1 lockPoint=0  579.367|105.389|244.555|0|27798.28|0
world_area 里 102 对应 area_id = 102000
scene_mode: world_city[102].type=11 -> sceneTypeId=11 -> mode=29（单人）
```

环境变量已支持覆盖：`AZUR_MAP_ID` / `AZUR_POINT_ID`（默认 100 / 10045）。

## 5. 官服参照基线（2026-12-04 一局真实对局）

### 5.1 场景切换的固定签名

一局里 8 次场景切换（home ×3 / forestfield ×3 / charluluvillage ×2），
**每一次都是同样的 58 行、同样的事件序列**：

```
[SceneVisibility] ArtRequest    visible=True
[SceneVisibility] ArtApply      scene=X  target=True current=False
[SceneVisibility] BRGRequest    scene=X  target=True previous=False
[SceneVisibility] BRGApply      scene=X  visible=True
   ... UI 关闭若干 ...
[GameFlowTask]   [frame]切换场景流程开始 | 当前是否为加载最大值:True
[Collider]       场景：X 加载Prefab碰撞：True
   ... 58 行 ...
[SceneVisibility] BRGReInit     scene=X
[SceneVisibility] SceneReady    scene=X
```

**注意 `BRGRequest` 这一步**——它是 apply 之前的"请求"阶段。
我们私服进 100 时只出现过 `BRGApply` + `BRGReInit`，没有 `BRGRequest`，
说明客户端认为"场景已经就位"，压根没走完整的切换流程。这是 100 卡住的直接症状。

### 5.2 官服的错误基线

一局 14 分钟、8 次场景切换，官服日志里只有 **4 条**不同错误，全是表现层：

```
×2  [家园]-[家园种植掉落] 掉落预制缺少 DropItem 组件
×1  [配置]-GetLangStr::vStr.value is null
×1  [None]-在图集 PageSoulEssence 中找不到 Sprite
×1  [None]-[RestoreClipBindings] Clip未找到: timeline_*
```

**没有任何协议/结构类错误。** 所以之前我们私服里那堆 NRE / 配置缺失，
全都不是"正常现象"，逐个清掉是对的。

### 5.3 已知的客户端自身崩溃

相机/拍照模式会切到 `unity_greenscreen_art`（绿幕影棚），**场景加载完之后
客户端在 `unityplayer` 里崩掉**（官服上复现，与私服无关）。
抓包/测试时不要碰相机模式，会白白中断会话。

## 6. 现在卡在哪

进 102 成功后剩下两类错误：

```
[Error]-[消息模块]-[EventAdapter] 逻辑运行失败, ESetMainControl事件触发导致错误.
[Error]-[None]-Player data is null uuid:1000
```

`1000` 就是 `playerpack.main_guid(pid)` 生成的英雄 guid。
客户端想把 `5001` 里的主控英雄设为主控，但**在场景里找不到这个 uuid 的实体数据**，
所以 `CreateMyPlayer` 一直是 0（`LoadFormation` 已经在跑，27 次）。

下一步方向：

1. 查 `attr_infos` 里有没有 `guid=1000` 的条目（`playerpack` 可能只发了基础属性）；
2. 查官服 `5001` 里"单位初始化"是怎么走的（`PlayerUnitSOP` / 单位创建通知）。

## 7. 抓包：pktmon 这条路走不通，已改中继

### 7.1 两次失败

| 版本 | 参数 | 结果 |
|---|---|---|
| v1 | `--comp nics` + `-p 2001 -p 443` | 2391 包，**游戏流量 0** |
| v2 | 不限组件 + `-t udp` | 339 包，**游戏流量 0** |

v2 那次是一局真实的 14 分钟官服对局（8 次 SceneReady 成功），
pktmon 抓到的全是 DNS / SSDP / 8080，**一个 KCP 段都没有**。
推测与这台机器上的 Hyper-V / WSL 虚拟网卡路由有关，不再尝试第三次。

### 7.2 新方案：自己当链路

```
客户端 → MITM(443) 改写 patch addr/port → 我们的 UDP 中继 → 真实官服
                                          ↑ 在这里落盘，丢包率恒为 0
```

两个零件已完成：

* `tools/udp_relay.py`：无损 UDP 中继，**自己写 pcapng**（合成 Ethernet/IPv4/UDP 头），
  产物能被 `kcp_analyze.mjs` 直接分析（已用一个 50 包的合成文件验证过）；
* `tools/mitm/proxy2.py`：改写 patch 响应的同时，把**官服真实 addr/port**
  落到 `configs/official_target.json`，中继用 `--target auto` 直接读。

剩下接线：让 MITM 把 addr/port 改写成中继地址，然后三步启动。

### 7.3 另一个副产品：不用人复述操作

`tools/correlate.py` 把 `Player.log` 和 `timeline.csv` 对齐成一条时间线，
用两个锚点线性插值：`C2S 5001` ↔ `Start EnterGame ServerOpen`、
`C2S 9100` ↔ `SceneService:EnterSceneInternal`。
这样"玩家做了什么"和"网络发了什么"是同一张表，抓一次会话就能离线复盘。

> 坑：两个锚点行都以 `Azur.` / `Lens.` 开头，而工具默认跳过堆栈行，
> 所以锚点必须在**原始日志**里找，不能拿过滤后的行去定锚。

## 8. 本轮修掉的问题（完整列表）

| 编号 | 现象 | 根因 | 修法 |
|---|---|---|---|
| FIX-19 | 登录早期崩溃 | 编造数据发 6102/6517/红点 | 先全关 |
| FIX-20/21 | worldMapData 刷屏 | `objs` 用假 id | 真表 `worldmap_100` |
| FIX-22 | 区域查不到配置 | `area_id` 填了不存在的 1 | 反推 → 100004 |
| FIX-23/26 | 进场批次不全 | 只发 3 条 vs 官服 19 条 | 补全 |
| FIX-24 | 客户端发 9132 | 我方把点列表塞进 9105 | 去掉 9105 |
| FIX-27 | 相机加载中跳变 | 进场坐标与传送坐标不一致 | 统一取表 |
| FIX-28 | 多段包被丢弃 | `continue` 写在 if 外 | 解析成功则继续 |
| FIX-29 | 9103 少一条全尺寸 | 官服是 642/643/61 三条 | 发 256+49+19 |
| FIX-30 | sceneMode 不存在 id=0 | `11055` 发空帧 | 从表推 → mode=29/1 |
| FIX-31 | ACE 桥接 NRE | 发空的 10901 | 不发 |
| FIX-33 | PetInfoHandler NRE | `pet_infos` 字段缺失 | 发 `{"pet_infos":{}}` |
| FIX-34 | Lua pairs(nil) | `10009` 空帧 | 不发 |
| **FIX-35** | **加载卡在 11.06936%** | **新号被塞进主城 100** | **改走序章 102** |

### 一条反复出现的规律

**"空 payload" 和 "字段为空" 在 protobuf 里完全不同。** 字段缺失 → 反序列化成 null
→ 客户端解引用就 NRE / Lua 报错，而这些异常发生在 `ReceiveNetMsg` 的队列处理里，
**会打断同批后续消息**。造不出来的消息宁可整条不发，也不要发空帧。

## 9. 反汇编方法论（可复用）

1. **metadata 结构体大小要实测**：本构建 `Il2CppTypeDefinition=88`（非 92）、
   `Il2CppMethodDefinition=36`（非 32）。判据是段大小能否整除 + 第一个类型必须是 `<Module>`。
2. **方法指针**：找 `"<Assembly>.dll"` 字符串 → 找指向它的唯一指针 → 那是
   `Il2CppCodeGenModule.moduleName`，`+8` 数量、`+16` 数组。
3. **下标**：数组下标要减去该 image 的方法起点；减错会整体错位一格，
   症状是"名字和反汇编语义对不上"（getter 变成 bool）。
4. **最硬的校验**：类初始化标志 `cmp byte ptr [GUARD],0`，同一类的方法 GUARD
   地址应当是**连续字节**。
5. **GUARD 连续只证明"这是一段连续方法"，不能证明"这是某个类的全部方法"**——
   因为标志字节是按类型顺序全局连续分配的，类边界得靠别的锚点。

已读出的结论：`LoadSceneTask.GetTaskProgress` 返回 `this+0x30`；
`IsTaskComplete` = `progress >= 1.0f`；`OnUpdate` 是空函数；
`LoadScene` 不写 `+0x30`——进度由外部聚合器喂。

## 10. 仓库地图

    docs/00-summary.md                  本文
    docs/01-wire-format.md              帧格式
    docs/02-handshake.md                X25519 + HKDF
    docs/03-login-sequence.md           登录与进场序列（官服实测）
    docs/04-capture-methodology.md      抓包方法论 + pktmon 调优 + 日志对齐
    docs/05-dead-ends.md                走过的死路
    docs/06-open-questions.md           求助用的精确问题
    docs/07-message-ids.md              消息 id 速查（105 条）
    docs/08-key-messages.md             关键消息字段布局
    docs/09-repro-setup.md              怎么让客户端连上本地服务端
    docs/10-client-flow-methods.md      IL2CPP metadata 解析 + 反汇编实录
    data/seq-*.json                     官服实测序列（机器可读）
    tools/                              kcp_analyze / log_digest / res_manifest
                                        correlate / udp_relay

## 11. 下一步（按优先级）

1. **让主控英雄实体生成**（当前唯一阻塞点）：补齐 `attr_infos` 或单位初始化；
2. **接好中继抓包**：拿到一局完整官服流量，验证 102→家园→100 的切换消息；
3. 用官服流量反推"序章结束后如何进 100"，再回头修 100 的加载；
4. 编队 / 战斗（`LoadFormation` 已在跑，尚未验证实体）。

## 12. 没做成的事（诚实记录）

* 100 大世界仍然进不去（但已知原因是"不该在新号阶段进"，不再是谜）；
* 进场批次里 `10800` / `9198` / `9205` / `9948` 仍是空帧；
* `6102` / `6517` 只发了新号最小内容（官服 313 / 610 字节）；
* `UpdateSource` 那 16 个源的地址映射没定下来（四种判据全部失效，见 docs/10 §9）；
* pktmon 抓包两次失败，中继方案尚未接线完毕。

---

## 13. 2026-12-06 补记：从「进得去」到「能操作」

这一轮把四个老大难逐个打穿，细节见 `docs/15-1206-progress.md`，通用结论见 `docs/14-protocol-pitfalls.md`。

**修好的**

```
加载条 0%      : UDP 包解析没校验 KCP 段 cmd，垃圾段把接收水位顶飞
加载卡住/重试   : 一条 9103 塞 372 个物体（8602B），超出客户端单帧上限；改成每帧 28 个
输入被锁        : 帧头 seq 字段从来没写过（永远 0），客户端按 (msgId, seqNo) 匹配的回调全不闭环
血条上限 0      : attr_val 是 sint64（ZigZag）+ MAXHP 是特殊属性（客户端 ÷10000）
跳过引导点不动   : PlayerData.basic_info.skip_guide = 0
任务栏占位文案   : 9853 TaskSync 从来没发过
```

**当前状态**

```
能走动 / 跳跃 / 有真实任务栏 / 血条正确
不能：序章教学怪（空气墙不开、CG 不播）、普攻与格挡、10705 世界模拟
```

**新增的两条方法论**

1. 用「官方逐帧时间线（id / 长度 / 时间 / 方向）」做对照，比读反汇编快一个数量级：
   先看官方在某条消息之后 10 秒内发了什么、多长，再决定补什么、发多大。
2. 每条修复先在日志里写「本轮本应出现的那一行」，看不到就是没生效。
