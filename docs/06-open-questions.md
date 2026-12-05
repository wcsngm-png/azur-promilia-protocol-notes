# 06 · 当前卡点：落地点找不到地面（原「停在 11.069%」已解决）

> **2026-12-05 更新：标题里的「停在 11.069%」已经不是当前卡点了。**
> 那个现象的原因后来定位到了 hero guid 被写死成 1000（详见 `docs/12`），
> 修复之后序章图 102 能稳定走到 `SceneReady`，玩家实体也建出来了。
> 本文保留原始记录，**当前卡点见最后一节**。

---

## 原始现象（2026-12-04，已解决）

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

**这条链路已在 2026-12-05 打通**：`LoadSceneTask` 能完成、`SceneReady` 稳定出现。

---

## 当前卡点（2026-12-05 夜）

```
[Error]-[PlayerUnitSOP]-[SafePosition:Birth] 已尝试 All，
       未找到满足玩家胶囊净空的有效位置；
       原始点 Geometry 无效: 向下探测范围内未找到有效地面
```

角色能创建、UI 正常，但脚下没有地形，掉虚空 → 场景重载 → 连接失效。

### 已排除

| 假设 | 证据 |
|---|---|
| 出生点坐标错 | 102/10201 = (579.36, 105.38, 244.55)，最近的物体 600393 在 (578.9, 106.5, 244.6)，水平距离 0.5m |
| area_id 错 | `area_id_for(102,10201)=102000`，在 `world_area` 表真实存在 |
| 世界物体发少了 | 从 12 加到 372（全部），仍然掉 |
| 出生点 Y 太高 | 压到 98m 仍然掉 |
| `9103` 的 cmd 该是 0 | **错**。参考实现用 256/49；实测 0 会抛 NRE |

### 当前最可信的线索

`9105 WorldMapPointSync` 下发的是 `u32s: [100]`，而进的是地图 102，
正确点号应是 `10201/10203/...`。该消息的语义就是**已解锁出生点列表**，
而报错恰好是 `SafePosition:**Birth**`。

另有多个消息族完全没发：`TaskSync` / `CampaignInfoSync` / `TrialDatas` /
`PlayableSync` / `CurMultiCampaignInfoSync`。

详见 `docs/12-world-entry-guid-rootcause.md` 第 6 节。
