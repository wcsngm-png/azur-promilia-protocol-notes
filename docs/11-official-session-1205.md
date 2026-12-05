# 11 · 真实会话结构（2026-12-05 官服一轮，relay 无损抓取）

> 来源：本机 relay 中继抓的一局官服真实对局，`conv=792402478`，对端为官服 gate（`<GATE_IP>:2001`）。
> 5,874 个 UDP 包 / 3,427 帧（C2S 2,101 / S2C 1,326），约 10 分钟。
> **注意**：这一轮 pcapng 的时间戳字段写错了（EPB 布局 bug，已修），
> 所以下面的时间信息只能用**帧序**表达，不能给毫秒。

---

## 1. 一句话结论

**官方在客户端宣布 `MapLoadFinish` 之前，会先推 `HomeSync + PetInfoSync + 4~5 条 SkillChgNtf`。**
我们私服把 `10800 SkillChgNtf` 发成空帧、`6102/6517` 只发一次，
**客户端等的就是这个推送序列**。

---

## 2. 进入场景的完整时序（最重要的一张图）

以第一次进图为例（按帧序）：

```
row 106~126   S2C 批量推送（在 C2S 9100 **之前**）：
                10009 ×N   ObjBattleInfoSync
                10800 ×N   SkillChgNtf
                9400       PlayableSync
                5008       SyncPlayerData
                10808      WorldHatredSync
                9103 ×2    全尺寸 WorldMapNotify
                9198        DynamicObjRefreshNtf
                10718       WorldAllEventInfo
                9103       小帧（cmd=19）
                11055      SceneModeChange
                9142        ServerDamageModeSync
                9205 ×2    PausableClockSync
                9100 (S2C) EnterWorldMap
                9948 / 11064 / 10901

row 127       C2S 9100   EnterWorldMap        ← 客户端确认进入

row 128~204   客户端上行：503 心跳 / 10900 AceData / 10705 / 11100 /
              18030 / 18032（这两个量很大）/ 5900 / 9953 ...

row 204       S2C 10800 ×4 (879/408/427/366) ← ★ 关键
row 205       C2S 9151   MapLoadFinish       ← 客户端宣布加载完成
```

**注意批推在 `C2S 9100` 之前。** 官方是"服务端先把地图状态推下去，客户端再确认进入"，
而不是"客户端请求、服务端才应答"。我们私服的做法正好相反。

---

## 3. `MapLoadFinish` 的前置条件（两次都一模一样）

三次 `C2S 9151` 出现在 row 205 / 1451 / 2330。其中两次的紧邻上文：

```
S2C 6102   HomeSync
S2C 6517   PetInfoSync
S2C 503    心跳应答
S2C 10800  ×4 ~ ×5   (366 ~ 816 字节)
S2C 504 / S2C 11074
C2S 18048 / C2S 503
>> C2S 9151  MapLoadFinish
```

**两次都是这个形状。** 这不是巧合。

### 对我们私服意味着什么

| 我们的做法 | 官方的做法 | 后果 |
|---|---|---|
| `10800` 发**空帧** | 4~5 条 366~816 字节 | 客户端拿不到技能变更，不宣布加载完成 |
| `6102`/`6517` 只发**一次** | 每约 2 秒推一次 | 状态同步断流 |
| 批推在 `C2S 9100` **之后** | 批推在它**之前** | 客户端"没收到地图就先被要求进图" |

---

## 4. 稳态流量（玩的时候服务端一直在推什么）

整局 S2C 频率 Top：

```
6102  HomeSync            287 次   约每 2 秒一次
6517  PetInfoSync         275 次   约每 2 秒一次
503   心跳应答            113 次
504                       102 次
6551  PetEatingFinishNotify 60 次
10009 ObjBattleInfoSync    53 次
11074                     52 次
10800 SkillChgNtf          29 次
5008  SyncPlayerData       25 次
10006                     24 次
11065                     20 次
9103  WorldMapNotify       19 次  ← 进图批推 3 条 + 后续 16 条
```

**`6102` / `6517` 是周期性推送，不是一次性同步。** 这条以前完全没意识到。

`9103` 的 19 次分布：

```
row 111,112,115    ← 进图批推（739/740/61 字节）
row 1354,1492,1680,1698,1729,1760,1810,1841,1862,1929,1944,2055,2183,2234,2252,2255
                   ← 游玩期间的增量世界地图同步
```

---

## 5. 客户端上行都在发什么

整局 C2S 频率 Top：

```
503   心跳                 565
504   回收                 476
10705                      381   ← 体量最大的一类，单条最大 1110 字节
11073                      197
11100                       76
11102                       76
10900 AceData               66
11108 / 11110               38 / 37
9193                        30
10786                       29
9133  世界物体交互          16   ← 玩家实际点击/采集
18032 / 18030                9 / 5
9151  MapLoadFinish           3
9100  EnterWorldMap           2
```

**`9133` 出现 16 次**——说明这一局玩家真的在世界里交互了（采集/开箱/对话）。
这些是"玩法层"的请求，比加载流程更靠后，之前完全没接触过。

---

## 6. `C2S 9100` 的长度是可变的

```
第一次：len=70   (载荷 21 字节)
第二次：len=56   (载荷 7 字节)
```

载荷是 GCM 加密的，被动抓包解不开（ECDH 需要一端私钥）。
但**长度不同**说明客户端确实会带内容——很可能是目标 `map_id` / `point_id`。
我们私服一直假设"客户端发的全是 0，由服务端决定地图"，这条假设需要重新验证。

---

## 7. 这一轮抓包本身的缺陷（已修）

* pcapng 的 EPB 块字段写错：把微秒写进了 `caplen`，导致**时间戳全部为 0**、
  抓到的负载长度也不对。已修正为 `interface_id / ts_high / ts_low / caplen / origlen`，
  时间戳用 64 位微秒计数。**这一轮数据的内容完整、时序不可用**；
* 中继首版每包 flush，突发时丢包 51%（S2C 缺 1392/2717）。已改成 4MB 接收缓冲 +
  每 8 包 flush + 空闲 flush + 收尾 close 时 flush。

---

## 8. 下一步（按优先级）

1. **改私服进场顺序**：批推移到 `C2S 9100` 之前；
2. **`10800` 不再发空帧**：至少发 4 条、带 `guid` 与 `skill_info`（可先用主控英雄 guid + 空列表？
   注意空列表在 Lua 里是 nil，得带至少一条真实条目）；
3. **`6102` / `6517` 改成周期推送**（约 2 秒一次），而不是进场一次性；
4. 重新抓一轮（时间戳已修），验证 `9100` 载荷长度差异对应哪个地图；
5. 分析 `10705` / `11073` / `11100` / `11102` 这几类高频上行，它们占客户端流量的绝大部分。

---

## 9. 高频消息的真实身份（补）

把 Top 那些 id 逐个查了 schema，这一局实际发生了不少事：

| id | 名称 | 次数 | 说明 |
|---|---|---|---|
| `10705` | `BattleInfoReduce` | 381 | **战斗状态压缩同步**，单条最大 1110 字节 |
| `11073` | `StateUpdate` | 197 | 客户端上行状态更新（移动/动作） |
| `11100` | `SkillStart` | 76 | 技能起手 |
| `11102` | `SkillStop` | 76 | 技能结束 |
| `11108` | `CreateBullet` | 38 | 发射子弹 |
| `11110` | `BulletActionChange` | 37 | 子弹行为变化 |
| `9133` | `WorldObjInteract` | 16 | 世界物体交互（采集/开箱） |
| `9193` | `WorldEcologyReset` | 30 | 生态重置 |
| `11234` | `TryCreateWorldObj` | — | 世界物体创建 |
| `11237` | `TryDeleteWorldObj` | — | 世界物体删除 |
| `9136` | `WorldObjEnemyInfo` | — | 世界物体敌人信息 |
| `18030` | `PlayerMallGetDiamondGoodsList` | 9 | **打开了商城**（钻石页） |
| `18032` | `PlayerMallGetPayGoodsList` | 9 | 商城付费页 |
| `6551` | `PetEatingFinishNotify` | 60 | 宠物进食完成（S2C） |
| `11065` | `BatchObjDisappearNtf` | 20 | 批量物体消失（S2C） |

也就是说这一局覆盖了：**进场景 ×2、战斗、技能、子弹、采集交互、商城浏览**。
覆盖面比预期好得多。

### 9.1 一个重要更正：`MultiCampaignPlayerLoaded` 是 **9596**，不是 9601

```
9596  CSProtoMultiCampaignPlayerLoaded   req=-   rsp=-
```

它在 row 1423 出现，紧跟着就是 `C2S 9151 MapLoadFinish`（row 1451）。

这印证了社区实现里的注释「`MultiCampaignPlayerLoaded` 结束场景转场、置 `client_loaded=true`」——
**但我们的构建里它是 9596**。之前有分析把这个语义对应到 `9601`，
而本构建的 `9601` 是 `CSProtoRedPointSet`（红点），完全无关。

**结论：`9151` 宣布"场景呈现完成"，`9596` 宣布"多人大厅玩家加载完成"，两者是两个不同阶段。**

---

## 10. 主控实体生成这一段：五次尝试的对照（2026-12-05 下午）

场景加载通了之后，卡点前移到 `LoadPlayerTask`：客户端**不生成主控英雄实体**，
`CreateMyPlayer` 恒为 0。下面是五次尝试的完整对照，按发现顺序。

### 10.1 客户端调用栈（读日志得到的确切链路）

```
LoadPlayerTask:OnStart()
 → PlayerUnitAdapter:ResumePlayerUnit()
 → SwitchToFormationMainControl()
 → PlayerManager:TriggerEvent(OnLoadFormation)
 → FormationComponent:LoadFormation() → CheckFormationReady() → SetMainControl()
 → MyPlayerData:set_mainControlEntityId(Int32)
 → ◆ OnMainControlSet fired            ← 事件确实触发了
 → [Error] EPlayerEvent.ESetMainControl ← handler 内部抛错
```

**关键：`OnMainControlSet` 已经 fired，说明编队/主控切换流程走通了，
只是 handler 在最后一步拿不到实体。**

### 10.2 五次尝试

| 编号 | 改动 | 结果 |
|---|---|---|
| FIX-38 | `10006` 改发**单条** `SCHeroAttrInfoSync`（guid=1000, conf=199001）。 原来 `hero_attr_sync()` 一次造 18 个英雄、conf_id 取表前 18 行，与 `5001` 下发的英雄对不上 | `Player data is null` 从 2 变 0（**有效**） |
| FIX-39 | `11064` 带上 `SCObjAppear.player`（`MapViewOtherPlayerInfo`：player_id / player_info / hero / hero_attr） | 同上；`ESetMainControl` 仍失败，多一句良性的 `is self, not other player` |
| FIX-40 | 恢复 `10009 ObjBattleInfoSync`，带 `uuid=1000, hp=10000` 一条真实条目（FIX-34 曾因空帧触发 Lua `pairs(nil)` 整条删掉） | 无效 |
| FIX-41 | `is_client_create=True`、去掉 `player` | **反而更差**：客户端报 `服务器发送的SCObjAppear数据有误，player为null` |
| FIX-42 | 回退到 FIX-39 形状（`is_client_create=False` + 完整 `player`） | 与 FIX-39 等价；`Player data is null` 在**同一份代码**下一轮 0、一轮 2 → **时序相关** |

### 10.3 得到的确定结论

1. **`SCObjAppear.player` 是必须的。** 缺了它客户端明确报 `player为null`；
   带上之后那句 `is self, not other player` 只是 `MultiTeam` 模块说"我方玩家不走别人的同步路径"，
   **不影响主流程**；
2. **`10006` 必须是单条、guid/conf 与 `5001` 对齐**，否则客户端按 uuid 查不到；
3. `CreateMyPlayer` 始终为 0，说明**还缺一条能触发"创建本地玩家实体"的消息**，
   而它不在上述任何一条里。

### 10.4 试过但失败的确定性路线（留给后来者）

想顺着日志字面量反查代码，走到第三步卡住：

```
1. 在 metadata 字面量池里找到 "Player data is null"      ✓ 池偏移 920228
2. 反查 stringLiteral 表 -> literal index 27620          ✓（长度 28，实际是带变量的格式串）
3. .text 里搜引用它的指令（mov ecx, 27620）              ✗ 命中 0
4. .text 里搜该 4 字节立即数本身                          ✗ 命中 0
```

**说明这版 IL2CPP 不是用"立即数传字面量索引"**，而是走 `Il2CppMetadataUsage` 表间接引用。
要走通得再拆一层用法表（`GetStringLiteralFromIndex` 的调用点），不是短时间能完成的。

### 10.5 还没试的方向（估计是盲猜）

* `agent_type` 的正确取值（`Azur.Gameplay.World.Service.AgentType` 是静态类，成员值是整数常量，
  没在字符串表里出现，猜不到）；
* `11234 TryCreateWorldObj`（官服在 9151 之后推 217 字节）；
* `10705 BattleInfoReduce`（官服整局 381 次，最大 1110 字节，是战斗状态压缩同步）。

### 10.6 建议的下一条路

**先打通 `Il2CppMetadataUsage`，再反汇编 `MyPlayerData` 的查找方法**，
看它到底按什么 key 查哪个容器。`MyPlayerData` 在 `Assembly-CSharp`（image#0），
下标免换算，比上次拆 `LoadSceneTask` 更容易。

方法论见 `docs/10-client-flow-methods.md`。

---

## 11. 第二轮真实会话（2026-12-05 12:02–12:20，17.6 分钟）

> `conv=2581816698`，14,584 个 UDP 包，9,077 帧（C2S 6,384 / S2C 2,693）。
> **这一轮时间戳是可用的**（EPB 已修），所以下面能给出真实秒数。

### 11.1 会话概况

```
时长 1057 秒
S2C 2,693 帧 / 550,991 B      GCM 序号 0..7122，缺 4,431（62%）
C2S 6,384 帧 / 1,312,924 B    GCM 序号 0..6859，缺 477（7%）
```

下行仍然丢得多（中继的 pump 线程压力大），但 **2,693 帧带时间戳**已经比上一轮
（1,326 帧、无时间戳）强得多。

### 11.2 更正上一轮的两个结论

#### ① 进场批次在 `C2S 9100` **之后**，不是之前

上一轮因为时间戳全为 0，只能按行序判断，得出了"批推在前、客户端确认在后"的错误结论。
这一轮的真实时序：

```
-28 ms   C2S 9100  EnterWorldMap (70 B)
-10 ms   S2C 批量：10800×5 / 10009×4 / 9400 / 5008(403) / 10808 /
                  9103(810) / 9198 / 10718 / 9103(61) / 11055 / 9142 / 9205×2
   +0 ms   S2C 9948(51)
   +0 ms   S2C 11064(49)      ← **空的**
  +21 ms   S2C 10901(132)
```

**批次是 `9100` 的应答，和我们的实现一致。** 之前那条"要提前推"的结论作废。

#### ② `9596 → 9151` 才是稳定配对，不是 6102/6517/10800

上一轮我从两次样本里得出"`6102+6517+10800×4` 之后客户端才发 9151"。
这一轮有 **6 次** `9151`，对照如下：

| `C2S 9596` | `C2S 9151` | 间隔 | 9151 前 2 秒内的 S2C |
|---|---|---|---|
| 7.7 s | 10.4 s | 2.7 s | 18032×7 / 18030×3 / 6102×2 / 6517×2 / 6073 / 18042 / 18046 / 18045 |
| 70.1 s | 71.1 s | 1.0 s | 9953×1 |
| 128.6 s | 129.3 s | 0.7 s | 9953 / 9204 / 18048 |
| 164.8 s | 166.1 s | 1.3 s | 9953×1 |
| 253.0 s | 254.5 s | 1.5 s | （空） |
| 733.4 s | 735.2 s | 1.8 s | 503×1 |

**`9596 MultiCampaignPlayerLoaded` 之后 0.7~2.7 秒必然出现 `9151`，6/6 全中。**
而 `6102/6517/10800` 只出现在第一次（那就是普通的周期性同步，恰好撞上）。

> 教训：**两次样本不足以归纳因果**。上一轮那个"前置条件"是过拟合。

### 11.3 `9151` 会触发 6 次，但 `9100` 只有 2 次

```
C2S 9100 ×2    @ 0.9s, 247.1s
C2S 9596 ×6    @ 7.7, 70.1, 128.6, 164.8, 253.0, 733.4
C2S 9151 ×6    @ 10.4, 71.1, 129.3, 166.1, 254.5, 735.2
```

说明 `9596`/`9151` 是**每次场景切换都会发**，包括不进 `EnterWorldMap` 的那些
（进副本、回大厅之类）。`9100` 只在"进一张新的世界地图"时发。

### 11.4 进场批次里几条关键消息的**真实尺寸**

| mid | 官服 | 我们（当前） | 备注 |
|---|---|---|---|
| `10800 SkillChgNtf` | **×5**，366 / 816 / 427 / 879 / 408 B | ×4，36 / 5 / 5 / 5 B | 我们带 1 条技能 CD，官服带很多 |
| `10009 ObjBattleInfoSync` | **×4**，各 68 B | ×1，61 B | 我们只带 1 个 uuid |
| `9103 WorldMapNotify` | 810 B + 61 B | 399 + 398 + 121 | 官服这条更大（世界物体更多） |
| `5008 SyncPlayerData` | 403 B | 458 B | 接近 |
| `11064 BatchObjAppear` | **49 B（空）** | 213 B（带 player） | **官服进场时是空的** |

最后一条值得注意：**官服进场时 `11064` 是空帧**，非空的那些（`S2C 11064` 共 68 次）
都发生在游玩过程中（65.5s / 71.5s / …），是真正的物体出现通知。

### 11.5 这一轮的玩法分布

```
C2S 10705 BattleInfoReduce   1705   战斗状态上报（占上行四分之一）
C2S 11073 StateUpdate         782
C2S 503/504 心跳/回收        982/588
C2S 11102/11100 技能结束/起手 444/442
C2S 11108/11110 子弹         331/278
C2S 10786 GamePause          115
C2S 11234 TryCreateWorldObj   62   采集/生成物体
C2S 9133 WorldObjInteract     17
```

```
S2C 10797 FightBreakNtf      331   战斗结算
S2C 10009 ObjBattleInfoSync  306   ★ 战斗实体状态，非常高
S2C 10706 BattleInfoReduceNtf 185
S2C 11074 StateUpdateBC      162
S2C 6102/6517 Home/Pet      128/99
S2C 10006 HeroAttrInfoSync   102
S2C 10800 SkillChgNtf        91
S2C 11064/11065 Obj appear/disappear 68/39
```

**这是一局战斗密集的会话**：`10009` 306 次、`10705` 1705 次，远超上一轮。

### 11.6 对卡点的意义

`CreateMyPlayer` 缺失仍然是唯一阻塞。这一轮数据给出的新线索：

1. 官服进场时 `11064` 是**空**的 → 我们塞 `player` 进去反而引入了 `is self` 的噪声，
   可以改回空帧；
2. `10009` 在官服是 **×4 各 68 B**，我们只发 1 条 → 可能需要给**多个** uuid
   （主控英雄 + 宠物 + 坐骑？）；
3. `9596`/`9151` 是客户端在**场景呈现完成**后自己发的，属于结果而非原因，
   **不要再用它们当"服务端该发什么"的依据**。

### 11.7 FIX-43 实测结果（同一天 14:10 一轮）

把 `11064` 改回空帧后：

```
进场批次 25 条: [... 11064(空) ... 10009 ...]
is self, not other player   0    ← 噪声消除 ✓
SceneReady                  1
ESetMainControl             4（错误 2）
Player data is null         2
CreateMyPlayer              0    ← 核心阻塞未变
```

**结论：`11064` 进场空帧是对的（噪声消失），但和 `CreateMyPlayer` 无关。**

### 11.8 主控实体这条线的最终判断

到 FIX-43 为止，围绕 `11064` / `10006` / `10009` 的排列组合已经穷尽：

| 已确认 | 结论 |
|---|---|
| `11064` 进场 | 官服就是空帧，带 `player` 只会引入噪声 |
| `10006` | 必须单条、guid/conf 与 `5001` 对齐（这条是**有效修正**） |
| `10009` | 官服发 4 帧是给 4 个不同实体，我们只有 1 个真实实体，凑数会引发新错误 |
| `9596` / `9151` | 客户端在场景呈现完成后自己发，是**结果**不是原因 |

**剩下的唯一出路是反汇编 `MyPlayerData`**，看 `set_mainControlEntityId` 之后那个 handler
到底按什么 key 查哪个容器。前置条件是先打通 `Il2CppMetadataUsage`
（日志字面量的引用不是立即数，见第 10.4 节）。

---

## 12. 反汇编突破：`Assembly-CSharp` 的方法解析跑通了

前面在 `UpdateSource`（`AzurFramework.dll`，image#38）上卡住，是因为下标要减去 image 方法起点，
而四种判据都失效。这一轮换了思路：**挑 image#0 的类型**，下标免换算，一次就通。

### 12.1 可用的解析器

```
Il2CppCodeGenModule @ file 0xDA76FC0
  count = 228,965
  methodPointers = 0x190A12160
数组下标 == 全局方法下标（image#0，methodStart 从 0 开始）
```

校验方式沿用之前那套：同一个类的方法，IL2CPP 类初始化 GUARD 字节应当连续。
`MyPlayerData` 的四个方法正好给出 `[0x1914F0805] / [06] / [07] / [08]`，顺序正确。

### 12.2 `MyPlayerData` 的方法表

```
Initialize  Clear  ResetUnitData  GetIsNewPlayer
GetFormationHero ×3   GetPetEntity ×2   GetHeroEntity ×2
GetPlayerMainControl  GetPlayerIsRidingMount  GetPlayerIsInRidingFlow
GetPlayerIsMountTransitioning  TryGetMountSpeed  GetIsSwimming
```

### 12.3 `GetHeroEntity(int uuid)` —— "Player data is null" 的来源

```asm
mov  rcx,[rbx+40h]        ; this+0x40 = Dictionary<uuid, entity>
call 0x187FAA160h         ; Dictionary.TryGetValue(key, out value)
test al,al
je   -> 返回 null          ; ← 客户端随后打 "Player data is null uuid:{0}"
```

**客户端维护着 `MyPlayerData+0x40` 这个 "uuid → 实体" 的字典，我们的 uuid=1000 不在里面。**

### 12.4 `CreateMyPlayer` 的真实结构（这里推翻了一个假设）

```asm
; 进入后先做一次检查
xor  edx,edx
call 0x1845393C0h          ; 读 this+0x10 -> +0x10 这个 int
test eax,eax
jne  ok
   mov edx,67h             ; 错误码 0x67 = 103
   call 0x18691AC30h       ; 打日志
ok:
mov  rdi,[rbx+10h]         ; 一个"玩家数据"对象
mov  rsi,[rbx+18h]         ; 一个"玩家单位管理器"
mov  eax,[rdi+10h]         ; 那个 int
mov  edx,eax
mov  rcx,rsi
call 0x188465FA0h          ; ★ 真正的创建动作
```

**关键更正：那个检查失败只打日志 0x67(103)，然后继续执行 —— 不是致命分支。**
所以之前"int 必须非零否则不创建"的推断是错的；把 `basic_info.map_id` 从 100 改成 102
（与序章场景一致）这件事本身是对的（数据一致性），但**不是卡点**。

实测也印证：改完 `CreateMyPlayer` 仍是 0，错误集合没有任何变化。

### 12.5 目前能确定的因果链

```
LoadPlayerTask:OnStart
 → ResumePlayerUnit → SwitchToFormationMainControl
 → FormationComponent.LoadFormation → CheckFormationReady → SetMainControl
 → MyPlayerData:set_mainControlEntityId(Int32)
 → OnMainControlSet 事件 fired
 → AttributeService.OnMainControlSet 里 call 0x181CF7780h(0) 返回 null
   → call 0x1810B6140h  （IL2CPP 抛 NullReferenceException 的辅助函数）
```

`AttributeService.OnMainControlSet` 里那个 `xor ecx,ecx; call ...` —— **参数是 0**，
拿回来是 null 就直接抛。所以"主控实体 id 为 0"这条仍然成立，
而它之所以是 0，是因为 `MyPlayerData+0x40` 那个字典里没有实体。

### 12.6 下一步（唯一还剩下的方向）

**找出谁往 `MyPlayerData+0x40` 那个字典里写条目。**
它是 `Dictionary<ulong, 实体>`，写入点必然在某个网络消息处理函数里。
可用的手段：

1. 在 `.text` 里搜对 `[reg+40h]` 的 `Dictionary.Add/Insert` 调用（配合已知的 Dictionary 方法地址）；
2. 或者反过来：列出所有 `PlayerModule` 命名空间下带 `OnRecv` / `Sync` / `OnSync` 的方法，
   逐个看哪个往 +0x40 写。

这条路是确定性的，但**每次都要几轮反汇编**，不像改字段那样一轮一测。

---

## 13. 顺手做出来的工具：`tools/il2cpp_resolve.py`

这一轮反汇编能推进，靠的是把"名字 → 地址"这一步自动化。我把它整理成了可复用的脚本：

```bash
python tools/il2cpp_resolve.py --list-types PlayerData      # 模糊找类型
python tools/il2cpp_resolve.py --type MyPlayerData          # 列出该类型全部方法 + 地址
python tools/il2cpp_resolve.py --find MainControl           # 全库搜方法名
python tools/il2cpp_resolve.py --type MyPlayerData --method GetHeroEntity --disasm 20
```

实测输出：

```
module: count=228965 methodPointers=0x190A12160
Azur.Gameplay.PlayerModule.MyPlayerData  type#21887
   idx=170973  0x18452D560   .text   Initialize
   idx=170974  0x18452B6D0   .text   Clear
   idx=170975  0x18452DAD0   .text   ResetUnitData
   idx=170976  0x18452C4D0   .text   GetIsNewPlayer
   ...
   idx=170982  0x18452C1B0   .text   GetHeroEntity   <--
   idx=170983  0x18452C2D0   .text   GetHeroEntity   <--
```

**需要的两个输入文件不随仓库分发**（都是客户端派生物）：

```
out/global-metadata.public.dec.dat    解密后的 metadata（v31）
refs/m1-disasm/GameAssembly.dll       客户端主程序集
```

脚本里把本构建的实测常量都写死了，并注明校验方式：

```
Il2CppTypeDefinition   = 88 字节（不是 92）
Il2CppMethodDefinition = 36 字节（不是 32）
Assembly-CSharp 的 module 在 file 0xDA76FC0，methodPointers = 0x190A12160
image#0 的数组下标 == 全局方法下标（免换算）
```

### 13.1 这一轮顺带否掉的两条线

| 尝试 | 结果 |
|---|---|
| `ResetUnitData` 是字典的填充点 | **不是**。它先 `mov rcx,[r14+40h]` 取集合，然后循环对每个 item 调 `0x184529B60/0x184529810`（重建），说明字典是被这两个 adder 填的，而 item 来自外部集合 |
| `SetHeroEntity` 是写入点 | **不是**。它属于 `Lens.Gameplay.Modules.BigWorld.MountData` / `MountEntity`，是**坐骑**相关的，和玩家英雄字典无关 |

### 13.2 下一步的落点

`0x184529B60(item, 0)` 和 `0x184529810(item, 0)` 是 `ResetUnitData` 里逐个调用的两个 adder。
**先看这两个函数往哪个偏移写**——如果写的就是 `+0x40`，那"字典的 key 来自 item 的哪个字段"
就能确定，进而知道该在哪个消息里补什么数据。

### 13.3 追到了真正的抛错点：`AttributeService.ForceSyncPlayerData`

`AttributeService.OnMainControlSet` 的最后一条指令是 `jmp 0x182F55F20h`，
也就是**尾调用 `ForceSyncPlayerData`**。它的主体（去掉类初始化模板后）：

```asm
call 0x182F55150h         ; 前置检查，返回 bool
test al,al
je   -> 直接返回

test rdi,rdi              ; rdi = arg2（事件参数）
je   0x182F562F7          ; ← 空指针分支（"Player data is null" 应该在这里）
mov  rax,[rdi+130h]       ; arg2 -> field_0x130
je   0x182F562F7
mov  rcx,[r14+38h]        ; this -> field_0x38   ← **就是这个容器**
je   0x182F562F7
mov  rdx,[rax+390h]      ; key = [[arg2+0x130]+0x390]
lea  r8,[rsp+108h]        ; out
call 0x1884CB370h         ; TryGetValue(key, out)
test al,al
je   -> 直接返回           ; 查不到就静默返回
```

**结论：`AttributeService+0x38` 是一个按 key 索引的容器，key 取自事件参数，
里面没有我们那个实体，所以查不到 → 走 `0x182F562F7` 的报错分支。**

这解释了为什么 `10006 HeroAttrInfoSync`（我们发的 guid=1000）没能解决问题：
要么 key 不是 1000（可能是**场景实体 id**，而不是英雄 guid），
要么写入这个容器的时机/条件没满足。

### 13.4 再往下要查的两件事

1. **`AttributeService+0x38` 由谁写入** —— 这是关键。它的 key 空间是什么
   （英雄 guid？场景实体 id？`agent_uid`？）决定了我们该补哪条消息；
2. `0x1884CB370h` 是 `TryGetValue`，可以从它的泛型实例反推 key 的实际类型
   （`ulong` vs `uint`）。

### 13.5 一个可以直接试的假设

我们发 `11064` 时 `agent_uid = _main_hero_guid = 1000`，
而 `SCObjAppear` 的 `obj` 字段（`ObjAppearData`）我们**一直没填**。
如果客户端把 `obj.obj_id` 或它内部的某个 id 当作"场景实体 id"，
那 `AttributeService+0x38` 的 key 就可能是**那个 id**，而不是 1000。

这解释了：为什么 `10006`（按 hero guid）能消掉一部分"Player data is null"，
却仍然让 `OnMainControlSet` 失败——**两个不同的 key 空间**。

### 13.6 属性容器的来源查清了（`AttributeService+0x38`）

扫了 `AttributeService` 全部方法，找"真正写这个字段"（排除 `[rsp+38h]` 栈槽）的指令：

```
idx=8592  AddAttributeWatcher        0x182F544B2   mov [rbx+38h], r14
idx=8596  RegisterEntityWatchers    0x182F59DA0   mov [rsi+38h], rdx
idx=8621  .ctor                     0x182F5A2B3   mov [rdi+38h], rbx   ← 构造函数里 new
```

再加上"`mov rcx,[rXX+38h]` 之后紧跟 call"的扫描，确认 `0x1884CB370` 就是
`Dictionary.TryGetValue`（`ForceSyncPlayerData` 和 `AttributeChangeNotifier` 都在用它）。

**完整链条：**

```
实体被创建 / 注册
  → RegisterEntityWatchers(实体)
      → AddAttributeWatcher(实体)          ; [AttributeService+38h][key] = watcher
  → 之后 OnMainControlSet → ForceSyncPlayerData 才能 TryGetValue 命中
```

**所以 `+0x38` 那个字典的写入完全由"实体注册"驱动，不是某条网络消息直接写的。**
这也解释了为什么改 `10006` / `11064` 都无效——**实体根本没被创建**，注册流程压根没跑。

### 13.7 `GetIsNewPlayer` 读的字段

```asm
mov  rax,[rbx+70h]          ; MyPlayerData+0x70
test rax,rax
je   -> NRE
movzx eax, byte ptr [rax+90h]   ; 返回 [this+0x70]+0x90 这个 byte
ret
```

也就是"是否新号"由 `MyPlayerData+0x70` 那个对象的 `+0x90` 字节决定。
如果它是 1，客户端可能走"新号/引导"分支而**不创建实体**。

这条目前只是可疑，还没证实——要证实得找到谁写 `[+0x70]+0x90`。

### 13.8 到目前为止的完整结论

```
服务端能做的都做了（9103/5008/5001/10006/10009/10800/11064 都有真实内容），
但客户端的 CreateMyPlayer 从未被调用：

  LoadPlayerTask.OnStart
    → ResumePlayerUnit → SwitchToFormationMainControl
    → LoadFormation → CheckFormationReady → SetMainControl
    → set_mainControlEntityId(0)         ← **id 是 0**
    → OnMainControlSet 事件
    → AttributeService.OnMainControlSet → ForceSyncPlayerData
    → 查 AttributeService+0x38 失败 → 抛 NRE

而 AttributeService+0x38 只在"实体注册"时被写，
实体注册又依赖 CreateMyPlayer —— **鸡生蛋问题**。
```

**下一步唯一有意义的方向**：查 `LoadFormation` / `CheckFormationReady` 为什么没把
主控实体 id 赋成非 0 —— 那是这个环的入口。

---

## 14. FIX-44 实测无效 + ResumePlayerUnit 的状态分支

### 14.1 从 LurukaPS 借来的线索，实测无效

对方 current-world-player.js 里有一条注释："OtherPlayerData 会按 hero slot 索引
pets 和 pet_cfgid 这两个平行数组"。WorldMapGroup 的 schema 里确实有
pets(tag 4) 和 pet_cfgid(tag 6)，我们一直没发，于是补齐：

    group: { heros: [...], hero_mid: [...], control: id, pets: [0], pet_cfgid: [0] }

**实测结果：无变化。** CreateMyPlayer 仍为 0，ESetMainControl 仍失败。
说明该字段不是这条链的必需项，客户端对缺失有兜底。

### 14.2 顺手否掉的另一个猜测

怀疑 9103 里 objs 为空。查证不成立：

    [replay] 世界物体 12 条（真表 worldmap_102）
    [replay] 9103 403 / 402 字节

worldmap_102.json 有 372 行，取了最近 12 条，确实发出去了。

### 14.3 ResumePlayerUnit 按状态值分三支

    mov rdx,[rbx]
    mov rax,[rdx+1D8h]      ; 虚调用
    call rax
    sub eax,1
    je  -> 分支 A
    sub eax,1
    je  -> 分支 B

状态值来自某个虚方法，我们既不知道它是什么，也不知道正常应该是几。

### 14.4 判断

客户端链已经画到最底层：

    LoadPlayerTask.OnStart
      -> PlayerUnitAdapter.ResumePlayerUnit      （状态值分支，值未知）
        -> SwitchToFormationMainControl
          -> LoadFormation -> CheckFormationReady -> SetMainControl
            -> set_mainControlEntityId(0)         （id 恒为 0）
              -> OnMainControlSet
                -> AttributeService.OnMainControlSet -> ForceSyncPlayerData
                  -> AttributeService+0x38 查表失败 -> 抛 NRE

服务端能给的数据已经给全，剩下的阻塞点在**客户端内部状态机**，
不是我们少发了什么。要继续就得拆 PlayerUnit 的状态机，那是另一段工作量。

---

## 15. 小号首登抓包（2026-12-05 16:21，77.9 秒）—— 最有价值的一份

> conv=1065737085，446 帧（S2C 207 / C2S 239）。
> 操作：两段 CG -> 进教学 -> 动几下 -> 关闭。这是唯一一份"新号首次进序章"的样本。

### 15.1 首次进场景的真实批次（C2S 9100 之后 22ms）

    9147(49) 9147(49) 10800(859) 10009(68) 9400(49) 5008(145) 10808(49)
    9103(246) 9198(51) 10718(49) 9103(60) 11055(51) 9142(51)
    9205(77) 9205(75) 10901(132) 9948(51)

和老号进图（我们之前照抄的那份）有三处关键不同：

| 消息 | 新号首进 | 老号进图 |
|---|---|---|
| 10800 | 1 条 859 | 5 条 366~879 |
| 10009 | 1 条 68 | 4 条 各 68 |
| 9103 | 246 + 60 | 810 + 61 |
| 11064 | 无 | 有 |
| 6102 / 6517 | 无 | 有 |
| 9100(S2C) | 无 | 有 |

我们一整天都在把老号的批次发给一个"新号首次进序章"的客户端。
已按这份重写（FIX-45，17 条），实测仍然 CreateMyPlayer = 0 —— 说明批次不是根因。

### 15.2 真正的差距：5001 的体量

    官服 S2C 5001  len=1161        <- 载荷 1112 字节
    我们 S2C 5001  len约 507       <- 载荷 458 字节

同时官服在新号登录阶段还会发：

    S2C 10006  len=872 / 944 / 944     我们 69
    S2C 6102   len=895 / 777 / 1044    我们 8
    S2C 6517   len=63                  我们 2
    S2C 5008   len=404 / 125           我们 458

PlayerData 一共 11 个字段，我们发了 7 个（缺 settings / home_settings /
catch_world_boss_info / custom_options），所以差的约 650 字节不是缺顶层字段，
而是每个字段里的内容太少 —— 最可能是 heros_info（英雄完整属性/技能/装备）
和 group_mgrs（编队详情）。**这是目前最可信的剩余差因。**

### 15.3 另一个明显缺口：家园同步

官服新号的 6102 有 895~1044 字节，我们只有 8 字节（空建筑列表）。
虽然新号"还没有建筑"，但官服显然发了大量默认家园状态（中枢、地块、科技树）。
我们手上有 home_* 全套真表，可以按表生成。

### 15.4 客户端侧时间线（官服，可作对照基线）

    +0.86 s   C2S 9100   进地图
    +0.88 s   S2C 批次    17 条
    +7.55 s   C2S 9596   MultiCampaignPlayerLoaded
    +10.43 s  C2S 9151   MapLoadFinish
    +57.5 s   C2S 11234  第一次创建世界物体

官服新号从进图到 MapLoadFinish 只要 10.4 秒。
