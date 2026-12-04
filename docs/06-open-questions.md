# 06 · 当前卡点：客户端场景加载停在 11.069%

这是本文档集里唯一**没有答案**的一篇。如果你做过 Unity 大世界场景流式加载，
或者逆向过类似项目，欢迎指教。

---

## 现象

协议层全部走通之后，客户端能：

1. 完成 KCP / Gate GCM 握手；
2. 收到 `SCEnterGame`（5001）并解析玩家数据；
3. 发出 `C2S 9100`（EnterWorldMap）；
4. 收到我们回的 `9103`，并调用
   `Azur.Gameplay.World.Service.SceneService:EnterSceneInternal(WorldMapNotify)`；
5. 场景资源加载：`BRGApply` / `BRGReInit` 都出现，`ColliderStreaming` 也初始化了；
6. **然后就停在这里。**

客户端日志：

```
[Error]-[None]-[ClientErrorCode] [LoadSceneTask] 已用时20.093s!
    加载进度:0.1106936,  [UpdateSource.UpdateCount]:16,  [UpdateSource.updatePercent]:1
```

之后每 5 秒重复一次同样的超时，20 秒后触发
`ReconnectPlugin:OnConnectBreak()` 并重连整个登录流程。

## 最关键的一条线索：进度值完全不变

`0.1106936` 这个数字在**每一次实验、每一次重连**里都是逐位相同的。
无论我们改 `cmd`、改 `area_id`、改世界物体、改报文组成、改坐标——它一动不动。

这说明它不是"慢慢卡住"，而是**一个确定性的等待点**：
`LoadSceneTask` 有若干子步骤，第一步完成后就再也没推进。

## 与官方日志的逐步对比

`WorldSceneManager` 的调用序列，官方和我们**前 9 个完全一致**：

```
官方: StartFlow, InitModules, StartFlow, StartFlow, InitModules,
      StartFlow, StartFlow, InitModules, StartFlow,
      → DuringTransition()  → SceneReady        （只隔 28 帧）

我们: StartFlow, InitModules, StartFlow, StartFlow, InitModules,
      StartFlow, StartFlow, InitModules, StartFlow,
      → （没有任何后续）                        （已经过了 3000+ 帧）
```

日志细节层面两者也几乎一样：

```
官方: [Collider] 场景：<scene> 加载Prefab碰撞：True
      → ColliderStreaming:Initialize → LoadSceneTask:LoadScene()
      → BRGApply → BRGReInit → Unloading 644 unused Assets → SceneReady

我们: [Collider] ... 加载Prefab碰撞：True
      → ColliderStreaming:Initialize → LoadSceneTask:LoadScene()
      → BRGApply → BRGReInit → Unloading ... unused Assets   ← 到此为止
```

也就是说：**场景资源本身加载成功了**（同一个场景、同一份本地资源），
卡的是 `WorldSceneManager.StartFlow()` 那个协程里 `yield return` 的某个条件。

## 已经排除的假设

下面每一条都实际改过、跑过、看结果，均**无变化**（进度仍是 0.1106936）：

| 假设 | 处理 | 结果 |
|---|---|---|
| `cmd` 值错（用了 Lua 的 0） | 改为 256 | `EnterSceneInternal` 从 0 次变 4 次（**有推进**），但进度不动 |
| `area_id` 是编造值 | 从 `worldmap_*.worldAreaIds` 反推（100004） | 无变化 |
| 缺 `map_info.objs` | 从真表 `worldmap_100` 填 12 个真实物体（9103 从 181B → 597B，与官方 593B 齐平） | `worldMapData-xxx` 报错消失，但进度不动 |
| 进场批次不全（只发 3 条，官方发 19 条） | 按官方顺序补到 19 条 | 无变化 |
| 出生点坐标是手填的（Y 低 118 米） | 从 `world_borthpos` 按点取值 | 无变化 |
| 玩家位置导致相机跳变 | 进场广播与传送用同一坐标 | `STREAMING FLOW ... 发生了位移` 报错消失，但进度不动 |
| `9105` 让客户端去请求传送（9132） | 去掉 9105（官方也不发） | 客户端不再发 9132，但进度不动 |

## 目前的猜测

`UpdateSource.UpdateCount: 16`，`updatePercent: 1` —— 16 个更新源只完成了 1 个。

可能的方向：

1. **某个异步 load 的完成回调永远不触发**：例如等待一个服务器推送，
   但我们发的 19 条里有 5 条（`10800` / `10009` / `9198` / `9205` / `10901`）**内容是空的**，
   官方这几条分别是 366~879B / 68B / 52B / 77B / 132B。空 payload 可能被客户端当成
   "数据未到"而不是"没有数据"。
2. 场景加载依赖一份**服务器下发的静态数据**（例如 navmesh / 怪物群 / 事件表），
   而这份数据在官方是由上面那几条消息携带的。
3. 客户端的某个 `UpdateSource` 依赖本地资源里的一个可选 bundle，
   而该 bundle 在我们的启动路径下没有被预加载。

## 下一步打算做的

* **反汇编 `Azur.Gameplay.Flows.LoadSceneTask` / `WorldSceneManager.StartFlow`**，
  直接读出 `yield return` 的判定条件，而不是继续用行为反推；
* 用**真表**把上面 5 条空内容的消息填成真实数据（表已经拿到），看是否是"数据未到"的问题。

## 如果你要复现 / 帮助排查

需要的最小集：

1. 客户端 `Player.log`（用 `tools/log_digest.py` 压过的时间线就够）；
2. 同一时刻的服务端发出的帧列表（mid + 长度）；
3. 卡住时的 `[LoadSceneTask]` 超时行（含 `加载进度` 与 `UpdateSource` 计数）。

> 任何"我们把 X 改成 Y 之后进度变了"的信息都非常有价值——
> 因为我们现在最缺的就是"哪个变量能让这个数字动一下"。
