# 交接手册 · 蓝色星原私服（2026-12-05 夜）

> 给下一个窗口的 agent。读完这一份就能接手。
> **本文所有结论都有实测证据；不确定的地方会明确标注「待验证」。**

---

## 0. 一句话现状

```
协议层  ✅  登录 ✅  场景加载 ✅  玩家实体创建 ✅
                              ↓
                     卡在「脚下没有地形」
             角色掉虚空 → 场景重载 10 次 → 连接失效
```

**角色已经能站在场景里了**（模型、UI、血条、小地图、编队全部正常显示）。
唯一的阻塞是落地点找不到地面。

---

## 1. 今天（12-05）的决定性突破

**根因：英雄 guid 被写死成 1000。**

`work/server/playerpack.py` 的 `HERO_SHAPE` 默认 `legacy`，而 legacy 分支返回
`guid = GUID_BASE = 1000`。真实公式是：

```
guid = (1 << 56) | (conf_id << 32) | account_id
     = (1 << 56) | (199001 << 32) | <PID>  = <PID>1985620
```

发现方式：把**官方成功进世界的 Player.log** 和我们的逐标记对比——

| 标记 | 官方 | 我们（修复前） |
|---|---|---|
| `CreateFormationEntity` | 3 | **0** |
| `CreateAvatarHero` | 3 | **0** |
| `ESetMainControl` 错误 | 0 | **4** |

修复后：`CreateFormationEntity=3`、`CreateAvatarHero=3`、`ESetMainControl=0`、`SceneReady=10`。

详见 `docs/116-进世界突破-GUID根因与地形缺失.md`。

---

## 2. 环境与路径

| 用途 | 路径 |
|---|---|
| 项目根 | `G:\DSH WorkSpace\AzurPromilia` |
| 私服主程序 | `work/server/kcp_replay.py` |
| 协议表 | `work/server/schema.py` + `out/dump/proto_index.json` |
| 编码器 | `work/server/pbcodec.py`（自实现 protobuf 线格式）|
| 内容生成 | `work/server/content.py` |
| 玩家数据 | `work/server/playerpack.py` |
| 客户端日志 | `C:\Users\<user>\AppData\LocalLow\manjuu\AzurPromilia\Player.log` |
| 服务端日志 | `out/_srv.log`（手动启动时重定向到这里）|
| 客户端 Lua 源码 | `refs/PotRooms__AzurPromiliaData/Lua/src/` ← **权威契约** |
| 真表数据 | `refs/AzurPromiliaDataXZ/CN/tables/` |
| 客户端程序集 | `refs/m1-disasm/GameAssembly.dll` |
| 解密后 metadata | `out/global-metadata.public.dec.dat` |
| 抓包会话 | `capture/sessions/<名字>/` |

---

## 3. 工具清单

### 3.1 当前在用（核心）

| 工具 | 用途 | 用法 |
|---|---|---|
| `work/server/kcp_replay.py` | **私服主程序** | 见 §4 |
| `tools/mitm/proxy2.py` | 443 TLS 中间人，把 patch 里的 gate 地址改写成 127.0.0.1:2001 | `AZUR_REWRITE_ADDR=127.0.0.1:2001 python -u tools/mitm/proxy2.py` |
| `tools/udp_relay.py` | 无损 UDP 中继（转发官方 + 落盘 pcapng），**抓包用** | `python tools/udp_relay.py --listen 2001 --target auto --out cap.pcapng` |
| `tools/kcp_analyze.mjs` | 抓包分析：会话拆分、丢包率、帧时间线 | `node tools/kcp_analyze.mjs <pcapng> <outdir>` |
| `tools/correlate.py` | 把 `timeline.csv` 和 `Player.log` 按双锚点对齐 | `python tools/correlate.py <timeline.csv> <Player.log> -o out.txt` |
| `tools/il2cpp_resolve.py` | **名字 → 地址**，反汇编 IL2CPP 方法 | `--list-types X` / `--type T` / `--find 关键字` / `--type T --method M --disasm 20` |
| `capture/2_start_capture.bat` | 一键抓包（提权 + 杀端口 + hosts + 中继 + MITM）| 双击 |
| `capture/3_stop_and_analyze.bat` | 停止抓包 + 关 hosts + 复制日志 + 分析 | 双击 |
| `capture/2a0_enable_hosts.bat` | **只开 hosts**（私服测试用，需管理员）| 双击 |
| `capture/2c_restore_official.bat` | **只关 hosts**（恢复官服）| 双击 |

### 3.2 已废弃（不要再用）

| 工具 | 为什么废弃 |
|---|---|
| `capture/1*.bat`（pktmon 系）| **抓不到游戏包**。实测两次真实会话分别只抓到 2391 / 339 个包，游戏包 0 个。改用 `udp_relay` |
| `switch/1_切到私服.bat` | 会连带启自己的服务端，和手工启动冲突。手工按 §4 起服务 |
| `tools/_*.py`（下划线开头）| 一次性探测脚本，用完即弃，不要当工具依赖 |
| `tools/azur_*.py` 大部分 | 早期破解阶段脚本（CODEPHIL / 5001 爆破等），现已无用 |

### 3.3 文档索引

```
docs/116-进世界突破-GUID根因与地形缺失.md   ★ 今天这一轮必读
docs/110-交接文档-进世界攻坚.md             上一轮交接（部分结论已过时）
docs/115-抓包操作手册.md                    抓包流程
docs/108-playerId未正确同步-根因与修复.md   guid 公式的原始出处
docs/84-场景加载链路挖掘记录.md             场景加载
docs/80-项目状态总览.md / 29-当前进度与能力边界.md
```

---

## 4. 怎么起服务（当前唯一可用配置）

```bash
cd /g/DSH WorkSpace/AzurPromilia

export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
export AZUR_LOGIN_REPLY=1
export AZUR_PID=<你的 pid>
export AZUR_SIGN=0x<PID>72a1d8
export AZUR_ZONE_ID=22
export AZUR_HERO_SHAPE=real      # ★ 必须！guid 走真实公式
export AZUR_MAP_ID=102           # ★ 唯一能完成场景加载的图
export AZUR_POINT_ID=10201
export AZUR_ENTRY_OBJS=372       # 全部世界物体
export AZUR_MAP_CMD=256          # ★ 不要改成 0

python -u work/server/kcp_replay.py 2001 <PID> > out/_srv.log 2>&1 &

# MITM（另一个窗口）
AZUR_REWRITE_ADDR=127.0.0.1:2001 python -u tools/mitm/proxy2.py > out/_mitm.log 2>&1 &
```

再跑一次 `capture/2a0_enable_hosts.bat`（管理员），然后启动客户端。

**环境自检三条：**

```bash
netstat -ano | grep "0.0.0.0:2001"      # 私服
netstat -ano | grep "0.0.0.0:443 "      # MITM
grep -c "^127.0.0.1.*manjuu" /c/Windows/System32/drivers/etc/hosts   # 应为 6
```

---

## 5. 当前计划

### P0 · `9105 WorldMapPointSync` 的出生点列表是错的（证据最硬）

`kcp_replay.py` 里唯一真正发送 9105 的地方：

```python
(9105, lambda kk: {'u32s': [100]})     # 只声明了出生点 100
```

而 `CSProtoWorldMapPointSync` 的语义是**已解锁出生点列表**，参考实现里它是世界同步的**第一条**：

```js
c.push('CSProtoWorldMapPointSync', { u32s: w.points })
```

我们进的是地图 102，正确点号应从 `world_borthpos`（cityId=102 有 11 个）取。
而报错正是 `SafePosition:Birth`——**和出生点直接相关**。

**动作**：按当前 `map_id` 从真表生成点号列表，放进进场批次，测 `SafePosition` 是否归零。

### P1 · 补齐缺失的消息族

| 消息 | 我们的状态 |
|---|---|
| `CSProtoWorldMapPointSync` (9105) | 只发 `[100]`（P0）|
| `CSProtoWorldMapMarkListSync` (9126) | 有代码，被 `AZUR_ENTRY_EXTRA=0` 关着 |
| `CSProtoTaskSync` | **无** ← 左上角任务栏「紧密锣鼓准备中」占位串的原因 |
| `CSProtoCampaignInfoSync` | 无 |
| `CSProtoTrialDatas` | 无 |
| `CSProtoPlayableSync` | 无 |
| `CSProtoCurMultiCampaignInfoSync` | 无 |
| 5008 / 10006 / 10009 / 9103 / 9147 / 11055 | ✅ 有 |

### P2 · 反汇编 `SafePosition`

用 `tools/il2cpp_resolve.py` 定位它的向下探测范围与层遮罩，
判断到底是「没地形」还是「探测范围太小」。

---

## 6. 仓库

| 仓库 | 地址 | 内容 |
|---|---|---|
| 公开研究仓库 | `https://github.com/wcsngm-png/azur-promilia-protocol-notes` | 协议、抓包方法论、工具、脱敏文档（25 文件）|
| 本地工作区 | `G:\DSH WorkSpace\AzurPromilia` | 全部实现、真表、客户端 Lua、日志（**不公开**）|

公开仓库推送需要代理：

```bash
cd "/g/DSH WorkSpace/azur-promilia-protocol-notes"
git -c "http.proxy=http://127.0.0.1:7890" -c "https.proxy=http://127.0.0.1:7890" push
```

推送前必做隐私扫描（应为 0 命中）：

```bash
grep -rn "<PID>\|179\.80\.\|<USER>\|43\.142\." . --exclude-dir=.git
```

---

## 7. 踩过的坑（照着这份别再踩）

1. **guid 必须走公式**：`AZUR_HERO_SHAPE=real`。legacy 的 1000 会让客户端找不到英雄模型，
   整条 `CreateFormationEntity` 链断掉。
2. **`HeroItemInfo.wguid` 是 uint32**。塞 64 位 guid 会让整包 protobuf 解不开，
   表象是 `UnPackPacket failed, msg=5001` + 登录超时 + 「连接失败」。
3. **`9103` 的 `cmd` 必须是 256（或 49）**，不是 0。
   依据：参考实现 `WORLD_MAP_CMD_ENTER = 256`，且实测 0 会让客户端抛 NRE、加载条退到 0%。
   （曾经误以为 Lua 里的 `WMCT_ENTER = 0` 是答案——那是把层级搞错了，
   `9103` 先由 C# 的 `SceneService:EnterSceneInternal` 消费。）
4. **进场批次不能精简到 17 条**。按官方新号抓包精简成 17 条后，
   100 和 251 全部 `LoadSceneTask` 超时；恢复 23~25 条后 102 才能 `SceneReady`。
5. **`MapVisitInfo`/空 payload 不是"空字段"**。proto3 里省略 = 不存在，
   客户端 Lua `pairs(nil)` 会中断 `ReceiveNetMsg` 队列，表现为"连接像死了一样"。
6. **两次样本不足以归纳因果**。曾从两次抓包得出"9596 之前必须先发 6102+6517"，
   六次样本一对照就被推翻。
7. **有官方成功日志时，逐标记对比胜过一切推理**。今天的突破就是这么发现的。
8. **客户端 Lua 是权威契约**，但要注意它是**哪一层**的消费者（见坑 3）。

---

## 8. 操作纪律

* 每次改完服务端：`taskkill` 掉占 2001 的进程 → 重启 → 确认 `netstat` 有监听
* 每次让用户测之前，先说清楚**看哪几个 `grep -c`**
* `AZUR_MAP_CMD`、`AZUR_SPAWN_Y`、`AZUR_ENTRY_OBJS` 都是调试开关，改完要记录
* 抓包前先删 `configs/official_target.json`（否则会用旧 gate IP）
* 改 hosts 必须管理员权限，脚本已自带提权
