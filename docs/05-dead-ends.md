# 05 · 死路与错误假设（Dead Ends）

这一篇记录我们**走过并证伪**的假设。每一条都花了至少一轮完整实验，
写下来是为了让别人不用再走一遍。

---

## 1. ACE（反作弊）不是卡点

最常见的猜测是"进不去是被 ACE 拦了"。实测**不是**：

* 服务 `ACE-BASE` 状态 `STATE: 1 STOPPED`，`WIN32_EXIT_CODE 1077`（从未启动过）；
* `ACE-CORE` 服务根本未安装；
* 进程列表里没有任何 ACE 相关进程；
* `AntiCheatManager.Initialize` 反汇编后是 `add rsp,0x28; ret` —— **空函数**，直接返回。

所以：**不要**去删/移 `AntiCheatExpert` 目录，那既没必要也可能让客户端启动失败。

（另注：管理员权限下 `OpenProcess(0x1F0FFF)` 能成功拿到句柄，但
`ReadProcessMemory` / `CreateToolhelp32Snapshot` 仍然返回 `err=5`。
这说明限制在更下层，与 ACE 无关。）

---

## 2. `cmd` 的陷阱：Lua 里的 `WMCT_ENTER = 0` 不是进场值

客户端 Lua 里确实有：

```lua
L_Const.WorldMapCmdType = { WMCT_ENTER = 0, WMCT_MOVE = 1, ... }
```

于是很容易认为"进场通知的 `cmd` 应该是 0"。**错。**

那是**另一套枚举**（采集 / 脚本 / 建造用）。真正驱动场景切换的是 C# 侧的
`SceneService`，它只认 `cmd` 的 **49 / 256**。

我们把 `cmd` 从 0 改成 256 之后，客户端日志里立刻从 0 次
`SceneService:EnterSceneInternal` 变成 4 次。

---

## 3. `9132` 是我们自己引出来的

有一轮客户端反复发 `C2S 9132`（WorldPoint，请求传送到某个出生点），
我们以为"这是进场必需的一步，服务端要回一条 `cmd=19` 的 WorldMapNotify"。

后来查官方抓包：**两次会话里 `9132` 出现 0 次**。

原因是我们往 `9105`（WorldMapPointSync）里塞了一个出生点列表，
客户端从列表里挑点请求传送。官方在进场阶段**根本不发 9105**。

把 9105 去掉之后，客户端就再也没发过 9132。

> 教训：**服务端多发一条"看起来合理"的消息，可能让客户端走一条官方永远不走的路径。**
> 判断"该不该发"要以官方抓包为准，不要以"接口存在"为准。

---

## 4. 弱混淆必须按帧解，不能按流解

`K = floor(frameLen / 3)` 里的 `frameLen` 是**单帧**长度。
如果按整条 TCP/UDP 流的总长去算，每一帧的头都会解错，
表现为 `error` 字段是随机数、`signature` 每帧都不同。

正确做法：先读前 7 字节拿到 `total` 和 `flag`（这两段永远明文），
再对**这一帧**的 `[7:total]` 做异或。

---

## 5. 编造的数据会把客户端打崩

我们一度用"结构正确但内容是假的"数据填充消息，结果：

| 消息 | 客户端报错 |
|---|---|
| `6102` HomeSync（假建筑 id） | `TDHomeBuilding is null buildId = 1000` → `HomeStore` NullReferenceException |
| `6517` PetInfoSync（假宠物） | `skillTpl.lua:30: attempt to index a nil value` |
| `9900` 红点（假索引） | `RedDot batch aborted: ArgumentOutOfRangeException` |
| `9103` 的 `objs`（假 obj_id 200000+） | `无法找到对应的worldMapData-200000-100` ×28 |

**这些异常在登录早期抛出，会把后面的加载流程整条带崩。**

正确做法：**要么用真表生成，要么干脆不发**。宁可少发，不要乱发。

---

## 6. 几个"看着像小问题、实际致命"的字段

### `heros[].oguid` 必须正好 5 个

`AccessoryManager.CheckAccessorySlotReddot` 会直接按 `slot - 1` 索引这个列表，
空数组 → `ArgumentOutOfRangeException` → **整个红点批次中止**。

### 主角 `conf_id` 不是随便挑一个英雄

来自 `game` 表的 `AVATAR_HERO_ID_FEMALE` / `AVATAR_HERO_ID_MALE`（实测 199001 / 199002）。
挑错的话 `HeroStore` 按 `HeroItemInfo.type == 1` 注册的默认 GUID 会挂在错的英雄上。

### `system_skill_levels` 的长度要按英雄的 `skillSystem` 条目数

主角是 6 条。写死 4 会让客户端按 6 个槽位取值时拿到 nil。

### `basic_info.name` 是原始 UTF-8，不做 base64

客户端 `getIsNewPlayer()` 用 `string.find(name, "&") == 1` 判断新号，
如果按 base64 编码（`JkF6dXJl...`）发过去，里面没有 `&`，会被当成"老玩家"。

---

## 7. 数据表必须是真表

我们前期用的是一份只有 **18 行**的裁剪版 `hero.json`（`game.json` 只有 **1 行**），
而真表是 **28 行** / **1208 行**。

差异直接导致：主角选错、出生点查不到、`area_id` 编造、`system_unlock` 只有 193 条（真表 244 条）。

**先确认表是全的，再谈协议。** 表不全时看到的一切"协议问题"都可能是数据问题。

---

## 追加（2026-12-05）：两条新的已证伪假设

### 「`9103` 的 `cmd` 应该是 0」——错

依据看起来很强：客户端 Lua `sceneParser.lua` 里
`if data.cmd == L_Const.WorldMapCmdType.WMCT_ENTER then ... rsp_swicthScene ...`，
而 Lua 枚举 `WMCT_ENTER = 0`。

**但这是把层级搞错了**：`9103` 在客户端里先由 C# 的
`SceneService:EnterSceneInternal(WorldMapNotify)` 消费，Lua 只是其中一条支路。

两条反证：

1. 参考实现 LurukaPS 用的是 `WORLD_MAP_CMD_ENTER = 256`，并注明
   "Only 49/256 enter a SceneProxy"；
2. 实测把 `AZUR_MAP_CMD` 改成 0 之后，客户端直接抛 `NullReferenceException`，
   加载条从「卡一半」退化到 **0%**。

**结论：`cmd` 保持 256，不要再改。**

### 「进场批次可以按官方新号抓包精简到 17 条」——错

拿官方新号首登抓包里 `C2S 9100` 之后的 17 条当作模板精简，结果 100 和 251 全部
`LoadSceneTask` 超时（`加载进度:0.0818` / `0.1106936`），连小房间都进不去。
恢复 23~25 条之后，102 才能稳定 `SceneReady`。

**教训：官服批次是"它那一刻需要什么"，不是"你必须发什么"。少发会卡住，多发的空帧无害。**
