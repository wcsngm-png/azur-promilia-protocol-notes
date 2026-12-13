# Azur Promilia · 协议研究笔记 / Protocol Research Notes

`https://github.com/wcsngm-png/azur-promilia-protocol-notes`

> 一个关于《蓝色星原：旅谣》(Azur Promilia) 客户端与服务端通信协议的**逆向分析记录**，
> 以及配套的抓包分析工具与实验性 Python 服务端源码（`server/`）。**不含**任何游戏资产、数据表、密钥、抓包文件或真实账号数据。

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

**最新进展（2026-12-13 更新）**：协议层、登录进图、大世界核心探索与战斗、养成、抽卡、商店、活动及常驻委托副本均已打通基本闭环（详见 [`docs/16-1213-progress.md`](docs/16-1213-progress.md)）。

### ✅ 可用功能

1. **大世界传送与解锁**：区域地图解锁、传送点/星脉节点激活与传送回血脱战
2. **大世界战斗与 BOSS 战**：野怪/随机生态群落/世界 BOSS 刷出、仇恨 AI、多阶段血条切换与击杀掉落
3. **解谜小游戏与大世界建造**：大世界多阶段宝箱、谜题互动与建造相关交互
4. **养成系统**：角色升级/突破/星赐/定弦、奇波升级/注能/进化/轮盘/坐骑/零食袋、武器与饰品养成穿戴
5. **捕获奇波**：大世界星结卡捉宠、捕捉概率与官方本名显示
6. **活跃度、常驻奖励与通行证系统**：日常/周常活跃度、档位宝箱、星之旅录、成就、邮箱与游记通行证
7. **大部分商店购买**：NPC 商店、常驻商城商品与皮肤/装扮同步穿戴
8. **抽卡系统**：全卡池抽卡、保底/定轨、重复命座碎片与星辉星尘副产物入账
9. **委托、副本与入门训练**：主线委托、日常材料本、往厄残影周本与角色试用/入门训练关
10. **个人资料与辅助功能**：改名、设置生日、自定义立牌、主角捏脸与装扮、拍照滤镜与 3D 场景展示等

### 🛠️ 正在计划中

1. **持续修补现有功能中的细节 BUG 与边界异常**
2. **虚拟 AI 联机队友（Bot）**：支持多人副本/共斗自动匹配内置随机角色 Bot 协同作战
3. **奇波对决**：奇波对决中心玩法与结算闭环
4. **家园系统**：种田、生产、牧场、料理与订单等家园核心玩法
5. **剧情与任务**：主线/支线任务链与剧情演出推进
6. **完整活动系统**：补全更多周期与限时活动玩法
7. **可视化 GM 面板**：更易用的本地调试与数据管理界面

---

### 成果截图 / Screenshots（2026-12-12 实机展示）

![大世界实机画面](images/screenshot-world-1212.jpg)

*大世界骑乘奇波坐骑实机画面：编队、任务、动作交互、坐骑轮盘与血条正常渲染。*

<details><summary>更多界面截图（角色养成 / 抽卡 / 商城，点击展开）</summary>

#### 角色面板与装备养成
![角色数据面板](images/screenshot-hero-1212.jpg)

#### 观测（抽卡）系统
![抽卡界面](images/screenshot-gacha-1212.jpg)

#### 商城与角色装扮
![商城页面](images/screenshot-mall-1212.jpg)

</details>

> 截图已对左下角 UID / 延迟数值打码；画面美术版权归《蓝色星原：旅谣》权利方所有，仅作研究进度说明，**非商业用途**，
> 如权利人要求将立即删除。详见 [`images/README.md`](images/README.md)。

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
│   ├── 15-1206-progress.md        2026-12-06：从「进得去」到「能操作」
│   └── 16-1213-progress.md        ★ 2026-12-13：大世界游玩、养成/抽卡/活动与委托副本闭环
├── server/                        实验性 Python 协议服务端源码与单测（不含数据表、密钥与存档）
│   ├── kcp.py / gate_crypto.py / pbcodec.py / pbguard.py / schema.py
│   ├── kcp_replay.py / content.py / playerpack.py / save_store.py
│   ├── world_combat.py / world_interact_sys.py / world_meta_sys.py
│   ├── pet_catch.py / pet_grow_sys.py / equip_sys.py / gacha_sys.py
│   ├── shop_mail_sys.py / activity_sys.py / profile_social_sys.py / entrust_sys.py
│   └── run_tests.py / test_pbcodec.py / test_gate2.py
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

* `server/`、`tools/` 与文档中的代码片段：**MIT**
* `docs/` 文字：**CC BY-NC 4.0**（署名 - 非商业性使用）
* 文中引用的第三方项目版权归其作者，遵循各自许可证（LurukaPS 为 AGPL-3.0）

---

## 联系 / Contact

发现问题或有更好的解法，欢迎开 Issue。
若是权利人认为本项目内容不当，请通过 Issue 说明，**核实后立即删除**。
