# 16 · 2026-12-13 阶段进展：大世界完整游玩、养成/抽卡/商店/活动与委托副本闭环

自 2026-12-06 打通「进入大世界与角色操作」之后，一周内持续按**协议对齐 → 分模块渐进接入 → 实机验证与回归**的节奏，将本地实验性 Python 服务端从「仅能空跑」推进至覆盖大世界核心探索、战斗、养成、抽卡、活动与常驻副本的可游玩基线（源码位于本仓库 `server/`，不含任何游戏资产、数据表、密钥与真实玩家存档）。

---

## 一、关键协议与工程突破（踩坑纪要）

1. **KCP 可靠交付与乱序丢包根治**
   - 修复会话中途乱序段错误快进 `rcv_nxt` 的缺陷，以及 `kcp.py` 重复段覆盖 `rcv_buf` 与分片倒计数 `frg` 越界问题；解决高频战斗中 `10705` 偶发丢包导致的客户端残余伤害预测泄露（表现为野怪在随机血量百分比锁死）。
2. **Protobuf 线格式精细对齐（`pbcodec.py` / `pbguard.py`）**
   - 补齐未解析短名枚举按 `wt=0` varint 编码、packed repeated 解码，以及 C# proto2 `Nullable<T>` 关键零值字段保留（`hero_star=0`、`obj_index=0`、`surprise_type=0`、`pity_count=0` 等），彻底解决角色定弦卡节点、抽卡保底/惊喜演出与战斗血条异常。
   - 确认 `HurtInfo.hp_change` / `real_damage` 与 `Position.x/y/z` 均为 `sint32` ZigZag 编码；`10705` 伤害结算须按 32 位 ZigZag 解码。
3. **大世界战斗、仇恨状态机与多阶段 BOSS**
   - 完整实现 `11234/11237` AOI 刷怪、`10009/10010` 血量与多阶段切血、`10805~10809` 仇恨图同步与传送点回血脱战。
   - 关键修正：① 副本敌群遵循 `levelPolicy == 3`（查 `world_difficulty_obj_level`）与 `dungeon.difficultIndex` / `dungeon_multi_index` 单精度 float32 缩放公式，解决刷怪残血；② 单怪阵亡不发 `10805/10806(inc=False)`，仅在整组全灭时防重推一次 `10807`，根治大世界与副本中途脱战。
4. **F3 委托、常驻副本与多幕教学关**
   - 新增 `server/entrust_sys.py`，打通主线委托、日常材料本、周本（货币 `104` 周常次数 + 体力 `3`）及入门训练/角色试用关全闭环。
   - 关键修正：`world_borthpos` 出生点列为 `borthPoint`；`WorldMapPlayer` 主键为 `player_id`；`11055 SceneModeChange` 须映射 `scene_mode.id`；`5987 -> 5988` 切换临时试用编队；多幕角色试用关第一幕 `9507` 保持 `status=2` 且将已清敌群标 `complete=True`，确保蓝光传送阵正常切入下一幕。
5. **个人资料、自定义装扮与存档安全**
   - 新增 `server/profile_social_sys.py` 覆盖改名、生日、签名、立牌、称号、主角捏脸/时装预设、拍照滤镜与场景展示；`server/save_store.py` 持久化本地进度并在副本中落盘时自动回写大世界安全坐标，避免重启卡死。

---

## 二、开源范围与免责提醒

- 本仓库 `server/` 仅包含自行编写的 Python 服务端代码与单元测试，**不包含**游戏客户端、任何解包数据表、本地化文本、`configs/wire-key.json` 密钥、抓包文件或真实账号存档。
- 如需本地运行或测试，请自行依据 `configs/wire-key.json.README` 准备配置，并通过环境变量指定本地数据表目录。
