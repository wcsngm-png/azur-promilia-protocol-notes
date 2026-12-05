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
