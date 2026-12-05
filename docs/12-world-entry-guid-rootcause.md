# 116 · 2026-12-05 攻坚记录：GUID 根因突破与地形缺失

来源：2026-12-05 全天（多模型接力）
结论先行：**角色终于进世界了**。卡了一整天的 `CreateMyPlayer=0` 根因是
**英雄 guid 被写死成 1000**。修好之后角色模型、UI、血条、编队全部正常，
但脚下没有地形，角色掉虚空、场景反复重载，最终连接失效。

---

## 1. 决定性突破：guid = 1000 是假 guid

### 1.1 怎么发现的

把**官方小号首登的 Player.log**（`capture/sessions/relay_162107_23750/Player.log`，
那份是成功进世界的）和我们私服的 Player.log 逐标记对比：

| 调用栈标记 | 官方 | 我们（修复前） |
|---|---|---|
| `CreateFormationEntity` | 3 | **0** |
| `CreateAvatarHero` | 3 | **0** |
| `OnHeroEntityCreate` | 2 | **0** |
| `CheckFormationReady` | 1 | 0 |
| `SetMainControl` | 1 | 0 |
| `ESetMainControl` 错误 | 0 | **4** |

官方的完整链路：

```
LoadFormation
  -> CreateFormationEntity(FormationHero, Action)
     -> EntityManager:CreateAvatarHero(uuid, conf_id, pos, rot, ...)
        -> OnHeroEntityCreated
           -> CheckFormationReady
              -> SetMainControl          OK
```

我们的链路（修复前）：`LoadFormation -> CheckFormationReady -> SetMainControl`，
**中间没有创建**。也就是说客户端认为编队里没有"可创建的英雄"。

### 1.2 根因

`work/server/playerpack.py`：

```python
HERO_SHAPE = os.environ.get('AZUR_HERO_SHAPE', 'legacy')   # <- 默认 legacy

if HERO_SHAPE == "legacy":
    return {"guid": GUID_BASE[0] + slot, ...}   # GUID_BASE = 1000
```

而真实公式（108 号文档里早就写着，代码里也有 `hero_guid()` 函数，只是被默认值挡住）：

```
guid = (1 << 56) | (conf_id << 32) | account_id
     = (1<<56) | (199001<<32) | <PID>
     = 72912298561985620
```

差 14 个数量级。客户端拿 1000 去查英雄模型查不到 -> 不建实体 -> 整链断掉。

### 1.3 修复（FIX-49）

`hero_item()` 非 legacy 分支走 `hero_guid(conf_id, account_id)`，并补 `wguid`。

### 1.4 踩到的坑：wguid 是 uint32

`HeroItemInfo` 的字段类型：

```
1 guid    uint64
5 wguid   uint32     <- 我第一次把 57 位值也塞进来
```

结果客户端 protobuf 解码直接抛：

```
[Error]-[网络日志]-[KCP] UnPackPacket failed, msg=5001
[Error]-[Login]-[KCP] login line timeout. attempt=1/12
```

-> 表现为"点击就是连接失败"。`wguid` 必须保持 32 位小值（沿用 1000）。

### 1.5 修复后的日志实证

```
CreateFormationEntity    3      <- 之前恒为 0
CreateAvatarHero         3      <- 之前恒为 0
CheckFormationReady      3
SetMainControl           3
ESetMainControl          0      <- 错误消失
SceneReady              10
```

截图确认：女主模型站在场景里，血条 100%，小地图、快捷键、编队、任务栏全部正常，
我们发的世界物体（几个小黄团）也渲染出来了。

---

## 2. 新问题：脚下没有地形

### 2.1 症状

```
[Error]-[PlayerUnitSOP]-[SafePosition:Birth] 已尝试 All，未找到满足玩家胶囊净空的有效位置；
       原始点 Geometry 无效: 向下探测范围内未找到有效地面 pos:(289...
```

`SceneReady` 10 次 / `SafePosition` 18 次 = "掉 -> 重载 -> 再掉"的循环，最终连接失效。

### 2.2 已排除的假设（重要，避免重复劳动）

| 假设 | 验证结果 |
|---|---|
| 出生点坐标错了 | **不是**。`102/10201 = (579.36, 105.38, 244.55)`，最近的物体 `600393` 在 `(578.9, 106.5, 244.6)`，水平距离 0.5m |
| area_id 错了 | **不是**。`area_id_for(102,10201)=102000`，在 `world_area` 表里真实存在，`worldmap_102` 有 304 行属于它 |
| 世界物体发少了 | **不是**。从 12 加到了 **372（全部）**，仍然掉 |
| 出生点 Y 太高 | **不是**。压到 98m 仍然掉，而且日志显示客户端把坐标改成了 `pos:(289...)`，不是我们给的 579 |
| 换小地图就没问题 | **不是**。251（夏露露村房间）连加载都完不成（`LoadSceneTask` 超时） |
| 换大世界 100 | **不是**。卡在 `加载进度:0.1106936`，与今天最早的症状完全一致 |

### 2.3 关键线索：`cmd` 决定一切

客户端 `ui/auxiliary/parser/sceneParser.lua` 的 `socket_9103`：

```lua
function this.socket_9103(data, errorCode)
  if Cmd2Func[data.cmd] then Cmd2Func[data.cmd](data, errorCode) end

  if data.cmd == L_Const.WorldMapCmdType.WMCT_ENTER then        -- 0
    L_AreaStore:rsp_swicthScene(data)          -- 设置区域 <- 地形流式加载的前提
    local sPlayer = data.map_info.players
    local needSwitchScene = table.find(sPlayer, _existSelf) ~= nil
    this.syncPlayer(sPlayer, not needSwitchScene)
  end
  if data.cmd == L_Const.WorldMapCmdType.WMCT_RETRACT then      -- 43
    ... transferMgr:ClientTransferStartFlow(position, rotation, ...)
  end
  L_HomeStore:syncHomeMapDatas()
end
```

**我们一直发 `cmd = 256`**（LurukaPS 里的 `WORLD_MAP_CMD_ENTER`），
客户端 `Cmd2Func[256]` 不存在，且不等于 0/43，所以 `map_info` 里除玩家以外的部分
（区域、物体、地形）**全部不生效**。这也解释了为什么只有玩家和少量物体会出现。

改发 `cmd = 0` 后：客户端进了 `rsp_swicthScene` 分支，但**抛 NullReferenceException**，
连加载流程都没启动（加载条 0%）。说明那条分支要的字段比我们现在给的多。

`rsp_swicthScene` 本体只读 `sData.map_id`：

```lua
function this:rsp_swicthScene(sData)
  self:switchScene(sData.map_id)
end
```

所以 NRE 在 `switchScene` 内部，或在其后紧接着的 `syncPlayer` / `syncHomeMapDatas` 里。

---

## 3. 另一个已修复的隐藏 bug：5011 的 player_id 写死 10001

```lua
-- playerParser.lua（全 Lua 树唯一写 playerId 的地方）
function this.socket_5011(data, errorCode)
  L_PlayerStore:setPlayerId(data.player_id)
end

-- sceneParser.lua
local _existSelf = function(v) return v.player_id == L_PlayerStore:getPlayerId() end

function this.syncPlayer(sPlayer, isSend, stopTransfer)
  local playerId = L_PlayerStore:getPlayerId()
  for _, v in ipairs(sPlayer) do
    if v.player_id == playerId then
      L_PlayerStore:rsp_syncPlayerMapInfo(v, isSend, stopTransfer)
    end
  end
end
```

服务端原来发 `player_id: 10001`（写死），真实 pid 是 <PID>。
**结果 `9103` 里所有 `player_id=<PID>` 的条目都被过滤掉，自己的地图信息从未同步。**

已修（FIX-52）：改成 `int(os.environ.get("AZUR_PID", "<PID>"))`。
（此修复的效果尚未单独验证——最后一次测试仍是循环掉落。）

---

## 4. 今日 FIX 索引

| 编号 | 内容 | 有效性 |
|---|---|---|
| FIX-44 | `WorldMapGroup` 补 `pets` / `pet_cfgid` | 无影响（保留，字段完整） |
| FIX-45 | 按官服新号抓包精简进场批次到 17 条 | **有害**，会导致 LoadSceneTask 超时，已回退 |
| FIX-48 | 恢复 23 条批次 | 恢复 102 的 SceneReady |
| FIX-49 | **guid 用真实公式** | **决定性** |
| FIX-49b | `wguid` 保持 uint32 | 修掉 UnPackPacket failed |
| FIX-50 | `9103` 的 cmd 可覆盖（默认仍 256） | cmd=0 会 NRE，暂不可用 |
| FIX-51 | 出生点 Y 可覆盖 | 对"没地面"无效，但保留为调试开关 |
| FIX-52 | `5011` 的 `player_id` 用真实 pid | 待验证 |

---

## 5. 当前可复现的最佳状态

```
启动参数：
  AZUR_HERO_SHAPE=real      # 必须，guid 走真实公式
  AZUR_MAP_ID=102           # 唯一能完成场景加载的图
  AZUR_POINT_ID=10201
  AZUR_ENTRY_OBJS=372       # 全部世界物体
  AZUR_MAP_CMD=256          # 0 会 NRE
  AZUR_PID=<PID>

结果：能进世界、有角色、有 UI、有血条，但脚下无地形，循环掉落。
```

---

## 6. 下一步（按优先级）

### 路线 A：修掉 `cmd=0` 的 NRE（推荐）

只有 `cmd=0` 会调用 `rsp_swicthScene` 设置区域，而**区域不设置，地形就不会流式加载**。
这是"没地面"最可能的根因。做法：

1. 在私服上用 `AZUR_MAP_CMD=0` 复现 NRE，抓完整堆栈（看是 `switchScene` 还是后面的调用）；
2. 按 `ui/store/area/*.lua` 把 `switchScene` 需要的字段补齐；
3. 补齐后确认 `9103` 能让客户端设置区域。

### 路线 B：换到官方同款场景验证

官方抓包里可用的场景：`unity_forestfield_art`（100，大世界）、`unity_charluluvillage_art`（200/201）、
`unity_charluluroom_art`（251）。目前 251 加载不完（可能与 `cmd` 同因），
100 卡 11.07%。先解决加载，再谈地形。

### 路线 C：反汇编 `SafePosition` 的探测逻辑

看它的向下探测范围和层遮罩，判断到底是"没地形"还是"探测范围太小"。
已有工具 `tools/il2cpp_resolve.py` 可直接定位。

---

## 7. 方法学沉淀（今天最有价值的部分）

1. **有官方成功日志时，逐标记对比胜过一切推理。**
   这次 breakthrough 就是靠"官方有 `CreateFormationEntity`，我们没有"这一条发现的。
2. **客户端 Lua 是权威契约。** `sceneParser.lua` 直接说明了每个 cmd 做什么，
   比从抓包反推可靠得多。
3. **字段类型必须核对。** `wguid` 是 uint32，塞 57 位值直接让整包解不开，
   表象却是"连接失败"，很容易误判成网络问题。
4. **proto3 的"空"和"不存在"不是一回事，但 uint32 溢出是真会炸。**
5. **两次样本不足以归纳因果。** 今天曾从两次抓包得出"9596 之前必须先发 6102+6517"
   的错误结论，六次样本一对照就推翻了。
