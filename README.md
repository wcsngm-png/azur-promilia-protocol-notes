# Azur Promilia · 协议研究笔记 / Protocol Research Notes

`https://github.com/wcsngm-png/azur-promilia-protocol-notes`

> 一个关于《蓝色星原：旅谣》(Azur Promilia) 客户端与服务端通信协议的**逆向分析记录**，
> 以及配套的抓包分析工具。**不是**可用的私服，**不含**任何游戏资产或数据表。

---

## 免责声明 / Disclaimer

本项目是**个人学习与技术研究**的产物，仅用于：

* 学习网络协议逆向分析、密码学工程、Unity/IL2CPP 应用的通信结构；
* 研究抓包方法论与数据完整性验证；
* 与同好交流分析方法。

**本项目：**

* **不提供**任何游戏客户端、游戏资源、数据表、可执行文件或抓包文件；
* `images/` 下少量客户端运行截图仅用于说明研究进度，版权归权利人所有，**非商业用途**，可应要求删除；
* **不提供**绕过任何身份验证、付费、或反作弊机制的手段；
* **不包含**任何真实玩家的账号信息（所有示例中的 id、token、签名均为占位符）；
* **无任何盈利行为**：无广告、无赞助、无付费内容、无捐赠入口。

**版权声明：** 本项目中的文字与代码均为自行撰写/实现。文中引用的第三方项目
（如 LurukaPS、AzurPromiliaData 等）仅作事实性引用与致谢，其版权归各自作者所有，
并遵循各自的许可证。若本项目内容**无意侵犯**了任何权利人的权益，请通过 Issue 联系，
**核实后将立即删除相关内容**。

**使用风险自负。** 本项目不鼓励、不建议将任何结论用于线上服务或违反游戏服务条款的场景。

### 关于作者能力边界

**本人不从事相关行业工作**，没有网络协议逆向、游戏服务端、密码学工程方面的专业背景。
本项目全部内容是在 AI 大模型辅助下完成的：

* 反汇编结论来自对工具输出的解读 + 反复的实验验证；
* 每一处"已验证"都有抓包或日志作为证据（文档里标注了判据）；
* 但**未经验证的部分可能存在理解偏差**。

因此：**若有专业性问题，可能无法准确回复**。如果你的判断与本项目结论冲突，
请优先相信你自己的证据 —— 本项目最希望收到的就是"你这里理解错了，实际是 X"这样的反馈。

---

## 借鉴与研究来源 / Prior Art

本笔记的若干结论来自与下列开源项目的交叉验证，在此致谢：

| 项目 | 我们用它做了什么 | 许可 |
|---|---|---|
| [dmlgzs/LurukaPS](https://github.com/dmlgzs/LurukaPS) | 服务端行为参照：`WORLD_MAP_CMD_ENTER=256`、`world_borthpos` 的用法、`WorldPoint` 的准入判定、`system_unlock` 的语义 | AGPL-3.0 |
| [PotRooms/AzurPromiliaData](https://github.com/PotRooms/AzurPromiliaData) | 客户端 Lua 逻辑（作为"客户端契约"的权威来源） | 见其仓库 |
| [X-Zero-L/AzurPromiliaData](https://github.com/X-Zero-L/AzurPromiliaData) | 从官方客户端解包的游戏数据表（**本仓库不附带**） | 见其仓库 |
| [PackageInstaller/DataTable](https://github.com/PackageInstaller/DataTable) | 部分游戏的解包数据（`game/AzurPromilia` 分支已下线） | 见其仓库 |

**本仓库不包含上述项目的任何代码或数据**，仅在文档中引用其公开结论并标注出处。

---

## 当前进度 / Status

目标：让**真实客户端**（`P3_CN_OB1.0-Client-PC-Release_51.139`）连上自建服务端并进入大世界。

| 环节 | 状态 | 说明 |
|---|---|---|
| 传输层（KCP over UDP 2001） | ✅ 已验证 | 与官方抓包逐字节比对 |
| 帧格式（25B 头 + weak-XOR / Gate GCM） | ✅ 已验证 | 见 `docs/01-wire-format.md` |
| 握手（X25519 + HKDF + transcript） | ✅ 已验证 | 见 `docs/02-handshake.md` |
| 登录序列（1001 / 5014 / 5011 / 5001） | ✅ 已验证 | 见 `docs/03-login-sequence.md` |
| 进场批次（`C2S 9100` 之后的 S2C） | ✅ 已验证 | 顺序与条数对齐官方新号抓包 |
| 客户端场景加载 | ✅ 已打通 | 需进序章图 102；`SceneReady` 稳定出现 |
| **玩家实体创建** | ✅ **已打通** | **根因是 hero guid 被写死成 1000**，见 `docs/12` |
| 地形 / 落地 | ✅ 已打通 | 坐标是 **sint32（ZigZag）**，需要发预编码值；见 `docs/14` 坑 2 |
| 请求/应答闭环（seq） | ✅ 已打通 | 应答必须带回请求的 `seqNo`，否则所有回调不触发；见 `docs/14` 坑 3 |
| 角色可操作（走动 / 跳跃） | ✅ 已打通 | 输入解锁的前置是 seq 闭环 + 引导态关闭；见 `docs/15` |
| 序章教学怪 / 剧情触发 | ❌ **当前卡点** | `worldmap` 里 `spawner.basicType==1` 才是战斗单位；实体广播参数仍在验证 |

**一句话现状（2026-12-06 更新）：协议层、登录、场景加载、玩家实体、地形落地、输入解锁全部打通 —— 角色能站在大世界里走动、跳跃、看到真实任务栏与血条。**

### 成果截图 / Screenshots（2026-12-06）

![world](images/screenshot-world-1206.jpg)

*角色已经站在序章场景里：地形正常、可走动、左侧是**真实任务名**（不再是占位串）、技能栏与血条渲染正常。*

<details><summary>主界面 / 角色页（点击展开）</summary>

![menu](images/screenshot-journey-1206.jpg)

</details>

> 截图已对 UID / 延迟数值打码；画面美术版权归《蓝色星原：旅谣》权利方所有，仅作研究进度说明，**非商业用途**，
> 如权利人要求将立即删除。详见 [`images/README.md`](images/README.md)。

**当前卡点：序章教学怪不出现（空气墙不开、CG 不播），普攻/格挡无效，客户端始终不发 `10705`（世界模拟未启动）。** 详见 [`docs/15`](docs/15-1206-progress.md)。

### 已确认的根因（2026-12-05）

`playerpack.py` 里 `HERO_SHAPE` 默认 `legacy`，把英雄 guid 写死成 `GUID_BASE = 1000`。
真实公式是：

```
guid = (1 << 56) | (conf_id << 32) | account_id
```

guid 不对，客户端查不到英雄模型 → `CreateFormationEntity` / `CreateAvatarHero` 从不执行
→ `SetMainControl` 拿到空实体 → 抛 `ESetMainControl`。修正后这几条全部正常。

> 附带一个坑：`HeroItemInfo.wguid` 是 **uint32**，把 64 位 guid 塞进去会让整包 protobuf
> 解码失败，表象是 `UnPackPacket failed` / 登录超时 / "连接失败"。

详见 [`docs/12-world-entry-guid-rootcause.md`](docs/12-world-entry-guid-rootcause.md)。

### 我们没解决的问题（欢迎指教）

* **`9105 WorldMapPointSync` 下发的出生点列表是错的**：现在只发 `u32s: [100]`，
  而进的是地图 102（正确点是 `10201/10203/...`）。`SafePosition:Birth` 探测失败与此高度相关；
* 缺失的消息族：`CSProtoTaskSync`（左上角任务栏占位串就是这个）、`CampaignInfoSync`、
  `TrialDatas`、`PlayableSync`、`CurMultiCampaignInfoSync`；
* `SafePosition:Birth` 的向下探测范围与层遮罩；
* 大世界图 100 的 `LoadSceneTask` 为何停在 `0.1106936`（序章图 102 可以走完）。

详见 [`docs/06-open-questions.md`](docs/06-open-questions.md)。

---

## 仓库内容 / What is in here

```
.
├── docs/
│   ├── 00-summary.md              ★ 先读这个：全景 + 当前进度 + 踩过的坑
│   ├── 01-wire-format.md          帧格式：25 字节头、flag 语义、弱混淆、Gate GCM
│   ├── 02-handshake.md            X25519 + HKDF-SHA256 + 94 字节 transcript 布局
│   ├── 03-login-sequence.md       官服实测的登录引导序列（pre-5001 80 帧 + 进场 19 帧）
│   ├── 04-capture-methodology.md  怎么抓、怎么判断抓包可不可信
│   ├── 05-dead-ends.md            ★ 走过的死路与错误假设（含 ACE 不是卡点）
│   ├── 06-open-questions.md       ★ 当前卡点，寻求帮助
│   ├── 07-message-ids.md          消息 id 速查（本项目覆盖到的 105 条）
│   ├── 08-key-messages.md         关键消息的字段布局（必须自己构造的那些）
│   ├── 09-repro-setup.md          复现环境：怎么让客户端连上本地服务端
│   ├── 10-client-flow-methods.md  ★ IL2CPP metadata 解析 + 卡住的那个任务类的方法名
│   ├── 14-protocol-pitfalls.md    ★ 协议对齐最容易踩的七个坑（wire type / seq / 帧大小 / 属性缩放）
│   └── 15-1206-progress.md        2026-12-06：从「进得去」到「能操作」
├── tools/
│   ├── kcp_analyze.mjs            pcapng → KCP → 应用帧，含抓包完整性判定
│   ├── log_digest.py              客户端 Player.log → 事件时间线
│   └── res_manifest.py            YOO AssetBundle 清单（*.bytes）解析
├── data/
│   ├── seq-login-pre5001.json     官服实测：S2C 5001 之前的 80 帧（mid + 帧长）
│   └── seq-enter-batch.json       官服实测：C2S 9100 之后 2 秒内的 S2C 帧
└── configs/
    └── wire-key.json.README       弱混淆密钥的获取方式（**密钥本身不随仓库分发**）
```

### 明确**不**包含

*游戏客户端、任何 `.dll` / `.exe`、任何 `.pcap` / `.etl` 抓包、
任何解包出来的游戏数据表、任何真实账号信息。*

---

## 工具用法 / Usage

### 1. 抓包分析

```bash
node tools/kcp_analyze.mjs <run.pcapng> [输出目录] [用于对比的 pcapng]
```

输出：UDP 五元组、按会话（远端 IP + KCP conv）拆分、**Gate GCM 序号缺口**、
抓包完整性判定、按 mid 汇总、`timeline.csv`、`s2c_order.json`、逐帧原始载荷。

核心技巧：**Gate GCM 帧体 `[25:33]` 是服务端单调递增的封包计数**，
所以"抓到多少帧 / 服务端封了多少帧"是可以精确算出来的 —— 这让"官方抓包"
从"大概对"变成"可量化可信"。详见 `docs/04-capture-methodology.md`。

### 2. 客户端日志摘要

```bash
python tools/log_digest.py [Player.log]
```

把几十万行的 `Player.log` 压成一条事件时间线（登录 / 进场 / 场景 / 断线），
并列出最后一次 `InitGame` 之后的前 25 条不同错误 + 重复次数 Top10。

### 3. Bundle 清单解析

```bash
python tools/res_manifest.py list  [清单路径]
python tools/res_manifest.py find  <关键词> [清单路径]
```

解析 YOO `PackageManifest`（magic `0x594F4F`，版本 2.3.1），
列出 pack / bundle / 加密标志 / 文件偏移。

---

## 环境 / Requirements

* Node.js ≥ 18（`kcp_analyze.mjs`）
* Python ≥ 3.8（`log_digest.py` / `res_manifest.py`，无第三方依赖）
* 弱混淆需要一份 `configs/wire-key.json`，获取方式见 `configs/wire-key.json.README`

---

## 许可 / License

* `tools/` 与文档中的代码片段：**MIT**
* `docs/` 文字：**CC BY-NC 4.0**（署名 - 非商业性使用）
* 文中引用的第三方项目版权归其作者，遵循各自许可证（LurukaPS 为 AGPL-3.0）

---

## 联系 / Contact

发现问题或有更好的解法，欢迎开 Issue。
若是权利人认为本项目内容不当，请通过 Issue 说明，**核实后立即删除**。
