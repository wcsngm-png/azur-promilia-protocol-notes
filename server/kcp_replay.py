# -*- coding: utf-8 -*-
"""KCP 回放式服务端：监听 UDP 2001，收到请求后按 message id 回放抓包里的 S2C 原始字节。

不依赖 body 解密：应用层头 [u32 BE total][u8 flag][u16 BE id] 是明文，足以路由。
"""
import json, os, socket, struct, sys, time, collections
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kcp

ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
LIB_PATH = os.path.join(ROOT, 'out', 'replay', 's2c_lib.json')
MSS = 1176
AUTO_HANDSHAKE = False
SESSION = {}
CMDSWEEP = [0]
def build_group_mgrs(hero_guid):
    """group_mgrs：对齐 LurukaPS —— 10 个编队 x 3 槽位，第 1 队 control 指向主控英雄 guid"""
    return playerpack.group_mgrs(hero_guid) if 'playerpack' in globals() else [
        {'groups': [{'id': 1,
                     'heros': [{'hero_id': hero_guid, 'pet_id': 0},
                               {'hero_id': 0, 'pet_id': 0},
                               {'hero_id': 0, 'pet_id': 0}],
                     'control': hero_guid}],
         'cur_group': 1, 'type': 1, 'last_group': 0}]

HERO_IDS = [107001]
HERO_IDX = [0]
SIG = int(os.environ.get('AZUR_SIGN', '0') or '0', 0)
VARIANT_IDX = [0]

# ---- 应用层构造（用于合成真实回包）----
import schema
import filler
import content
import pushpack
import loginpack
import pbcodec
import playerpack
import prelogin
import save_store
import equip_sys
import world_combat
import pet_catch
import gacha_sys
import world_interact_sys
import pet_grow_sys
import world_meta_sys
import shop_mail_sys
import activity_sys
import profile_social_sys
import entrust_sys


# ===== B 类：请求消息 =====
_B1_IDS = set()   # 有响应，走通用应答
_B2_IDS = set()   # 无响应，静默吞掉
try:
    _p = pushpack.plan()
    _B1_IDS = {x['id'] for x in _p.get('B1', [])}
    _B2_IDS = {x['id'] for x in _p.get('B2', [])}
except Exception:
    pass

# [FIX-2] 玩家主控实体 guid：必须与 heros_info.heros[].guid 和 group_mgrs.control 一致，
# 否则 FormationComponent.CheckFormationReady 找不到实体 -> playerId未正确同步
_MY_GUID = 1000

# 9100 之前允许出站的 mid：基础握手 + 官服登录序列 + 5001 之后紧跟的几条
# [FIX-98] 把 10006 放进闸门白名单：官方在登录阶段（5001 前后）就下发 10006×11，
#   全部早于 9100/9103（timeline.csv 实测）。参考实现注释：CheckHeroData 按真实 GUID 缓存，
#   且发生在"地图实体装配之前"。所以我们也要在 5001 应答后立刻补一条，不能被闸门挡掉。
_GATE_BASE = set([1001, 5011, 5014, 5015, 5001, 503, 504, 9871, 5200, 10006]) | prelogin.allow_set()

WORLD_STATE = {'map_id': 100, 'client_loaded': False, 'loaded_at': None,
               'transition': None}
# [FIX-105] 之前 WORLD_STATE['map_id'] 写死 100，AZUR_MAP_ID=102 根本没生效 ——
#   于是进场批次/9103/11064 全按 100 的内容发，出生点却按 102 算，整轮对不上。
try:
    import os as _os0
    # [FIX-107] 回退：AZUR_MAP_ID 只管"出生点取自哪张表"，世界内容仍跟客户端实际地图走。
    #   12-06 能正常站立的组合就是 WORLD=100 + 出生点取 10201，改成 102 反而立刻倒地。
    WORLD_STATE['map_id'] = int(_os0.environ.get('AZUR_WORLD_MAP_ID', '100') or 100)
except Exception:
    pass
import gate_crypto

# ===== 登录推送包开关（代码常量，避免环境变量不生效）=====
LOGIN_PUSH_ENABLE = False     # 总开关
LOGIN_PUSH_IDS = [6518]      # 只推这些 id；None = 全推

_WIRE_KEY = json.load(open(os.path.join(ROOT, 'refs', 'dmlgzs__LurukaPS', 'configs', 'wire-key.json'), encoding='utf-8'))

def weak_xor(buf, off):
    n = len(_WIRE_KEY)
    return bytes(b ^ _WIRE_KEY[(off + i) % n] for i, b in enumerate(buf))

RC4_KEY = bytes(range(16))          # 我们自己定的会话密钥（会下发给客户端）

def rc4(data, key, start=0):
    box = list(range(256)); j = 0
    for i in range(256):
        j = (j + box[i] + key[i % len(key)]) & 255
        box[i], box[j] = box[j], box[i]
    i = j = 0
    out = bytearray(data)
    for p in range(start, len(out)):
        i = (i + 1) & 255; j = (j + box[i]) & 255
        box[i], box[j] = box[j], box[i]
        out[p] ^= box[(box[i] + box[j]) & 255]
    return bytes(out)

HEADER_LEN = 25

def decompress_lz4(data, max_output=4 * 1024 * 1024):
    """[R22] 解压 OB1.0 CompressUtility.DecompressLZ4 裸 LZ4 块（对齐 LurukaPS compression.js）。
    当 C2S 帧 flag & 1 为 1（常见于 flag=5 的大包 10705/11234）时，GCM 解密输出是裸 LZ4 压缩块。
    """
    n = len(data)
    out = bytearray()
    ip = 0
    while ip < n:
        token = data[ip]
        ip += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                if ip >= n:
                    raise ValueError('truncated lz4 literal length')
                b = data[ip]
                ip += 1
                lit_len += b
                if lit_len > max_output:
                    raise ValueError('lz4 literal limit')
                if b != 255:
                    break
        if ip + lit_len > n or len(out) + lit_len > max_output:
            raise ValueError('invalid lz4 literals')
        out.extend(data[ip:ip + lit_len])
        ip += lit_len
        if ip >= n:
            break
        if ip + 2 > n:
            raise ValueError('truncated lz4 offset')
        offset = data[ip] | (data[ip + 1] << 8)
        ip += 2
        if offset == 0 or offset > len(out):
            raise ValueError('invalid lz4 offset')
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                if ip >= n:
                    raise ValueError('truncated lz4 match length')
                b = data[ip]
                ip += 1
                match_len += b
                if len(out) + match_len > max_output:
                    raise ValueError('lz4 match limit')
                if b != 255:
                    break
        if len(out) + match_len > max_output:
            raise ValueError('lz4 output limit')
        # 必须逐字节拷贝以正确处理重叠回溯（offset < match_len）
        base = len(out) - offset
        for i in range(match_len):
            out.append(out[base + i])
    return bytes(out)


def gcm_open(frame, material):
    """用 material(20B: key16+prefix4) 解一帧 AES-GCM；返回明文或 None"""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        key, prefix = material[:16], material[16:20]
        seq = int.from_bytes(frame[25:33], 'big')
        return AESGCM(key).decrypt(prefix + seq.to_bytes(8, 'big'), frame[33:], frame[:33])
    except Exception:
        return None

def pb_walk(buf):
    """正确的 protobuf 遍历（支持多字节 tag），返回 {field: value}"""
    def varint(b, i):
        v = 0; sh = 0
        while i < len(b):
            c = b[i]; i += 1; v |= (c & 0x7f) << sh; sh += 7
            if not (c & 0x80): return v, i
        return v, i
    out = {}; i = 0
    while i < len(buf):
        tag, i = varint(buf, i)
        f, wt = tag >> 3, tag & 7
        if f == 0: break
        if wt == 0:
            v, i = varint(buf, i); out[f] = v
        elif wt == 2:
            ln, i = varint(buf, i); out[f] = buf[i:i+ln]; i += ln
        elif wt == 5: i += 4
        elif wt == 1: i += 8
        else: break
    return out          # [size4][flag1][id2][error2][seq4][pushSeq4][sign8]（实测）

def _weak_from7(buf, total):
    """S2C/C2S 通用：从 offset 7（id 之后）开始用 key[(total//3 + i) % 127] 混淆"""
    K = total // 3
    out = bytearray(buf)
    for i in range(7, len(out)):
        out[i] ^= WIRE_KEY[(K + (i - 7)) % len(WIRE_KEY)]
    return bytes(out)

WIRE_KEY = bytes(__import__('json').load(open(os.path.join(ROOT, 'refs', 'dmlgzs__LurukaPS', 'configs', 'wire-key.json'), encoding='utf-8')))

#: [FIX-82] 最近一条客户端请求的 seq / pushSeq。AZUR_ECHO_SEQ=1 时回包复用它们
#:   （参考实现 LurukaPS 的 packet() 每条应答都带 {seq: frame.seq, pushSeq: frame.pushSeq}）
LAST_REQ = {'seq': 0, 'push': 0}

#: [P0-1] 进场批次暂存区。AZUR_ENTRY_MODE=push 时，9100 分支不再把这 19~25 条塞进应答，
#:   而是存到这里，由 on_message 在 9100 处理完之后按 AZUR_PUSH_GAP_MS 逐帧拨出去
#:   （官服实测：C2S 9100 无对应应答，29ms 后起一串 seq=0 的 push，见 docs/131 §0）
ENTRY_PUSH = []

#: [P0-1b] 官服"只收不回"的 id 清单（10106 帧统计：C2S 有、S2C 恒 0）。
#:   我们对任何 flag&4 的未处理消息都回一个空帧 —— 等于给每条请求都塞了个空答复，
#:   客户端拿到结构不对的答复会走错分支（docs/130 的教训）。AZUR_SILENT 给这批 id 静音。
SILENT_IDS = set(int(x) for x in
                 (os.environ.get('AZUR_SILENT', '') or '').replace(' ', '').split(',')
                 if x.isdigit())
if str(os.environ.get('AZUR_WORLD_COMBAT', '1')).strip() not in ('0', '', 'false', 'False'):
    SILENT_IDS.discard(11237)
# [R12/R13/R15/R16/R18/R20] 官服绝不直接回同 mid 空包的单向战斗/世界事件（OB schema、LurukaPS 及 docs/138 抓包均证实 S2C=0）
# 注意：10705/11100/11102/11073/9101 不放进入口 SILENT_IDS，确保先走解码埋点/战斗结算/位置嗅探再静默。
NO_EMPTY_REPLY_IDS = frozenset((
    10705, 10726, 10731, 10754, 11100, 11102, 11104, 11106, 11108, 11110, 11112, 11121, 11122, 11150, 11904,
    11231, 11232, 11233, 11229, 11218, 10798, 10753, 11271,
    11059, 11061, 11073, 9101, 9150, 11237,
))


# ===== [R15/R16/R19] 编队/英雄/奇波/背包/货币/坐骑/传送点 会话态与存档辅助函数 =====
def _persist(pid):
    save_store.save_world_state(pid, WORLD_STATE)


def _ensure_heroes(pid):
    pid = int(pid)
    save_store.load_world_state(pid, WORLD_STATE)
    if WORLD_STATE.get('heroes_pid') != pid or not WORLD_STATE.get('heroes'):
        WORLD_STATE['heroes'] = playerpack.hero_list(pid)
        WORLD_STATE['heroes_pid'] = pid
    # [R21] OB1.0 HeroData.Populate(HeroItemInfo) 把 heroGrade 读取挂在 ShouldSerializeHeroStar() 下，
    #   补齐旧存档里缺失的 hero_star/hero_grade 默认值，保证 5001 与 5008 必然在线上发出 tag 7。
    for _h in WORLD_STATE['heroes']:
        if isinstance(_h, dict):
            _h.setdefault('hero_star', 0)
            _h.setdefault('hero_grade', 0)
    return WORLD_STATE['heroes']


def _ensure_group_mgrs(pid):
    pid = int(pid)
    save_store.load_world_state(pid, WORLD_STATE)
    if WORLD_STATE.get('gmgrs_pid') != pid or not WORLD_STATE.get('group_mgrs'):
        WORLD_STATE['group_mgrs'] = playerpack.group_mgrs(playerpack.main_guid(pid))
        WORLD_STATE['gmgrs_pid'] = pid
    return WORLD_STATE['group_mgrs']


def _ensure_pets(pid):
    pid = int(pid)
    save_store.load_world_state(pid, WORLD_STATE)
    if not _env_on('AZUR_STARTER_PETS', '1'):
        return []
    if WORLD_STATE.get('pets_pid') != pid or WORLD_STATE.get('pets') is None:
        WORLD_STATE['pets'] = content.starter_pets(pid)
        WORLD_STATE['pets_pid'] = pid
    return WORLD_STATE['pets']


def _ensure_bag_and_currencies(pid):
    pid = int(pid)
    save_store.load_world_state(pid, WORLD_STATE)
    if WORLD_STATE.get('bag_pid') != pid or WORLD_STATE.get('bag_items') is None:
        _pd = playerpack.player_data(pid, name=b'Tester', sex=2)
        items = list((_pd.get('sbag_infos') or {}).get('items') or [])
        currs = {int(a['attr_id']): int(a['attr_val'])
                 for a in ((_pd.get('attr_infos') or {}).get('attrs') or [])}
        WORLD_STATE['bag_items'] = items
        WORLD_STATE['currencies'] = currs
        WORLD_STATE['next_item_guid'] = max([int(it.get('guid') or 0) for it in items] + [0]) + 1
        WORLD_STATE['bag_pid'] = pid
    elif 'next_item_guid' not in WORLD_STATE:
        items = WORLD_STATE.get('bag_items') or []
        WORLD_STATE['next_item_guid'] = max([int(it.get('guid') or 0) for it in items] + [0]) + 1
    if _env_on('AZUR_ENTRUST', '1'):
        entrust_sys.ensure_state(WORLD_STATE)
    return WORLD_STATE['bag_items'], WORLD_STATE['currencies']


def _grant_rewards_to_state(pid, rewards):
    """[R16/R19] 将奖励持久化写入背包(sbag_infos)或货币(attr_infos/basic_info)，返回 (bag_changed, changed_curr_ids)。"""
    items, currs = _ensure_bag_and_currencies(pid)
    bag_changed = False
    curr_ids = set()
    for r in (rewards or []):
        itype = int(r.get('itemtype') or 3)
        iid = int(r.get('itemid') or 0)
        inum = int(r.get('itemnum') or 0)
        if iid <= 0 or inum <= 0:
            continue
        if itype == 3:
            slot = next((it for it in items if int(it.get('itemid') or 0) == iid and not int(it.get('deadtime') or 0)), None)
            if slot is None:
                ng = int(WORLD_STATE.get('next_item_guid') or 1)
                WORLD_STATE['next_item_guid'] = ng + 1
                items.append({'guid': ng, 'itemid': iid, 'itemnum': inum, 'itemtype': 3})
            else:
                slot['itemnum'] = int(slot.get('itemnum') or 0) + inum
            bag_changed = True
        elif itype == 10:
            currs[iid] = int(currs.get(iid) or 0) + inum
            curr_ids.add(iid)
    return bag_changed, curr_ids


def _current_basic_info(pid, currs):
    bi = playerpack.basic_info(pid, name=b'Tester', sex=2)
    _ovr = playerpack._override() or {}
    for _k in ('lv', 'home_lv', 'exp'):
        if _k in _ovr:
            try:
                bi[_k] = int(_ovr[_k])
            except Exception:
                pass
    bi['diamond'] = int((currs or {}).get(1) or 0)
    bi['gold'] = int((currs or {}).get(2) or 0)
    profile_social_sys.apply_profile_to_basic_info(
        WORLD_STATE, bi, heroes=WORLD_STATE.get('heroes'), pets=WORLD_STATE.get('pets'))
    return bi


def _ensure_soulessences(pid):
    pid = int(pid)
    save_store.load_world_state(pid, WORLD_STATE)
    if not _env_on('AZUR_EQUIPMENT', '1'):
        return []
    if WORLD_STATE.get('souls_pid') != pid or WORLD_STATE.get('soulessences') is None:
        WORLD_STATE['soulessences'] = equip_sys.starter_soulessences()
        WORLD_STATE['souls_pid'] = pid
    return WORLD_STATE['soulessences']


def _ensure_ornaments(pid):
    pid = int(pid)
    save_store.load_world_state(pid, WORLD_STATE)
    if not _env_on('AZUR_EQUIPMENT', '1'):
        return []
    if WORLD_STATE.get('orns_pid') != pid or WORLD_STATE.get('ornaments') is None:
        WORLD_STATE['ornaments'] = equip_sys.starter_ornaments()
        WORLD_STATE['smelt_num'] = int(WORLD_STATE.get('smelt_num') or 0)
        WORLD_STATE['orns_pid'] = pid
    return WORLD_STATE['ornaments']


def _topup_equip_materials(pid):
    """[R20] 为已有旧存档(如 R19 存档)一次性补齐武器精炼石与饰品强化材料，不覆盖玩家进度。"""
    if not _env_on('AZUR_EQUIPMENT', '1') or WORLD_STATE.get('equip_mats_seeded'):
        return False
    items, _ = _ensure_bag_and_currencies(pid)
    valid_ci = {int(r['id']) for r in content.table('common_item') if isinstance(r, dict) and r.get('id') is not None}
    by_iid = {int(it.get('itemid') or 0): it for it in items if not int(it.get('deadtime') or 0)}
    changed = False
    for iid, need_qty in content.equipment_material_specs():
        if iid not in valid_ci or need_qty <= 0:
            continue
        slot = by_iid.get(iid)
        if slot is None:
            ng = int(WORLD_STATE.get('next_item_guid') or 1)
            WORLD_STATE['next_item_guid'] = ng + 1
            rec = {'guid': ng, 'itemid': int(iid), 'itemnum': int(need_qty), 'itemtype': 3}
            items.append(rec)
            by_iid[iid] = rec
            changed = True
        elif int(slot.get('itemnum') or 0) < int(need_qty):
            slot['itemnum'] = int(need_qty)
            changed = True
    WORLD_STATE['equip_mats_seeded'] = True
    return changed


def _topup_gacha_tickets(pid):
    """[R24] 为已有旧存档一次性补齐三种抽卡券(501000/501001/501002 各 500 张)，不覆盖玩家进度。"""
    if not _env_on('AZUR_GACHA', '1') or WORLD_STATE.get('gacha_tickets_seeded'):
        return False
    items, _ = _ensure_bag_and_currencies(pid)
    by_iid = {int(it.get('itemid') or 0): it for it in items if not int(it.get('deadtime') or 0)}
    changed = False
    for iid, need_qty in gacha_sys.GACHA_TICKET_SPECS:
        slot = by_iid.get(iid)
        if slot is None:
            ng = int(WORLD_STATE.get('next_item_guid') or 1)
            WORLD_STATE['next_item_guid'] = ng + 1
            rec = {'guid': ng, 'itemid': int(iid), 'itemnum': int(need_qty), 'itemtype': 3}
            items.append(rec)
            by_iid[iid] = rec
            changed = True
        elif int(slot.get('itemnum') or 0) < int(need_qty):
            slot['itemnum'] = int(need_qty)
            changed = True
    WORLD_STATE['gacha_tickets_seeded'] = True
    return changed


def _topup_r27_test_items(pid):
    """[R27] 一次性补齐大世界修复/建造材料与全档位星结卡（不覆盖玩家已有更高数量）。"""
    if WORLD_STATE.get('r27_mats_seeded'):
        return False
    items, _ = _ensure_bag_and_currencies(pid)
    by_iid = {int(it.get('itemid') or 0): it for it in items if not int(it.get('deadtime') or 0)}
    specs = [
        # 大世界修复(common_world_repair) & 采集建造(home_building_collection) 材料
        (300000, 500), (301000, 500), (303000, 500), (303001, 500), (317001, 500), (3100002, 500),
        # 全档位星结卡（1..9 级各 >=50 张 + 必中卡 1000091 >=10 张，便于对比测试捕获概率）
        (1000001, 50), (1000002, 50), (1000003, 50), (1000004, 50), (1000005, 50),
        (1000006, 50), (1000007, 50), (1000008, 50), (1000009, 50), (1000091, 10),
    ]
    changed = False
    for iid, need_qty in specs:
        slot = by_iid.get(iid)
        if slot is None:
            ng = int(WORLD_STATE.get('next_item_guid') or 1)
            WORLD_STATE['next_item_guid'] = ng + 1
            rec = {'guid': ng, 'itemid': int(iid), 'itemnum': int(need_qty), 'itemtype': 3}
            items.append(rec)
            by_iid[iid] = rec
            changed = True
        elif int(slot.get('itemnum') or 0) < int(need_qty):
            slot['itemnum'] = int(need_qty)
            changed = True
    WORLD_STATE['r27_mats_seeded'] = True
    return changed


def _ornament_sync_pb(pid, ornaments=None, removed=None, full=False):
    orns = _ensure_ornaments(pid) if ornaments is None else list(ornaments)
    smelt_num = int(WORLD_STATE.get('smelt_num') or 0)
    if full:
        return pbcodec.encode('protocal.cs.SCGetAllEquipOrnament', {
            'ornaments': orns,
            'smelt_num': smelt_num,
        })
    return pbcodec.encode('protocal.cs.SCUpdateOrnament', {
        'ornaments': orns,
        'guid': [int(x) for x in (removed or []) if int(x) > 0],
        'smelt_num': smelt_num,
    })


def _emit_player_deltas(pid, out, *, bag=False, heroes=None, basic=False, changed_currs=None,
                        changed_bag_ids=None, soulessences=None, del_souls=None):
    """[R19/R20] 分离且紧凑推送 5008，隔离 playerState.lua:263 syncAttrInfo 异常并避免单帧超 MTU。

    1) 先发不含 attr_infos 的紧凑 5008（含 heros_info / soulessence_infos / basic_info / 仅变动的 sbag_infos）；
    2) 若有实际变动的货币 ID，再单发仅含变动项的极简 attr_infos 5008 刷新 C# MyPlayerData 余额。
    """
    import pbguard as _pbg
    _k8 = (schema.DISPATCH.get(5008) or {}).get('rsp_key') or 'protocal.cs.PlayerData'
    items, currs = _ensure_bag_and_currencies(pid)
    curr_ids = sorted({int(x) for x in (changed_currs or []) if int(x) > 0})
    bag_id_set = {int(x) for x in (changed_bag_ids or []) if int(x) > 0}
    delta1 = {}
    if basic or (1 in curr_ids) or (2 in curr_ids):
        delta1['basic_info'] = _current_basic_info(pid, currs)
    if heroes is not None:
        delta1['heros_info'] = {'heros': list(heroes)}
    if soulessences is not None or del_souls:
        se_obj = {'soulessences': list(soulessences or [])}
        if del_souls:
            se_obj['del_pos'] = [int(x) for x in del_souls if int(x) > 0]
        delta1['soulessence_infos'] = se_obj
    if bag:
        if bag_id_set:
            sub_items = [it for it in items if int(it.get('itemid') or 0) in bag_id_set]
            if sub_items:
                delta1['sbag_infos'] = {'items': sub_items}
        else:
            delta1['sbag_infos'] = {'items': items}
    if delta1:
        out.append((5008, pbcodec.encode(_k8, _pbg.prune(delta1, _k8))))
    if bag:
        WORLD_STATE['bag_items'] = [it for it in items if int(it.get('itemnum') or 0) > 0]
    if curr_ids:
        sub_currs = {cid: int(currs.get(cid) or 0) for cid in curr_ids}
        delta2 = {'attr_infos': content.attr_infos_payload(sub_currs)}
        out.append((5008, pbcodec.encode(_k8, _pbg.prune(delta2, _k8))))


def _encode_bag_currency_delta(pid, bag_changed=True, curr_changed=True):
    items, currs = _ensure_bag_and_currencies(pid)
    delta = {}
    if bag_changed:
        delta['sbag_infos'] = {'items': items}
    if curr_changed:
        delta['basic_info'] = _current_basic_info(pid, currs)
        if isinstance(curr_changed, (set, list, tuple)):
            sub = {int(c): int(currs.get(int(c)) or 0) for c in curr_changed if int(c) > 0}
            if sub:
                delta['attr_infos'] = content.attr_infos_payload(sub)
        else:
            delta['attr_infos'] = content.attr_infos_payload({k: currs[k] for k in (1, 2, 3) if k in currs})
    import pbguard as _pbg
    _k8 = (schema.DISPATCH.get(5008) or {}).get('rsp_key') or 'protocal.cs.PlayerData'
    return pbcodec.encode(_k8, _pbg.prune(delta, _k8))


def _ensure_mount_state(pid):
    pid = int(pid)
    if WORLD_STATE.get('mount_pid') != pid or not isinstance(WORLD_STATE.get('mount_state'), dict):
        ms = {}
        content.mount_info_payload(_ensure_pets(pid), ms)
        WORLD_STATE['mount_state'] = ms
        WORLD_STATE['mount_pid'] = pid
    return WORLD_STATE['mount_state']


def _ensure_roulettes(pid):
    """[R17] 奇波解谜轮盘(type=1)与道具轮盘(type=3)会话态（对齐 LurukaPS handlers/roulette.js）。"""
    pid = int(pid)
    if WORLD_STATE.get('roulettes_pid') != pid or not isinstance(WORLD_STATE.get('roulettes'), dict):
        WORLD_STATE['roulettes'] = {
            1: {'type': 1, 'guid': [0] * 9, 'pos': 0},
            3: {'type': 3, 'guid': [0] * 9, 'pos': 0},
        }
        WORLD_STATE['roulettes_pid'] = pid
    return WORLD_STATE['roulettes']


def _ensure_snack_bags(pid):
    """[R18] 奇波坐骑/角色零食袋会话态（对齐 LurukaPS snack-bags.js，修 PageMountSnackBag 添加不保存）。"""
    pid = int(pid)
    if WORLD_STATE.get('snack_pid') != pid or not isinstance(WORLD_STATE.get('snack_bags'), dict):
        WORLD_STATE['snack_bags'] = content.default_snack_bags()
        WORLD_STATE['snack_pid'] = pid
    return WORLD_STATE['snack_bags']


def _snack_bags_pb(pid):
    return pbcodec.encode('protocal.cs.AllSnackBagInfo', content.snack_bags_payload(_ensure_snack_bags(pid)))


def _ensure_pet_boxes(pid):
    pid = int(pid)
    if WORLD_STATE.get('pboxes_pid') != pid or not isinstance(WORLD_STATE.get('pet_boxes'), list):
        WORLD_STATE['pet_boxes'] = [{'id': 1, 'box_name': u'\u5947\u6ce2\u5c0f\u5c4b1'.encode('utf-8')}]
        WORLD_STATE['pboxes_pid'] = pid
    return WORLD_STATE['pet_boxes']


def _roulette_sync_pb(pid):
    rs = _ensure_roulettes(pid)
    pets = _ensure_pets(pid)
    owned_p = {int(p.get('guid') or 0) for p in pets}
    rows = []
    for rtype in sorted(rs.keys()):
        row = rs[rtype]
        guids = [int(g or 0) for g in (row.get('guid') or [])][:9]
        while len(guids) < 9:
            guids.append(0)
        if rtype == 1:
            guids = [g if (g == 0 or g in owned_p) else 0 for g in guids]
        rows.append({'type': int(rtype), 'guid': guids, 'pos': int(row.get('pos') or 0)})
    return pbcodec.encode('protocal.cs.AllRouletteInfo', {'roulettes': rows})


def _spend_costs_from_state(pid, costs):
    """[R17/R19] 扣减消耗（支持 itemtype=10 货币 与 itemtype=3 背包道具）。返回 (ok, bag_chg, changed_curr_ids)。"""
    items, currs = _ensure_bag_and_currencies(pid)
    # 先校验余额充足
    for c in (costs or []):
        ct = int(c.get('itemtype') or 0)
        cid = int(c.get('itemid') or 0)
        cnum = int(c.get('itemnum') or 0)
        if cnum <= 0:
            continue
        if ct == 10:
            if int(currs.get(cid) or 0) < cnum:
                return False, False, set()
        elif ct == 3:
            have = sum(int(it.get('itemnum') or 0) for it in items if int(it.get('itemid') or 0) == cid)
            if have < cnum:
                return False, False, set()
    bag_chg = False
    curr_ids = set()
    for c in (costs or []):
        ct = int(c.get('itemtype') or 0)
        cid = int(c.get('itemid') or 0)
        cnum = int(c.get('itemnum') or 0)
        if cnum <= 0:
            continue
        if ct == 10:
            currs[cid] = max(0, int(currs.get(cid) or 0) - cnum)
            curr_ids.add(cid)
        elif ct == 3:
            left = cnum
            for it in items:
                if int(it.get('itemid') or 0) == cid and left > 0:
                    take = min(left, int(it.get('itemnum') or 0))
                    it['itemnum'] = int(it.get('itemnum') or 0) - take
                    left -= take
            bag_chg = True
    # [R29] 自动累加体力消耗(11006)与金币/代币消费(15099)至活跃度/通行证
    if _env_on('AZUR_ACTIVITIES', '1'):
        for c in (costs or []):
            tp = int(c.get('itemtype') or 3)
            iid = int(c.get('itemid') or 0)
            num = int(c.get('itemnum') or 0)
            if num <= 0:
                continue
            if tp == 10 and iid == 11:
                activity_sys.record_activity_event(WORLD_STATE, 11006, num)
            elif tp == 10 and iid in (2, 10011):
                activity_sys.record_activity_event(WORLD_STATE, 15099, num)
    return True, bag_chg, curr_ids


def _emit_activity_progress(out, kind, delta=1):
    """[R29] 行为触发后记录活跃度/通行证计数并即时推 6601 + 18000，无需重登即可看到进度与红点。"""
    if not _env_on('AZUR_ACTIVITIES', '1') or int(delta or 0) <= 0:
        return
    if activity_sys.record_activity_event(WORLD_STATE, kind, delta):
        out.append((6601, pbcodec.encode('protocal.cs.PlayerActiveInfo',
                                         activity_sys.daily_active_sync_payload(WORLD_STATE))))
        out.append((18000, pbcodec.encode('protocal.cs.SCBattlePassSync',
                                          activity_sys.battle_pass_sync_payload(WORLD_STATE))))


def _ensure_unlocked_points():
    if WORLD_STATE.get('unlocked_points') is None:
        _env_pts = (os.environ.get('AZUR_UNLOCKED_POINTS') or '').strip()
        if _env_pts:
            pts = {int(x.strip()) for x in _env_pts.split(',') if x.strip().isdigit()}
        else:
            pts = set(content.DEFAULT_UNLOCKED_POINTS)
        WORLD_STATE['unlocked_points'] = pts
    return WORLD_STATE['unlocked_points']


def _wire_pos(pos):
    """按 AZUR_ZZ_POS 配置决定是否对 Position.x/y/z 预做 ZigZag（AZUR_ZZ_POS=0 时需手动预编码）。"""
    if not isinstance(pos, dict):
        return {'x': 0, 'y': 0, 'z': 0}
    if os.environ.get('AZUR_ZZ_POS', '0') == '1':
        return {'x': int(pos.get('x', 0)), 'y': int(pos.get('y', 0)), 'z': int(pos.get('z', 0))}
    return {'x': pbcodec._zz(int(pos.get('x', 0))),
            'y': pbcodec._zz(int(pos.get('y', 0))),
            'z': pbcodec._zz(int(pos.get('z', 0)))}


def _current_wire_pose(pid):
    """返回玩家当前线格式位置 (pos_dict, angle, area_id)，优先取 11059 嗅探到的实时坐标。"""
    if isinstance(WORLD_STATE.get('live_pos'), dict):
        return (dict(WORLD_STATE['live_pos']),
                int(WORLD_STATE.get('live_angle') or 0),
                int(WORLD_STATE.get('live_area_id') or 100004))
    _mp = int(WORLD_STATE.get('map_id') or 100)
    _pt = int(os.environ.get('AZUR_POINT_ID', '10001') or 10001)
    _bp, _ba = content.birth_pose(_pt, _mp)
    _pov = os.environ.get('AZUR_SPAWN_POS', '').strip()
    if _pov:
        _vv = [int(float(x)) for x in _pov.split(',')]
        if len(_vv) == 3:
            return ({'x': _vv[0], 'y': _vv[1], 'z': _vv[2]}, _ba, content.area_id_for(_mp, _pt))
    return (_wire_pos(_bp), _ba, content.area_id_for(_mp, _pt))


def _player_status_9103_pb(pid, cmd):
    """对齐 LurukaPS world.js:73-99 playerStatusSync：只推状态/坐骑增量，不重发 group。"""
    _mp = int(WORLD_STATE.get('map_id') or 100)
    _pos, _ang, _ar = _current_wire_pose(pid)
    _st = int(WORLD_STATE.get('player_status') or 0)
    _mnt = int(WORLD_STATE.get('mount_guid') or 0)
    _mst = int(WORLD_STATE.get('mount_move_status') or 0)
    _ply = {
        'player_id': int(pid),
        'status': _st,
        'mount': _mnt,
        'mount_status': _mst,
    }
    if _st != 0:
        _mv = {'pos': _pos, 'move_status': 1, 'angle': _ang, 'area_id': _ar,
               'is_ground': 1, 'timestamp': int(time.time() * 1000)}
        _ply['move'] = [_mv]
        if _mnt:
            _ply['mount_move'] = _mv
    _k3 = (schema.DISPATCH.get(9103) or {}).get('rsp_key') or 'protocal.cs.WorldMapNotify'
    return pbcodec.encode(_k3, {
        'cmd': int(cmd),
        'creator_id': int(pid),
        'map_id': _mp,
        'player_id': int(pid),
        'notify_id': int(pid),
        'zone_id': 0,
        'map_info': {
            'creator_id': int(pid),
            'map_id': _mp,
            'exist': True,
            'area_id': _ar,
            'players': [_ply],
        },
    })


def _reconcile_formation_pets(heroes, pets, gmgrs):
    """对齐 LurukaPS formation-pets.js：同步 group.heros[i].pet_id 与 hero.pet_id / pet.hero_id。"""
    hmap = {int(h.get('guid') or 0): h for h in (heroes or []) if h.get('guid')}
    pmap = {int(p.get('guid') or 0): p for p in (pets or []) if p.get('guid')}
    for mgr in (gmgrs or []):
        if int(mgr.get('type') or 0) != 1:
            continue
        for grp in (mgr.get('groups') or []):
            if int(grp.get('id') or 0) == 0:
                continue
            for slot in (grp.get('heros') or []):
                hid = int(slot.get('hero_id') or 0)
                h = hmap.get(hid)
                pid2 = int(h.get('pet_id') or 0) if h else 0
                p = pmap.get(pid2)
                slot['pet_id'] = pid2 if (p and int(p.get('hero_id') or 0) == hid) else 0


def _encode_gmgr_src1(mgr, groups):
    """编码 PlayerData.group_mgrs (tag 20) 并带 GroupManager.src=1（GMS_SWITCH，不重建场景实体）。"""
    _gm_pb = pbcodec.encode('protocal.cs.GroupManager', {
        'type': int(mgr.get('type') or 1),
        'cur_group': int(mgr.get('cur_group') or 1),
        'groups': list(groups),
    })
    return _pb_len(20, _gm_pb + b'\x30\x01')


def _active_world_group_payload(pid):
    """从当前 1 号探索编队构建 9103 WorldMapGroup（含已装备的奇波 pets/pet_cfgid）。"""
    _mg = playerpack.main_guid(pid)
    _gmgrs = _ensure_group_mgrs(pid)
    _pets = _ensure_pets(pid)
    _pmap = {int(p.get('guid') or 0): int(p.get('config_id') or 0) for p in _pets}
    _tg_cur = WORLD_STATE.get('trial_group')
    if isinstance(_tg_cur, dict):
        for _tp in (_tg_cur.get('pets') or []):
            if isinstance(_tp, dict) and int(_tp.get('guid') or 0):
                _pmap[int(_tp['guid'])] = int(_tp.get('config_id') or 0)
    _mgr = next((m for m in _gmgrs if int(m.get('type') or 0) == 1), _gmgrs[0])
    _cur = int(_mgr.get('cur_group') or 1)
    _grp = next((g for g in (_mgr.get('groups') or []) if int(g.get('id') or 0) == _cur), None)
    if _cur == 0 and _grp is None:
        _grp = next((g for g in (_mgr.get('groups') or []) if int(g.get('id') or 0) == 0), None)
    if not _grp:
        return {'heros': [_mg], 'hero_mid': [_mg], 'pets': [0], 'pet_cfgid': [0], 'control': _mg}
    _slots = [s for s in (_grp.get('heros') or []) if int(s.get('hero_id') or 0)]
    if not _slots:
        return {'heros': [_mg], 'hero_mid': [_mg], 'pets': [0], 'pet_cfgid': [0], 'control': _mg}
    _hids = [int(s['hero_id']) for s in _slots]
    _pids = [int(s.get('pet_id') or 0) for s in _slots]
    _pcfg = [_pmap.get(pg, 0) if pg else 0 for pg in _pids]
    _ctrl = int(_grp.get('control') or _hids[0])
    if _ctrl not in _hids:
        _ctrl = _hids[0]
    return {'heros': _hids, 'hero_mid': list(_hids), 'pets': _pids, 'pet_cfgid': _pcfg, 'control': _ctrl}


def _normalize_utf8_name(raw_name, max_chars=30):
    if isinstance(raw_name, (bytes, bytearray)):
        txt = bytes(raw_name).decode('utf-8', 'ignore')
    else:
        txt = str(raw_name or '')
    txt = txt.strip()[:max_chars]
    return txt.encode('utf-8')

#: [P0-1c] 关键 C2S 解码埋点：10705/11100/11102 一出现就要能读到内容
SEEN = {}

def _pb_v(v):
    """最小 protobuf varint 编码"""
    out = bytearray(); v = int(v) & 0xFFFFFFFFFFFFFFFF
    while True:
        b = v & 0x7F; v >>= 7
        out.append(b | (0x80 if v else 0))
        if not v:
            return bytes(out)

def _pb_len(f, data):
    return _pb_v((f << 3) | 2) + _pb_v(len(data)) + data

def _pb_var(f, v):
    v = int(v)
    return b'' if v == 0 else _pb_v(f << 3) + _pb_v(v)

def _pb_fixed32(f, v):
    return _pb_v((f << 3) | 5) + struct.pack('<I', int(v) & 0xFFFFFFFF)

def encode_scentergame(pd_pb, pid, now_s, req_seq=1, ntf_seq=0,
                       token=b'0000000000000000', tz=8, zone_id=22):
    """按官方 CSCore.proto 的 SCEnterGame 手写编码。

    [FIX-89] 我们的 proto 索引把 time(4)/time_msec(5) 标成了 uint32(varint)，
    而官方是 **fixed32(wire type 5)**（见 refs/LurukaPS-main/proto/lua/proto/CSCore.proto:136-151）。
    wire type 对不上时客户端会整条 5001 解码失败 —— 这条消息正是
    GameEnterCallbackHandle / GameEnterTokenHandle 的输入，解不出来
    GameConnectStatus 就永远不是「已连接」，那个 10 秒的 TimerItem 就会
    -> PluginsDoConnectBreak -> OnConnectBreak（实测断线栈就是这个）。
    所以这里不走 pbcodec，直接按官方字段号与 wire type 手写。
    """
    b = bytearray()
    b += _pb_len(1, pd_pb)                 # data
    b += _pb_var(3, tz)                    # time_zone int32
    b += _pb_fixed32(4, int(now_s))        # time     fixed32
    b += _pb_fixed32(5, int((now_s % 1) * 1000) or 1)   # time_msec fixed32
    b += _pb_var(6, pid)                   # player_id uint32
    b += _pb_len(7, token)                 # server_token string
    b += _pb_var(9, ntf_seq)               # ntf_seq
    b += _pb_var(10, req_seq)              # req_seq
    b += _pb_len(12, b'local')             # server_id
    b += _pb_len(13, b'node-1')            # node_id
    b += _pb_var(14, zone_id)              # global_zone_id
    return bytes(b)

def encode_scping(client_ts, now=None, tz=8):
    """SCPing 手写编码：官方 CSCore.proto:286
         int32 time_zone=1 / fixed32 time=2 / fixed32 time_msec=3 / uint64 client_ts=4
    我们的索引把 time/time_msec 当 uint32(varint)，wire type 差一位就会让客户端
    整条 SCPing 解码失败 —— 表现正是「左下角延迟绿色但 0 毫秒」。
    """
    import time as _t
    _now = _t.time() if now is None else now
    b = bytearray()
    b += _pb_var(1, tz)
    b += _pb_fixed32(2, int(_now))
    b += _pb_fixed32(3, int((_now % 1) * 1000) or 1)
    b += _pb_var(4, int(client_ts or 0))
    return bytes(b)

def _env_on(name, default='0'):
    return str(os.environ.get(name, default)).strip() not in ('', '0', 'false', 'False')

def p5011(pid, now=None):
    """5011 SCEnterGameCallbackStart 统一构造（原来 4 处各写一遍，单位都不一致）。

    [FIX-82] 官方明文 24 字节，我们 19 字节。差 5 字节的三个候选：
      server_time 秒→毫秒(+2)、time_offset 非 0(+3)、crc_rand_index(1~2)。
      AZUR_5011_TIME_MS=1 时改发毫秒 + time_offset=28800（UTC+8），默认保持现状。
    """
    import time as _t
    _now = _t.time() if now is None else now
    if _env_on('AZUR_5011_TIME_MS'):
        st = int(_now * 1000)
        to = int(os.environ.get('AZUR_5011_TZ', '28800') or 0)
    else:
        st = int(_now); to = 0
    return {'reconnect': False, 'player_id': int(pid),
            'crc_rand_index': int(os.environ.get('AZUR_CRC_RAND', '0') or 0),
            'server_time': st, 'time_offset': to}

def build_app(mid, proto_bytes, flag=0, push_seq=0):
    """构造一条 S2C 应用层消息：[u32 BE total][u8 flag][u16 BE id][body]

    方向不对称（实测）：
      C2S：body 做过弱 XOR（我们收包时要解）
      S2C：body 是**明文 protobuf**（客户端日志：包体加密 False, 压缩 False）
    """
    total = HEADER_LEN + len(proto_bytes)
    pid = int(os.environ.get('AZUR_PID', '1737186388'))
    if push_seq == 0 and _env_on('AZUR_ECHO_SEQ'):
        push_seq = LAST_REQ['push']
    h18 = bytearray(18)
    h18[9] = push_seq & 0xFF                 # 推送序号（真服：5014=2, 5011=3, 5015=4 …）
    h18[14:18] = pid.to_bytes(4, 'big')   # 真服实测：头最后 4 字节 = 玩家 pid (0x678B5C54)
    head = total.to_bytes(4, 'big') + bytes([flag]) + mid.to_bytes(2, 'big') + bytes(h18)
    return _weak_from7(head + bytes(proto_bytes), total)

def decode_req(mid, raw):
    """解析客户端请求体（flag=0 / build_app 封装帧需先解弱 XOR）"""
    try:
        total = int.from_bytes(raw[0:4], 'big')
        flag = raw[4]
        unx = gate_crypto.weak_xor(raw, total) if not (flag & 4) else raw
        plain = unx[HEADER_LEN:] if len(unx) >= HEADER_LEN else unx[7:]
        d = schema.DISPATCH.get(mid) or {}
        key = d.get('req_key')
        if not key:
            return None
        return pbcodec.decode(key, plain)
    except Exception:
        return None

def load_lib():
    with open(LIB_PATH, encoding='utf-8') as f:
        raw = json.load(f)
    return {int(k): [bytes.fromhex(h) for h in v] for k, v in raw.items()}

def split_stream(buf):
    """把字节流切成 (id, flag, raw_message)；切不动就前移 1 字节"""
    out, i, n = [], 0, len(buf)
    while i + 7 <= n:
        total = int.from_bytes(buf[i:i+4], 'big')
        if total < HEADER_LEN or total > 2_000_000 or i + total > n:
            i += 1; continue
        flag = buf[i+4]; mid = int.from_bytes(buf[i+5:i+7], 'big')
        if i + 17 <= n:
            LAST_REQ['seq'] = int.from_bytes(buf[i+9:i+13], 'big')
            LAST_REQ['push'] = int.from_bytes(buf[i+13:i+17], 'big')
        if not (1 <= mid <= 40000) or flag not in (0, 1, 4, 5):
            i += 1; continue
        # [FIX-100] 把这一帧的 seq/pushSeq 一并带出去，应答要用**这一条请求**的 seq
        _sq = int.from_bytes(buf[i+9:i+13], 'big') if i + 13 <= n else 0
        _pu = int.from_bytes(buf[i+13:i+17], 'big') if i + 17 <= n else 0
        out.append((mid, flag, buf[i:i+total], _sq, _pu))
        i += total
    return out, buf[i:]

def _c2s_sig(raw):
    """读 C2S 帧 [17:25] 的 signature。

    官服实测（两次抓包一致）：S2C 5001 的 signature 与客户端 C2S 5001 的**完全相同**
    （game_215449: 5c83d46af1fd5e94；game_220805: 4d4ab396a4dd30e8）。
    它不是服务端签的，是客户端给的会话串，服务端原样回声。
    普通帧的低 32 位是玩家 id —— 那部分 _header18 已经在做，只有 5001 需要回声。
    """
    try:
        if len(raw) < 25:
            return 0
        total = int.from_bytes(raw[0:4], 'big')
        flag = raw[4]
        if flag & 4:                     # GCM：头是明文
            return int.from_bytes(raw[17:25], 'big')
        b = gate_crypto.weak_xor(raw, total)   # 弱混淆：从 offset 7 起还原
        return int.from_bytes(b[17:25], 'big')
    except Exception:
        return 0


HS_LOG = os.path.join(ROOT, 'out', 'handshake_capture.txt')

def dump_handshake(mid, raw, extra=''):
    """把关键握手消息的原始与解码结果落盘，供离线分析"""
    try:
        os.makedirs(os.path.dirname(HS_LOG), exist_ok=True)
        total = int.from_bytes(raw[0:4], 'big'); flag = raw[4]
        body = raw[7:]
        plain = rc4(body, RC4_KEY) if (flag & 4) else weak_xor(body, total // 3)
        d = schema.DISPATCH.get(mid) or {}
        key = d.get('req_key')
        obj = None
        if key:
            try: obj = pbcodec.decode(key, plain)
            except Exception as e: obj = 'ERR ' + str(e)[:60]
        with open(HS_LOG, 'a', encoding='utf-8') as f:
            f.write('=== id=%d flag=%d total=%d %s\n' % (mid, flag, total, extra))
            f.write('body_hex=%s\n' % body.hex())
            f.write('plain_hex=%s\n' % plain[:128].hex())
            f.write('decoded=%s\n' % str(obj)[:600])
        print('[replay] id=%d 已落盘握手样本 -> out/handshake_capture.txt' % mid, flush=True)
    except Exception as e:
        print('[replay] dump 失败 %s' % str(e)[:60], flush=True)

def world_reply(mid, raw, pid):
    """处理客户端进入世界后的请求：9100 EnterWorldMap / 10900 AceData / 503 心跳"""
    # [P0-1b·修正] 静默栅栏必须放在**函数入口**，不能放在末尾的兜底分支：
    #   world_reply 里 9596/9151 有专门分支（直接回 9103 26 字节），走不到兜底，
    #   2026-12-08 18:35 那轮因此只有 11904 被静音，9151 仍然回了 8 次 → 变量没生效。
    if mid in SILENT_IDS:
        print('[replay] id=%-6d 官服不回包 → 静默（入口栅栏）' % mid, flush=True)
        return []
    # [P0-1c] 埋点：这三条是"进战斗/放技能"的证据，出现即解码落日志（每 id 只打前 3 条）
    if mid in (10705, 11100, 11102):
        _n = SEEN.get(mid, 0) + 1
        SEEN[mid] = _n
        if _n <= 3:
            try:
                _rq = decode_req(mid, raw) or {}
                print('[C2S-DEC] id=%d #%d %s' % (mid, _n, str(_rq)[:280]), flush=True)
            except Exception as _e:
                print('[C2S-DEC] id=%d 解码失败 %s' % (mid, str(_e)[:60]), flush=True)
    try:
        total = int.from_bytes(raw[0:4], 'big')
        plain = gate_crypto.weak_xor(raw, total)
        body = plain[HEADER_LEN:] if len(plain) >= HEADER_LEN else plain[7:]
        req = pb_walk(body)
    except Exception:
        req = {}
    if mid == 9100:
        SESSION['enter9100_seen'] = True
        try:
            _r = decode_req(9100, raw) or {}
            print('[replay] 9100 请求参数 map_id=%s point_id=%s trans_type=%s  raw=%s' % (
                _r.get('map_id'), _r.get('point_id'), _r.get('trans_type'), [f for f in _r]) , flush=True)
            print('[replay] 9100 raw hex: %s' % raw[:40].hex(), flush=True)
        except Exception as _e:
            print('[replay] 9100 解码失败 %s' % str(_e)[:50], flush=True)                      # 请求进图 → 回 WorldMapNotify(9103)
        # [FIX-18] cmd 必须是 WMCT_ENTER = 0。
        #   客户端 sceneParser.socket_9103 的分支是
        #     if data.cmd == L_Const.WorldMapCmdType.WMCT_ENTER then   -- WMCT_ENTER = 0
        #         L_AreaStore:rsp_swicthScene(data)                     -- 真正切场景
        #         this.syncPlayer(...)
        #   原来这里 CMD SWEEP 扫 1..8，**永远扫不到 0**，所以
        #   rsp_swicthScene 从没被调用过 → LoadSceneTask 20 秒超时 → OnConnectBreak。
        #   这就是"一直卡在加载"的直接原因。
        # [FIX-20] cmd 用 256（WORLD_MAP_CMD_ENTER），不是 0。
        #   参考实现 refs/dmlgzs__LurukaPS/src/handlers/world.js:49
        #     export const WORLD_MAP_CMD_ENTER = 256
        #   且注释写明「SceneService only calls EnterScene/CutWorld for cmd 49/256」。
        #   Lua 里那个 WMCT_ENTER=0 是另一套枚举（采集/脚本用），不是进场。
        # [FIX-50] cmd 必须用 0（WMCT_ENTER），不是 256！
        #   客户端 Lua sceneParser.lua: socket_9103 里只对
        #     data.cmd == WMCT_ENTER(0)   -> L_AreaStore:rsp_swicthScene(data)
        #     data.cmd == WMCT_RETRACT(43) -> transferMgr:ClientTransferStartFlow
        #     data.cmd == WMCT_PLAYER(19)  -> 只更新玩家
        #   有分支。我们一直发 256（LurukaPS 的 WORLD_MAP_CMD_ENTER），
        #   客户端 Cmd2Func 里没有这个 key，整条 map_info 被**静默忽略** ——
        #   所以区域不设置、物体不创建、地形不流式加载，最后 SafePosition 探测不到地面。
        _cmd = int(os.environ.get('AZUR_MAP_CMD', '0') or 0)
        k = (schema.DISPATCH.get(9103) or {}).get('rsp_key')
        # [FIX-35] 地图与出生点可用环境变量覆盖，用于验证「新号是否应该进序章 102」。
        #   game 表里 INIT_SWITCHSCENE_ID = 102、OPEN_PRELUDE_TASK = 1，
        #   而 102 对应 world_city[102].artScene = unity_dragonbornruin_art（小场景）。
        #   一直强行把新号塞进 100（大世界 MainCity）可能与客户端的序章状态冲突。
        _MAP_ENV = int(os.environ.get('AZUR_MAP_ID', '0') or 0)
        _PT_ENV = int(os.environ.get('AZUR_POINT_ID', '0') or 0)
        if _MAP_ENV:
            map_id = _MAP_ENV
        else:
            map_id = int(req.get('map_id') or 100)
            if map_id not in (100, 101, 102, 103, 104, 105, 200):
                map_id = 100
        if _PT_ENV:
            _point_id = _PT_ENV
        elif map_id == 102:
            _point_id = 10201          # world_city[102] 的 mainPoint
        else:
            _point_id = 10045
        # [FIX-22] area_id 用真表算
        area_id = int(req.get('area_id') or 0) or content.area_id_for(map_id, _point_id)
        try:
            # [FIX-12] WorldMapGroup.heros/control 是 uint64 英雄 guid，不是 conf_id。
            #   用与 5001/5008 相同的 guid 公式，否则大世界里的编队 control 解析不到实体。
            _main_hero_guid = playerpack.main_guid(pid)
            _bpos0, _bangle0 = content.birth_pose(_point_id, map_id)
            # [FIX-55] 三轴绝对覆盖，用来判定「客户端到底读不读我们的 pos」。
            #   给一个不可能的高度（y=50000 = 500m），再回读 Player.log 的
            #   SafePosition 原始点：变了 -> 客户端读我们的值；没变 -> 它用本地表。
            _posovr = os.environ.get('AZUR_SPAWN_POS', '').strip()
            _ovel = [int(float(v)) for v in _posovr.split(',')] if _posovr else []
            if len(_ovel) == 3:
                _bpos0 = {'x': _ovel[0], 'y': _ovel[1], 'z': _ovel[2]}
                print('[replay] 出生点三轴覆盖 AZUR_SPAWN_POS=(%d,%d,%d)' % (_ovel[0], _ovel[1], _ovel[2]), flush=True)
            # [FIX-51] 出生点 Y 可覆盖。world_borthpos 的 Y 不一定是地面高度：
            #   102/10201 给的是 105.38m，而附近最近的物体 600012 在 96.6m（差 8.8m），
            #   客户端 SafePosition:Birth 向下探测找不到地面 -> 掉虚空 -> 场景反复重载。
            _yv = int(os.environ.get('AZUR_SPAWN_Y', '0') or 0)
            if _yv:
                _bpos0 = dict(_bpos0); _bpos0['y'] = _yv
                print('[replay] 出生点 Y 覆盖为 %d (%.2f m)' % (_yv, _yv / 100.0), flush=True)
            _pstat = int(os.environ.get('AZUR_PLAYER_STATUS', '0') or 0)
            me = {'player_id': pid, 'status': _pstat, 'host': True, 'zone': 1,
                  'group': {'heros': [_main_hero_guid], 'control': _main_hero_guid,
                            'hero_mid': [playerpack.MAIN_HERO_CONF],
                            # [FIX-44] WorldMapGroup 的 pets / pet_cfgid 必须存在。
                            #   LurukaPS 明确写着 OtherPlayerData 会按槽位索引这两个平行数组，
                            #   我们一直只发 heros/hero_mid/control，客户端取 pets[i] 会是 nil。
                            'pets': [0], 'pet_cfgid': [0]},
                  'name': b'Tester',
                  'face': content.wardrobe(sex=2),
                  'move': [{'pos': _bpos0, 'move_status': 0,
                            'angle': _bangle0, 'is_ground': 1}]}
            # WorldMapPlayer（对照 LurukaPS mapPlayer()）
            # [R19] 若存档中已有上次大世界坐标/朝向/区域，优先从上次位置继续
            save_store.load_world_state(pid, WORLD_STATE)
            if isinstance(WORLD_STATE.get('live_pos'), dict):
                _bpos = dict(WORLD_STATE['live_pos'])
                _bangle = int(WORLD_STATE.get('live_angle') or _bangle0)
                if WORLD_STATE.get('live_area_id'):
                    area_id = int(WORLD_STATE['live_area_id'])
                # 反 ZigZag 得到有符号厘米坐标，供附近世界物体查询
                def _unzz(u):
                    u = int(u)
                    return (u >> 1) ^ -(u & 1)
                _bpos0 = ({k: _unzz(_bpos[k]) for k in ('x', 'y', 'z')}
                          if os.environ.get('AZUR_ZZ_POS', '0') != '1' else dict(_bpos))
                print('[save] 9100 使用存档坐标继续 pos=%s angle=%d area=%d'
                      % (_bpos, _bangle, area_id), flush=True)
            else:
                _bpos, _bangle = content.birth_pose(_point_id, map_id)
                if int(os.environ.get('AZUR_SPAWN_Y', '0') or 0):
                    _bpos = dict(_bpos); _bpos['y'] = int(os.environ.get('AZUR_SPAWN_Y'))
                if len(_ovel) == 3:
                    _bpos = {'x': _ovel[0], 'y': _ovel[1], 'z': _ovel[2]}
            _move = {'pos': _bpos, 'move_status': 1,
                     'angle': _bangle, 'area_id': area_id, 'is_ground': 1,
                     'timestamp': int(time.time() * 1000)}
            # [FIX-27] 恢复坐标。官服 9103 里的 players 是带 move 的；
            #   FIX-25 把坐标去掉是错的（那次之后客户端反而一进来就发 9132 请求传送）。
            # [R12] WorldMapPlayer.status: LurukaPS world.js:575/662 证实 status=1 为骑乘态，
            #   正常步行态必须为 0（AZUR_PLAYER_STATUS 可切回 1 做 A/B）。
            _ply = {'player_id': pid, 'move': [_move], 'status': _pstat, 'host': True,
                    'name': b'Tester', 'face': content.wardrobe(sex=2),
                    'clothes_info': content.default_clothes_info(sex=2),
                    'group': _active_world_group_payload(pid),
                    'mount_status': 0}
            _me = _ply
            # WorldMapNotify（对照 worldSync 里 c.push('CSProtoWorldMapSync', ...)）
            _wm = {'cmd': _cmd, 'creator_id': pid, 'map_id': map_id, 'player_id': pid,
                   'notify_id': pid, 'zone_id': 0, 'client_trans_data': 0,
                   'map_info': {'creator_id': pid, 'map_id': map_id, 'exist': True,
                                'area_id': area_id, 'area_line': 1, 'players': [_ply]}}
            info = _wm['map_info']
            pb3 = pbcodec.encode(k, _wm) if k else b''
            k4 = (schema.DISPATCH.get(9104) or {}).get('rsp_key')
            pb4 = pbcodec.encode(k4, info) if k4 else b''
            k8 = (schema.DISPATCH.get(5008) or {}).get('rsp_key')
            pb8 = b''
            if k8:
                try:
                    # [FIX-12] 5008 与 5001 用同一套 PlayerData：
                    #   hero guid 必须一致（guid=(1<<56)|(conf<<32)|pid），
                    #   否则 5008 的 delta 会把 formation.control 指向一个不存在的 guid,
                    #   FormationComponent.SetMainControl -> MyPlayerData.set_mainControlEntityId
                    #   -> Lua setMainControlEntityId 索引 nil。
                    _pd8 = playerpack.player_data(
                        pid, name=b'Tester', sex=2, now=int(__import__('time').time()))
                    _pd8['heros_info']['heros'] = _ensure_heroes(pid)
                    _pd8['group_mgrs'] = _ensure_group_mgrs(pid)
                    if _env_on('AZUR_EQUIPMENT', '1'):
                        _pd8['soulessence_infos'] = {'soulessences': _ensure_soulessences(pid)}
                    _bi8, _cu8 = _ensure_bag_and_currencies(pid)
                    _pd8['sbag_infos'] = {'items': _bi8}
                    # [R19] 5001 已同步全量 attr_infos；9100 的 5008 省略 attr_infos 避免触发 Lua syncAttrInfo 异常
                    _pd8.pop('attr_infos', None)
                    _pd8['basic_info']['diamond'] = int(_cu8.get(1) or 0)
                    _pd8['basic_info']['gold'] = int(_cu8.get(2) or 0)
                    pb8 = pbcodec.encode(k8, _pd8)
                except Exception as _e8:
                    print('[replay] 5008 构造失败: %s' % str(_e8)[:80], flush=True)
                    pb8 = b''
            WORLD_STATE['transition'] = {'from_map_id': 0, 'to_map_id': 100,
                                         'command': 256, 'started_at': int(__import__('time').time())}
            WORLD_STATE['client_loaded'] = False
            print('[world] begin transition -> 100 (cmd=256)', flush=True)
            print('[replay] 进图应答(cmd=%d): 9104 %d B + 9103 %d B + 5008 %d B' % (_cmd, len(pb4), len(pb3), len(pb8)), flush=True)
            # ===== 按真服时序：5008(343) + 9103(cmd0 ~600B) + 9103(cmd43 ~600B) + 9103(cmd1 61B) =====
            # [FIX-21] 世界物体改成从真表 worldmap_<map>.json 取（现在有完整表了）。
            #   之前 content.world_objs 造的是 200000+ 的假 id，客户端会刷
            #   "无法找到对应的worldMapData-200000-100"。真表里 id 都是 10097 这种。
            _objs = content.world_objs_real(
                map_id, int(os.environ.get('AZUR_ENTRY_OBJS', '12')), near=_bpos0)
            # [FIX-88 / R12] 单帧物体数封顶（原 _mk9103 为死代码从未调用，导致 AZUR_OBJS_PER_FRAME 失效）
            _per = int(os.environ.get('AZUR_OBJS_PER_FRAME', '28') or 0)
            _zz_pos = (os.environ.get('AZUR_ZZ_POS', '0') != '1')
            _saved_wobjs = content.saved_world_objs_for_map(WORLD_STATE, map_id=map_id, zigzag_pos=_zz_pos)
            _saved_by_oid = {int(o['obj_id']): o for o in _saved_wobjs}
            _init_objs = []
            _seen_oid = set()
            for _o0 in (_objs[:_per] if (_objs and _per > 0) else (_objs or [])):
                _oid0 = int(_o0.get('obj_id') or 0)
                if _oid0 in _saved_by_oid:
                    _init_objs.append(_saved_by_oid[_oid0])
                else:
                    _init_objs.append(_o0)
                _seen_oid.add(_oid0)
            for _oid0, _so in _saved_by_oid.items():
                if _oid0 not in _seen_oid:
                    _init_objs.append(_so)
                    _seen_oid.add(_oid0)
            if _env_on('AZUR_WORLD_POINTS', '1'):
                _tp_objs = content.teleporter_world_objs(
                    _ensure_unlocked_points(), map_id=map_id, zigzag_pos=_zz_pos)
                for _tpo in _tp_objs:
                    if int(_tpo['obj_id']) not in _seen_oid:
                        _init_objs.append(_tpo)
                        _seen_oid.add(int(_tpo['obj_id']))
            if _init_objs:
                _wm['map_info']['objs'] = _init_objs
                print('[replay] 世界物体 %d/%d 条（真表 worldmap_%d, saved=%d, PER_FRAME=%d）'
                      % (len(_wm['map_info']['objs']), len(_objs), map_id, len(_saved_by_oid), _per), flush=True)

            def _mk9103(_cmd, _with_objs):
                # 用客户端请求里给的 map_id/area_id，别写死 100
                _mi = {'map_id': map_id, 'exist': True, 'area_id': area_id, 'area_line': 1,
                       'players': [_me], 'default_objs': [], 'del_objs': []}
                if _with_objs and _objs:
                    _mi['objs'] = _objs[:_per] if _per > 0 else _objs
                return pbcodec.encode(k, {'cmd': _cmd, 'notify_id': 1, 'map_id': map_id,
                                          'player_id': pid, 'area_id': area_id, 'area_line': 1,
                                          'map_info': _mi})
            rsp = []
            # [FIX-20] 按 LurukaPS worldSync() 的推送顺序：
            #   9105 CSProtoWorldMapPointSync {u32s: 已解锁出生点}
            #   9126 CSProtoWorldMapMarkListSync
            #   9103 CSProtoWorldMapSync {cmd:256, creator_id/map_id/player_id/notify_id=pid,
            #                             zone_id:0, map_info:{creator_id,map_id,exist,area_id,players}}
            #   9147 CSProtoWorldCheckpointSync
            # 关键：creator_id / notify_id 都是**玩家 id**，不是 1。
            # [FIX-23] 严格对齐官服进场时的报文组成。
            #   官服抓包（game_220805 t=946ms）C2S 9100 之后是：
            #     5008(404) -> 9103(642) -> 9103(643) -> 9103(61)
            #   **没有** 9105 / 9126 / 9147。
            #   我们之前多发 9105(出生点) / 9126 / 9147，还只发一条 9103。
            # [FIX-26] 按官服实测的**完整**进场批次发（之前只发了 5008 + 9103×2，少了一半）。
            #   官服 C2S 9100 之后 21ms 内发出（game_220805, official_1810020247）：
            #     9147(x2,49) 10800(366~879) 10009(68,x8) 9400(49) 5008(404/431)
            #     10808(49) 9103(642/503) 9198(52) 10718(49) 9103(61) 11055(51)
            #     9142(51) 9205(77/75) 9100(49) 9948(51) 11064(49) 10901(132)
            #   其中 49 字节的那批 = 空 payload（25 头 + 24 GCM 开销），直接发空帧即可。
            #   我们之前一条都没发，客户端很可能就在等其中的某一条。
            try:
                # 从真表推 scene_mode：world_city[map].type -> scene_mode.sceneTypeId（单人）
                # [FIX-47] 允许用 AZUR_SCENE_MODE 直接覆盖，用来验证「是不是因为
                #   发了单机 mode，客户端才不进入 campaign 状态、从而不发 9596」。
                _scene_mode = 1
                try:
                    _city_type = None
                    for _r in content.table('world_city'):
                        if int(_r.get('id') or 0) == int(map_id):
                            _city_type = int(_r.get('type') or 0)
                            break
                    for _r in content.table('scene_mode'):
                        if int(_r.get('sceneTypeId') or -1) == (_city_type if _city_type is not None else 1) \
                                and int(_r.get('isMultiPlay') or 0) == 0:
                            _scene_mode = int(_r['id'])
                            break
                    _env_mode = int(os.environ.get('AZUR_SCENE_MODE', '0') or 0)
                    if _env_mode:
                        _scene_mode = _env_mode
                        print('[replay] scene_mode=%d（AZUR_SCENE_MODE 覆盖，原本推出来的是表值）' % _scene_mode, flush=True)
                    else:
                        print('[replay] scene_mode=%d（world_city[%d].type=%s）' % (_scene_mode, map_id, _city_type), flush=True)
                except Exception:
                    pass
                _wm_cut = dict(_wm)
                _wm_cut['cmd'] = 49
                # [FIX-53] 官方进场批次里 9103 是三条（642 / 643 / 61 字节）：
                #   两条大帧只差 1 字节 = varint 256(2B) 与 49(1B) 的长度差。
                #   LurukaPS：`[WORLD_MAP_CMD_ENTER, 49, 19]` 三条都进 SceneProxy。
                #   而这里 _wm_cut 构造完从未被 append（死代码），cmd=49 从没上过线。
                #   AZUR_WM_CUT=0 可一键退回旧的「两次 256」形状。
                _wm_2nd = _wm_cut if os.environ.get('AZUR_WM_CUT', '1') == '1' else _wm
                _wm_small = {'cmd': 19, 'creator_id': pid, 'map_id': map_id, 'player_id': pid,
                             'notify_id': pid, 'zone_id': 0, 'client_trans_data': 0,
                             'map_info': {'creator_id': pid, 'map_id': map_id, 'exist': True,
                                          'area_id': area_id, 'area_line': 1, 'players': [_ply]}}
                _skn = int(os.environ.get('AZUR_SKILLCHG_N', '4') or 0)
                # [FIX-112] AZUR_BATCH_10800=0 时让批次里的 10800 全部空帧（回到 12-06 形状）
                _batch10800 = _env_on('AZUR_BATCH_10800', '1')
                def _skillchg(i):
                    if not _batch10800:
                        return b''
                    _kk = (schema.DISPATCH.get(10800) or {}).get('rsp_key')
                    if not _kk:
                        return None
                    _now = int(time.time() * 1000)
                    # [FIX-101] 第一帧带主角全部技能（原来只发一个灵子 id，
                    #   技能轮盘/攻击键因此全空）。官方这一批是 366~879 字节。
                    if i == 0:
                        # [R5/R12] 第 0 条必须 force_flush=True（原写 _skn==1 在默认 _skn=4 时恒为 False）
                        _o = content.skill_chg(_main_hero_guid, playerpack.MAIN_HERO_CONF,
                                               now=_now, force_flush=True)
                    else:
                        _o = {'guid': _main_hero_guid, 'force_flush': False}
                    return pbcodec.encode(_kk, _o)

                def _empty(mx):
                    kk = (schema.DISPATCH.get(mx) or {}).get('rsp_key')
                    if not kk:
                        return b''
                    try:
                        return pbcodec.encode(kk, {})
                    except Exception:
                        return b''

                _main_h = next((h for h in _ensure_heroes(pid) if int(h.get('guid') or 0) == int(_main_hero_guid)), None)
                _se_list = _ensure_soulessences(pid)
                _orn_list = _ensure_ornaments(pid)
                _maxhp_real, _maxsp_real = content.hero_battle_limits(
                    playerpack.MAIN_HERO_CONF,
                    (_main_h.get('hero_lv', 1) if _main_h else playerpack._hlv()),
                    hero=_main_h, soulessences=_se_list, ornaments=_orn_list)
                _env_hpv = int(os.environ.get('AZUR_HP_VALUE', '0') or 0)
                _hp_use = min(_env_hpv, _maxhp_real) if _env_hpv > 0 else _maxhp_real
                _hp_use = max(1, _hp_use * int(os.environ.get('AZUR_HP_SCALE', '1') or 1))
                # [R12] AliveStateType (OB 1.0.0.30 / CommonMsg.proto:229): AST_Alive=0, AST_Dead=1, AST_OverHurt=2
                _alive_use = int(os.environ.get('AZUR_ALIVE_STATE', '0') or 0)

                def _boi(guid, reason=0):
                    """单实体战斗信息（SCObjBattleInfoSync）：对齐 10006 上限与 AliveStateType=0。"""
                    return {'infos': [{
                        'uuid': guid,
                        'hp': _hp_use,
                        'sp': _maxsp_real,
                        'reason': reason,
                        'alive_state': _alive_use,
                    }]}
                _pb_10006 = pbcodec.encode(
                    'protocal.cs.SCHeroAttrInfoSync',
                    content.hero_attr_sync_one(_main_hero_guid, playerpack.MAIN_HERO_CONF, hero=_main_h,
                                               soulessences=_se_list, ornaments=_orn_list))
                _pb_10009 = pbcodec.encode('protocal.cs.SCObjBattleInfoSync', _boi(_main_hero_guid, reason=1))
                _pb_9400 = (pbcodec.encode('protocal.cs.PlayableSync',
                                           world_combat.playable_sync_payload(WORLD_STATE, map_id, all_sync=True))
                            if _env_on('AZUR_WORLD_COMBAT', '1') else _empty(9400))
                _hab_9103 = []
                if _env_on('AZUR_WORLD_COMBAT', '1') and _env_on('AZUR_RANDOM_HABITATS', '1'):
                    _habs = world_combat.random_habitat_world_objs(WORLD_STATE, map_id, zigzag_pos=_zz_pos)
                    _hchunk = max(1, min(24, _per if _per > 0 else 24))
                    for _hi in range(0, len(_habs), _hchunk):
                        _hab_9103.append((9103, pbcodec.encode(k, {
                            'cmd': 2, 'creator_id': pid, 'map_id': map_id, 'player_id': pid,
                            'notify_id': pid, 'zone_id': 0,
                            'map_info': {'creator_id': pid, 'map_id': map_id, 'exist': True,
                                         'area_id': area_id, 'objs': _habs[_hi:_hi + _hchunk]},
                        })))
                    if _habs:
                        print('[world] 进图补齐 OT=51 随机生态群落 %d 处（分 %d 帧 9103 cmd=2）'
                              % (len(_habs), len(_hab_9103)), flush=True)
                _after_9103 = _env_on('AZUR_BATTLE_AFTER_9103', '1')
                _seq = [
                    (9147, _empty(9147)), (9147, _empty(9147)), (9400, _pb_9400),
                    *([(9121, pbcodec.encode('protocal.cs.SCWorldBossChestInfoNtf',
                                             world_combat.boss_first_chest_sync_payload(WORLD_STATE)))]
                      if _env_on('AZUR_WORLD_COMBAT', '1') else []),
                    *([(6031, _ornament_sync_pb(pid, full=True))] if _env_on('AZUR_EQUIPMENT', '1') else []),
                    (10800, _skillchg(0)),
                    (10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', _boi(_main_hero_guid, reason=0))),
                    (10800, _skillchg(1)),
                    (10800, _skillchg(2)), (10800, _skillchg(3)),
                    (5008, pb8),
                    *([(9105, pbcodec.encode('protocal.cs.CSRepeatedUint32',
                                             {'u32s': sorted(_ensure_unlocked_points())}))]
                      if _env_on('AZUR_WORLD_POINTS', '1') else []),
                    *([(9853, pbcodec.encode('protocal.cs.SCTaskSync', content.task_sync()))]
                      if _env_on('AZUR_BATCH_9853', '1') else []),
                    *([] if _after_9103 else [(10009, _pb_10009), (10006, _pb_10006)]),
                    (10808, _empty(10808)),
                    (9103, pbcodec.encode(k, _wm)),
                    (9198, _empty(9198)), (10718, _empty(10718)),
                    (9103, pbcodec.encode(k, _wm_2nd)),
                    (9103, pbcodec.encode(k, _wm_small)),
                    *_hab_9103,
                    (11055, pbcodec.encode((schema.DISPATCH.get(11055) or {}).get('rsp_key') or
                                           'protocal.cs.SceneModeChange', {'mode': _scene_mode})),
                    # [R12] 对齐 LurukaPS handlers/world.js:285/412-413：
                    #   9103 会清客户端非战斗缓存，10006 + 10009 必须在 9103 + 11055 之后同步。
                    *([(10006, _pb_10006), (10009, _pb_10009)] if _after_9103 else []),
                    (9142, _empty(9142)), (9205, _empty(9205)), (9205, _empty(9205)),
                    (5200, pbcodec.encode('protocal.cs.CommonTimeConf',
                                          shop_mail_sys.unified_common_time_conf_payload(
                                              gacha_payload=(gacha_sys.common_time_conf_payload()
                                                             if _env_on('AZUR_GACHA', '1') else None)))),
                    *([(9700, pbcodec.encode('protocal.cs.SCGetGachaInfo',
                                             gacha_sys.gacha_info_payload(WORLD_STATE, pid)))]
                      if _env_on('AZUR_GACHA', '1') else []),
                    (11064, _empty(11064)), (9100, b''), (9948, _empty(9948)),
                    *([(9148, pbcodec.encode('protocal.cs.SCOculusSync',
                                             world_interact_sys.oculus_sync_payload(WORLD_STATE)))]
                      if _env_on('AZUR_WORLD_INTERACT', '1') else []),
                    *([(11400, pbcodec.encode('protocal.cs.SCWorldDifficultyInfoSync',
                                              world_meta_sys.world_difficulty_sync_payload(WORLD_STATE, map_id=map_id))),
                       (9125, pbcodec.encode('protocal.cs.SCExplorationSync',
                                             world_meta_sys.exploration_sync_payload(WORLD_STATE, login=True))),
                       (11020, pbcodec.encode('protocal.cs.SCPetHandbookInfoSync',
                                              pet_grow_sys.pet_handbook_sync_payload(WORLD_STATE, _ensure_pets(pid)))),
                       *world_meta_sys.esc_background_login_packets(WORLD_STATE, heroes=_ensure_heroes(pid))]
                      if _env_on('AZUR_WORLD_META', '1') else []),
                    *([(18020, pbcodec.encode('protocal.cs.SCMonthlyCardInfoSync',
                                              shop_mail_sys.monthly_card_sync_payload(WORLD_STATE))),
                       (18040, pbcodec.encode('protocal.cs.NovicePackInfo',
                                              shop_mail_sys.novice_pack_sync_payload(WORLD_STATE))),
                       (18045, pbcodec.encode('protocal.cs.MallReddotInfo',
                                              shop_mail_sys.mall_reddot_sync_payload(WORLD_STATE))),
                       (6549, pbcodec.encode('protocal.cs.SCPetSkinInfoSync',
                                             shop_mail_sys.pet_skins_sync_payload(WORLD_STATE))),
                       (6592, pbcodec.encode('protocal.cs.SCVehicleDataSync',
                                             shop_mail_sys.vehicle_sync_payload(WORLD_STATE)))]
                      if _env_on('AZUR_MALL', '1') else []),
                    *([(6601, pbcodec.encode('protocal.cs.PlayerActiveInfo',
                                             activity_sys.daily_active_sync_payload(WORLD_STATE))),
                       (18000, pbcodec.encode('protocal.cs.SCBattlePassSync',
                                              activity_sys.battle_pass_sync_payload(WORLD_STATE))),
                       (9900, pbcodec.encode('protocal.cs.SCAchievementSync',
                                             activity_sys.achievement_sync_payload(WORLD_STATE))),
                       (11880, pbcodec.encode('protocal.cs.SCJourneySync',
                                              activity_sys.journey_sync_payload(WORLD_STATE))),
                       (10400, pbcodec.encode('protocal.cs.ActivitySync',
                                              activity_sys.activity_sync_payload(WORLD_STATE))),
                       *((10772, pbcodec.encode('protocal.cs.SCNDayInfoSync', _nday_p))
                         for _nday_p in [activity_sys.nday_info_sync_payload(WORLD_STATE)] if _nday_p)]
                      if _env_on('AZUR_ACTIVITIES', '1') else []),
                    *([*profile_social_sys.login_sync_packets(WORLD_STATE)]
                      if _env_on('AZUR_PROFILE', '1') else []),
                    *([*entrust_sys.login_sync_packets(WORLD_STATE),
                       (5008, pbcodec.encode('protocal.cs.PlayerData', {
                           'attr_infos': content.attr_infos_payload({104: int(_cu8.get(104, 3))}),
                       }))]
                      if _env_on('AZUR_ENTRUST', '1') else []),
                    (6102, pbcodec.encode('protocal.cs.SCHomeSync', content.home_sync_rich(WORLD_STATE))),
                    *([(6517, pbcodec.encode('protocal.cs.SCPetInfoSync',
                                             content.pet_sync_payload(_ensure_pets(pid)))),
                       (6547, pbcodec.encode('protocal.cs.CSPetBoxInfoSync',
                                             content.pet_box_sync(_ensure_pet_boxes(pid)))),
                       *([(6565, pbcodec.encode('protocal.cs.PlayerMountInfo',
                                                content.mount_info_payload(_ensure_pets(pid), _ensure_mount_state(pid))))]
                         if _env_on('AZUR_MOUNTS', '1') else []),
                       *([(6567, _snack_bags_pb(pid))]
                         if _env_on('AZUR_SNACK_BAG', '1') else []),
                       *([(6563, _roulette_sync_pb(pid))]
                         if _env_on('AZUR_ROULETTE', '1') else []),
                       (10740, pbcodec.encode('protocal.cs.PlayerKiboDuelBase',
                                              content.kibo_duel_sync_payload(
                                                  WORLD_STATE.get('kibo_duel_groups'),
                                                  WORLD_STATE.get('kibo_duel_slot', 1))))]
                      if _env_on('AZUR_STARTER_PETS', '1') else
                      [(6517, pbcodec.encode('protocal.cs.SCPetInfoSync', {'pet_infos': {}}))]),
                ]
                # [FIX-54] 可选的「6102 前置」：Lua socket_9103 收尾无条件调
                #   L_HomeStore:syncHomeMapDatas()，而我们的 6102 一直排在批次**最后**。
                #   之前 cmd=0 抛的 NRE 很可能就是 home 数据尚未到达 -> null。
                #   AZUR_HOME_FIRST=1 时把 6102 提到批次第一条，单独一个变量验证。
                if os.environ.get('AZUR_HOME_FIRST', '0') == '1':
                    _seq.insert(0, (6102, pbcodec.encode('protocal.cs.SCHomeSync',
                                                content.home_sync_rich(WORLD_STATE))))
                    print('[replay] 6102 已前置到第 1 条（AZUR_HOME_FIRST=1）', flush=True)
                # [FIX-78] 官方登录后 1.5 秒内发了 80 种消息，其中 30 种 payload 为空。
                #   空包解析风险为零（客户端解出空对象，不触发任何字段访问），
                #   所以可以照发；而「有内容的」那些我们造不出来，一补就崩（已实测两次）。
                #   数据来源：capture/sessions/relay_162638_12065（小号序章，同场景同出生点）。
                #   开关 AZUR_EMPTY_SYNC=1 启用，默认关闭。
                if os.environ.get('AZUR_EMPTY_SYNC', '0') == '1':
                    _EMPTY_SYNC = [9907, 9147, 9909, 9616, 11600, 9512, 9700, 11025, 6229,
                                   11260, 11255, 18050, 11001, 9813, 9815, 9810, 9970, 6547,
                                   11020, 11014, 10500, 10505, 6563, 6215, 9180, 9121,
                                   11400, 9190, 9105, 11035]
                    _have = set(m for m, _ in _seq)
                    _added = 0
                    for _em in _EMPTY_SYNC:
                        if _em in _have:
                            continue
                        _ek = (schema.DISPATCH.get(_em) or {}).get('rsp_key')
                        if not _ek:
                            continue
                        try:
                            _seq.append((_em, pbcodec.encode(_ek, {})))
                            _added += 1
                        except Exception:
                            pass
                    print('[replay] 空包同步补齐 %d 条（AZUR_EMPTY_SYNC=1）' % _added, flush=True)
                _skip = set()
                if os.environ.get('AZUR_SKIP_10009', '0') == '1':
                    _skip.add(10009)
                if os.environ.get('AZUR_SKIP_10006', '0') == '1':
                    _skip.add(10006)
                if _skip:
                    _seq = [(m, p) for (m, p) in _seq if m not in _skip]
                    print('[replay] 本批次已跳过 %s' % sorted(_skip), flush=True)
                for _m, _p in _seq:
                    rsp.append((_m, _p))
                print('[replay] 进场批次 %d 条: %s' % (len(_seq), [_m for _m, _ in _seq]), flush=True)
                print('[replay] 9103 cmd = %s / %s / %s  (AZUR_WM_CUT=%s)' % (
                    _wm.get('cmd'), _wm_2nd.get('cmd'), _wm_small.get('cmd'),
                    os.environ.get('AZUR_WM_CUT', '1')), flush=True)
            except Exception as _ew:
                print('[replay] 世界同步构造失败 %s' % str(_ew)[:80], flush=True)
            # [FIX-19] 下面这批「按参考实现补齐」的帧全是 filler 造的结构，
            #   内容经不起客户端校验，实测各自抛异常：
            #     6102 -> "TDHomeBuilding is null buildId = 1000, buildGuid = 5000"
            #             -> HomeStore.OnSCHome_6102 NullReferenceException
            #     6517 -> skillTpl.lua:30 attempt to index a nil value
            #     9900/5008 红点 -> "RedDot batch aborted: ArgumentOutOfRangeException"
            #   这些异常在登录早期抛出，直接把 LoadPlayerTask 带崩。
            #   默认不发；要试某一条用 AZUR_ENTRY_EXTRA=1。
            _extra = [(9126, lambda kk: filler.default_for(kk)),
                      (9105, lambda kk: {'u32s': [100]}),
                      (9147, lambda kk: filler.default_for(kk)),
                      (10006, lambda kk: content.hero_attr_sync()),
                      (10009, lambda kk: filler.default_for(kk)),
                      (9853, lambda kk: content.task_sync()),
                      (9400, lambda kk: filler.default_for(kk)),
                      (9505, lambda kk: filler.default_for(kk)),
                      (9002, lambda kk: filler.default_for(kk))]
            if os.environ.get('AZUR_ENTRY_EXTRA', '0') != '1':
                _extra = []
            for _xm, _xf in _extra:
                try:
                    _xk = (schema.DISPATCH.get(_xm) or {}).get('rsp_key')
                    if not _xk:
                        continue
                    rsp.append((_xm, pbcodec.encode(_xk, _xf(_xk))))
                except Exception as _xe:
                    print('[replay] 附加 %d 失败 %s' % (_xm, str(_xe)[:40]), flush=True)
            if os.environ.get('AZUR_ENTRY_EXTRA', '0') == '1':
                try:
                    rsp.append((6102, pbcodec.encode((schema.DISPATCH.get(6102) or {}).get('rsp_key'),
                                                content.home_sync())))
                    rsp.append((6517, pbcodec.encode((schema.DISPATCH.get(6517) or {}).get('rsp_key'),
                                                content.pet_info_sync())))
                except Exception as _eh:
                    print('[replay] 6102/6517 附加失败 %s' % str(_eh)[:50], flush=True)
            print('[replay] 9100 批次形状: %s' % [(m, len(x)) for m, x in rsp], flush=True)
            # ===== [P0-1] 进场批次：应答 or 推送（唯一变量开关）=====
            #   回复（旧行为，默认，可回退）：19~25 条全塞进 9100 的应答里，回显请求 seq。
            #   推送（官服形状）：9100 不进应答，批次由 _after_9100() 逐帧拨出，
            #     seq=0 + pushSeq 单调递增。docs/131 §0 的 10106 帧实测就是这样。
            global ENTRY_PUSH
            if os.environ.get('AZUR_ENTRY_MODE', 'reply') == 'push':
                ENTRY_PUSH = list(rsp)
                print('[replay] ENTRY_MODE=push 批次 %d 条已暂存（9100 本身回 %s）'
                      % (len(ENTRY_PUSH), os.environ.get('AZUR_9100_REPLY', 'none')), flush=True)
                if os.environ.get('AZUR_9100_REPLY', 'none') == 'empty':
                    return [(9100, b'')]
                return []
            return rsp
        except Exception as e:
            print('[replay] 9103 构造失败: %s' % str(e)[:80], flush=True)
            return (9103, b'')
    # ===== [R16] 9132 CSProtoWorldPoint：地图传送（对齐 LurukaPS handlers/world.js:416-471）=====
    if mid == 9132:
        try:
            _rq32 = decode_req(9132, raw) or {}
            _pt = int(_rq32.get('point_id') or req.get(1) or 0) or 10045
            _ctd = int(_rq32.get('client_trans_data') or req.get(4) or 0)
        except Exception:
            _pt, _ctd = 10045, 0
        _row = None
        try:
            for r_ in content.table('world_borthpos'):
                if int(r_.get('id') or 0) == _pt:
                    _row = r_
                    break
        except Exception:
            pass
        _unlocked = _ensure_unlocked_points() if _env_on('AZUR_WORLD_POINTS', '1') else set()
        if _row is not None and int(_row.get('lockPoint') or 0) != 0 and _pt not in _unlocked:
            print('[replay] 9132 拒绝未解锁传送点 point=%d（已解锁=%s）' % (_pt, sorted(_unlocked)), flush=True)
            _pt = 10045
            _row = next((r_ for r_ in content.table('world_borthpos') if int(r_.get('id') or 0) == _pt), None)
        _mx = int(_row.get('cityId') or 100) if _row is not None else 100
        _raw_pos, _pang = content.birth_pose(_pt, _mx)
        _ppos = _wire_pos(_raw_pos)
        _pare = content.area_id_for(_mx, _pt)
        # [R23] 传送时先清空全图仇恨（推 10808 ClearRelationGraph），防止传送走后仍卡在"战斗中"状态
        _old_map = int(WORLD_STATE.get('map_id') or 100)
        _out = []
        if _env_on('AZUR_WORLD_COMBAT', '1'):
            _out.extend(world_combat.reset_all_hatred_packets(WORLD_STATE, _old_map))
        # 传送时重置骑乘态并更新实时坐标缓存
        WORLD_STATE['map_id'] = _mx
        WORLD_STATE['live_pos'] = dict(_ppos)
        WORLD_STATE['live_angle'] = int(_pang)
        WORLD_STATE['live_area_id'] = int(_pare)
        WORLD_STATE['player_status'] = 0
        WORLD_STATE['mount_guid'] = 0
        WORLD_STATE['mount_move_status'] = 0
        _mv = {'pos': _ppos, 'move_status': 1, 'angle': _pang, 'area_id': _pare,
               'is_ground': 1, 'timestamp': int(time.time() * 1000)}
        _pl = {'player_id': pid, 'move': [_mv],
               'status': 0, 'host': True,
               'name': b'Tester', 'face': content.wardrobe(sex=2),
               'clothes_info': content.default_clothes_info(sex=2),
               'group': _active_world_group_payload(pid),
               'mount_status': 0}
        _tp_objs = (content.teleporter_world_objs(
            _unlocked, map_id=_mx, zigzag_pos=(os.environ.get('AZUR_ZZ_POS', '0') != '1'))
            if _env_on('AZUR_WORLD_POINTS', '1') else [])
        _wm19 = {'cmd': 19, 'creator_id': pid, 'map_id': _mx, 'player_id': pid,
                 'notify_id': pid, 'zone_id': 0, 'client_trans_data': _ctd,
                 'map_info': {'creator_id': pid, 'map_id': _mx, 'exist': True,
                              'area_id': _pare, 'area_line': 1,
                              'objs': _tp_objs, 'players': [_pl]}}
        _kpt = (schema.DISPATCH.get(9103) or {}).get('rsp_key')
        if _kpt:
            _out.append((9103, pbcodec.encode(_kpt, _wm19)))
        _out.append((9132, b''))
        _persist(pid)
        print('[replay] 9132 传送 point=%d -> map=%d area=%d raw_pos=%s (10808脱战 + 9103 cmd=19)'
              % (_pt, _mx, _pare, _raw_pos), flush=True)
        return _out

    # ===== [R23] 9102 CSProtoWorldMapActiveBehavior：传送点回血(type=3) / 摔落复位(type=1) =====
    if mid == 9102:
        try:
            _rq02 = decode_req(9102, raw) or {}
            _bt = int(_rq02.get('type') or 0)
            _out = []
            if _bt == 3:
                # 靠近/到达传送点恢复全队英雄与奇波满血（对齐 LurukaPS transpoint-recovery.js）
                _heroes = _ensure_heroes(pid)
                _souls = _ensure_soulessences(pid)
                _orns = _ensure_ornaments(pid)
                _h_hp_map = WORLD_STATE.setdefault('hero_hp', {})
                _infos = []
                for _h in _heroes:
                    _mhp, _msp = content.hero_battle_limits(
                        _h['conf_id'], _h.get('hero_lv', 1), hero=_h,
                        soulessences=_souls, ornaments=_orns)
                    _h_hp_map[int(_h['guid'])] = _mhp
                    _infos.append({'uuid': int(_h['guid']), 'hp': _mhp, 'sp': _msp, 'alive_state': 0, 'reason': 1})
                for _pt in _ensure_pets(pid):
                    if int(_pt.get('hero_id') or 0) > 0:
                        _infos.append({'uuid': int(_pt['guid']), 'sp': 100, 'alive_state': 0, 'reason': 1})
                if _infos:
                    _out.append((10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {'infos': _infos})))
                print('[world] 9102 type=3 传送点恢复全队血量 heroes=%d' % len(_heroes), flush=True)
            elif _bt == 1:
                # 摔落复位：清仇恨脱战并同步当前位置
                _cur_map = int(WORLD_STATE.get('map_id') or 100)
                if _env_on('AZUR_WORLD_COMBAT', '1'):
                    _out.extend(world_combat.reset_all_hatred_packets(WORLD_STATE, _cur_map))
                _out.append((9103, _player_status_9103_pb(pid, 19)))
                print('[world] 9102 type=1 摔落复位 -> 10808脱战 + 9103 cmd=19', flush=True)
            _out.append((9102, b''))
            return _out
        except Exception as _e02:
            print('[world] 9102 处理失败 %s' % str(_e02)[:60], flush=True)
            return [(9102, b'')]

    # ===== 大世界物体交互（采集/宝箱入包 + 传送点正常激活解锁 + [R26] 多阶段宝箱/谜题状态机与 9103 同步）=====
    if mid == 9133 and os.environ.get('AZUR_OBJ_INTERACT', '1') == '1':
        try:
            # [R33] 处于委托/材料/周本场景内时，优先交由 entrust_sys 处理触发点(type=13)与宝箱(type=30)
            if _env_on('AZUR_ENTRUST', '1') and isinstance(WORLD_STATE.get('entrust_run'), dict):
                _eoids = []
                _ack_chunks = bytearray()
                for _tg, _wt, _val in content._pb_fields(body or b''):
                    if _tg != 1 or _wt != 2:
                        continue
                    _obj_raw = b''
                    for _st, _swt, _sval in content._pb_fields(_val):
                        if _st == 1 and _swt == 2:
                            _obj_raw = _sval
                    if _obj_raw:
                        _wobj = pbcodec.decode('protocal.cs.WorldObj', _obj_raw)
                        if isinstance(_wobj, dict) and _wobj.get('obj_id'):
                            _eoids.append(int(_wobj['obj_id']))
                        _ack_chunks += content._pblen(1, content._pblen(1, _obj_raw))
                if _eoids:
                    _heroes_e = _ensure_heroes(pid)
                    _, _currs_e = _ensure_bag_and_currencies(pid)
                    _bi_e = _current_basic_info(pid, _currs_e)
                    _tgrp_e = _active_world_group_payload(pid)
                    _handled_e, _epkts, _erwds = entrust_sys.handle_dungeon_object_interact(
                        WORLD_STATE, pid, _eoids, _heroes_e, _bi_e,
                        spend_fn=_spend_costs_from_state, team_group=_tgrp_e)
                    if _handled_e:
                        _out_e = []
                        if _erwds:
                            _bc_e, _cids_e = _grant_rewards_to_state(pid, _erwds)
                            _biids_e = {int(r['itemid']) for r in _erwds if int(r.get('itemtype') or 3) == 3}
                            _emit_player_deltas(pid, _out_e, bag=_bc_e, basic=bool(_cids_e),
                                                changed_currs=_cids_e, changed_bag_ids=_biids_e)
                        # [R33b] 对齐 LurukaPS syncEntrustStage：必须先回 9133 ACK 完成本地触发点状态，再推 9513/9505 与 9103(cmd=47)，否则挑战计时器不会启动！
                        _out_e.append((9133, bytes(_ack_chunks)))
                        _out_e.extend(_epkts)
                        _persist(pid)
                        print('[entrust] 9133 副本交互 objs=%s -> 先ACK再推%d帧 奖励=%d'
                              % (_eoids, len(_epkts), len(_erwds)), flush=True)
                        return _out_e
            _pb = b''
            _n = 0
            _rwds = []
            _oids = []
            _sync_objs = []
            _mp = int(WORLD_STATE.get('map_id') or 100)
            _zz_9133 = (os.environ.get('AZUR_ZZ_POS', '0') != '1')
            if _env_on('AZUR_OBJ_INTERACT_REAL', '1'):
                _pb, _n, _rwds, _oids = content.world_obj_interact_rsp(
                    body, map_id=_mp, ws=WORLD_STATE, out_sync_objs=_sync_objs, zigzag_pos=_zz_9133)
            if not _pb:
                _req = decode_req(9133, raw) or {}
                _n = len(_req.get('objs') or []) or 1
                _k = (schema.DISPATCH.get(9133) or {}).get('rsp_key')
                _pb = pbcodec.encode(_k, {'objs': [{} for _ in range(_n)]}) if _k else b''
            _out = []
            _state_objs = []
            # [R16] 识别传送点/星脉节点激活：写入已解锁列表，并前置推送 9105 + 9103(cmd=2)
            if _env_on('AZUR_WORLD_POINTS', '1') and _oids:
                _unlocked = _ensure_unlocked_points()
                _activated_objs = []
                _added_pts = []
                for _oid in _oids:
                    _tp = content.teleporter_for_obj(_oid, map_id=_mp)
                    if not _tp:
                        continue
                    _tpid = int(_tp['point_id'])
                    if _tpid not in _unlocked:
                        _unlocked.add(_tpid)
                        _added_pts.append(_tpid)
                    _activated_objs.append({
                        'obj_id': int(_tp['obj_id']),
                        'active': True,
                        'complete': True,
                        'pos': _wire_pos(_tp['pos']),
                    })
                if _activated_objs:
                    _out.append((9105, pbcodec.encode('protocal.cs.CSRepeatedUint32',
                                                      {'u32s': sorted(_unlocked)})))
                    _state_objs.extend(_activated_objs)
                    print('[world] 9133 激活传送点 objs=%s 新增点=%s 当前已解锁=%s'
                          % ([o['obj_id'] for o in _activated_objs], _added_pts, sorted(_unlocked)), flush=True)
            # [R26] 合并已完成/状态变化的宝箱、解谜、可破坏物，前置推送 9103(cmd=2) 更新客户端 ServerMap 与 SetStateComplete
            _seen_s = {int(o.get('obj_id') or 0) for o in _state_objs}
            for _so in _sync_objs:
                _soid = int(_so.get('obj_id') or 0)
                if _soid and _soid not in _seen_s:
                    _state_objs.append(_so)
                    _seen_s.add(_soid)
            if _state_objs:
                _k3 = (schema.DISPATCH.get(9103) or {}).get('rsp_key') or 'protocal.cs.WorldMapNotify'
                _ar = int(WORLD_STATE.get('live_area_id') or 100004)
                _out.append((9103, pbcodec.encode(_k3, {
                    'cmd': 2, 'creator_id': pid, 'map_id': _mp, 'player_id': pid,
                    'notify_id': pid, 'zone_id': 0,
                    'map_info': {'creator_id': pid, 'map_id': _mp, 'exist': True,
                                 'area_id': _ar, 'objs': _state_objs},
                })))
            # [R16/R19] 采集/宝箱真实掉落入包并前置推送 5008 增量（分离 attr_infos）
            _need_save = bool(_oids or _state_objs)
            if _env_on('AZUR_BAG_CURRENCY', '1') and _rwds:
                _bc, _cids = _grant_rewards_to_state(pid, _rwds)
                if _bc or _cids:
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                    _need_save = True
            if _state_objs and any(o.get('complete') for o in _state_objs):
                _emit_activity_progress(_out, 12072, 1)
                _need_save = True
            if _need_save:
                _persist(pid)
            _out.append((9133, _pb))
            print('[replay] 9133 交互回执 %d 个物体 %d B 同步9103=%d 掉落=%s -> %s'
                  % (_n, len(_pb), len(_state_objs), [(r.get('itemid'), r.get('itemnum')) for r in _rwds[:4]],
                     [(m, len(b)) for m, b in _out]), flush=True)
            return _out
        except Exception as _e:
            print('[replay] 9133 回执失败 %s' % str(_e)[:60], flush=True)

    # ===== [R16] 11073 StateUpdate / 9101 WorldMapMove 实时位置嗅探（静默不回空包，供坐骑上马 9117 复用实时坐标）=====
    if mid in (11073, 9101):
        try:
            _su = decode_req(mid, raw) or {}
            _mm = _su.get('move_msg') if mid == 11073 else _su
            _mvs = (_mm or {}).get('move') or []
            if _mvs:
                _last = _mvs[-1].get('info') or {}
                _lp = _last.get('pos')
                if isinstance(_lp, dict) and ('x' in _lp or 'y' in _lp or 'z' in _lp):
                    WORLD_STATE['live_pos'] = {
                        'x': int(_lp.get('x', 0)),
                        'y': int(_lp.get('y', 0)),
                        'z': int(_lp.get('z', 0)),
                    }
                    if 'angle' in _last:
                        WORLD_STATE['live_angle'] = int(_last.get('angle') or 0)
                    if _last.get('area_id'):
                        WORLD_STATE['live_area_id'] = int(_last.get('area_id') or 100004)
                    if time.time() - float(WORLD_STATE.get('_last_save_ts') or 0) >= 5.0:
                        _persist(pid)
        except Exception:
            pass
        return None

    # ===== [R18] 奇波坐骑零食袋（6562/6566 -> 6567，修 PageMountSnackBag 添加食物不保存）=====
    if mid in (6562, 6566) and _env_on('AZUR_SNACK_BAG', '1'):
        try:
            _bags = _ensure_snack_bags(pid)
            _bag_changed = False
            if mid == 6562:  # CSProtoOperateSnackBag
                _rq = decode_req(6562, raw) or {}
                _sb = int(_rq.get('source_bag') or 1)
                _tb = int(_rq.get('target_bag') or _sb)
                _op = int(_rq.get('operate_type') or 0)
                _iid = int(_rq.get('item_id') or 0)
                _inum = int(_rq.get('item_num') or 0)
                _ss = int(_rq.get('source_slot') or 0)
                _ts = int(_rq.get('target_slot') or 0)
                if _sb in (1, 2) and 0 <= _ss < 4:
                    _bag = _bags[_sb]
                    _slot = _bag['items'][_ss]
                    if _op == 1 and _iid > 0 and _inum > 0:  # 添加/补充食物
                        _cap = content._game_int('SNACKBAG_SLOT_FOOD_MAX_LIMIT', 999)
                        _same = (int(_slot['item_id']) == _iid)
                        _base_n = int(_slot['item_num']) if _same else 0
                        if _base_n + _inum <= _cap:
                            _ok, _bc, _ = _spend_costs_from_state(pid, [{'itemtype': 3, 'itemid': _iid, 'itemnum': _inum}])
                            if _ok:
                                if (not _same) and int(_slot['item_num']) > 0 and int(_slot['item_id']) > 0:
                                    _grant_rewards_to_state(pid, [{'itemtype': 3, 'itemid': int(_slot['item_id']), 'itemnum': int(_slot['item_num'])}])
                                _bag['items'][_ss] = {'item_id': _iid, 'item_num': _base_n + _inum}
                                _bag_changed = True
                    elif _op == 0:  # 卸下整格食物并返还背包
                        if int(_slot['item_num']) > 0 and int(_slot['item_id']) > 0:
                            _grant_rewards_to_state(pid, [{'itemtype': 3, 'itemid': int(_slot['item_id']), 'itemnum': int(_slot['item_num'])}])
                            _bag_changed = True
                        _bag['items'][_ss] = {'item_id': 0, 'item_num': 0}
                    elif _op == 2 and _tb in (1, 2) and 0 <= _ts < 4:  # 交换槽位
                        _bags[_sb]['items'][_ss], _bags[_tb]['items'][_ts] = _bags[_tb]['items'][_ts], _bags[_sb]['items'][_ss]
            else:  # 6566 CSProtoSetSnackBagNum
                _entries = content.decode_set_snack_bag_num(body)
                for _bt, _num in _entries:
                    _cap = content._game_int('PET_SATIETY_MAX_VALUE' if _bt == 1 else 'MAX_CHARGE_SATIETY_VALUE', 100)
                    _bags[_bt]['num'] = max(0, min(_cap, int(_num)))
            _out = []
            if _bag_changed:
                _emit_player_deltas(pid, _out, bag=True)
            _pb67 = _snack_bags_pb(pid)
            _out.append((6567, _pb67))
            _out.append((mid, b''))
            _persist(pid)
            print('[snack] id=%d bag1=%s -> %s'
                  % (mid, _bags[1], [(m, len(b)) for m, b in _out]), flush=True)
            return _out
        except Exception as _esn:
            print('[snack] id=%d 失败 %s' % (mid, str(_esn)[:70]), flush=True)
            return [(mid, b'')]

    # ===== [R18] 奇波加锁 / 小屋整理与改名 / 抚摸好感（6521/6541/6543/6546/6555/6534）=====
    if mid in (6521, 6541, 6543, 6546, 6555, 6534) and _env_on('AZUR_STARTER_PETS', '1'):
        try:
            _pets = _ensure_pets(pid)
            _boxes = _ensure_pet_boxes(pid)
            _rq = decode_req(mid, raw) or {}
            if mid == 6521:  # CSProtoPetLock
                _pg = int(_rq.get('guid') or 0)
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pg), None)
                if _pet is not None:
                    _pet['is_lock'] = bool(_rq.get('lock_operate'))
                _persist(pid)
                _pbp = pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))
                return [(6517, _pbp), (6521, b'')]
            if mid == 6541:  # CSProtoSetPetBoxInfo
                _pg = int(_rq.get('guid') or 0)
                _bid = int(_rq.get('box_id') or 0)
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pg), None)
                _out = []
                if _pet is not None and _bid >= 101:
                    _pet['box_id'] = _bid
                    _bidx = _bid // 100
                    if not any(int(b.get('id') or 0) == _bidx for b in _boxes):
                        _boxes.append({'id': _bidx, 'box_name': (u'\u5947\u6ce2\u5c0f\u5c4b%d' % _bidx).encode('utf-8')})
                        _out.append((6547, pbcodec.encode('protocal.cs.CSPetBoxInfoSync', content.pet_box_sync(_boxes))))
                _persist(pid)
                _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))))
                _out.append((6541, b''))
                return _out
            if mid == 6543:  # CSProtoExchangePetBoxId
                _pa = next((p for p in _pets if int(p.get('guid') or 0) == int(_rq.get('guid') or 0)), None)
                _pb_t = next((p for p in _pets if int(p.get('guid') or 0) == int(_rq.get('target_guid') or 0)), None)
                if _pa is not None and _pb_t is not None:
                    _pa['box_id'], _pb_t['box_id'] = _pb_t.get('box_id', 101), _pa.get('box_id', 101)
                _persist(pid)
                return [(6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))), (6543, b'')]
            if mid == 6546:  # CSProtoPetBoxRename
                _bidx = int(_rq.get('box_id') or 1)
                _nm = _normalize_utf8_name(_rq.get('box_name'), 20)
                _bx = next((b for b in _boxes if int(b.get('id') or 0) == _bidx), None)
                if _nm:
                    if _bx is not None:
                        _bx['box_name'] = _nm
                    else:
                        _boxes.append({'id': _bidx, 'box_name': _nm})
                _persist(pid)
                return [(6547, pbcodec.encode('protocal.cs.CSPetBoxInfoSync', content.pet_box_sync(_boxes))), (6546, b'')]
            if mid == 6555:  # CSProtoPetCaressCount
                return [(6555, b'')]
            if mid == 6534:  # CSProtoPetCaress
                _pg = int(_rq.get('u64') or 0)
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pg), None)
                _eadd, _ladd = content.apply_pet_caress(_pet) if _pet is not None else (0, 0)
                _persist(pid)
                _pbp = pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))
                _pbr = pbcodec.encode('protocal.cs.SCPetFavorAddInfo', {
                    'pet_guid': _pg, 'favor_exp_add': _eadd, 'favor_lv_add': _ladd,
                })
                print('[pet] 6534 抚摸 guid=%d +exp=%d +lv=%d' % (_pg, _eadd, _ladd), flush=True)
                return [(6517, _pbp), (6534, _pbr)]
        except Exception as _epx:
            print('[pet] id=%d 交互失败 %s' % (mid, str(_epx)[:60]), flush=True)
            return [(mid, b'')]

    # ===== [R18/R19/R20] 角色与奇波完整养成（6001升级/6016符文/6017突破/6018合成/6019突破奖/6007技能/6055定弦/6008升星/6509奇波升级/11912源脉注能/6533资质果/6510奇波进化）=====
    if mid in (6001, 6007, 6008, 6016, 6017, 6018, 6019, 6055, 6509, 6510, 6533, 11912) and _env_on('AZUR_PROGRESSION', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _heroes = _ensure_heroes(pid)
            _pets = _ensure_pets(pid)
            _souls = _ensure_soulessences(pid)
            _orns = _ensure_ornaments(pid)
            _plv = int((content.load_json('player.json', {}) or {}).get('lv') or 60)
            _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
            _k9 = (schema.DISPATCH.get(10009) or {}).get('rsp_key')
            _out = []

            def _push_hero_battle(h):
                if _k6:
                    _out.append((10006, pbcodec.encode(_k6, content.hero_attr_sync_one(
                        h['guid'], h['conf_id'], hero=h, soulessences=_souls, ornaments=_orns))))
                if _k9:
                    _mhp, _msp = content.hero_battle_limits(
                        h['conf_id'], h.get('hero_lv', 1), hero=h, soulessences=_souls, ornaments=_orns)
                    _out.append((10009, pbcodec.encode(_k9, {'infos': [{
                        'uuid': int(h['guid']), 'hp': _mhp, 'sp': _msp, 'reason': 1, 'alive_state': 0,
                    }]})))

            def _push_pet_battle(pt):
                if _k6:
                    _oh = next((h for h in _heroes if int(h.get('guid') or 0) == int(pt.get('hero_id') or 0)), None)
                    _ha = content.hero_base_attrs(_oh['conf_id'], _oh.get('hero_lv', 1)) if _oh else None
                    _out.append((10006, pbcodec.encode(_k6, content.pet_attr_sync_one(pt, _ha))))

            if mid == 6001:  # CSProtoLvUpHero
                _hguid = int(_rq.get('hero_id') or 0)
                _hero = next((h for h in _heroes if int(h.get('guid') or 0) == _hguid), None)
                if _hero is not None:
                    _plan = content.compute_level_up('hero', _hero.get('hero_lv', 1), _hero.get('hero_exp', 0),
                                                     _rq.get('items') or [], player_lv=_plv)
                    if _plan:
                        _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _hero['hero_lv'] = _plan['new_lv']
                            _hero['hero_exp'] = _plan['new_exp']
                            _emit_player_deltas(pid, _out, bag=_bc, heroes=_heroes, basic=True, changed_currs=_cids)
                            _push_hero_battle(_hero)
                            _emit_activity_progress(_out, 15000, 1)
                            _persist(pid)
                            print('[prog] 6001 角色升级 conf=%d -> lv=%d exp=%d gold=-%d'
                                  % (_hero['conf_id'], _hero['hero_lv'], _hero['hero_exp'], _plan['gold_cost']), flush=True)
                _out.append((6001, content._rewards_pb([], src=0)))
                return _out

            if mid == 6016:  # CSProtoHeroRuneEquip
                _hguid = int(_rq.get('hero_id') or 0)
                _hero = next((h for h in _heroes if int(h.get('guid') or 0) == _hguid), None)
                _rsp_obj = {'atrrs': [], 'skills': []}
                if _hero is not None:
                    _items, _ = _ensure_bag_and_currencies(pid)
                    _plan = content.plan_hero_rune_equip(
                        _hero, _rq.get('slot_ids') or [], bag_items=_items,
                        use_gift_item=bool(_rq.get('useGiftItem')))
                    if _plan:
                        _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _hero['rune_ids'] = _plan['new_rune_ids']
                            _emit_player_deltas(pid, _out, bag=_bc, heroes=[_hero], basic=bool(_cids), changed_currs=_cids)
                            _push_hero_battle(_hero)
                            _persist(pid)
                            _rsp_obj = {'atrrs': _plan['atrrs'], 'skills': _plan['skills']}
                            print('[prog] 6016 符文装配 conf=%d rank=%d runes=%s'
                                  % (_hero['conf_id'], _hero.get('hero_rank', 1), _hero['rune_ids']), flush=True)
                _out.append((6016, pbcodec.encode('protocal.cs.SCHeroRuneAttrChange', _rsp_obj)))
                return _out

            if mid == 6017:  # CSProtoHeroRuneLevelUp（角色突破升阶）
                _hguid = int(_rq.get('hero_id') or 0)
                _hero = next((h for h in _heroes if int(h.get('guid') or 0) == _hguid), None)
                _rsp_obj = {'atrrs': [], 'skills': []}
                if _hero is not None:
                    _plan = content.plan_hero_rune_level_up(_hero)
                    if _plan:
                        _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _hero['hero_rank'] = _plan['next_rank']
                            _hero['rune_ids'] = _plan['next_rune_ids']
                            _emit_player_deltas(pid, _out, bag=_bc, heroes=[_hero], basic=bool(_cids), changed_currs=_cids)
                            _push_hero_battle(_hero)
                            _persist(pid)
                            _rsp_obj = {'atrrs': _plan['atrrs'], 'skills': []}
                            print('[prog] 6017 角色突破 conf=%d -> rank=%d'
                                  % (_hero['conf_id'], _hero['hero_rank']), flush=True)
                _out.append((6017, pbcodec.encode('protocal.cs.SCHeroRuneAttrChange', _rsp_obj)))
                return _out

            if mid == 6018:  # CSProtoComposeRune
                _iid = int(_rq.get('item_id') or 0)
                _num = int(_rq.get('num') or 1)
                _equip = bool(_rq.get('equip'))
                _items, _ = _ensure_bag_and_currencies(pid)
                _plan = content.plan_compose_rune(_iid, _num, bag_items=_items)
                _rwds = []
                if _plan:
                    _ok, _bc1, _cids1 = _spend_costs_from_state(pid, _plan['costs'])
                    if _ok:
                        _bc2, _cids2 = _grant_rewards_to_state(pid, _plan['rewards'])
                        _emit_player_deltas(pid, _out, bag=(_bc1 or _bc2), changed_currs=(_cids1 | _cids2))
                        _persist(pid)
                        _rwds = _plan['rewards']
                        print('[prog] 6018 符文合成 item=%d x%d' % (_iid, _num), flush=True)
                _rsp18 = bytearray()
                _rsp18 += content._pblen(1, content._rewards_pb(_rwds, src=0))
                if _equip:
                    _rsp18 += content._pbvar(2, 1)
                _out.append((6018, bytes(_rsp18)))
                return _out

            if mid == 6019:  # CSProtoHeroRankReward
                _hguid = int(_rq.get('hero_id') or 0)
                _rid = int(_rq.get('rank_id') or 0)
                _hero = next((h for h in _heroes if int(h.get('guid') or 0) == _hguid), None)
                _rwds = []
                if _hero is not None:
                    _plan = content.plan_hero_rank_reward(_hero, rank_id=_rid)
                    if _plan['rewards']:
                        _bc, _cids = _grant_rewards_to_state(pid, _plan['rewards'])
                        _hero['hero_rank_reward'] = _plan['new_mask']
                        _emit_player_deltas(pid, _out, bag=_bc, heroes=[_hero], basic=bool(_cids), changed_currs=_cids)
                        _persist(pid)
                        _rwds = _plan['rewards']
                        print('[prog] 6019 突破奖励 conf=%d mask=%d rwds=%s'
                              % (_hero['conf_id'], _hero['hero_rank_reward'], _rwds), flush=True)
                _out.append((6019, content._rewards_pb(_rwds, src=0)))
                return _out

            if mid == 6007:  # CSProtoLvUpSkill
                _hguid = int(_rq.get('hero_id') or 0)
                _slot = int(_rq.get('skill_id') or 0)
                _hero = next((h for h in _heroes if int(h.get('guid') or 0) == _hguid), None)
                if _hero is not None:
                    _plan = content.plan_hero_skill_up(_hero, _slot)
                    if _plan:
                        _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _hero['system_skill_levels'] = _plan['new_levels']
                            _emit_player_deltas(pid, _out, bag=_bc, heroes=[_hero], basic=bool(_cids), changed_currs=_cids)
                            _push_hero_battle(_hero)
                            _persist(pid)
                            print('[prog] 6007 技能升级 conf=%d slot=%d -> lv=%d'
                                  % (_hero['conf_id'], _slot, _plan['next_lv']), flush=True)
                _out.append((6007, b''))
                return _out

            if mid == 6055:  # CSProtoGradeUpHero（角色定弦/命座）
                _hguid = int(_rq.get('u64') or 0)
                _hero = next((h for h in _heroes if int(h.get('guid') or 0) == _hguid), None)
                _rwds = []
                if _hero is not None:
                    _plan = content.plan_hero_grade_up(_hero)
                    if _plan:
                        _ok, _bc1, _cids1 = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _bc2, _cids2 = _grant_rewards_to_state(pid, _plan['rewards'])
                            _hero['hero_star'] = int(_hero.get('hero_star') or 0)
                            _hero['hero_grade'] = _plan['next_grade']
                            _changed_iids = {int(c['itemid']) for c in (_plan['costs'] + _plan['rewards'])
                                             if int(c.get('itemtype') or 3) == 3}
                            # [R21] 对齐官服 OB1.0 (06236..06240) + HeroData.Populate(HeroItemInfo):
                            #   1) 推送 10006/10009 (seq=0) 更新战斗属性；
                            #   2) 合并成单条紧凑 5008 (seq=0，同时含 heros_info[带 tag7 hero_star] + 变动 sbag_infos)；
                            #   3) 6055 应答仅在 6 命有头像奖励时带 Rewards(src=128)，1~5 命回空 b''。
                            _push_hero_battle(_hero)
                            _emit_player_deltas(pid, _out,
                                                bag=(_bc1 or _bc2),
                                                heroes=[_hero],
                                                basic=bool(_cids1 | _cids2),
                                                changed_currs=(_cids1 | _cids2),
                                                changed_bag_ids=_changed_iids)
                            _persist(pid)
                            _rwds = _plan['rewards']
                            print('[prog] 6055 角色定弦 conf=%d -> grade=%d star=%d rwds=%s'
                                  % (_hero['conf_id'], _hero['hero_grade'], _hero['hero_star'], _rwds), flush=True)
                _out.append((6055, content._rewards_pb(_rwds, src=128) if _rwds else b''))
                return _out

            if mid == 6008:  # CSProtoStarUpHero
                _hguid = int(_rq.get('u64') or 0)
                _hero = next((h for h in _heroes if int(h.get('guid') or 0) == _hguid), None)
                if _hero is not None:
                    _hero['hero_star'] = min(6, int(_hero.get('hero_star') or 0) + 1)
                    _emit_player_deltas(pid, _out, heroes=[_hero])
                    _push_hero_battle(_hero)
                    _persist(pid)
                    print('[prog] 6008 角色升星 conf=%d -> star=%d'
                          % (_hero['conf_id'], _hero['hero_star']), flush=True)
                _out.append((6008, b''))
                return _out

            if mid == 6509:  # CSProtoLvUpPet
                _pguid = int(_rq.get('pet_id') or 0)
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pguid), None)
                if _pet is not None:
                    _plan = content.compute_level_up('pet', _pet.get('lv', 1), _pet.get('exp', 0),
                                                     _rq.get('items') or [], player_lv=_plv)
                    if _plan:
                        _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _pet['lv'] = _plan['new_lv']
                            _pet['exp'] = _plan['new_exp']
                            _push_pet_battle(_pet)
                            _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))))
                            _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                            _emit_activity_progress(_out, 15002, 1)
                            _persist(pid)
                            print('[prog] 6509 奇波升级 cid=%d -> lv=%d exp=%d'
                                  % (_pet['config_id'], _pet['lv'], _pet['exp']), flush=True)
                _out.append((6509, content._rewards_pb([], src=0)))
                return _out

            if mid == 11912:  # CSProtoKiboStarLinkSoulUpdate（奇波源脉注能）
                _pguid = int(_rq.get('u64') or 0)
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pguid), None)
                if _pet is not None:
                    _plan = content.plan_pet_star_soul_update(_pet)
                    if _plan:
                        _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _pet['soul_link_level'] = _plan['new_soul_link_level']
                            _pet['inherent_skills'] = _plan['new_skills']
                            _push_pet_battle(_pet)
                            _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))))
                            _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                            _emit_activity_progress(_out, 15002, 1)
                            _persist(pid)
                            _st = _pet['soul_link_level'] >> 32
                            _nd = _pet['soul_link_level'] & 0xFFFFFFFF
                            print('[prog] 11912 奇波源脉注能 cid=%d -> group=%d node=%d'
                                  % (_pet['config_id'], _st, _nd), flush=True)
                _out.append((11912, b''))
                return _out

            if mid == 6533:  # CSProtoLvUpComprehension（奇波资质果培养）
                _pguid = int(_rq.get('pet_id') or 0)
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pguid), None)
                if _pet is not None:
                    _plan = content.plan_pet_comprehension(_pet, _rq.get('items') or [])
                    if _plan:
                        _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _pet['comprehension'] = _plan['comprehension']
                            if _plan['favor_add'] > 0:
                                content.apply_pet_caress(_pet, exp_add=_plan['favor_add'])
                            _push_pet_battle(_pet)
                            _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))))
                            _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                            _emit_activity_progress(_out, 15002, 1)
                            _persist(pid)
                            print('[prog] 6533 奇波资质培养 cid=%d +favor=%d'
                                  % (_pet['config_id'], _plan['favor_add']), flush=True)
                _out.append((6533, b''))
                return _out

            if mid == 6510:  # CSProtoRankUpPet（奇波进化）
                _pguid = int(_rq.get('u64') or 0)
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pguid), None)
                if _pet is not None:
                    _plan = content.plan_pet_evolution(_pet)
                    if _plan:
                        _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                        if _ok:
                            _pet.update(_plan['update'])
                            _ms = _ensure_mount_state(pid)
                            _out.append((6565, pbcodec.encode('protocal.cs.PlayerMountInfo',
                                                              content.mount_info_payload(_pets, _ms))))
                            _push_pet_battle(_pet)
                            _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))))
                            _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                            _emit_activity_progress(_out, 15002, 1)
                            _persist(pid)
                            print('[prog] 6510 奇波进化 %d -> %d rank=%d'
                                  % (_plan['from_conf_id'], _plan['to_conf_id'], _pet['rank']), flush=True)
                _out.append((6510, b''))
                return _out
        except Exception as _epr:
            print('[prog] id=%d 养成处理失败 %s' % (mid, str(_epr)[:70]), flush=True)
            if mid in (6001, 6019, 6055, 6509):
                return [(mid, content._rewards_pb([], src=128 if mid == 6055 else 0))]
            return [(mid, b'')]

    # ===== [R20] 武器(星器/灵子) 与 饰品(Ornament) 完整装备系统（13 条协议）=====
    if mid in (6046, 6047, 6048, 6049, 6050, 6051, 6020, 6021, 6022, 6023, 6027, 6028, 6034, 6035, 10205) and _env_on('AZUR_EQUIPMENT', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _heroes = _ensure_heroes(pid)
            _souls = _ensure_soulessences(pid)
            _orns = _ensure_ornaments(pid)
            _plv = int((content.load_json('player.json', {}) or {}).get('lv') or 60)
            _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
            _k9 = (schema.DISPATCH.get(10009) or {}).get('rsp_key')
            _out = []

            def _push_eq_battle(hlist):
                seen_h = set()
                for h in (hlist or []):
                    if h is None:
                        continue
                    hg = int(h.get('guid') or 0)
                    if hg in seen_h:
                        continue
                    seen_h.add(hg)
                    if _k6:
                        _out.append((10006, pbcodec.encode(_k6, content.hero_attr_sync_one(
                            hg, h['conf_id'], hero=h, soulessences=_souls, ornaments=_orns))))
                    if _k9:
                        _mhp, _msp = content.hero_battle_limits(
                            h['conf_id'], h.get('hero_lv', 1), hero=h, soulessences=_souls, ornaments=_orns)
                        _out.append((10009, pbcodec.encode(_k9, {'infos': [{
                            'uuid': hg, 'hp': _mhp, 'sp': _msp, 'reason': 1, 'alive_state': 0,
                        }]})))

            def _wearer_of_soul(s):
                wg = int((s or {}).get('wear_hero') or 0)
                return [h for h in _heroes if int(h.get('guid') or 0) == wg] if wg else []

            def _wearer_of_orn(o):
                wg = int((o or {}).get('wear_hero') or 0)
                return [h for h in _heroes if int(h.get('guid') or 0) == wg] if wg else []

            if mid == 6046:  # CSProtoMoveSoulEssence
                _res = equip_sys.apply_move_soulessence(_heroes, _souls, _rq.get('hero_id'), _rq.get('guid'))
                if _res:
                    _ch, _cs = _res
                    _emit_player_deltas(pid, _out, heroes=_ch, soulessences=_cs)
                    _push_eq_battle(_ch)
                    _persist(pid)
                    print('[equip] 6046 武器穿戴 hero=%s soul=%s' % (_rq.get('hero_id'), _rq.get('guid')), flush=True)
                _out.append((6046, b''))
                return _out

            if mid == 6048:  # CSProtoSetLockSoulEssence
                _cs = equip_sys.apply_lock_soulessence(_souls, _rq.get('guid'), _rq.get('guids'), bool(_rq.get('lock')))
                if _cs:
                    _emit_player_deltas(pid, _out, soulessences=_cs)
                    _persist(pid)
                _out.append((6048, b''))
                return _out

            if mid == 6047:  # CSProtoComposeSoulEssence（武器升级）
                _plan = equip_sys.plan_compose_soulessence(_souls, _rq.get('guid'), _rq.get('costs'), _rq.get('cost_items'))
                if _plan:
                    _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                    if _ok:
                        _del = set(_plan['consumed_guids'])
                        if _del:
                            WORLD_STATE['soulessences'] = [s for s in _souls if int(s.get('guid') or 0) not in _del]
                            _souls = WORLD_STATE['soulessences']
                        _tgt = _plan['target']
                        _tgt['lv'] = _plan['new_lv']
                        _tgt['exp'] = _plan['new_exp']
                        _biids = {int(c['itemid']) for c in _plan['costs'] if int(c.get('itemtype') or 3) == 3}
                        _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids,
                                            changed_bag_ids=_biids, soulessences=[_tgt], del_souls=list(_del))
                        _push_eq_battle(_wearer_of_soul(_tgt))
                        _emit_activity_progress(_out, 15001, 1)
                        _persist(pid)
                        print('[equip] 6047 武器升级 guid=%d -> lv=%d exp=%d del=%d'
                              % (_tgt['guid'], _tgt['lv'], _tgt['exp'], len(_del)), flush=True)
                _out.append((6047, content._rewards_pb([], src=0)))
                return _out

            if mid == 6049:  # CSProtoRankUpSoulEssence（武器突破）
                _plan = equip_sys.plan_rank_up_soulessence(_souls, _rq.get('guid'), player_lv=_plv)
                if _plan:
                    _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                    if _ok:
                        _tgt = _plan['target']
                        _tgt['rank'] = _plan['next_rank']
                        _biids = {int(c['itemid']) for c in _plan['costs'] if int(c.get('itemtype') or 3) == 3}
                        _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids,
                                            changed_bag_ids=_biids, soulessences=[_tgt])
                        _push_eq_battle(_wearer_of_soul(_tgt))
                        _persist(pid)
                        print('[equip] 6049 武器突破 guid=%d -> rank=%d' % (_tgt['guid'], _tgt['rank']), flush=True)
                _out.append((6049, b''))
                return _out

            if mid == 6050:  # CSProtoRisingStarSoulEssence（武器精炼升星）
                _plan = equip_sys.plan_rising_star_soulessence(_heroes, _souls, _rq.get('guid'),
                                                               _rq.get('guids'), _rq.get('cost_items'))
                if _plan:
                    _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                    if _ok:
                        _del = set(_plan['consumed_guids'])
                        if _del:
                            WORLD_STATE['soulessences'] = [s for s in _souls if int(s.get('guid') or 0) not in _del]
                            _souls = WORLD_STATE['soulessences']
                        _tgt = _plan['target']
                        _tgt['advance'] = _plan['next_advance']
                        _biids = {int(c['itemid']) for c in _plan['costs'] if int(c.get('itemtype') or 3) == 3}
                        _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids,
                                            changed_bag_ids=_biids, soulessences=[_tgt], del_souls=list(_del))
                        _push_eq_battle(_wearer_of_soul(_tgt))
                        _emit_activity_progress(_out, 15001, 1)
                        _persist(pid)
                        print('[equip] 6050 武器精炼 guid=%d -> advance=%d del=%d'
                              % (_tgt['guid'], _tgt['advance'], len(_del)), flush=True)
                _out.append((6050, content._rewards_pb([], src=0)))
                return _out

            if mid == 6051:  # CSProtoDecomposeSoulEssence（武器分解）
                _plan = equip_sys.plan_decompose_soulessence(_heroes, _souls, _rq.get('guids'))
                _rwds = []
                if _plan:
                    _del = set(_plan['selected'])
                    WORLD_STATE['soulessences'] = [s for s in _souls if int(s.get('guid') or 0) not in _del]
                    _souls = WORLD_STATE['soulessences']
                    _bc, _cids = _grant_rewards_to_state(pid, _plan['rewards'])
                    _biids = {int(r['itemid']) for r in _plan['rewards'] if int(r.get('itemtype') or 3) == 3}
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids,
                                        changed_bag_ids=_biids, soulessences=[], del_souls=list(_del))
                    _persist(pid)
                    _rwds = _plan['rewards']
                    print('[equip] 6051 武器分解 del=%d rwds=%s' % (len(_del), _rwds), flush=True)
                _out.append((6051, content._rewards_pb(_rwds, src=155)))
                return _out

            if mid == 6020:  # CSProtoMoveOrnament（饰品穿戴/替换）
                _res = equip_sys.apply_move_ornament(_heroes, _orns, _rq.get('hero_id'), _rq.get('ornament_guid'))
                if _res:
                    _ch, _co = _res
                    _out.append((6029, _ornament_sync_pb(pid, ornaments=_orns)))
                    _emit_player_deltas(pid, _out, heroes=_ch)
                    _push_eq_battle(_ch)
                    _persist(pid)
                    print('[equip] 6020 饰品穿戴 hero=%s orn=%s' % (_rq.get('hero_id'), _rq.get('ornament_guid')), flush=True)
                _out.append((6020, b''))
                return _out

            if mid == 6027:  # CSProtoRemoveOrnament（饰品卸下）
                _res = equip_sys.apply_remove_ornament(_heroes, _orns, _rq.get('hero_id'),
                                                       _rq.get('type'), bool(_rq.get('remove_all')))
                if _res:
                    _ch, _co = _res
                    _out.append((6029, _ornament_sync_pb(pid, ornaments=_orns)))
                    _emit_player_deltas(pid, _out, heroes=_ch)
                    _push_eq_battle(_ch)
                    _persist(pid)
                _out.append((6027, b''))
                return _out

            if mid == 6028:  # CSProtoQuickWear（一键穿戴武器+饰品）
                _res = equip_sys.apply_quick_wear(_heroes, _souls, _orns, _rq.get('hero_guid'),
                                                  _rq.get('soulessence_guid'), _rq.get('ornament_guids'))
                if _res:
                    _ch, _cs, _co = _res
                    _out.append((6029, _ornament_sync_pb(pid, ornaments=_orns)))
                    _emit_player_deltas(pid, _out, heroes=_ch, soulessences=(_cs if _cs else None))
                    _push_eq_battle(_ch)
                    _persist(pid)
                    print('[equip] 6028 一键穿戴 hero=%s soul=%s orns=%s'
                          % (_rq.get('hero_guid'), _rq.get('soulessence_guid'), _rq.get('ornament_guids')), flush=True)
                _out.append((6028, b''))
                return _out

            if mid == 6022:  # CSProtoSetLockOrnament
                _item = equip_sys.apply_lock_ornament(_orns, _rq.get('guid'), bool(_rq.get('lock')))
                if _item is not None:
                    _out.append((6029, _ornament_sync_pb(pid, ornaments=[_item])))
                    _persist(pid)
                _out.append((6022, b''))
                return _out

            if mid == 6021:  # CSProtoUpgradeOrnament（饰品强化）
                _plan = equip_sys.plan_upgrade_ornament(_orns, _rq.get('u32'))
                if _plan:
                    _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                    if _ok:
                        _tgt = _plan['target']
                        _tgt['lv'] = _plan['next_lv']
                        _biids = {int(c['itemid']) for c in _plan['costs'] if int(c.get('itemtype') or 3) == 3}
                        _out.append((6029, _ornament_sync_pb(pid, ornaments=_orns)))
                        _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids),
                                            changed_currs=_cids, changed_bag_ids=_biids)
                        _push_eq_battle(_wearer_of_orn(_tgt))
                        _persist(pid)
                        print('[equip] 6021 饰品强化 guid=%d -> lv=%d' % (_tgt['guid'], _tgt['lv']), flush=True)
                _out.append((6021, b''))
                return _out

            if mid == 6034:  # CSProtoOrnamentGradeUp（饰品升星）
                _plan = equip_sys.plan_ornament_grade_up(_heroes, _orns, _rq.get('target_guid'), _rq.get('material_guids'))
                _rwds = []
                if _plan:
                    _ok, _bc1, _cids1 = _spend_costs_from_state(pid, _plan['costs'])
                    if _ok:
                        _del = set(_plan['consumed_guids'])
                        WORLD_STATE['ornaments'] = [o for o in _orns if int(o.get('guid') or 0) not in _del]
                        _orns = WORLD_STATE['ornaments']
                        _tgt = _plan['target']
                        _tgt['grade'] = _plan['next_grade']
                        _bc2, _cids2 = _grant_rewards_to_state(pid, _plan['rewards'])
                        _biids = {int(x['itemid']) for x in (_plan['costs'] + _plan['rewards'])
                                  if int(x.get('itemtype') or 3) == 3}
                        _out.append((6029, _ornament_sync_pb(pid, ornaments=_orns, removed=list(_del))))
                        _emit_player_deltas(pid, _out, bag=(_bc1 or _bc2), basic=bool(_cids1 | _cids2),
                                            changed_currs=(_cids1 | _cids2), changed_bag_ids=_biids)
                        _push_eq_battle(_wearer_of_orn(_tgt))
                        _persist(pid)
                        _rwds = _plan['rewards']
                        print('[equip] 6034 饰品升星 guid=%d -> grade=%d del=%d'
                              % (_tgt['guid'], _tgt['grade'], len(_del)), flush=True)
                _out.append((6034, content._rewards_pb(_rwds, src=154)))
                return _out

            if mid == 6035:  # CSProtoOrnamentInherit（饰品品质继承）
                _plan = equip_sys.plan_ornament_inherit(_heroes, _orns, _rq.get('target_quality_guid'),
                                                        _rq.get('source_quality_guid'))
                if _plan:
                    _ok, _bc, _cids = _spend_costs_from_state(pid, _plan['costs'])
                    if _ok:
                        _cur, _cand = _plan['current'], _plan['candidate']
                        _cur['quality'], _cand['quality'] = _cand['quality'], _cur['quality']
                        _out.append((6029, _ornament_sync_pb(pid, ornaments=_orns)))
                        _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                        _push_eq_battle(_wearer_of_orn(_cur))
                        _persist(pid)
                        print('[equip] 6035 饰品继承 cur=%d(q=%d) <-> cand=%d(q=%d)'
                              % (_cur['guid'], _cur['quality'], _cand['guid'], _cand['quality']), flush=True)
                _out.append((6035, b''))
                return _out

            if mid in (10205, 6023):  # CSProtoSmeltOrnament / CSProtoBreakDownOrnament
                _glist = _rq.get('ornament_guid') if mid == 10205 else ([_rq.get('u32')] if _rq.get('u32') else [])
                _plan = equip_sys.plan_smelt_ornaments(_heroes, _orns, _glist)
                _rwds = []
                if _plan:
                    _del = set(_plan['selected'])
                    WORLD_STATE['ornaments'] = [o for o in _orns if int(o.get('guid') or 0) not in _del]
                    _orns = WORLD_STATE['ornaments']
                    WORLD_STATE['smelt_num'] = int(WORLD_STATE.get('smelt_num') or 0) + len(_del)
                    _bc, _cids = _grant_rewards_to_state(pid, _plan['rewards'])
                    _biids = {int(r['itemid']) for r in _plan['rewards'] if int(r.get('itemtype') or 3) == 3}
                    _out.append((6029, _ornament_sync_pb(pid, ornaments=_orns, removed=list(_del))))
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids),
                                        changed_currs=_cids, changed_bag_ids=_biids)
                    _persist(pid)
                    _rwds = _plan['rewards']
                    print('[equip] %d 饰品熔炼/分解 del=%d rwds=%s' % (mid, len(_del), _rwds), flush=True)
                _out.append((mid, content._rewards_pb(_rwds, src=95)))
                return _out
        except Exception as _eeq:
            print('[equip] id=%d 装备处理失败 %s' % (mid, str(_eeq)[:70]), flush=True)
            if mid in (6047, 6050, 6051, 6023, 6034, 10205):
                return [(mid, content._rewards_pb([], src=0))]
            return [(mid, b'')]

    # ===== [R17] 6564 CSProtoSetRouletteItem：奇波解谜轮盘(type=1)/道具轮盘(type=3)编辑与一键装配 =====
    if mid == 6564 and _env_on('AZUR_ROULETTE', '1'):
        try:
            _rq = decode_req(6564, raw) or {}
            _rtype = int(_rq.get('type') or 1)
            _guids = [int(x or 0) for x in (_rq.get('guid') or [])][:9]
            while len(_guids) < 9:
                _guids.append(0)
            _rpos = int(_rq.get('pos') or 0)
            _rs = _ensure_roulettes(pid)
            _rs[_rtype] = {'type': _rtype, 'guid': _guids, 'pos': _rpos}
            _persist(pid)
            _pb63 = _roulette_sync_pb(pid)
            print('[roulette] 6564 type=%d pos=%d filled=%d -> 6563(%dB)'
                  % (_rtype, _rpos, sum(1 for g in _guids if g), len(_pb63)), flush=True)
            return [(6563, _pb63), (6564, b'')]
        except Exception as _er64:
            print('[roulette] 6564 失败 %s' % str(_er64)[:60], flush=True)
            return [(6564, b'')]

    # ===== [R17] NPC 商店查询与购买（6070/6073/6071/6074，对齐 LurukaPS handlers/shops.js）=====
    if mid in (6070, 6071, 6073, 6074) and _env_on('AZUR_NPC_SHOP', '1'):
        try:
            _purchases = WORLD_STATE.setdefault('shop_purchases', {})
            _pb_tip = pbcodec.encode('protocal.cs.SCShopGoodsTipSync', {'tipInfos': [], 'isAll': True})
            if mid == 6074:  # CSProtoShopGoodsTipReq
                return [(6075, _pb_tip), (6074, b'')]
            if mid == 6070:  # CSProtoShopInfoReq
                _rq = decode_req(6070, raw) or {}
                _sid = int(_rq.get('shop_id') or 0)
                _pb72 = content.sc_shop_info_sync_pb(_sid, purchases=_purchases)
                print('[shop] 6070 shop=%d -> 6072(%dB)' % (_sid, len(_pb72)), flush=True)
                return [(6072, _pb72), (6075, _pb_tip), (6070, b'')]
            if mid == 6073:  # CSProtoListShopArrayItems
                _rq = decode_req(6073, raw) or {}
                _sids = list(_rq.get('shop_ids') or [])
                _pb73 = content.sc_list_shop_array_pb(_sids, purchases=_purchases)
                print('[shop] 6073 shops=%s -> (%dB)' % (_sids, len(_pb73)), flush=True)
                return [(6075, _pb_tip), (6073, _pb73)]
            if mid == 6071:  # CSProtoShopBuyItems
                _rq = decode_req(6071, raw) or {}
                _sid = int(_rq.get('shop_id') or 0)
                _lines = list(_rq.get('items') or [])
                _all_costs = []
                _plans = []
                for _ln in _lines:
                    _slid = int(_ln.get('slot_id') or 0)
                    _times = max(1, int(_ln.get('times') or 1))
                    _ent = content.shop_goods_entry(_sid, _slid)
                    if not _ent:
                        continue
                    for _c in _ent['costs']:
                        _all_costs.append({'itemtype': _c['itemtype'], 'itemid': _c['itemid'], 'itemnum': _c['itemnum'] * _times})
                    _rwds = [{'itemtype': _r['itemtype'], 'itemid': _r['itemid'], 'itemnum': _r['itemnum'] * _times}
                             for _r in _ent['rewards']]
                    _plans.append((_slid, _times, _rwds))
                _ok, _bc1, _cids1 = _spend_costs_from_state(pid, _all_costs)
                _out = []
                _rsp_pb = bytearray()
                _rsp_pb += content._pbvar(1, _sid)
                if _ok and _plans:
                    _bc2, _cids2 = False, set()
                    for _slid, _times, _rwds in _plans:
                        _purchases[(_sid, _slid)] = int(_purchases.get((_sid, _slid), 0)) + _times
                        _b, _c = _grant_rewards_to_state(pid, _rwds)
                        _bc2 = _bc2 or _b
                        _cids2 |= _c
                        _rsp_pb += content._pblen(2, content._rewards_pb(_rwds, src=0))
                    WORLD_STATE['shop_pid'] = int(pid)
                    if _bc1 or _bc2 or _cids1 or _cids2:
                        _emit_player_deltas(pid, _out, bag=(_bc1 or _bc2), basic=bool(_cids1 | _cids2),
                                            changed_currs=(_cids1 | _cids2))
                    _persist(pid)
                _out.append((6072, content.sc_shop_info_sync_pb(_sid, purchases=_purchases)))
                _out.append((6071, bytes(_rsp_pb)))
                print('[shop] 6071 buy shop=%d ok=%s plans=%d -> %s'
                      % (_sid, _ok, len(_plans), [(m, len(b)) for m, b in _out]), flush=True)
                return _out
        except Exception as _eshop:
            print('[shop] id=%d 失败 %s' % (mid, str(_eshop)[:70]), flush=True)
            return [(mid, b'')]

    # ===== [R16] 坐骑轮盘与骑乘控制（6560/6561/9116/9117/9120，对齐 LurukaPS world.js & collection.js）=====
    if mid in (6560, 6561) and _env_on('AZUR_MOUNTS', '1') and _env_on('AZUR_STARTER_PETS', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _pets = _ensure_pets(pid)
            _ms = _ensure_mount_state(pid)
            if mid == 6560:  # CSProtoPetSetRoulettePos
                _pg = int(_rq.get('guid') or 0)
                _pos = int(_rq.get('pos') or 0)
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pg), None)
                if _pet is not None and 1 <= _pos <= 8:
                    for _p in _pets:
                        if int(_p.get('roulette_pos') or 0) == _pos:
                            _p['roulette_pos'] = 0
                    _pet['roulette_pos'] = _pos
            else:            # 6561 CSProtoPetRemoveRoulettePos
                _pos = int(_rq.get('u32') or 0)
                if 1 <= _pos <= 8:
                    for _p in _pets:
                        if int(_p.get('roulette_pos') or 0) == _pos:
                            _p['roulette_pos'] = 0
            _pb_pets = pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))
            _pb_mnt = pbcodec.encode('protocal.cs.PlayerMountInfo', content.mount_info_payload(_pets, _ms))
            _persist(pid)
            print('[mount] id=%d wheel=%s ride=%s'
                  % (mid, [(p['config_id'], p.get('roulette_pos')) for p in _pets if p.get('roulette_pos')],
                     _ms.get('ride_id')), flush=True)
            return [(6517, _pb_pets), (6565, _pb_mnt), (mid, b'')]
        except Exception as _emw:
            print('[mount] 轮盘操作 id=%d 失败 %s' % (mid, str(_emw)[:60]), flush=True)
            return [(mid, b'')]

    if mid == 9117 and _env_on('AZUR_MOUNTS', '1'):  # CSProtoWorldMapPlayerStatus（上马/下马）
        try:
            _rq = decode_req(9117, raw) or {}
            _st = int(_rq.get('status') or 0)
            _arg = int(_rq.get('arg') or 0)
            _do_rec = bool(_rq.get('doRecord'))
            _pets = _ensure_pets(pid)
            _ms = _ensure_mount_state(pid)
            _prev_mnt = int(WORLD_STATE.get('mount_guid') or 0)
            _out = []
            if _st == 1:
                _pet = next((p for p in _pets if int(p.get('guid') or 0) == _arg), None)
                if _pet is None and _ms.get('ride_id'):
                    _pet = next((p for p in _pets if int(p.get('guid') or 0) == int(_ms['ride_id'])), None)
                if _pet is not None:
                    _mguid = int(_pet['guid'])
                    WORLD_STATE['mount_guid'] = _mguid
                    WORLD_STATE['player_status'] = 1
                    WORLD_STATE['mount_move_status'] = content.mount_default_move_type(_pet.get('config_id'))
                    _changed = (_ms.get('ride_id') != _mguid)
                    _ms['ride_id'] = _mguid
                    if _do_rec or _changed:
                        _ms['last_ride_id'] = _mguid
                        if content.mount_can_fly(_pet.get('config_id')):
                            _ms['last_fly_ride_id'] = _mguid
                        _out.append((6565, pbcodec.encode('protocal.cs.PlayerMountInfo',
                                                          content.mount_info_payload(_pets, _ms))))
                else:
                    WORLD_STATE['player_status'] = 0
                    WORLD_STATE['mount_guid'] = 0
            else:
                WORLD_STATE['player_status'] = _st
                WORLD_STATE['mount_guid'] = 0
                WORLD_STATE['mount_move_status'] = 0
            if int(WORLD_STATE.get('mount_guid') or 0) != _prev_mnt:
                _out.append((9103, _player_status_9103_pb(pid, 17)))
            _out.append((9103, _player_status_9103_pb(pid, 25)))
            _out.append((9117, b''))
            print('[mount] 9117 status=%d arg=%d -> mount=%s %s'
                  % (_st, _arg, WORLD_STATE.get('mount_guid'), [(m, len(b)) for m, b in _out]), flush=True)
            return _out
        except Exception as _e9117:
            print('[mount] 9117 失败 %s' % str(_e9117)[:60], flush=True)
            return [(9117, b'')]

    if mid == 9116 and _env_on('AZUR_MOUNTS', '1'):  # CSProtoWorldMapPlayerMountStatus（地面/飞行/水上切换）
        try:
            _rq = decode_req(9116, raw) or {}
            _ms_val = int(_rq.get('u32') or 0)
            WORLD_STATE['mount_move_status'] = _ms_val
            _out = []
            if int(WORLD_STATE.get('player_status') or 0) == 1:
                _out.append((9103, _player_status_9103_pb(pid, 17)))
            _out.append((9116, b''))
            print('[mount] 9116 mount_status=%d -> %s' % (_ms_val, [(m, len(b)) for m, b in _out]), flush=True)
            return _out
        except Exception as _e9116:
            print('[mount] 9116 失败 %s' % str(_e9116)[:60], flush=True)
            return [(9116, b'')]

    if mid == 9120 and _env_on('AZUR_MOUNTS', '1'):  # CSProtoWorldMapPlayerPlayerAction（坐骑冲刺/技能动作）
        try:
            _rq = decode_req(9120, raw) or {}
            print('[mount] 9120 action=%s' % _rq.get('action'), flush=True)
        except Exception:
            pass
        return [(9120, b'')]

    # ===== [R16] 6030/6038 背包使用道具（支持体力药等基础消耗品）=====
    if mid in (6030, 6038) and _env_on('AZUR_BAG_CURRENCY', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _uses = _rq.get('items') if mid == 6038 else [_rq]
            _items, _currs = _ensure_bag_and_currencies(pid)
            _ci_m = {int(r['id']): r for r in content.table('common_item') if isinstance(r, dict) and r.get('id') is not None}
            _granted = []
            for _u in (_uses or []):
                _iid = int(_u.get('itemid') or 0)
                _num = int(_u.get('num') or 0)
                if _iid <= 0 or _num <= 0:
                    continue
                _slot = next((it for it in _items if int(it.get('itemid') or 0) == _iid and int(it.get('itemnum') or 0) >= _num), None)
                _cfg = _ci_m.get(_iid)
                if _slot is None or not _cfg:
                    continue
                if int(_cfg.get('type') or 0) == 100:  # 体力消耗品
                    _val = int(str(_cfg.get('useFunction') or '0').split('|')[0] or 0)
                    if _val > 0:
                        _slot['itemnum'] = int(_slot['itemnum']) - _num
                        _gain = _val * _num
                        _currs[3] = int(_currs.get(3) or 0) + _gain
                        _granted.append({'itemtype': 10, 'itemid': 3, 'itemnum': _gain})
            _out = []
            if _granted:
                _emit_player_deltas(pid, _out, bag=True, changed_currs={3})
                _persist(pid)
            _out.append((mid, content._rewards_pb(_granted, src=0)))
            print('[bag] id=%d 使用道具 -> granted=%s' % (mid, _granted), flush=True)
            return _out
        except Exception as _euse:
            print('[bag] id=%d 使用道具失败 %s' % (mid, str(_euse)[:60]), flush=True)
            return [(mid, content._rewards_pb([], src=0))]
    # ===== 换图状态机：客户端就绪回执（9151 MapLoadFinish / 9596 就绪上报）=====
    # [R33b] 处于委托/副本或刚退出副本返回大世界时，绝不推送无 players 的旧版 9103(cmd=0)（会导致二次加载并掉入虚空！）；
    #   9596 交由下方 AZUR_ENTRUST 统一处理。
    if mid == 9151 and _env_on('AZUR_ENTRUST', '1') and (
            isinstance(WORLD_STATE.get('entrust_run'), dict) or WORLD_STATE.pop('_just_quit_dungeon', False)):
        WORLD_STATE['client_loaded'] = True
        print('[world] 9151 副本/退图场景加载完成 map=%d（跳过旧版二次9103）' % int(WORLD_STATE.get('map_id') or 100), flush=True)
        return []
    if mid in (9151, 9596) and not (mid == 9596 and _env_on('AZUR_ENTRUST', '1')) and os.environ.get('AZUR_SCENE_FSM', '1') == '1':
        import time as _t2
        _tr = WORLD_STATE.get('transition')
        if _tr and _tr.get('to_map_id') == WORLD_STATE['map_id']:
            WORLD_STATE['transition'] = None
        WORLD_STATE['client_loaded'] = True
            
        WORLD_STATE['loaded_at'] = int(_t2.time())
        print('[world] client loaded map=%d id=%d' % (WORLD_STATE['map_id'], mid), flush=True)
        # [FIX-90] 补发 5011（GameEnterCallbackStart）。
        #   122 §5 的反汇编结论：MainChannel.SetGameConnectStatus 的 12 个调用点里有 2 个
        #   在 GameEnterCallbackHandle（处理 5011）内部 ——「已连接」状态是靠 5011 建立的。
        #   我们的 5011 只在登录那一瞬间发一次（在 5014 之后 0ms），客户端那时可能还没装好
        #   会话密钥/没注册回调；而那个 10 秒 TimerItem 只有在状态变「已连接」后才取消。
        #   AZUR_5011_AFTER_LOAD=1 时在「客户端报加载完成」这一刻再补一条。
        # [FIX-91] 官方在 9151 之后 +441ms 就推了一条 **11064 BatchObjAppear，409 字节**
        #   （数据来自 out/an_new/official_sample_session/timeline.csv：9151 后 10 秒的 S2C 明细
        #     = 10800×6(366~879B) → 11064×1(409B) → 10784×1(51B) → 503/504…）。
        #   我们发的是**空载荷 11064**，等于告诉客户端「一个物体都没有」——
        #   世界的实体/交互全都不存在，而客户端加载完成后的那套 10 秒自检就在等这批物体。
        #   这里用真表 worldmap_<map> 的最近 N 个对象补上。
        _extra_ready = []
        if _env_on('AZUR_11064', '1'):
            try:
                _n64 = int(os.environ.get('AZUR_11064_N', '40') or 0)
                _mp = WORLD_STATE['map_id']
                _pt = int(os.environ.get('AZUR_POINT_ID', '10201') or 10201)
                _bp0, _ = content.birth_pose(_pt, _mp)
                _real = content.world_monsters(_mp, _n64) if _n64 > 0 else []
                _k64 = (schema.DISPATCH.get(11064) or {}).get('rsp_key')
                _chunk = 40
                _sent = 0
                for _i in range(0, len(_real), _chunk):
                    _arr = [{'agent_uid': o['obj_id'], 'agent_type': 4, 'lv': 1,
                             'obj': {'obj_id': o['obj_id'], 'obj_type': o.get('obj_type', 0),
                                     # [R13] 补 cli_battle_data.unit_id，修 EntityService.SyncBattleEntitySyncInfo NRE
                                     'obj_data': [{'obj_index': 0, 'cli_battle_data': {'unit_id': o['obj_id']}}]},
                             'is_client_create': False} for o in _real[_i:_i + _chunk]]
                    _pb64 = pbcodec.encode(_k64, {'obj': _arr})
                    # [R12] world_reply 是模块函数无 self，原来调 self.send_payload 恒抛 NameError 被吞！
                    _extra_ready.append((11064, _pb64))
                    _sent += len(_arr)
                print('[replay] 9151 后推 11064 BatchObjAppear 共 %d 个物体，分 %d 帧发出（官方 409B/1 条）'
                      % (_sent, (_sent + _chunk - 1) // _chunk if _sent else 0), flush=True)
            except Exception as _e64:
                print('[replay] 11064 构造失败 %s' % str(_e64)[:70], flush=True)
            # [P0-GM / R12] 测试刷怪：不再提前 return 截断 9103，也不受上面 11064 异常影响
            _te = (os.environ.get('AZUR_SPAWN_TEST_ENEMY') or '').strip()
            if _te and _te != '0':
                try:
                    _eid = int(_te)
                    _hp = int(os.environ.get('AZUR_ENEMY_HP', '1000') or 1000)
                    _obj_a = int(os.environ.get('AZUR_ENEMY_OBJ_ID', '200029') or 0)
                    _k64 = (schema.DISPATCH.get(11064) or {}).get('rsp_key')
                    _k9 = (schema.DISPATCH.get(10009) or {}).get('rsp_key')
                    if _k64 and _k9:
                        _specs = [(9900001, _obj_a), (9900002, _eid)]
                        _arr = [{'agent_uid': _u, 'agent_type': 4, 'lv': 1,
                                 'obj': {'obj_id': _o, 'obj_type': 2,
                                         'obj_data': [{'obj_index': 0, 'cli_battle_data': {'unit_id': _u}}]},
                                 'is_client_create': False} for _u, _o in _specs]
                        _pb64 = pbcodec.encode(_k64, {'obj': _arr})
                        _pb9 = pbcodec.encode(_k9, {'infos': [
                            {'uuid': _u, 'hp': _hp, 'sp': 0, 'reason': 0,
                             'alive_state': int(os.environ.get('AZUR_ALIVE_STATE', '0') or 0)}
                            for _u, _o in _specs]})
                        print('[world] TEST-ENEMY enemy=%d hp=%d A:obj=%d B:obj=%d 11064=%dB 10009=%dB'
                              % (_eid, _hp, _obj_a, _eid, len(_pb64), len(_pb9)), flush=True)
                        _extra_ready.extend([(11064, _pb64), (10009, _pb9)])
                except Exception as _et:
                    print('[world] TEST-ENEMY failed %s' % str(_et)[:80], flush=True)
        if _env_on('AZUR_5011_AFTER_LOAD'):
            try:
                _k1 = (schema.DISPATCH.get(5011) or {}).get('rsp_key')
                _pb1 = pbcodec.encode(_k1, p5011(int(os.environ.get('AZUR_PID', '1737186388'))))
                _extra_ready.append((5011, _pb1))
                print('[replay] 9151 后补发 5011（GameConnectStatus 候选）len=%d' % len(_pb1), flush=True)
            except Exception as _e1:
                print('[replay] 补发 5011 失败 %s' % str(_e1)[:60], flush=True)
        try:
            _objs = content.world_objs(WORLD_STATE['map_id'], int(os.environ.get('AZUR_WORLD_OBJS', '200')))
            _full = {'map_id': WORLD_STATE['map_id'], 'exist': True,
                     'area_id': 1, 'area_line': 1, 'objs': _objs}
            _kf = (schema.DISPATCH.get(9103) or {}).get('rsp_key')
            _pbf = pbcodec.encode(_kf, {'cmd': 0, 'map_id': WORLD_STATE['map_id'],
                                        'notify_id': 2, 'player_id': pid,
                                        'area_id': 1, 'area_line': 1, 'map_info': _full})
            print('[world] push full world: 9103 %d B, objs=%d' % (len(_pbf), len(_objs)), flush=True)
            _out = [(9103, _pbf)] + _extra_ready
            if os.environ.get('AZUR_READY_EXTRA', '0') == '1':
                try:
                    _kc = (schema.DISPATCH.get(9505) or {}).get('rsp_key')
                    _now = int(__import__('time').time())
                    _pbc = pbcodec.encode(_kc, {'start_time': _now, 'end_time': 0,
                                                'cur_scene_id': WORLD_STATE['map_id']}) if _kc else b''
                    if _pbc:
                        _out.append((9505, _pbc))
                    _kt = (schema.DISPATCH.get(9853) or {}).get('rsp_key')
                    _pbt = pbcodec.encode(_kt, content.task_sync()) if _kt else b''
                    if _pbt:
                        _out.append((9853, _pbt))
                    print('[world] 补推战役/任务: %s' % [(m, len(p)) for m, p in _out], flush=True)
                except Exception as _e2:
                    print('[world] 补推失败: %s' % str(_e2)[:60], flush=True)
            return _out
        except Exception as _e:
            print('[world] full world failed: %s' % str(_e)[:80], flush=True)
            return _extra_ready or None
    # [FIX-61 作废] 9132 的应答已在上面 9132 分支里实现（FIX-62），此处代码不可达。
    #   （原注释）客户端在 Lua 里等的是 9103 且 cmd==43（WMCT_RETRACT）：
    #     sceneParser.lua socket_9103 -> data.cmd==43 ->
    #     transferMgr:ClientTransferStartFlow(position, rotation, ...)
    #   我们以前只回一个空 ack，客户端拿不到落点，只能退回自己表里 10201 的原值
    #   （埋在地面下），于是 SafePosition 失败 -> 卡位自救 -> 再失败 -> 死循环。
    #   现在把落点由我们指定。
    if False and mid == 9132:   # [FIX-61 作废] 上面已 return
        _k3 = (schema.DISPATCH.get(9103) or {}).get('rsp_key')
        if _k3:
            _mp = int(os.environ.get('AZUR_MAP_ID', '102') or 102)
            _pt = int(os.environ.get('AZUR_POINT_ID', '10201') or 10201)
            _pid2 = _pt
            try:
                _rq = decode_req(9132, raw) or {}
                _v = _rq.get('point_id')
                if isinstance(_v, int) and _v > 0:
                    _pid2 = _v
            except Exception:
                pass
            _bp, _ba = content.birth_pose(_pid2, _mp)
            _pov = os.environ.get('AZUR_SPAWN_POS', '').strip()
            if _pov:
                _vv = [int(float(x)) for x in _pov.split(',')]
                if len(_vv) == 3:
                    _bp = {'x': _vv[0], 'y': _vv[1], 'z': _vv[2]}
            _ar = content.area_id_for(_mp, _pid2)
            _g = playerpack.main_guid(pid)
            _ply = {'player_id': pid, 'status': 1, 'host': True, 'name': b'Tester',
                    'face': content.wardrobe(sex=2),
                    'move': [{'pos': _bp, 'move_status': 1, 'angle': _ba,
                              'area_id': _ar, 'is_ground': 1,
                              'timestamp': int(time.time() * 1000)}],
                    'group': {'heros': [_g], 'control': _g, 'hero_mid': [_g],
                              'pets': [0], 'pet_cfgid': [0]}}
            _mi = {'creator_id': pid, 'map_id': _mp, 'exist': True, 'area_id': _ar,
                   'area_line': 1, 'players': [_ply],
                   'default_objs': [], 'del_objs': []}
            _pb = pbcodec.encode(_k3, {'cmd': 43, 'creator_id': pid, 'map_id': _mp,
                                       'player_id': pid, 'notify_id': pid, 'zone_id': 0,
                                       'client_trans_data': 0, 'map_info': _mi})
            print('[replay] 9132 转场应答 -> 9103 cmd=43 落点=(%s,%s,%s)'
                  % (_bp.get('x'), _bp.get('y'), _bp.get('z')), flush=True)
            return [(9103, _pb)]

    # [FIX-59 / R31] 旧版商城空表回包兜底：仅在 AZUR_MALL=0 时生效！
    #   [R31 根因] 之前无条件拦截 18030/18032 并回空 goods_list，直接把下方 L3850 的真实商城处理器屏蔽成死代码，
    #   导致客户端商城几乎无商品且皮肤页异常显示已售/商品期错误！
    _MALL_ECHO = {
        18030: ('protocal.cs.SCPlayerMallGetDiamondGoodsList', ('diamond_shop_id',)),
        18032: ('protocal.cs.SCPlayerMallGetPayGoodsList', ('pay_shop_id', 'pay_goods_id')),
    }
    if mid in _MALL_ECHO and (not _env_on('AZUR_MALL', '1')) and os.environ.get('AZUR_MALL_ECHO', '1') == '1':
        _key, _fields = _MALL_ECHO[mid]
        try:
            _req = decode_req(mid, raw) or {}
        except Exception:
            _req = {}
        _obj = {}
        for _f in _fields:
            _v = _req.get(_f)
            if isinstance(_v, int):
                _obj[_f] = _v
        try:
            return build_app(mid, pbcodec.encode(_key, _obj), 0)
        except Exception as _e:
            print('[replay] 商城回包失败 id=%d %s' % (mid, str(_e)[:50]), flush=True)

    # ===== [R24] 抽卡系统（9700..9707，产物/重复命座碎片/武器/副产物全量落盘与同步）=====
    if mid in (9700, 9701, 9702, 9703, 9704, 9705, 9707) and _env_on('AZUR_GACHA', '1'):
        import pbguard as _pbg_g
        _now_g = int(time.time())
        try:
            gacha_sys.ensure_state(WORLD_STATE, pid)
            if mid == 9700:
                _obj = gacha_sys.gacha_info_payload(WORLD_STATE, pid)
                _pb = pbcodec.encode('protocal.cs.SCGetGachaInfo',
                                     _pbg_g.prune(_obj, 'protocal.cs.SCGetGachaInfo'))
                print('[gacha] 9700 GachaData pools=%d (%dB)'
                      % (len(_obj.get('gacha_pools') or []), len(_pb)), flush=True)
                return [(9700, _pb)]
            if mid == 9701:
                _req = decode_req(9701, raw) or {}
                _pool_id = int(_req.get('pool_id') or 0)
                _cnt = int(_req.get('draw_count') or 0)
                _heroes = _ensure_heroes(pid)
                _souls = _ensure_soulessences(pid)
                _items, _currs = _ensure_bag_and_currencies(pid)
                _reply, _meta = gacha_sys.handle_draw(
                    WORLD_STATE, pid, _pool_id, _cnt,
                    _heroes, _souls, _items, _currs, now=_now_g)
                if _reply is None:
                    print('[gacha] 9701 GachaDraw 拒绝 pool=%d cnt=%d reason=%s'
                          % (_pool_id, _cnt, _meta), flush=True)
                    _snap = gacha_sys._snapshot_pool(WORLD_STATE, _pool_id)
                    _fb = {'pool_info': _snap} if _snap else {}
                    return [(9701, pbcodec.encode('protocal.cs.SCDoGachaRsp',
                                                  _pbg_g.prune(_fb, 'protocal.cs.SCDoGachaRsp')))]
                _out = []
                _emit_player_deltas(
                    pid, _out,
                    bag=bool(_meta['changed_bag_ids']),
                    heroes=(_meta['new_heroes'] or None),
                    changed_currs=_meta['changed_currs'],
                    changed_bag_ids=_meta['changed_bag_ids'],
                    soulessences=(_meta['new_soulessences'] or None),
                )
                if _meta['new_heroes']:
                    _orn_g = _ensure_ornaments(pid)
                    _alive_g = int(os.environ.get('AZUR_ALIVE_STATE', '0') or 0)
                    for _nh in _meta['new_heroes']:
                        _ng = int(_nh['guid'])
                        _nc = int(_nh['conf_id'])
                        _out.append((10006, pbcodec.encode(
                            'protocal.cs.SCHeroAttrInfoSync',
                            content.hero_attr_sync_one(_ng, _nc, hero=_nh,
                                                       soulessences=_souls, ornaments=_orn_g))))
                        _mhp, _msp = content.hero_battle_limits(
                            _nc, int(_nh.get('hero_lv') or 1), hero=_nh,
                            soulessences=_souls, ornaments=_orn_g)
                        _out.append((10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {
                            'infos': [{'uuid': _ng, 'hp': _mhp, 'sp': _msp,
                                       'reason': 1, 'alive_state': _alive_g}],
                        })))
                _pb = pbcodec.encode('protocal.cs.SCDoGachaRsp',
                                     _pbg_g.prune(_reply, 'protocal.cs.SCDoGachaRsp'))
                _emit_activity_progress(_out, 15005, max(1, _cnt))
                _out.append((9701, _pb))
                _persist(pid)
                print('[gacha] 9701 GachaDraw pool=%d cnt=%d fee=%d new_h=%d new_se=%d bag_ids=%s currs=%s (%dB)'
                      % (_pool_id, _cnt, _meta['fee'], len(_meta['new_heroes']),
                         len(_meta['new_soulessences']), sorted(_meta['changed_bag_ids']),
                         sorted(_meta['changed_currs']), len(_pb)), flush=True)
                return _out
            if mid in (9702, 9703):
                _req = decode_req(mid, raw) or {}
                _pool_id = int(_req.get('u32') or 0)
                _items, _currs = _ensure_bag_and_currencies(pid)
                if mid == 9702:
                    _reply, _meta = gacha_sys.handle_step_reward(WORLD_STATE, _pool_id, _items, _currs)
                else:
                    _reply, _meta = gacha_sys.handle_up_reward(WORLD_STATE, _pool_id, _items, _currs)
                if _reply is None:
                    print('[gacha] %d 拒绝 pool=%d reason=%s' % (mid, _pool_id, _meta), flush=True)
                    return [(mid, b'')]
                _out = []
                _emit_player_deltas(
                    pid, _out,
                    bag=bool(_meta['changed_bag_ids']),
                    changed_currs=_meta['changed_currs'],
                    changed_bag_ids=_meta['changed_bag_ids'],
                )
                _pb = pbcodec.encode('protocal.cs.SCGachaRewardRsp',
                                     _pbg_g.prune(_reply, 'protocal.cs.SCGachaRewardRsp'))
                _out.append((mid, _pb))
                _persist(pid)
                print('[gacha] %d 领取成功 pool=%d rewards=%d (%dB)'
                      % (mid, _pool_id, len((_reply.get('rewards') or {}).get('rewards') or []), len(_pb)), flush=True)
                return _out
            if mid == 9704:
                _req = decode_req(9704, raw) or {}
                _pool_id = int(_req.get('pool_id') or 0)
                _item_id = int(_req.get('item_id') or 0)
                _heroes = _ensure_heroes(pid)
                _souls = _ensure_soulessences(pid)
                _items, _currs = _ensure_bag_and_currencies(pid)
                _reply, _meta = gacha_sys.handle_self_choose(
                    WORLD_STATE, pid, _pool_id, _item_id,
                    _heroes, _souls, _items, _currs, now=_now_g)
                if _reply is None:
                    print('[gacha] 9704 自选拒绝 pool=%d item=%d reason=%s'
                          % (_pool_id, _item_id, _meta), flush=True)
                    return [(9704, b'')]
                _out = []
                _emit_player_deltas(
                    pid, _out,
                    bag=bool(_meta['changed_bag_ids']),
                    heroes=(_meta['new_heroes'] or None),
                    changed_currs=_meta['changed_currs'],
                    changed_bag_ids=_meta['changed_bag_ids'],
                )
                if _meta['new_heroes']:
                    _orn_g = _ensure_ornaments(pid)
                    _alive_g = int(os.environ.get('AZUR_ALIVE_STATE', '0') or 0)
                    for _nh in _meta['new_heroes']:
                        _ng = int(_nh['guid'])
                        _nc = int(_nh['conf_id'])
                        _out.append((10006, pbcodec.encode(
                            'protocal.cs.SCHeroAttrInfoSync',
                            content.hero_attr_sync_one(_ng, _nc, hero=_nh,
                                                       soulessences=_souls, ornaments=_orn_g))))
                        _mhp, _msp = content.hero_battle_limits(
                            _nc, int(_nh.get('hero_lv') or 1), hero=_nh,
                            soulessences=_souls, ornaments=_orn_g)
                        _out.append((10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {
                            'infos': [{'uuid': _ng, 'hp': _mhp, 'sp': _msp,
                                       'reason': 1, 'alive_state': _alive_g}],
                        })))
                _pb = pbcodec.encode('protocal.cs.SCGachaRewardRsp',
                                     _pbg_g.prune(_reply, 'protocal.cs.SCGachaRewardRsp'))
                _out.append((9704, _pb))
                _persist(pid)
                print('[gacha] 9704 自选SSR pool=%d item=%d new_h=%d (%dB)'
                      % (_pool_id, _item_id, len(_meta['new_heroes']), len(_pb)), flush=True)
                return _out
            if mid == 9705:
                _req = decode_req(9705, raw) or {}
                _gtype = int(_req.get('gacha_type') or 0)
                _cursor = int(_req.get('cursor') or 0)
                _num = int(_req.get('select_num') or 20)
                _ntf = gacha_sys.handle_history(WORLD_STATE, _gtype, _cursor, _num)
                _pb_ntf = pbcodec.encode('protocal.cs.SCGachaHistoryNtf',
                                         _pbg_g.prune(_ntf, 'protocal.cs.SCGachaHistoryNtf'))
                print('[gacha] 9705->9706 历史记录 type=%d cursor=%d items=%d/%d (%dB)'
                      % (_gtype, _cursor, len(_ntf['items']), _ntf['total_count'], len(_pb_ntf)), flush=True)
                return [(9706, _pb_ntf), (9705, b'')]
            if mid == 9707:
                _req = decode_req(9707, raw) or {}
                _pool_id = int(_req.get('pool_id') or 0)
                _item_id = int(_req.get('item_id') or 0)
                _reply, _err = gacha_sys.handle_aim_target(WORLD_STATE, _pool_id, _item_id)
                if _reply is None:
                    print('[gacha] 9707 定轨拒绝 pool=%d item=%d reason=%s'
                          % (_pool_id, _item_id, _err), flush=True)
                    return [(9707, b'')]
                _pb = pbcodec.encode('protocal.cs.SCGachaAimTargetRsp',
                                     _pbg_g.prune(_reply, 'protocal.cs.SCGachaAimTargetRsp'))
                _persist(pid)
                print('[gacha] 9707 定轨成功 pool=%d item=%d (%dB)' % (_pool_id, _item_id, len(_pb)), flush=True)
                return [(9707, _pb)]
        except Exception as _eg:
            print('[gacha] 处理异常 id=%d: %s' % (mid, str(_eg)[:90]), flush=True)

    # ===== 卡池 / 商城（AZUR_SHOP_GACHA=1 时启用）=====
    if mid in (9700, 6073, 18030, 18032, 18046) and os.environ.get('AZUR_SHOP_GACHA', '0') == '1':
        import time as _t
        _now = int(_t.time())
        try:
            if mid == 9700:
                k = (schema.DISPATCH.get(9700) or {}).get('rsp_key')
                pb = pbcodec.encode(k, content.gacha_info()) if k else b''
                print('[replay] 9700 → 卡池信息(表驱动) %d B' % len(pb), flush=True)
                return [(9700, pb)]
            if mid == 6073:
                k = (schema.DISPATCH.get(6073) or {}).get('rsp_key')
                pb = pbcodec.encode(k, content.shop_list(_now)) if k else b''
                print('[replay] 6073 → 商店列表(表驱动) %d B' % len(pb), flush=True)
                return [(6073, pb)]
            if mid == 18030:
                req = decode_req(18030, raw) or {}
                k = (schema.DISPATCH.get(18030) or {}).get('rsp_key')
                pb = pbcodec.encode(k, {'diamond_shop_id': int(req.get('diamond_shop_id') or 1),
                                        'diamond_goods_list': []}) if k else b''
                print('[replay] 18030 → 钻石商品 %d B' % len(pb), flush=True)
                return [(18030, pb)]
            if mid == 18032:
                req = decode_req(18032, raw) or {}
                k = (schema.DISPATCH.get(18032) or {}).get('rsp_key')
                pb = pbcodec.encode(k, {'pay_shop_id': int(req.get('pay_shop_id') or 1),
                                        'pay_goods_id': int(req.get('pay_goods_id') or 1),
                                        'pay_goods_list': []}) if k else b''
                print('[replay] 18032 → 付费商品 %d B' % len(pb), flush=True)
                return [(18032, pb)]
            if mid == 18046:
                k = (schema.DISPATCH.get(18045) or {}).get('rsp_key')
                pb = pbcodec.encode(k, {'diamond_reddot': [], 'pay_reddot': []}) if k else b''
                print('[replay] 18046 → 商城红点 %d B' % len(pb), flush=True)
                return [(18045, pb)]
        except Exception as e:
            print('[replay] 卡池/商城应答失败 %s' % str(e)[:70], flush=True)
    if mid == 9500 and not _env_on('AZUR_ENTRUST', '1'):                      # CampaignCreate → 回 CampaignInfo(9505)
        k = (schema.DISPATCH.get(9505) or {}).get('rsp_key')
        import time as _t
        now2 = int(_t.time())
        try:
            obj = {'start_time': now2, 'star_values': [0], 'star': 0,
                   'win_values': [0], 'lose_values': [0],
                   'cur_scene_id': 100,          # area.json：areaId=1 → sceneId=100（世界场景）
                   'end_time': 0, 'dungeon_id': 5000, 'dungeon_instance_id': 1}
            pb = pbcodec.encode(k, obj) if k else b''
            pb += bytes([0x18, 0x02])          # field 3 status = 2 (CstStart)
            print('[replay] 9500 → 9505 CampaignInfo status=CstStart cur_scene_id=100 dungeon=5000 len=%d' % len(pb), flush=True)
            if os.environ.get('AZUR_EXTRA_9505', '0') == '1':
                return [(9505, pb)]
            return None
        except Exception as e:
            print('[replay] 9505 构造失败 %s' % str(e)[:70], flush=True)
            return [(9505, b'')]
    if mid == 10900:                     # AceData → 回 10901
        k = (schema.DISPATCH.get(10901) or {}).get('rsp_key')
        try:
            return [(10901, pbcodec.encode(k, {'data': b'', 'game_client_enable': True}) if k else b'')]
        except Exception:
            return (10901, b'')
    if mid == 503:                       # Ping
        k = (schema.DISPATCH.get(503) or {}).get('rsp_key')
        import time as _t
        # [FIX-92] 手写 SCPing（fixed32 time/time_msec + 原样回显 client_ts）。
        #   原来 time/time_msec 走 varint → 客户端解码失败 → 延迟永远显示 0ms。
        # [R0-ping] pbcodec.decode 返回的是 **tag 整数键**（{4:0, 7:1796733337447}），
        #   不是字段名 —— 所以 req.get('client_ts') 一直是 None，我们回出去的 client_ts 恒为 0，
        #   客户端拿它算延迟 ⇒ 恒为最大值 999（官方 SCPing 明文 19B，我们只有 12B 就是这个原因）。
        _cts = req.get(7)
        if _cts is None:
            _cts = req.get('client_ts') or 0
        try:
            _pl = encode_scping(_cts)
            print('[ping] 503 应答 client_ts=%s payload=%dB' % (_cts, len(_pl)), flush=True)
            return [(503, _pl)]
        except Exception as _e53:
            print('[replay] 503 手写编码失败 %s' % str(_e53)[:50], flush=True)
            return (503, b'')
    # ===== [R13b/R23] 9118 CSProtoWorldMapPlayerRevive：复活后清仇恨脱战 + 恢复全队满血并重推 10006/10009 =====
    if mid == 9118:
        try:
            _heroes = _ensure_heroes(pid)
            _souls = _ensure_soulessences(pid)
            _orns = _ensure_ornaments(pid)
            _h_hp_map = WORLD_STATE.setdefault('hero_hp', {})
            _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
            _k9 = (schema.DISPATCH.get(10009) or {}).get('rsp_key')
            _out = []
            if _env_on('AZUR_WORLD_COMBAT', '1'):
                _out.extend(world_combat.reset_all_hatred_packets(WORLD_STATE, int(WORLD_STATE.get('map_id') or 100)))
            _infos = []
            for _h in _heroes:
                _mhp, _msp = content.hero_battle_limits(
                    _h['conf_id'], _h.get('hero_lv', 1), hero=_h,
                    soulessences=_souls, ornaments=_orns)
                _h_hp_map[int(_h['guid'])] = _mhp
                _infos.append({'uuid': int(_h['guid']), 'hp': _mhp, 'sp': _msp, 'reason': 1, 'alive_state': 0})
            if _k6 and _heroes:
                _h0 = _heroes[0]
                _out.append((10006, pbcodec.encode(
                    _k6, content.hero_attr_sync_one(_h0['guid'], _h0['conf_id'], hero=_h0,
                                                    soulessences=_souls, ornaments=_orns))))
            if _k9 and _infos:
                _out.append((10009, pbcodec.encode(_k9, {'infos': _infos})))
            _out.append((9118, b''))
            print('[world] 9118 玩家复活 -> 10808脱战 + 全队满血(%d人)' % len(_infos), flush=True)
            return _out
        except Exception as _er:
            print('[world] 9118 复活失败 %s' % str(_er)[:60], flush=True)
            return [(9118, b'')]
    # [R13] 10786 CSProtoGamePause：对齐 LurukaPS client-state.js:17-27，原样回显 operate/game_time
    if mid == 10786:
        _kp = (schema.DISPATCH.get(10786) or {}).get('rsp_key')
        try:
            _rq = decode_req(10786, raw) or {}
            _po = {'operate': bool(_rq.get('operate')), 'game_time': int(_rq.get('game_time') or 0)}
            return [(10786, pbcodec.encode(_kp, _po) if _kp else b'')]
        except Exception as _e86:
            print('[replay] 10786 应答失败 %s' % str(_e86)[:50], flush=True)
            return [(10786, b'')]
    # ===== [R13/R15] 编队/换人/改队名/穿戴奇波/奇波改名（5980~5984, 6011, 6511，对齐 LurukaPS handlers/collection.js）=====
    if mid in (5980, 5981, 5982, 5983, 5984) and _env_on('AZUR_GROUP_SWITCH', '1'):
        try:
            _heroes = _ensure_heroes(pid)
            _pets = _ensure_pets(pid)
            _gmgrs = _ensure_group_mgrs(pid)
            _rq = decode_req(mid, raw) or {}
            _gtype = int(_rq.get('type') or 1)
            _mgr = next((m for m in _gmgrs if int(m.get('type') or 0) == _gtype), _gmgrs[0])
            _is_meta_only = False
            _meta_grp = None
            _pets_changed = False
            _sync_hero_info = False
            if mid == 5984:  # CSProtoChangeGroupName
                _gid = int(_rq.get('group_id') or _mgr.get('cur_group') or 1)
                _grp = next((g for g in _mgr['groups'] if int(g.get('id') or 0) == _gid), _mgr['groups'][0])
                _new_name = _normalize_utf8_name(_rq.get('name'), 30)
                if _new_name:
                    _grp['group_name'] = _new_name
                _is_meta_only = True
                _meta_grp = _grp
                print('[group] 5984 改队名 type=%d gid=%d name=%r'
                      % (_gtype, _gid, _grp['group_name'].decode('utf-8', 'ignore')), flush=True)
            elif mid == 5981:  # CSProtoQuickChangeGroupInfo
                _gid = int(_rq.get('id') or _mgr.get('cur_group') or 1)
                _grp = next((g for g in _mgr['groups'] if int(g.get('id') or 0) == _gid), _mgr['groups'][0])
                _infos = _rq.get('infos') or []
                if _infos:
                    _hslots = [{'hero_id': int(x.get('hero_guid') or 0), 'pet_id': int(x.get('pet_guid') or 0)}
                               for x in _infos[:3]]
                    while len(_hslots) < 3:
                        _hslots.append({'hero_id': 0, 'pet_id': 0})
                    _valid_ids = [x['hero_id'] for x in _hslots if x['hero_id']]
                    if _valid_ids:
                        if _pets:
                            _sel_h = set(_valid_ids)
                            _sel_p = {x['pet_id'] for x in _hslots if x['pet_id']}
                            _hmap = {int(h['guid']): h for h in _heroes}
                            _pmap = {int(p['guid']): p for p in _pets}
                            for _h in _heroes:
                                if int(_h['guid']) in _sel_h or int(_h.get('pet_id') or 0) in _sel_p:
                                    _h['pet_id'] = 0
                            for _p in _pets:
                                if int(_p.get('hero_id') or 0) in _sel_h or int(_p['guid']) in _sel_p:
                                    _p['hero_id'] = 0
                            for _s in _hslots:
                                _hi, _pi = _s['hero_id'], _s['pet_id']
                                if _hi and _hi in _hmap and _pi and _pi in _pmap:
                                    _hmap[_hi]['pet_id'] = _pi
                                    _pmap[_pi]['hero_id'] = _hi
                            _pets_changed = True
                            _sync_hero_info = True
                        _grp['heros'] = _hslots
                        if _grp.get('control') not in _valid_ids:
                            _grp['control'] = _valid_ids[0]
                        _reconcile_formation_pets(_heroes, _pets, _gmgrs)
            elif mid == 5980:  # CSProtoChangeHeroGroupIndex
                _ng = _rq.get('group') or {}
                _gid = int(_ng.get('id') or _mgr.get('cur_group') or 1)
                _grp = next((g for g in _mgr['groups'] if int(g.get('id') or 0) == _gid), _mgr['groups'][0])
                _hslots = [{'hero_id': int(x.get('hero_id') or 0), 'pet_id': int(x.get('pet_id') or 0)}
                           for x in (_ng.get('heros') or [])[:3]]
                _valid_ids = [x['hero_id'] for x in _hslots if x['hero_id']]
                if _valid_ids:
                    while len(_hslots) < 3:
                        _hslots.append({'hero_id': 0, 'pet_id': 0})
                    _grp['heros'] = _hslots
                    _nc = int(_ng.get('control') or 0)
                    _grp['control'] = _nc if _nc in _valid_ids else _valid_ids[0]
                    _reconcile_formation_pets(_heroes, _pets, _gmgrs)
            elif mid == 5982:  # CSProtoSwitchWorldGroup
                _gid = int(_rq.get('group_id') or 1)
                if any(int(g.get('id') or 0) == _gid for g in _mgr['groups']):
                    _mgr['last_group'] = int(_mgr.get('cur_group') or 1)
                    _mgr['cur_group'] = _gid
                    _reconcile_formation_pets(_heroes, _pets, _gmgrs)
            elif mid == 5983:  # CSProtoSwitchWorldGroupControl
                _gid = int(_mgr.get('cur_group') or 1)
                _grp = next((g for g in _mgr['groups'] if int(g.get('id') or 0) == _gid), _mgr['groups'][0])
                _nc = int(_rq.get('control') or 0)
                if _nc and any(int(x.get('hero_id') or 0) == _nc for x in (_grp.get('heros') or [])):
                    _grp['control'] = _nc
                    _is_meta_only = True
                    _meta_grp = _grp
            _k8 = (schema.DISPATCH.get(5008) or {}).get('rsp_key') or 'protocal.cs.PlayerData'
            _out = []
            if _is_meta_only and _meta_grp is not None:
                # 对齐 LurukaPS syncGroupControl / ChangeGroupName：src=1 (GroupManager tag 6 varint=1) 避免重建角色实体
                _pb8 = _encode_gmgr_src1(_mgr, [_meta_grp])
                _out.append((5008, _pb8))
            else:
                import pbguard as _pbg
                _delta = {'group_mgrs': _gmgrs}
                if _sync_hero_info:
                    _delta['heros_info'] = {'heros': _heroes}
                _pb8 = pbcodec.encode(_k8, _pbg.prune(_delta, _k8))
                _out.append((5008, _pb8))
                if _pets_changed and _pets:
                    _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync',
                                                      content.pet_sync_payload(_pets))))
                    _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
                    _k9 = (schema.DISPATCH.get(10009) or {}).get('rsp_key')
                    _act_pets = [p for p in _pets if int(p.get('hero_id') or 0)]
                    if _k6:
                        _hmap = {int(h['guid']): h for h in _heroes}
                        for _p in _act_pets:
                            _oh = _hmap.get(int(_p['hero_id']))
                            _ha = content.hero_base_attrs(_oh['conf_id'], _oh.get('hero_lv', 1)) if _oh else None
                            _out.append((10006, pbcodec.encode(_k6, content.pet_attr_sync_one(_p, _ha))))
                    if _k9 and _act_pets:
                        _out.append((10009, pbcodec.encode(_k9, {'infos': [
                            {'uuid': int(p['guid']), 'sp': 100, 'reason': 1} for p in _act_pets
                        ]})))
            _out.append((mid, b''))
            _persist(pid)
            print('[group] id=%d type=%d cur=%s meta_only=%s -> %s'
                  % (mid, _gtype, _mgr.get('cur_group'), _is_meta_only, [(m, len(b)) for m, b in _out]), flush=True)
            return _out
        except Exception as _eg:
            print('[group] id=%d 处理失败 %s' % (mid, str(_eg)[:70]), flush=True)
            return [(mid, b'')]
    # ===== [R15] 6011 CSProtoWearPet：给角色装备/卸下奇波（对齐 LurukaPS collection.js:163-177）=====
    if mid == 6011 and _env_on('AZUR_GROUP_SWITCH', '1') and _env_on('AZUR_STARTER_PETS', '1'):
        try:
            _rq = decode_req(6011, raw) or {}
            _hguid = int(_rq.get('hero_guid') or 0)
            _pguid = int(_rq.get('pet_guid') or 0)
            _heroes = _ensure_heroes(pid)
            _pets = _ensure_pets(pid)
            _gmgrs = _ensure_group_mgrs(pid)
            _hero = next((h for h in _heroes if int(h.get('guid') or 0) == _hguid), None)
            _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pguid), None) if _pguid else None
            if _hero is not None:
                for _p in _pets:
                    if int(_p.get('hero_id') or 0) == _hguid:
                        _p['hero_id'] = 0
                if _pet is not None:
                    for _h in _heroes:
                        if int(_h.get('pet_id') or 0) == _pguid:
                            _h['pet_id'] = 0
                    _hero['pet_id'] = _pguid
                    _pet['hero_id'] = _hguid
                else:
                    _hero['pet_id'] = 0
                _reconcile_formation_pets(_heroes, _pets, _gmgrs)
            import pbguard as _pbg
            _k8 = (schema.DISPATCH.get(5008) or {}).get('rsp_key') or 'protocal.cs.PlayerData'
            _pb8 = pbcodec.encode(_k8, _pbg.prune({'heros_info': {'heros': _heroes},
                                                   'group_mgrs': _gmgrs}, _k8))
            _pb_pets = pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))
            _out = [(5008, _pb8), (6517, _pb_pets)]
            if _pet is not None and _hero is not None:
                _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
                _k9 = (schema.DISPATCH.get(10009) or {}).get('rsp_key')
                if _k6:
                    _ha = content.hero_base_attrs(_hero['conf_id'], _hero.get('hero_lv', 1))
                    _out.append((10006, pbcodec.encode(_k6, content.pet_attr_sync_one(_pet, _ha))))
                if _k9:
                    _out.append((10009, pbcodec.encode(_k9, {'infos': [
                        {'uuid': int(_pet['guid']), 'sp': 100, 'reason': 1}
                    ]})))
            _out.append((6011, b''))
            _persist(pid)
            print('[pet] 6011 WearPet hero=%d pet=%d -> %s'
                  % (_hguid, _pguid, [(m, len(b)) for m, b in _out]), flush=True)
            return _out
        except Exception as _ewp:
            print('[pet] 6011 WearPet 失败 %s' % str(_ewp)[:70], flush=True)
            return [(6011, b'')]
    # ===== [R15] 6511 CSProtoPetChangeName：奇波改名 =====
    if mid == 6511 and _env_on('AZUR_STARTER_PETS', '1'):
        try:
            _rq = decode_req(6511, raw) or {}
            _pguid = int(_rq.get('guid') or 0)
            _pets = _ensure_pets(pid)
            _pet = next((p for p in _pets if int(p.get('guid') or 0) == _pguid), None)
            _nm = _normalize_utf8_name(_rq.get('pet_name'), 20)
            if _pet is not None and _nm:
                _pet['pet_name'] = _nm
            _pb_pets = pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))
            _persist(pid)
            print('[pet] 6511 PetChangeName guid=%d name=%r'
                  % (_pguid, _nm.decode('utf-8', 'ignore')), flush=True)
            return [(6517, _pb_pets), (6511, b'')]
        except Exception as _epn:
            print('[pet] 6511 改名失败 %s' % str(_epn)[:60], flush=True)
            return [(6511, b'')]
    # ===== [R15] 奇波对决编队编辑与切换（10741/10743/11701/11702，对齐 LurukaPS kibo-duel*.js）=====
    if mid in (10741, 10743, 11701, 11702) and _env_on('AZUR_STARTER_PETS', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _dgroups = WORLD_STATE.setdefault('kibo_duel_groups', {})
            _dslot = int(WORLD_STATE.get('kibo_duel_slot') or 1)
            _out = []
            if mid in (10741, 11701):
                _gsrc = _rq.get('group') if mid == 11701 else _rq
                _gsrc = _gsrc or {}
                _slot = int(_gsrc.get('slot') or _dslot or 1)
                _raw_pgs = list(_gsrc.get('pet_guids') or [])
                _norm_pgs = []
                for _e in _raw_pgs[:8]:
                    _eg = int(_e.get('guid') or _e.get('id') or 0)
                    _ei = int(_e.get('id') or _eg or 0)
                    _it = bool(_e.get('is_trial'))
                    _norm_pgs.append({'guid': _eg, 'id': _ei, 'is_trial': _it})
                while len(_norm_pgs) < 8:
                    _norm_pgs.append({'guid': 0, 'id': 0, 'is_trial': False})
                _grp_obj = {
                    'slot': _slot,
                    'pet_guids': _norm_pgs,
                    'hero': int(_gsrc.get('hero') or 0),
                    'hero_skills': list(_gsrc.get('hero_skills') or []),
                    'duel_id': int(_gsrc.get('duel_id') or 0),
                    'index': int(_gsrc.get('index') or 0),
                }
                _dgroups[_slot] = _grp_obj
                if mid == 11701:
                    _gmgrs = _ensure_group_mgrs(pid)
                    _arena = next((m for m in _gmgrs if int(m.get('type') or 0) == 6), None)
                    if _arena is None:
                        _arena = {'type': 6, 'cur_group': 1, 'last_group': 1, 'groups': []}
                        _gmgrs.append(_arena)
                    _ser = pbcodec.encode('protocal.cs.PetDuelGroupInfo', _grp_obj)
                    _ag = next((g for g in _arena['groups'] if int(g.get('id') or 0) == _slot), None)
                    if _ag is not None:
                        _ag['pet_duel_group_info'] = _ser
                    else:
                        _arena['groups'].append({'id': _slot, 'heros': [], 'control': 0, 'pet_duel_group_info': _ser})
                    import pbguard as _pbg
                    _k8 = (schema.DISPATCH.get(5008) or {}).get('rsp_key') or 'protocal.cs.PlayerData'
                    _out.append((5008, pbcodec.encode(_k8, _pbg.prune({'group_mgrs': [_arena]}, _k8))))
            elif mid in (10743, 11702):
                _ns = int(_rq.get('cur_group') or _rq.get('u32') or 1)
                if _ns > 0:
                    WORLD_STATE['kibo_duel_slot'] = _ns
                    _dslot = _ns
                if mid == 11702:
                    _gmgrs = _ensure_group_mgrs(pid)
                    _arena = next((m for m in _gmgrs if int(m.get('type') or 0) == 6), None)
                    if _arena is None:
                        _arena = {'type': 6, 'cur_group': _dslot, 'last_group': 1, 'groups': []}
                        _gmgrs.append(_arena)
                    else:
                        _arena['last_group'] = int(_arena.get('cur_group') or 1)
                        _arena['cur_group'] = _dslot
                    import pbguard as _pbg
                    _k8 = (schema.DISPATCH.get(5008) or {}).get('rsp_key') or 'protocal.cs.PlayerData'
                    _out.append((5008, pbcodec.encode(_k8, _pbg.prune({'group_mgrs': [_arena]}, _k8))))
            WORLD_STATE['kibo_duel_pid'] = int(pid)
            _pb_kd = pbcodec.encode('protocal.cs.PlayerKiboDuelBase',
                                    content.kibo_duel_sync_payload(_dgroups, WORLD_STATE.get('kibo_duel_slot', 1)))
            _out.append((10740, _pb_kd))
            _out.append((mid, b''))
            _persist(pid)
            print('[pet] 奇波对决编队 id=%d slot=%d -> %s'
                  % (mid, WORLD_STATE.get('kibo_duel_slot', 1), [(m, len(b)) for m, b in _out]), flush=True)
            return _out
        except Exception as _ekd:
            print('[pet] 奇波对决编队 id=%d 失败 %s' % (mid, str(_ekd)[:70]), flush=True)
            return [(mid, b'')]
    # [FIX-93] 官方 S2C 10784 DayWeatherSync = 51 字节（明文 2 字节 = 08 01，weather=1）。
    #   我们以前走「未知 id 空应答」，发 49 字节空包 —— 客户端拿不到天气就一直每 3 秒重问
    #   （实测 C2S 10784 每 ~3s 一次，共 4 次）。这条重问是「有子系统没满足」的直接证据。
    if mid == 10784:
        _kw = (schema.DISPATCH.get(10784) or {}).get('rsp_key')
        try:
            return [(10784, pbcodec.encode(_kw, {'weather': 1}) if _kw else b'')]
        except Exception as _e84:
            print('[replay] 10784 应答失败 %s' % str(_e84)[:50], flush=True)
            return [(10784, b'')]
    # [R26] 移除旧 [FIX-93] 10807 兜底分支：
    #   旧逻辑位于 L3266 world_combat.handle_hatred_reset 之前，导致真实 10807 处理器沦为死代码；
    #   并且每当外围任意怪脱战上报 10807(is_player=False, obj_id=怪GUID) 时，旧分支盲目回显
    #   (is_player=True, obj_id=pid)，直接把玩家整张战斗仇恨图清空，造成正在打的怪血条突然消失！
    #   现在统一交由下方 world_combat.handle_hatred_reset 原样回显 (is_player, obj_id)。
    # ===== [P0-GM] 邮件（AZUR_MAIL=1 才生效，默认关闭，避免污染登录流程）=====
    # [FIX-109] 邮件先关回去：上一轮它从 12/16 字节空壳变成 139 字节真列表之后，
    #   客户端出现了"加载转圈不消失" —— 最可能是手写 protobuf 的字段号与官方不一致，
    #   客户端解析异常后卡在 loading。要开时设 AZUR_MAIL=1 单独验。
    if _env_on('AZUR_MAIL', '0') and mid in (5900, 5901, 5903, 5905, 5906):
        _conf = content.load_json('mail.json') or {}
        _mails = [m for m in (_conf.get('mails') or []) if not m.get('claimed')]
        if mid == 5900:      # 邮箱摘要（未读数 / 红点）
            return [(5900, content.sc_mailbox_summary_pb(len(_mails)))]
        if mid == 5901:      # 邮件列表
            return [(5901, content.sc_list_mails_pb(_mails))]
        if mid in (5903, 5905):   # 已读 / 删除：直接回空结构
            return [(mid, b'')]
        if mid == 5906:      # 领取：把附件并进 data/player.json，然后把信标记已领
            try:
                _req = decode_req(5906, raw) or {}
                _mid = int(_req.get('mail_id') or _req.get('id') or 0)
            except Exception:
                _mid = 0
            _target = None
            for _m in _mails:
                if _mid and int(_m.get('id') or 0) == _mid:
                    _target = _m
                    break
            if _target is None and _mails:
                _target = _mails[0]
            if _target:
                _pv = content.load_json('player.json') or {}
                _items = list(_pv.get('items') or [])
                _items.extend(_target.get('items') or [])
                _pv['items'] = _items
                for _k in ('gold', 'diamond'):
                    if _target.get(_k):
                        _pv[_k] = int(_pv.get(_k) or 0) + int(_target[_k])
                content.save_json('player.json', _pv)
                _target['claimed'] = True
                content.save_json('mail.json', _conf)
                print('[replay] MAIL-CLAIM id=%s items=%d gold=%s diamond=%s'
                      % (_target.get('id'), len(_target.get('items') or []),
                         _target.get('gold'), _target.get('diamond')), flush=True)
            return [(5906, b'')]

    if mid == 9193 and _env_on('AZUR_9193'):
        # 官方 C2S 严格每 10.00s 一发；rsp = ProtoNullRsp（空载荷）
        return [(9193, b'')]
    if mid == 5002 and _env_on('AZUR_5002'):
        # CSProtoHeartbeat：官方 req/rsp 同名，参考实现回 client_time + server_time
        k5 = (schema.DISPATCH.get(5002) or {}).get('rsp_key')
        try:
            _rq = decode_req(5002, raw) or {}
            _o = {'client_time': _rq.get('client_time') or {},
                  'server_time': {'time_zone': 8, 'time': str(int(time.time())),
                                  'time_usec': int((time.time() % 1) * 1000000)}}
            return [(5002, pbcodec.encode(k5, _o) if k5 else b'')]
        except Exception as _e:
            print('[replay] 5002 应答失败 %s' % str(_e)[:50], flush=True)
            return [(5002, b'')]
    # ===== [R20/R22/R26] 大世界野怪/世界BOSS/首通宝箱/真实战斗/仇恨同步/大世界小型副本(Playable) =====
    if mid in (11234, 11237, 9122, 9170, 9199, 10705, 10805, 10806, 10807, 10809, 9136, 9403, 9404, 9405, 9406, 9409) and _env_on('AZUR_WORLD_COMBAT', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _map_id = int(WORLD_STATE.get('map_id') or 100)

            if mid in (10805, 10806):  # CSProtoObjHatredIncSync / CSProtoPlayerHatredIncSync
                _pkts = world_combat.handle_hatred_inc(WORLD_STATE, _map_id, mid, _rq)
                _hinfo = _rq.get('info') if isinstance(_rq.get('info'), dict) else {}
                print('[combat] %d 仇恨同步 inc=%s id=%s targets=%s players=%s'
                      % (mid, _rq.get('inc'), _hinfo.get('id'),
                         _hinfo.get('target_obj_ids'), _hinfo.get('player_obj_ids')), flush=True)
                return _pkts

            if mid == 10807:  # CSProtoHatredResetSync
                _pkts = world_combat.handle_hatred_reset(WORLD_STATE, _map_id, _rq)
                print('[combat] 10807 仇恨重置 is_player=%s obj=%s'
                      % (_rq.get('is_player'), _rq.get('obj_id')), flush=True)
                return _pkts

            if mid == 10809:  # CSProtoHatredResetToHomeSync
                _pkts = world_combat.handle_hatred_reset_home(WORLD_STATE, _map_id, _rq)
                print('[combat] 10809 怪物脱战回巢 obj=%s' % _rq.get('obj_id'), flush=True)
                return _pkts

            if mid == 11234:  # CSProtoTryCreateWorldObj -> 11234 ACK + 10009 + 11063 + 11067
                _ids = _rq.get('objs') or _rq.get(1) or req.get(1) or []
                if isinstance(_ids, int):
                    _ids = [_ids]
                _pkts = world_combat.handle_try_create_world_obj(WORLD_STATE, _map_id, _ids)
                if len(_pkts) > 1:
                    print('[combat] 11234 刷出大世界对象 req=%d -> 推送 %d 帧'
                          % (len(_ids), len(_pkts)), flush=True)
                return _pkts

            if mid == 11237:  # CSProtoTryDeleteWorldObj -> 11237 ACK + 11068 + 11066
                _ids = _rq.get('u64s') or _rq.get(1) or req.get(1) or []
                if isinstance(_ids, int):
                    _ids = [_ids]
                return world_combat.handle_try_delete_world_obj(WORLD_STATE, _map_id, _ids)

            if mid == 9170:  # CSProtoClientQueryObjInfo
                _oids = _rq.get('obj_id') or []
                if isinstance(_oids, int):
                    _oids = [_oids]
                return [(9170, world_combat.handle_client_query_obj_info(WORLD_STATE, _map_id, _oids))]

            if mid == 9199:  # SCProtoDynamicObjInfosReq -> 9200 SCDynamicObjInfosSync
                _qmap = int(_rq.get('u32') or _map_id)
                return [(9200, world_combat.handle_dynamic_obj_infos_req(WORLD_STATE, _qmap)), (9199, b'')]

            if mid == 9122:  # [R26] CSProtoWorldBossChestGetReq（领取世界 BOSS 首通宝箱）
                _cid = int(_rq.get('u32') or 0)
                _after_pkts, _rwds, _rsp_pb = world_combat.handle_boss_first_chest_get(WORLD_STATE, _map_id, _cid)
                _out = []
                if _rwds:
                    _bc, _cids = _grant_rewards_to_state(pid, _rwds)
                    _biids = {int(r['itemid']) for r in _rwds if int(r.get('itemtype') or 3) == 3}
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids),
                                        changed_currs=_cids, changed_bag_ids=_biids)
                _out.append((9122, _rsp_pb))
                _out.extend(_after_pkts)
                _persist(pid)
                print('[boss] 9122 领取世界BOSS首通宝箱 chest_id=%d 掉落=%s'
                      % (_cid, [(r.get('itemid'), r.get('itemnum')) for r in _rwds[:4]]), flush=True)
                return _out

            if mid == 10705:  # CSProtoBattleInfoReduce（真实伤害结算/击杀/掉落）
                _heroes = _ensure_heroes(pid)
                _res = world_combat.handle_battle_info_reduce(WORLD_STATE, _map_id, _rq, _heroes)
                _out = list(_res['packets'])
                _need_save_10705 = any(m == 9121 for m, _ in _out)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _biids = {int(r['itemid']) for r in _res['rewards'] if int(r.get('itemtype') or 3) == 3}
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids),
                                        changed_currs=_cids, changed_bag_ids=_biids)
                    _need_save_10705 = True
                if _res['kills']:
                    _emit_activity_progress(_out, 12002, len(_res['kills']))
                    _eb_cnt = sum(1 for _k in _res['kills'] if _k.get('is_boss') or int(_k.get('enemy_type') or 0) >= 2)
                    if _eb_cnt > 0:
                        _emit_activity_progress(_out, 15014, _eb_cnt)
                    _need_save_10705 = True
                    print('[combat] 10705 击杀 %s 掉落=%s'
                          % ([(k['config_id'], 'Lv.%d' % k['level'], 'BOSS' if k['is_boss'] else '怪') for k in _res['kills']],
                             _res['rewards']), flush=True)
                # [R33] 副本波次推进与通关结算
                if _env_on('AZUR_ENTRUST', '1') and isinstance(WORLD_STATE.get('entrust_run'), dict):
                    _, _currs_c = _ensure_bag_and_currencies(pid)
                    _bi_c = _current_basic_info(pid, _currs_c)
                    _epkts_c, _erwds_c = entrust_sys.advance_combat_on_kills(
                        WORLD_STATE, pid, _res['kills'], int(_res.get('dmg_total') or 0), _heroes, _bi_c)
                    if _erwds_c:
                        _bc_c, _cids_c = _grant_rewards_to_state(pid, _erwds_c)
                        _biids_c = {int(r['itemid']) for r in _erwds_c if int(r.get('itemtype') or 3) == 3}
                        _emit_player_deltas(pid, _out, bag=_bc_c, basic=bool(_cids_c),
                                            changed_currs=_cids_c, changed_bag_ids=_biids_c)
                        _need_save_10705 = True
                    if _epkts_c:
                        _out.extend(_epkts_c)
                        _need_save_10705 = True
                if _need_save_10705:
                    _persist(pid)
                return _out

            if mid == 9136:  # CSProtoWorldObjEnemyInfo（大世界挑战/小副本敌群分配）
                _play_id = int(_rq.get('play_id') or 0)
                _oid = int(_rq.get('obj_id') or 0)
                _obj = world_combat.handle_world_obj_enemy_info(WORLD_STATE, _map_id, _play_id, _oid)
                _pb = pbcodec.encode('protocal.cs.SCWorldObjEnemyInfo', _obj)
                print('[playable] 9136 play=%d obj=%d -> monsters=%d'
                      % (_play_id, _oid, len((_obj.get('monster_info') or {}).get('monsters') or [])), flush=True)
                return [(9136, _pb)]

            if mid == 9403:  # CSProtoPlayableStart
                _play_id = int(_rq.get('u32') or 0)
                _pkts = world_combat.handle_playable_start(WORLD_STATE, _map_id, _play_id)
                print('[playable] 9403 开始挑战 play=%d' % _play_id, flush=True)
                return _pkts

            if mid == 9406:  # CSProtoPlayableStep
                _pos, _, _ = _current_wire_pose(pid)
                _pkts, _rwds = world_combat.handle_playable_step(WORLD_STATE, _map_id, _rq, _pos)
                _out = []
                if _rwds:
                    _bc, _cids = _grant_rewards_to_state(pid, _rwds)
                    _biids = {int(r['itemid']) for r in _rwds if int(r.get('itemtype') or 3) == 3}
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids),
                                        changed_currs=_cids, changed_bag_ids=_biids)
                    _persist(pid)
                _out.extend(_pkts)
                return _out

            if mid == 9404:  # CSProtoPlayableFinish
                _pos, _, _ = _current_wire_pose(pid)
                _pkts = world_combat.handle_playable_finish(WORLD_STATE, _map_id, _rq, _pos)
                _persist(pid)
                print('[playable] 9404 完成挑战 play=%s score=%s'
                      % (_rq.get('playId'), _rq.get('score')), flush=True)
                return _pkts

            if mid == 9405:  # CSProtoPlayableCancel
                _play_id = int(_rq.get('playId') or 0)
                return world_combat.handle_playable_cancel(WORLD_STATE, _map_id, _play_id)

            if mid == 9409:  # CSProtoPlayableScoreReward
                _pkts, _rwds = world_combat.handle_playable_score_reward(WORLD_STATE, _map_id, _rq)
                _out = []
                if _rwds:
                    _bc, _cids = _grant_rewards_to_state(pid, _rwds)
                    _biids = {int(r['itemid']) for r in _rwds if int(r.get('itemtype') or 3) == 3}
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids),
                                        changed_currs=_cids, changed_bag_ids=_biids)
                    _persist(pid)
                _out.extend(_pkts)
                return _out
        except Exception as _ewc:
            print('[combat] id=%d 处理失败 %s' % (mid, str(_ewc)[:70]), flush=True)
            if mid in (10705,):
                return []
            return [(mid, b'')]

    # ===== [R27] 大世界建造/修复、升降梯、全解密与小游戏存档复位、星灵目供奉、探索探测 =====
    if mid in (6526, 6529, 9138, 9139, 9149, 9407, 9408, 9410, 11058, 11075, 11077, 11931) and _env_on('AZUR_WORLD_INTERACT', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _map_id = int(WORLD_STATE.get('map_id') or 100)
            _zz_wi = (os.environ.get('AZUR_ZZ_POS', '0') != '1')

            if mid == 9139:  # CSProtoWorldCommonRepair（大世界断桥/残垣修复建造）
                _res = world_interact_sys.handle_world_common_repair(
                    WORLD_STATE, pid, _map_id, _rq, _spend_costs_from_state, zigzag_pos=_zz_wi)
                _out = []
                if _res['sync_objs']:
                    _k3 = (schema.DISPATCH.get(9103) or {}).get('rsp_key') or 'protocal.cs.WorldMapNotify'
                    _ar = int(WORLD_STATE.get('live_area_id') or 100004)
                    _out.append((9103, pbcodec.encode(_k3, {
                        'cmd': 2, 'creator_id': pid, 'map_id': _map_id, 'player_id': pid,
                        'notify_id': pid, 'zone_id': 0,
                        'map_info': {'creator_id': pid, 'map_id': _map_id, 'exist': True,
                                     'area_id': _ar, 'objs': _res['sync_objs']},
                    })))
                _bc = _res['changed_spend']
                _cids = set()
                if _res['rewards']:
                    _b2, _c2 = _grant_rewards_to_state(pid, _res['rewards'])
                    _bc = _bc or _b2
                    _cids |= _c2
                if _bc or _cids:
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['sync_objs'] or _bc or _cids:
                    _persist(pid)
                _out.append((9139, _res['rsp_pb']))
                print('[world] 9139 修复建造 repair=%s obj=%s sync=%d 掉落=%s'
                      % (_rq.get('repair_id'), _rq.get('obj_id'), len(_res['sync_objs']),
                         [(r['itemid'], r['itemnum']) for r in _res['rewards'][:4]]), flush=True)
                return _out

            if mid == 6526:  # CSProtoCollectBuildCreate（大世界采集建筑建造）
                _res = world_interact_sys.handle_collect_build_create(
                    WORLD_STATE, pid, _rq, _spend_costs_from_state)
                _out = []
                if _res['changed_spend']:
                    _emit_player_deltas(pid, _out, bag=True, basic=True)
                if _res['ok']:
                    _out.append((6102, pbcodec.encode('protocal.cs.SCHomeSync',
                                                      content.home_sync_rich(WORLD_STATE))))
                    _persist(pid)
                _out.append((6526, b''))
                print('[build] 6526 大世界建造 collect_id=%s ok=%s entry=%s'
                      % (_rq.get('collect_id'), _res['ok'], (_res['entry'] or {}).get('guid')), flush=True)
                return _out

            if mid == 11931:  # CSProtoHomeCollectBuildSwitchProduct（切换大世界采集建筑产线）
                _ok = world_interact_sys.handle_collect_switch_product(WORLD_STATE, _rq)
                _out = []
                if _ok:
                    _out.append((6102, pbcodec.encode('protocal.cs.SCHomeSync',
                                                      content.home_sync_rich(WORLD_STATE))))
                    _persist(pid)
                _out.append((11931, b''))
                return _out

            if mid == 6529:  # CSProtoCollectGetReward（大世界采集建筑收菜）
                _res = world_interact_sys.handle_collect_get_reward(WORLD_STATE, _rq)
                _out = []
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                    _out.append((6102, pbcodec.encode('protocal.cs.SCHomeSync',
                                                      content.home_sync_rich(WORLD_STATE))))
                    _persist(pid)
                _out.append((6529, _res['rsp_pb']))
                return _out

            if mid == 9138:  # CSProtoWorldMapTakeElevator（升降梯 & 双段奇波解密机关）
                _res = world_interact_sys.handle_take_elevator(
                    WORLD_STATE, _map_id, _rq, zigzag_pos=_zz_wi)
                _out = []
                if _res['sync_objs']:
                    _k3 = (schema.DISPATCH.get(9103) or {}).get('rsp_key') or 'protocal.cs.WorldMapNotify'
                    _ar = int(WORLD_STATE.get('live_area_id') or 100004)
                    _out.append((9103, pbcodec.encode(_k3, {
                        'cmd': 2, 'creator_id': pid, 'map_id': _map_id, 'player_id': pid,
                        'notify_id': pid, 'zone_id': 0,
                        'map_info': {'creator_id': pid, 'map_id': _map_id, 'exist': True,
                                     'area_id': _ar, 'objs': _res['sync_objs']},
                    })))
                    _persist(pid)
                _out.append((9138, _res['rsp_pb']))
                print('[world] 9138 升降梯/双段解密 obj=%s floor=%s'
                      % (_rq.get('obj_id'), _rq.get('floor')), flush=True)
                return _out

            if mid == 9407:  # CSProtoPlayableUploadSaveData（解密/小游戏存档上传）
                _pb = world_interact_sys.handle_playable_upload_save(WORLD_STATE, _rq)
                _persist(pid)
                return [(9407, _pb)]

            if mid == 9408:  # CSProtoPlayableGetSaveData（解密/小游戏存档读取）
                _pb = world_interact_sys.handle_playable_get_save(WORLD_STATE, _rq)
                return [(9408, _pb)]

            if mid == 9410:  # CSProtoPlayableResetPosition（解密/小游戏复位传回起点）
                _pkts = world_interact_sys.handle_playable_reset_position(
                    WORLD_STATE, pid, _map_id, _rq, _wire_pos)
                if _pkts:
                    _persist(pid)
                    return _pkts
                return [(9410, b'')]

            if mid == 11058:  # CSProtoWorldObjCommonValueListSync（机关虚拟状态同步）
                return world_interact_sys.handle_world_obj_common_values(WORLD_STATE, _map_id, _rq)

            if mid == 9149:  # CSProtoOculusSubmit（星灵目/神瞳供奉领奖）
                _res = world_interact_sys.handle_oculus_submit(
                    WORLD_STATE, pid, _rq, _spend_costs_from_state)
                _out = []
                if _res['changed']:
                    _bc = True
                    _cids = set()
                    if _res['rewards']:
                        _b2, _c2 = _grant_rewards_to_state(pid, _res['rewards'])
                        _bc = _bc or _b2
                        _cids |= _c2
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                    _out.append((9148, pbcodec.encode('protocal.cs.SCOculusSync',
                                                      world_interact_sys.oculus_sync_payload(WORLD_STATE))))
                    _persist(pid)
                _out.append((9149, _res['rsp_pb']))
                print('[world] 9149 星灵目供奉 area=%s cnt=%s 奖励=%d'
                      % (_rq.get('area_id'), _rq.get('count'), len(_res['rewards'])), flush=True)
                return _out

            if mid == 11075:  # CSProtoFindUnCompletedWorldObj（探测仪寻宝）
                return [(11075, world_interact_sys.handle_find_uncompleted_obj(WORLD_STATE, _map_id, _rq))]

            if mid == 11077:  # CSProtoWorldObjSearch（奇波蛋/特殊奇波搜索）
                return [(11077, world_interact_sys.handle_world_obj_search(WORLD_STATE, _map_id, _rq, _wire_pos))]
        except Exception as _ewi:
            print('[world_interact] id=%d 处理失败 %s' % (mid, str(_ewi)[:70]), flush=True)
            if mid in (11058,):
                return []
            return [(mid, b'')]

    # ===== [R28] 奇波放生/因子突变/潜能训练/基因果/图鉴/孵蛋/烹饪 =====
    if mid in (6512, 6513, 6539, 6544, 11913, 6523, 11021, 11022, 6506, 10201, 11012) and _env_on('AZUR_PET_GROW', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _pets = _ensure_pets(pid)
            _heroes = _ensure_heroes(pid)
            _out = []

            if mid == 6512:  # CSProtoDelPet（放生奇波）
                _res = pet_grow_sys.handle_del_pet(WORLD_STATE, _rq, _pets, _heroes)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['del_guids']:
                    _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync',
                                                      content.pet_sync_payload(_pets, del_guids=_res['del_guids']))))
                    _persist(pid)
                _out.append((6512, _res['rsp_pb']))
                print('[pet] 6512 放生奇波 del=%d 返还=%d' % (len(_res['del_guids']), len(_res['rewards'])), flush=True)
                return _out

            if mid == 6513:  # CSProtoDelEgg（弃蛋）
                _res = pet_grow_sys.handle_del_egg(WORLD_STATE, _rq)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['del_guids']:
                    _persist(pid)
                _out.append((6513, _res['rsp_pb']))
                return _out

            if mid in (6539, 6544):  # 因子突变生成 / 确认放弃
                _pet = (pet_grow_sys.handle_use_mutation_times(WORLD_STATE, _rq, _pets)
                        if mid == 6539 else pet_grow_sys.handle_chose_mutation(WORLD_STATE, _rq, _pets))
                if _pet is not None:
                    _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))))
                    _persist(pid)
                _out.append((mid, b''))
                print('[pet] %d 因子突变 pet=%s' % (mid, _rq.get('pet_guid')), flush=True)
                return _out

            if mid == 11913:  # CSProtoKiboTrain（潜能训练）
                _res = pet_grow_sys.handle_kibo_train(WORLD_STATE, pid, _rq, _pets, _heroes, _spend_costs_from_state)
                _bc, _cids = _res.get('changed_spend', False), set()
                if _res['rewards']:
                    _b2, _c2 = _grant_rewards_to_state(pid, _res['rewards'])
                    _bc = _bc or _b2
                    _cids |= _c2
                if _bc or _cids:
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['ok']:
                    _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync',
                                                      content.pet_sync_payload(_pets, del_guids=_res['del_guids']))))
                    _persist(pid)
                _out.append((11913, _res['rsp_pb']))
                print('[pet] 11913 潜能训练 ok=%s del=%s' % (_res['ok'], _res['del_guids']), flush=True)
                return _out

            if mid == 6523:  # CSProtoUseGeneFruitReq（使用基因果）
                _res = pet_grow_sys.handle_use_gene_fruit(WORLD_STATE, pid, _rq, _pets, _spend_costs_from_state)
                if _res['ok']:
                    _emit_player_deltas(pid, _out, bag=True)
                    _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))))
                    _persist(pid)
                _out.append((6523, b''))
                return _out

            if mid == 11021:  # CSProtoPetHandbookRewardGet（图鉴领奖）
                _res = pet_grow_sys.handle_pet_handbook_reward(WORLD_STATE, _pets)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['changed']:
                    _out.append((11020, pbcodec.encode('protocal.cs.SCPetHandbookInfoSync',
                                                       pet_grow_sys.pet_handbook_sync_payload(WORLD_STATE, _pets))))
                    _persist(pid)
                _out.append((11021, _res['rsp_pb']))
                return _out

            if mid == 11022:  # CSProtoPetHandbookColorfulSelect
                _res = pet_grow_sys.handle_pet_handbook_colorful(WORLD_STATE, _rq, _pets)
                if _res['changed']:
                    _out.append((11020, pbcodec.encode('protocal.cs.SCPetHandbookInfoSync',
                                                       pet_grow_sys.pet_handbook_sync_payload(WORLD_STATE, _pets))))
                    _persist(pid)
                _out.append((11022, _res['rsp_pb']))
                return _out

            if mid == 6506:  # CSProtoHatchPetEgg（即时孵蛋）
                _np = pet_grow_sys.handle_hatch_pet_egg(WORLD_STATE, pid, _rq, _pets, _ensure_pet_boxes(pid))
                if _np is not None:
                    _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync', content.pet_sync_payload(_pets))))
                    _out.append((11020, pbcodec.encode('protocal.cs.SCPetHandbookInfoSync',
                                                       pet_grow_sys.pet_handbook_sync_payload(WORLD_STATE, _pets))))
                    _persist(pid)
                _out.append((6506, b''))
                return _out

            if mid in (10201, 11012):  # 烹饪
                _res = pet_grow_sys.handle_cook_request(WORLD_STATE, pid, _rq, _spend_costs_from_state)
                if _res['ok'] and _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=True, basic=bool(_cids), changed_currs=_cids)
                    _emit_activity_progress(_out, 15011, 1)
                    _persist(pid)
                _out.append((mid, _res['rsp_pb'] if mid == 10201 else b''))
                return _out
        except Exception as _epg:
            print('[pet_grow] id=%d 失败 %s' % (mid, str(_epg)[:70]), flush=True)
            return [(mid, b'')]

    # ===== [R28/R29] 主要等级系统：世界难度(11401/11402)、地图探索领奖(9124)、体力(9960/9962)、轮播背景(19001) =====
    if mid in (11401, 11402, 9124, 9960, 9962, 19001) and _env_on('AZUR_WORLD_META', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            if mid == 19001:
                _pkts = world_meta_sys.handle_save_esc_background(WORLD_STATE, _rq, heroes=_ensure_heroes(pid))
                _persist(pid)
                print('[meta] 19001 保存主界面轮播背景 tab=%s play=%s'
                      % (_rq.get('tab_type'), _rq.get('play_type')), flush=True)
                return _pkts
            if mid == 11401:
                _pkts = world_meta_sys.handle_world_difficulty_switch(WORLD_STATE, _rq)
                _persist(pid)
                print('[meta] 11401 切换世界难度 -> Lv.%d' % WORLD_STATE.get('world_diff_lv', 1), flush=True)
                return _pkts
            if mid == 11402:
                _pkts = world_meta_sys.handle_world_difficulty_redpoint(WORLD_STATE, _rq)
                _persist(pid)
                return _pkts
            if mid == 9124:
                _res = world_meta_sys.handle_explore_reward(WORLD_STATE, _rq)
                _out = []
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['sync_pb']:
                    _out.append((9125, _res['sync_pb']))
                if _res['changed']:
                    _persist(pid)
                _out.append((9124, _res['rsp_pb']))
                print('[meta] 9124 地图探索领奖 rewards=%d' % len(_res['rewards']), flush=True)
                return _out
            if mid == 9962:
                _, _currs = _ensure_bag_and_currencies(pid)
                _out = []
                if world_meta_sys.refresh_stamina(WORLD_STATE, _currs):
                    _emit_player_deltas(pid, _out, bag=False, basic=False, changed_currs={11})
                    _persist(pid)
                _out.append((9962, b''))
                return _out
            if mid == 9960:
                _, _currs = _ensure_bag_and_currencies(pid)
                _res = world_meta_sys.handle_buy_stamina(WORLD_STATE, pid, _currs, _spend_costs_from_state)
                _out = []
                if _res['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True, changed_currs=_res['changed_currs'])
                    _persist(pid)
                _out.append((9960, b''))
                return _out
        except Exception as _ewm:
            print('[meta] id=%d 失败 %s' % (mid, str(_ewm)[:70]), flush=True)
            return [(mid, b'')]

    # ===== [R28/R29/R31] 游戏主商城（18021..18048，含本地模拟氪金 18034/18037）与装扮穿戴（11903/6548/6590/6591）=====
    if mid in (18021, 18030, 18031, 18032, 18033, 18034, 18037, 18041, 18042, 18046, 18047, 18048,
               11903, 6548, 6590, 6591) and _env_on('AZUR_MALL', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            if mid == 11903:  # CSProtoHeroUpdateSkin（角色换装）
                _res = shop_mail_sys.handle_hero_update_skin(WORLD_STATE, _ensure_heroes(pid), _rq)
                _out = []
                if _res['ok'] and _res['hero']:
                    _emit_player_deltas(pid, _out, bag=False, basic=False, heroes=[_res['hero']])
                    _persist(pid)
                _out.append((11903, b''))
                return _out
            if mid == 6548:  # CSProtoWearPetSkin（奇波穿戴/卸下装扮）
                _res = shop_mail_sys.handle_wear_pet_skin(WORLD_STATE, _ensure_pets(pid), _rq)
                _out = []
                if _res['ok']:
                    _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync',
                                                      content.pet_sync_payload(_ensure_pets(pid)))))
                    _persist(pid)
                _out.append((6548, _res['rsp_pb']))
                return _out
            if mid in (6590, 6591):  # 载具轮盘上下阵
                _res = shop_mail_sys.handle_vehicle_roulette(WORLD_STATE, _rq, remove=(mid == 6591))
                _out = list(_res['push_pkts'])
                if _res['changed']:
                    _persist(pid)
                _out.append((mid, b''))
                return _out
            if mid == 18030:
                return [(18030, shop_mail_sys.handle_mall_get_diamond_goods(WORLD_STATE, _rq))]
            if mid == 18032:
                return [(18032, shop_mail_sys.handle_mall_get_pay_goods(WORLD_STATE, _rq))]
            if mid == 18042:
                return [(18042, shop_mail_sys.handle_mall_get_recharge_diamond(WORLD_STATE))]
            if mid == 18046:
                _pb45 = shop_mail_sys.handle_mall_reddot_set(WORLD_STATE, _rq)
                _persist(pid)
                return [(18045, _pb45), (18046, b'')]
            if mid == 18048:
                _pb48, _popped = shop_mail_sys.handle_get_recharge_popup(WORLD_STATE)
                if _popped:
                    _persist(pid)
                return [(18048, _pb48)]
            if mid == 18021:  # CSProtoMonthlyCardReward（月卡每日领奖）
                _res = shop_mail_sys.handle_monthly_card_reward(WORLD_STATE)
                _out = []
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['changed']:
                    _out.append((18020, _res['sync_pb']))
                    _persist(pid)
                _out.append((18021, _res['rsp_pb']))
                return _out
            if mid == 18041:  # CSProtoMallGetNovicePackReward（初见礼包每日领奖）
                _res = shop_mail_sys.handle_novice_pack_reward(WORLD_STATE, _rq)
                _out = []
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['changed']:
                    _out.append((18040, _res['sync_pb']))
                    _persist(pid)
                _out.append((18041, _res['rsp_pb']))
                return _out
            if mid == 18031:
                _res = shop_mail_sys.handle_mall_buy_diamond_goods(WORLD_STATE, pid, _rq, _spend_costs_from_state)
                _out = []
                _bc, _cids = _res['changed_spend'], set()
                _new_ses = []
                if _res['rewards']:
                    _b2, _c2 = _grant_rewards_to_state(pid, _res['rewards'])
                    _bc = _bc or _b2
                    _cids |= _c2
                    for _rr in _res['rewards']:
                        if int(_rr.get('itemtype') or 0) == 9 and int(_rr.get('itemid') or 0) > 0:
                            _ses = _ensure_soulessences(pid)
                            _ng = max([int(s.get('guid') or 0) for s in _ses] + [900000]) + 1
                            for _ in range(max(1, int(_rr.get('itemnum') or 1))):
                                _nse = {'guid': _ng, 'id': int(_rr['itemid']), 'lv': 1, 'exp': 0, 'rank': 1, 'lock': False, 'wear_hero': 0, 'advance': 1}
                                _ses.append(_nse)
                                _new_ses.append(_nse)
                                _ng += 1
                if _bc or _cids or _new_ses:
                    _emit_player_deltas(pid, _out, bag=_bc, basic=True, changed_currs=_cids, soulessences=(_new_ses or None))
                _out.extend(_res.get('cosmetic_pkts') or [])
                if _res['ok']:
                    _persist(pid)
                _out.append((18031, _res['rsp_pb']))
                print('[mall] 18031 购买商品 goods=%s ok=%s rwds=%d'
                      % (_rq.get('diamond_goods_id'), _res['ok'], len(_res['rewards'])), flush=True)
                return _out
            if mid == 18033:  # CSProtoPlayerMallBuyPayGoods（付费空晶买皮肤/装扮）
                _res = shop_mail_sys.handle_mall_buy_pay_goods(WORLD_STATE, pid, _rq, _spend_costs_from_state)
                _out = []
                _bc, _cids = _res['changed_spend'], set()
                if _res['rewards']:
                    _b2, _c2 = _grant_rewards_to_state(pid, _res['rewards'])
                    _bc = _bc or _b2
                    _cids |= _c2
                if _bc or _cids:
                    _emit_player_deltas(pid, _out, bag=_bc, basic=True, changed_currs=_cids | {901, 902, 1})
                # [R31] 装扮所有权同步包（11901/6549/9790/6592+10006/6102）必须在 18033 ACK 之前送达！
                _out.extend(_res.get('cosmetic_pkts') or [])
                if _res['ok']:
                    _persist(pid)
                _out.append((18033, _res['rsp_pb']))
                print('[mall] 18033 购买皮肤/装扮 goods=%s ok=%s rwds=%d cos=%s'
                      % (_rq.get('pay_goods_id'), _res['ok'], len(_res['rewards']),
                         [m for m, _ in (_res.get('cosmetic_pkts') or [])]), flush=True)
                return _out
            if mid in (18034, 18037):  # 本地模拟氪金：直购礼包 / 648 空晶 / 月卡 / 通行证
                _res = shop_mail_sys.handle_create_pay_order(WORLD_STATE, _rq, is_mall=(mid == 18034))
                _out = []
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=True, changed_currs=_cids | {1, 901, 902})
                _out.extend(_res['push_pkts'])
                _out.append((mid, b''))
                if _res['ok']:
                    _persist(pid)
                print('[pay] %d 模拟氪金完成 sdk=%d rwds=%d pkts=%s'
                      % (mid, _res['sdk_id'], len(_res['rewards']), [m for m, _ in _res['push_pkts']]), flush=True)
                return _out
            if mid == 18047:
                _res = shop_mail_sys.handle_mall_exchange_diamond(WORLD_STATE, pid, _rq, _spend_costs_from_state)
                _out = []
                if _res['ok']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=True, changed_currs=_cids | {1, 901, 902})
                    _persist(pid)
                _out.append((18047, _res['rsp_pb']))
                return _out
        except Exception as _emall:
            print('[mall] id=%d 失败 %s' % (mid, str(_emall)[:70]), flush=True)
            return [(mid, b'')]

    if mid in (5900, 5901, 5902, 5903, 5904, 5905, 5906, 5908) and _env_on('AZUR_MAIL_V2', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            if mid == 5900:
                return [(5900, shop_mail_sys.handle_mail_summary(WORLD_STATE))]
            if mid == 5901:
                return [(5901, shop_mail_sys.handle_mail_list(WORLD_STATE, _rq))]
            if mid == 5902:
                return [(5902, shop_mail_sys.handle_mail_sync(WORLD_STATE, _rq))]
            if mid == 5903:
                _pb, _ch, _dpb = shop_mail_sys.handle_mail_read(WORLD_STATE, _rq)
                _out = []
                if _dpb:
                    _out.append((5907, _dpb))
                if _ch:
                    _persist(pid)
                _out.append((5903, _pb))
                return _out
            if mid == 5904:
                _pb, _ch, _dpb = shop_mail_sys.handle_mail_favorite(WORLD_STATE, _rq)
                _out = []
                if _dpb:
                    _out.append((5907, _dpb))
                if _ch:
                    _persist(pid)
                _out.append((5904, _pb))
                return _out
            if mid == 5906:
                _res = shop_mail_sys.handle_mail_claim(WORLD_STATE, _rq)
                _out = []
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res.get('delta_pb'):
                    _out.append((5907, _res['delta_pb']))
                if _res['changed']:
                    _persist(pid)
                _out.append((5906, _res['rsp_pb']))
                print('[mail] 5906 领取邮件附件 rewards=%d delta=%s'
                      % (len(_res['rewards']), bool(_res.get('delta_pb'))), flush=True)
                return _out
            if mid == 5908:
                _res = shop_mail_sys.handle_mail_claim_all(WORLD_STATE, _rq)
                _out = []
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res.get('delta_pb'):
                    _out.append((5907, _res['delta_pb']))
                if _res['changed']:
                    _persist(pid)
                _out.append((5908, _res['pb_5908']))
                _out.append((5909, _res['pb_5909']))
                print('[mail] 5908 一键领取邮件 rewards=%d delta=%s'
                      % (len(_res['rewards']), bool(_res.get('delta_pb'))), flush=True)
                return _out
            if mid == 5905:
                _res = shop_mail_sys.handle_mail_delete(WORLD_STATE, _rq)
                _out = []
                if _res.get('delta_pb'):
                    _out.append((5907, _res['delta_pb']))
                if _res['changed']:
                    _persist(pid)
                _out.append((5905, _res['rsp_pb']))
                return _out
        except Exception as _emv2:
            print('[mail] id=%d 失败 %s' % (mid, str(_emv2)[:70]), flush=True)
            return [(mid, b'')]

    # ===== [R28/R29/R31] 日常/周常活跃度、通行证、成就、星之旅录与 F2 活动中心 =====
    if mid in (6600, 6702, 18001, 18002, 18003, 18004, 18010, 18011, 9902, 9905,
               9869, 11881, 11882, 11883, 11884, 10401, 10403, 10405, 10428, 10430, 10431, 10432, 10771) and _env_on('AZUR_ACTIVITIES', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _out = []
            if mid == 10401:  # CSProtoActivityGet（活动列表拉取，补齐 5200 + 10400 + 10772 + 10401 confs）
                _gp = gacha_sys.common_time_conf_payload() if _env_on('AZUR_GACHA', '1') else None
                _res = activity_sys.handle_activity_get(WORLD_STATE, gacha_payload=_gp)
                _out.extend(_res['push_pkts'])
                _out.append((10401, _res['rsp_pb']))
                return _out
            if mid in (6600, 6702):
                _res = (activity_sys.handle_get_active_reward(WORLD_STATE, _rq)
                        if mid == 6600 else activity_sys.handle_get_active_value_reward(WORLD_STATE, _rq))
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['changed']:
                    _out.append((6601, _res['sync_pb']))
                    if _res.get('bp_pb'):
                        _out.append((18000, _res['bp_pb']))
                    _persist(pid)
                _out.append((mid, _res['rsp_pb']))
                return _out
            if mid in (10403, 10428):  # 七日签到 / 版本签到
                _res = activity_sys.handle_activity_daily_sign(WORLD_STATE, _rq, is_version=(mid == 10428))
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                # [R31] 载具/装扮同步（如 2001 第 2 天载具 500930 -> 6592 + 10006）必须在 10403 ACK 之前！
                _out.extend(_res.get('cosmetic_pkts') or [])
                if _res['changed']:
                    _out.append((10400, _res['sync_pb']))
                    _persist(pid)
                _out.append((mid, _res['rsp_pb']))
                return _out
            if mid == 10405:  # 活动条目领奖
                _res = activity_sys.handle_activity_reward(WORLD_STATE, _rq)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                _out.extend(_res.get('cosmetic_pkts') or [])
                if _res['changed']:
                    _out.append((10400, _res['sync_pb']))
                    _persist(pid)
                _out.append((10405, _res['rsp_pb']))
                return _out
            if mid == 10430:  # 关注社媒活动领奖
                _res = activity_sys.handle_activity_follow_reward(WORLD_STATE, _rq)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                _out.extend(_res.get('cosmetic_pkts') or [])
                if _res['changed']:
                    _out.append((10400, _res['sync_pb']))
                    _persist(pid)
                _out.append((10430, _res['rsp_pb']))
                return _out
            if mid == 10431:  # 活动快速解锁
                _aid = int(_rq.get('u32') or 0)
                if _aid:
                    activity_sys._ensure_f2_entry(WORLD_STATE, _aid)['quick_unlock_status'] = 1
                    _persist(pid)
                return [(10400, pbcodec.encode('protocal.cs.ActivitySync', activity_sys.activity_sync_payload(WORLD_STATE))),
                        (10431, b'')]
            if mid == 10432:  # 分享有礼
                _aid = int(_rq.get('u32') or 0)
                if _aid:
                    activity_sys._ensure_f2_entry(WORLD_STATE, _aid)['app_share_fetched'] = 1
                    _persist(pid)
                return [(10400, pbcodec.encode('protocal.cs.ActivitySync', activity_sys.activity_sync_payload(WORLD_STATE))),
                        (10432, pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0}))]
            if mid == 10771:  # 七日目标领奖
                _res = activity_sys.handle_nday_reward(WORLD_STATE, _rq)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['changed']:
                    if _res.get('sync_pb'):
                        _out.append((10400, _res['sync_pb']))
                    if _res.get('nday_pb'):
                        _out.append((10772, _res['nday_pb']))
                    _persist(pid)
                _out.append((10771, _res['rsp_pb']))
                return _out
            if mid in (18001, 18004):
                _res = activity_sys.handle_bp_get_level_reward(WORLD_STATE, _rq, all_levels=(mid == 18004))
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['changed']:
                    _out.extend(_res['sync_pkts'])
                    _persist(pid)
                _out.append((mid, _res['rsp_pb']))
                return _out
            if mid in (18002, 18003):
                _res = activity_sys.handle_bp_get_task_reward(WORLD_STATE, _rq, all_tasks=(mid == 18003))
                if _res['changed']:
                    _out.extend(_res['sync_pkts'])
                    _persist(pid)
                _out.append((mid, _res['rsp_pb']))
                return _out
            if mid == 18010:
                _res = activity_sys.handle_bp_buy_level(WORLD_STATE, pid, _rq, _spend_costs_from_state)
                if _res['changed']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True, changed_currs={1})
                    _out.append((18005, _res['rsp_pb']))
                    _persist(pid)
                _out.append((18010, _res['rsp_pb']))
                return _out
            if mid == 18011:
                return [(18011, pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0}))]
            if mid in (9902, 9905):
                _res = activity_sys.handle_achievement_reward(WORLD_STATE, _rq, is_point=(mid == 9905))
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                if _res['changed']:
                    _out.append((9900, _res['sync_pb']))
                    _persist(pid)
                _out.append((mid, _res['rsp_pb']))
                return _out
            if mid == 9869:
                _res = activity_sys.handle_journey_finish(WORLD_STATE, _rq)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                # [R30-e] 无论是否真的领到，都回推一次 11880：客户端靠它刷新"可领取/已完成"状态，
                #   否则点了没反应（实测：星之旅录奖励点了不动、完成项重复显示）。
                _out.append((11880, _res['sync_pb']))
                if _res['changed']:
                    _persist(pid)
                _out.append((9869, _res['rsp_pb']))
                return _out
            if mid == 11881:
                _j = activity_sys._ensure_journey(WORLD_STATE)
                _j['trace_id'] = int(_rq.get('journey_id') or _j.get('trace_id') or 20000)
                _persist(pid)
                return [(11880, pbcodec.encode('protocal.cs.SCJourneySync', activity_sys.journey_sync_payload(WORLD_STATE))),
                        (11881, b'')]
            if mid == 11882:
                _res = activity_sys.handle_journey_point_reward(WORLD_STATE)
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids)
                _out.append((11880, _res['sync_pb']))
                if _res['changed']:
                    _persist(pid)
                _out.append((11882, _res['rsp_pb']))
                return _out
            if mid == 11883:
                _res = activity_sys.handle_journey_special_reward(WORLD_STATE, _rq)
                _new_ses = []
                if _res['rewards']:
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    for _rr in _res['rewards']:
                        if int(_rr.get('itemtype') or 0) == 9 and int(_rr.get('itemid') or 0) > 0:
                            _ses = _ensure_soulessences(pid)
                            _ng = max([int(s.get('guid') or 0) for s in _ses] + [900000]) + 1
                            _nse = {'guid': _ng, 'id': int(_rr['itemid']), 'lv': 1, 'exp': 0, 'rank': 1, 'lock': False, 'wear_hero': 0, 'advance': 1}
                            _ses.append(_nse)
                            _new_ses.append(_nse)
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids), changed_currs=_cids, soulessences=(_new_ses or None))
                _out.append((11880, _res['sync_pb']))
                if _res['changed']:
                    _persist(pid)
                _out.append((11883, _res['rsp_pb']))
                return _out
            if mid == 11884:
                _j = activity_sys._ensure_journey(WORLD_STATE)
                _j['window_show'] = 1
                _persist(pid)
                return [(11884, b'')]
        except Exception as _eact:
            print('[activity] id=%d 失败 %s' % (mid, str(_eact)[:70]), flush=True)
            return [(mid, b'')]

    # ===== [R32] 玩家个人资料、自定义立牌、自定义主角（捏脸/换装/预设）、拍照模板与场景展示、称号、聊天装扮 =====
    if mid in (5021, 5023, 5100, 6135, 6136, 6137, 6138, 6139, 6140, 6141, 6142, 6143, 6144, 6145, 6146, 6158,
               9805, 9807, 9808, 9809, 9814, 9816, 9941, 9950, 9952, 10300, 10301, 11212, 11214) and _env_on('AZUR_PROFILE', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _out = []
            if mid == 6135:  # 改名
                if profile_social_sys.handle_change_name(WORLD_STATE, _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((6135, b''))
                return _out
            if mid == 6136:  # 改签名
                if profile_social_sys.handle_change_sign(WORLD_STATE, _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((6136, b''))
                return _out
            if mid == 6140:  # 设置生日
                if profile_social_sys.handle_change_birthday(WORLD_STATE, _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((6140, b''))
                return _out
            if mid == 6158:  # 改家园名
                if profile_social_sys.handle_set_home_name(WORLD_STATE, _rq)['ok']:
                    _out.append((6102, pbcodec.encode('protocal.cs.SCHomeSync', content.home_sync_rich(WORLD_STATE))))
                    _persist(pid)
                _out.append((6158, b''))
                return _out
            if mid == 5100:  # 查询玩家基础资料
                _, _currs = _ensure_bag_and_currencies(pid)
                _bi = _current_basic_info(pid, _currs)
                return [(5100, profile_social_sys.handle_player_info_query(pid, _bi, _rq))]
            if mid == 6139:  # 查询展示奇波详情
                return [(6139, profile_social_sys.handle_get_complex_info(WORLD_STATE, _ensure_pets(pid), _rq))]
            if mid == 6141:  # 修改自定义立牌 / 头像 / 头像框
                if profile_social_sys.handle_change_stand_plates(WORLD_STATE, _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((6141, b''))
                return _out
            if mid == 6142:  # 保存自定义角色立牌截图
                _res = profile_social_sys.handle_set_stand_plates_role(WORLD_STATE, _rq)
                if _res['ok']:
                    if _res.get('push_5104'):
                        _out.append((5104, _res['push_5104']))
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((6142, b''))
                return _out
            if mid == 6137:  # 修改名片展示角色
                if profile_social_sys.handle_change_show_hero(WORLD_STATE, _ensure_heroes(pid), _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((6137, b''))
                return _out
            if mid == 6138:  # 修改名片展示奇波
                if profile_social_sys.handle_change_show_pet(WORLD_STATE, _ensure_pets(pid), _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((6138, b''))
                return _out
            if mid == 10300:  # 获取称号列表
                return [(10300, pbcodec.encode('protocal.cs.TitleList', profile_social_sys.title_list_payload(WORLD_STATE)))]
            if mid == 10301:  # 切换前缀/后缀称号
                if profile_social_sys.handle_title_change(WORLD_STATE, _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((10301, b''))
                return _out
            if mid == 9805:  # 主角捏脸/性别/体型/肤色
                _, _currs = _ensure_bag_and_currencies(pid)
                _base_w = _current_basic_info(pid, _currs).get('wardrobe')
                if profile_social_sys.handle_pinch_face(WORLD_STATE, _base_w, _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((9805, b''))
                return _out
            if mid == 5023:  # 主角换装/染色
                if profile_social_sys.handle_clothes_change(WORLD_STATE, _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((5023, b''))
                return _out
            if mid == 5021:  # 主角挂饰/配饰
                if profile_social_sys.handle_apparel_change(WORLD_STATE, _rq)['ok']:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((5021, b''))
                return _out
            if mid == 9814:  # 保存捏脸预设
                _res = profile_social_sys.handle_preset_wardrobe(WORLD_STATE, _rq)
                _out.append((9813, _res['sync_pb']))
                if _res['ok']:
                    _persist(pid)
                _out.append((9814, b''))
                return _out
            if mid == 9816:  # 保存时装染色预设
                _res = profile_social_sys.handle_preset_clothes(WORLD_STATE, _rq)
                _out.append((9815, _res['sync_pb']))
                if _res['ok']:
                    _persist(pid)
                _out.append((9816, b''))
                return _out
            if mid in (9808, 9809, 9807):  # 拍照滤镜模板保存 / 重命名 / 删除
                if mid == 9808:
                    _res = profile_social_sys.handle_save_photo_template(WORLD_STATE, _rq)
                elif mid == 9809:
                    _res = profile_social_sys.handle_rename_photo_template(WORLD_STATE, _rq)
                else:
                    _res = profile_social_sys.handle_delete_photo_template(WORLD_STATE, _rq)
                _out.append((9810, _res['sync_pb']))
                if _res['ok']:
                    _persist(pid)
                _out.append((mid, b''))
                return _out
            if mid in (6143, 6144, 6145):  # 3D 拍照场景展示保存 / 模式切换 / 槽位切换
                if mid == 6143:
                    _ok = profile_social_sys.handle_change_scene_showcase(WORLD_STATE, _rq)['ok']
                elif mid == 6144:
                    _ok = profile_social_sys.handle_change_showcase_type(WORLD_STATE, _rq)['ok']
                else:
                    _ok = profile_social_sys.handle_change_showcase_id(WORLD_STATE, _rq)['ok']
                if _ok:
                    _emit_player_deltas(pid, _out, bag=False, basic=True)
                    _persist(pid)
                _out.append((mid, b''))
                return _out
            if mid == 6146:  # 新手标记
                return [(6146, b'')]
            if mid == 9941:  # 聊天表情收藏
                _res = profile_social_sys.handle_collect_chat_emoji(WORLD_STATE, _rq)
                _out.append((9942, _res['sync_pb']))
                _persist(pid)
                _out.append((9941, b''))
                return _out
            if mid == 9950:  # 切换聊天气泡
                _res = profile_social_sys.handle_change_chat_bubble(WORLD_STATE, _rq)
                _out.append((9949, _res['sync_pb']))
                if _res['ok']:
                    _persist(pid)
                _out.append((9950, b''))
                return _out
            if mid == 9952:  # 切换聊天背景
                _res = profile_social_sys.handle_change_chat_bg(WORLD_STATE, _rq)
                _out.append((9951, _res['sync_pb']))
                if _res['ok']:
                    _persist(pid)
                _out.append((9952, b''))
                return _out
            if mid == 11212:  # 大世界/拍照表演动作
                _pb13 = pbcodec.encode('protocal.cs.SetPerformActionMsg', _rq)
                return [(11213, _pb13), (11212, b'')]
            if mid == 11214:  # 停止表演动作
                _pb15 = pbcodec.encode('protocal.cs.StopPerformActionMsg', _rq)
                return [(11215, _pb15), (11214, b'')]
        except Exception as _eprof:
            print('[profile] id=%d 失败 %s' % (mid, str(_eprof)[:70]), flush=True)
            return [(mid, b'')]

    # ===== [R33/R33b] F3 委托第一批：主线委托/日常材料本/往厄残影周本/入门训练 + 试用编队(5987) + 教学斩杀(10799) =====
    if mid in (5987, 5989, 9500, 9501, 9503, 9506, 9507, 9508, 9509, 9510, 9511, 9514, 9515,
               9569, 9596, 9602, 9604, 9974, 9979, 10799, 11002, 11850) and _env_on('AZUR_ENTRUST', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _heroes = _ensure_heroes(pid)
            _, _currs = _ensure_bag_and_currencies(pid)
            _bi = _current_basic_info(pid, _currs)
            _tgrp = _active_world_group_payload(pid)

            def _restore_team_hp_packets(extra_heroes=None):
                _souls_e = _ensure_soulessences(pid)
                _orns_e = _ensure_ornaments(pid)
                _hmap = WORLD_STATE.setdefault('hero_hp', {})
                _infs = []
                for _h in list(_heroes) + list(extra_heroes or []):
                    _mhp, _msp = content.hero_battle_limits(
                        _h['conf_id'], _h.get('hero_lv', 1), hero=_h,
                        soulessences=_souls_e, ornaments=_orns_e)
                    _hmap[int(_h['guid'])] = _mhp
                    _infs.append({'uuid': int(_h['guid']), 'hp': _mhp, 'sp': _msp, 'reason': 1, 'alive_state': 0})
                return [(10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {'infos': _infs}))] if _infs else []

            if mid == 5987:  # [R33b] CSProtoTrialGroupChange（教学/剧情试用编队切换）
                _gmgrs_t = _ensure_group_mgrs(pid)
                _pets_t = _ensure_pets(pid)
                _res = entrust_sys.handle_trial_group_change(WORLD_STATE, pid, _rq, _heroes, _pets_t, _gmgrs_t, _bi)
                _out = []
                if _res.get('changed'):
                    _th = _res.get('trial_heroes') or []
                    _souls_t = _ensure_soulessences(pid)
                    _orns_t = _ensure_ornaments(pid)
                    for _h in _th:
                        _out.append((10006, pbcodec.encode(
                            'protocal.cs.SCHeroAttrInfoSync',
                            content.hero_attr_sync_one(_h['guid'], _h['conf_id'], hero=_h,
                                                       soulessences=_souls_t, ornaments=_orns_t))))
                    _out.extend(_restore_team_hp_packets(extra_heroes=_th))
                    _out.append((5988, pbcodec.encode('protocal.cs.CSTrialDatas',
                                                      entrust_sys.trial_datas_payload(WORLD_STATE))))
                    _out.append((5008, pbcodec.encode('protocal.cs.PlayerData', {'group_mgrs': _gmgrs_t})))
                    _new_grp = _res.get('trial_group_payload') or _active_world_group_payload(pid)
                    _cur_map_t = int(WORLD_STATE.get('map_id') or 100)
                    _run_t = WORLD_STATE.get('entrust_run')
                    if isinstance(_run_t, dict):
                        _rt_t = entrust_sys.resolve_teaching_route(_run_t['entrust_id']) if _run_t['kind'] == 'teaching' else entrust_sys.resolve_route(_run_t['kind'], _run_t['entrust_id'])
                        _pt_t = entrust_sys._current_route_point(_rt_t, _run_t) if _rt_t else {'pos': {'x': 0, 'y': 0, 'z': 0}, 'angle': 0, 'area_id': 0}
                        _pos_w = entrust_sys._wpos(_pt_t['pos'])
                        _ang_t = _pt_t.get('angle') or 0
                        _ar_t = _pt_t.get('area_id') or 0
                    else:
                        _pos_w = dict(WORLD_STATE.get('live_pos') or {'x': 0, 'y': 0, 'z': 0})
                        _ang_t = int(WORLD_STATE.get('live_angle') or 0)
                        _ar_t = int(WORLD_STATE.get('live_area_id') or 100004)
                    _ply_t = entrust_sys._make_player_entry(pid, _heroes, _pos_w, _ang_t, _ar_t,
                                                            int(time.time()), basic_info=_bi, team_group=_new_grp)
                    _out.append((9103, entrust_sys._world_map_notify_pb(
                        pid, _cur_map_t, 19, [], player_entry=_ply_t, area_id=_ar_t)))
                _out.append((5987, b''))
                print('[entrust] 5987 试用编队 open=%s trial_id=%s changed=%s heroes=%d'
                      % (_rq.get('open'), _rq.get('trial_id'), _res.get('changed'), len(_res.get('trial_heroes') or [])), flush=True)
                return _out

            if mid == 5989:  # CSProtoGetTrialGroup
                return [(5988, pbcodec.encode('protocal.cs.CSTrialDatas',
                                              entrust_sys.trial_datas_payload(WORLD_STATE))), (5989, b'')]

            if mid == 10799:  # [R33b] CSProtoStoryKill（教学关脚本斩杀敌方实体）
                _pkts_sk, _rwds_sk = entrust_sys.handle_story_kill(WORLD_STATE, pid, _rq, _heroes, _bi)
                _out = []
                if _rwds_sk:
                    _bc_sk, _cids_sk = _grant_rewards_to_state(pid, _rwds_sk)
                    _biids_sk = {int(r['itemid']) for r in _rwds_sk if int(r.get('itemtype') or 3) == 3}
                    _emit_player_deltas(pid, _out, bag=_bc_sk, basic=bool(_cids_sk),
                                        changed_currs=_cids_sk, changed_bag_ids=_biids_sk)
                _out.extend(_pkts_sk)
                _out.append((10799, b''))
                if _pkts_sk or _rwds_sk:
                    _persist(pid)
                print('[entrust] 10799 StoryKill guids=%s -> 推%d帧' % (_rq.get('guid'), len(_pkts_sk)), flush=True)
                return _out

            if mid in (9514, 9508):  # EnterEntrust / ReEnterEntrust（主线委托）
                _eid = int(_rq.get('entrust_id') or _rq.get('id') or 0)
                if _eid <= 0 and isinstance(WORLD_STATE.get('entrust_run'), dict):
                    _eid = int(WORLD_STATE['entrust_run'].get('entrust_id') or 0)
                _res = entrust_sys.start_dungeon(WORLD_STATE, pid, 'entrust', _eid, _heroes, _bi,
                                                 restart=(mid == 9508), team_group=_tgrp)
                _out = list(_res.get('packets') or [])
                if _res.get('ok'):
                    _out.extend(_restore_team_hp_packets())
                _out.append((mid, b''))
                print('[entrust] %d 主线委托 eid=%d ok=%s map=%s 推%d帧'
                      % (mid, _eid, _res.get('ok'), (_res.get('run') or {}).get('map_id'), len(_out)), flush=True)
                return _out

            if mid == 9510:  # MultiCampaignCreate（日常材料本 / 周本）
                _res = entrust_sys.start_multi_campaign(WORLD_STATE, pid, _rq, _heroes, _bi, team_group=_tgrp)
                _out = list(_res.get('packets') or [])
                if _res.get('ok'):
                    _out.extend(_restore_team_hp_packets())
                _out.append((9510, b''))
                print('[entrust] 9510 多人/材料/周本 dungeon=%s ok=%s kind=%s map=%s 推%d帧'
                      % (_rq.get('dungeon_id'), _res.get('ok'), (_res.get('run') or {}).get('kind'),
                         (_res.get('run') or {}).get('map_id'), len(_out)), flush=True)
                return _out

            if mid == 11002:  # TeachStart（入门训练）
                _tid = int(_rq.get('id') or _rq.get('taskid') or _rq.get('task_id') or 0)
                _res = entrust_sys.start_dungeon(WORLD_STATE, pid, 'teaching', _tid, _heroes, _bi, team_group=_tgrp)
                _out = list(_res.get('packets') or [])
                if _res.get('ok'):
                    _out.extend(_restore_team_hp_packets())
                _out.append((11002, b''))
                print('[entrust] 11002 入门训练 task=%d ok=%s map=%s 推%d帧'
                      % (_tid, _res.get('ok'), (_res.get('run') or {}).get('map_id'), len(_out)), flush=True)
                return _out

            if mid == 9500:  # CampaignCreate（兜底按 dungeon_id 匹配主线委托/材料/周本）
                _did = int(_rq.get('dungeon_id') or 0)
                _res = entrust_sys.start_multi_campaign(WORLD_STATE, pid, {'dungeon_id': _did}, _heroes, _bi, team_group=_tgrp)
                if not _res.get('ok') and _did > 0:
                    entrust_sys._ensure_tables()
                    _erow = next((r for r in entrust_sys._ENTRUSTS.values()
                                  if int(r.get('dungeonId') or 0) == _did), None)
                    if _erow:
                        _res = entrust_sys.start_dungeon(WORLD_STATE, pid, 'entrust', int(_erow['id']),
                                                         _heroes, _bi, team_group=_tgrp)
                _out = list(_res.get('packets') or [])
                if _res.get('ok'):
                    _out.extend(_restore_team_hp_packets())
                _out.append((9500, b''))
                print('[entrust] 9500 CampaignCreate did=%d ok=%s 推%d帧'
                      % (_did, _res.get('ok'), len(_out)), flush=True)
                return _out

            if mid == 9506:  # [R33b] EnterDungeonScene（支持多场景教学传送阵切幕 + 加载就绪）
                _pkts = entrust_sys.handle_enter_dungeon_scene(
                    WORLD_STATE, pid, _rq, _heroes, _bi, team_group=_tgrp)
                _out = list(_pkts) + [(9506, b'')]
                print('[entrust] 9506 副本切幕/加载 scene_id=%s -> 推%d帧' % (_rq.get('scene_id'), len(_out)), flush=True)
                return _out

            if mid in (9509, 9596, 9602, 9604):  # 副本场景加载完成握手
                _pkts = entrust_sys.handle_scene_load_ready(
                    WORLD_STATE, pid, _heroes, _bi, is_multi_finish=(mid == 9602))
                _out = list(_pkts)
                if mid == 9509:
                    _out.append((mid, b''))
                print('[entrust] %d 副本加载就绪 -> 推%d帧' % (mid, len(_out)), flush=True)
                return _out

            if mid == 9507:  # EndDungeonScene（单人/教学上报结算）
                _res = entrust_sys.handle_end_dungeon_scene(WORLD_STATE, pid, _rq, _heroes, _bi)
                _out = []
                if _res.get('rewards'):
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _biids = {int(r['itemid']) for r in _res['rewards'] if int(r.get('itemtype') or 3) == 3}
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids),
                                        changed_currs=_cids, changed_bag_ids=_biids)
                _out.extend(_res.get('packets') or [])
                _out.append((9507, b''))
                if _res.get('changed'):
                    _persist(pid)
                print('[entrust] 9507 结算副本 result=%s 奖励=%d' % (_rq.get('result'), len(_res.get('rewards') or [])), flush=True)
                return _out

            if mid == 9974:  # StaminaBoxGet（领取副本宝箱）
                _res = entrust_sys.handle_stamina_box_get(
                    WORLD_STATE, pid, _rq, _heroes, _bi, spend_fn=_spend_costs_from_state)
                _out = []
                _cids_all = set(_res.get('spent_currs') or [])
                _bc_all = False
                _biids_all = set()
                if _res.get('rewards'):
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _bc_all = _bc
                    _cids_all |= set(_cids or [])
                    _biids_all = {int(r['itemid']) for r in _res['rewards'] if int(r.get('itemtype') or 3) == 3}
                if _bc_all or _cids_all:
                    _emit_player_deltas(pid, _out, bag=_bc_all, basic=bool(_cids_all),
                                        changed_currs=_cids_all, changed_bag_ids=_biids_all)
                _out.extend(_res.get('packets') or [])
                _out.append((9974, _res['rsp_pb']))
                if _res.get('ok'):
                    _persist(pid)
                print('[entrust] 9974 领体力宝箱 ok=%s times=%s 掉落=%d'
                      % (_res.get('ok'), _rq.get('times'), len(_res.get('rewards') or [])), flush=True)
                return _out

            if mid == 9979:  # StaminaBoxGiveUp
                _pkts = entrust_sys.handle_stamina_box_give_up(WORLD_STATE, pid, _heroes, _bi)
                _out = list(_pkts) + [(9979, b'')]
                print('[entrust] 9979 放弃体力宝箱', flush=True)
                return _out

            if mid == 9515:  # EntrustStarReward（主线委托分组星级奖励）
                _res = entrust_sys.handle_entrust_star_reward(WORLD_STATE, _rq)
                _out = []
                if _res.get('rewards'):
                    _bc, _cids = _grant_rewards_to_state(pid, _res['rewards'])
                    _biids = {int(r['itemid']) for r in _res['rewards'] if int(r.get('itemtype') or 3) == 3}
                    _emit_player_deltas(pid, _out, bag=_bc, basic=bool(_cids),
                                        changed_currs=_cids, changed_bag_ids=_biids)
                _out.append((9517, _res['sync_pb']))
                _out.append((9515, _res['rsp_pb']))
                if _res.get('changed'):
                    _persist(pid)
                print('[entrust] 9515 领委托星级奖励 changed=%s 奖励=%d'
                      % (_res.get('changed'), len(_res.get('rewards') or [])), flush=True)
                return _out

            if mid == 9569:  # MultiCampaignSetTeamOptionReq
                _stay = bool(_rq.get('stay', True))
                _pb76 = pbcodec.encode('protocal.cs.MultiCampaignPlayerTeamOption',
                                       {'player_id': int(pid), 'stay': _stay})
                return [(9576, _pb76)]

            if mid in (9501, 11850):  # CampaignRestart / MultiCampaignRestart
                _res = entrust_sys.handle_restart_dungeon(WORLD_STATE, pid, _heroes, _bi, team_group=_tgrp)
                _out = list(_res.get('packets') or [])
                if _res.get('ok'):
                    _out.extend(_restore_team_hp_packets())
                _out.append((mid, b''))
                print('[entrust] %d 重新挑战副本 ok=%s 推%d帧' % (mid, _res.get('ok'), len(_out)), flush=True)
                return _out

            if mid in (9503, 9511):  # [R33b] CampaignQuit / MultiCampaignQuit（清试用编队 + 带大世界物体单次切回原坐标）
                _gmgrs_q = _ensure_group_mgrs(pid)
                _pre_clear = entrust_sys.clear_trial_group(WORLD_STATE, _gmgrs_q)
                _tgrp_q = _active_world_group_payload(pid)
                _ret_map = int(((WORLD_STATE.get('entrust_run') or {}).get('return_world') or {}).get('map_id') or 100)
                _zz_q = (os.environ.get('AZUR_ZZ_POS', '0') != '1')
                _wobjs_q = content.saved_world_objs_for_map(WORLD_STATE, map_id=_ret_map, zigzag_pos=_zz_q)
                _unlocked_q = _ensure_unlocked_points() if _env_on('AZUR_WORLD_POINTS', '1') else set()
                if _unlocked_q:
                    _seen_q = {int(o.get('obj_id') or 0) for o in _wobjs_q}
                    for _tpo in content.teleporter_world_objs(_unlocked_q, map_id=_ret_map, zigzag_pos=_zz_q):
                        if int(_tpo['obj_id']) not in _seen_q:
                            _wobjs_q.append(_tpo)
                _res = entrust_sys.handle_quit_dungeon(
                    WORLD_STATE, pid, _heroes, _bi, team_group=_tgrp_q,
                    world_objs=_wobjs_q, unlocked_points=_unlocked_q, gmgrs=_gmgrs_q)
                _out = []
                if _pre_clear:
                    _out.append((5988, pbcodec.encode('protocal.cs.CSTrialDatas', {'trial_heros': [], 'trial_pets': []})))
                    _out.append((5008, pbcodec.encode('protocal.cs.PlayerData', {'group_mgrs': _gmgrs_q})))
                _out.extend(_res.get('packets') or [])
                _out.extend(_restore_team_hp_packets())
                _out.append((mid, b''))
                WORLD_STATE['_just_quit_dungeon'] = True
                _persist(pid)
                print('[entrust] %d 退出副本返回大世界 map=%s objs=%d 推%d帧'
                      % (mid, _res.get('return_map'), len(_wobjs_q), len(_out)), flush=True)
                return _out
        except Exception as _eent:
            print('[entrust] id=%d 失败 %s' % (mid, str(_eent)[:80]), flush=True)
            return [(mid, b'')]

    # ===== [R21] 大世界捉宠（星结卡捕获：11030/11031/11914/11223/10714/11224/6576）=====
    if mid in (11030, 11914, 11223, 10714, 11224, 6576) and _env_on('AZUR_PET_CATCH', '1'):
        try:
            _rq = decode_req(mid, raw) or {}
            _map_id = int(WORLD_STATE.get('map_id') or 100)

            if mid == 11030:  # CSProtoGetCatchPetInfo -> 推 11031 SCGetCatchPetInfo + 回 11030
                _pkts = pet_catch.handle_get_catch_pet_info(WORLD_STATE, _map_id, _rq)
                print('[catch] 11030 预览野生奇波 tar=%s -> 11031(%dB)'
                      % (_rq.get('tar_id'), len(_pkts[0][1]) if _pkts else 0), flush=True)
                return _pkts

            if mid == 11914:  # CSProtoKiboCatchProbability
                _pb = pet_catch.handle_catch_probability(WORLD_STATE, _map_id, _rq)
                print('[catch] 11914 捕获概率 card=%s obj=%s len=%d'
                      % (_rq.get('cardId'), _rq.get('objId'), len(_pb)), flush=True)
                return [(11914, _pb)]

            if mid == 11223:  # CSProtoCatchPetCard（扣/退星结卡并分配 catch_key）
                _pb, _ciid = pet_catch.handle_catch_pet_card(
                    WORLD_STATE, pid, _rq, _spend_costs_from_state, _grant_rewards_to_state)
                _out = []
                if _ciid:
                    _emit_player_deltas(pid, _out, bag=True, changed_bag_ids={_ciid})
                    _persist(pid)
                _out.append((11223, _pb))
                print('[catch] 11223 星结卡 create=%s item=%s key=%s changed=%d'
                      % (_rq.get('is_create'), _rq.get('item_id'), _rq.get('catch_key'), _ciid), flush=True)
                return _out

            if mid == 10714:  # CSProtoCatchPet（真实捕获入箱）
                _pets = _ensure_pets(pid)
                _pboxes = _ensure_pet_boxes(pid)
                _old_box_n = len(_pboxes)
                _res = pet_catch.handle_catch_pet(
                    WORLD_STATE, pid, _map_id, _rq, _pets, _pboxes,
                    spend_fn=_spend_costs_from_state)
                _out = list(_res['retire_packets'])
                if _res['changed_card_id']:
                    _emit_player_deltas(pid, _out, bag=True, changed_bag_ids={_res['changed_card_id']})
                _np = _res['new_pet']
                if _np is not None:
                    if len(_pboxes) != _old_box_n:
                        _out.append((6547, pbcodec.encode('protocal.cs.CSPetBoxInfoSync',
                                                          content.pet_box_sync(_pboxes))))
                    _out.append((6517, pbcodec.encode('protocal.cs.SCPetInfoSync',
                                                      content.pet_sync_payload(_pets))))
                    _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
                    if _k6:
                        _out.append((10006, pbcodec.encode(_k6, content.pet_attr_sync_one(_np))))
                    if pet_catch.is_mountable_pet(_np.get('config_id')) and _env_on('AZUR_MOUNTS', '1'):
                        _ms = _ensure_mount_state(pid)
                        _out.append((6565, pbcodec.encode('protocal.cs.PlayerMountInfo',
                                                          content.mount_info_payload(_pets, _ms))))
                    _emit_activity_progress(_out, 13109, 1)
                    _persist(pid)
                    print('[catch] 10714 捕获成功 pet=%d guid=%d lv=%d box=%d total_pets=%d'
                          % (_np['config_id'], _np['guid'], _np['lv'], _np['box_id'], len(_pets)), flush=True)
                _out.append((10714, _res['rsp_pb']))
                return _out

            if mid == 11224:  # CSProtoCatchPetPlayOver
                _pb = pet_catch.handle_catch_play_over(_rq)
                print('[catch] 11224 捉宠结算动画结束 tar=%s' % _rq.get('tar_id'), flush=True)
                return [(11224, _pb)]

            if mid == 6576:  # CSProtoSetDefaultCatchCard
                _cid = int(_rq.get('catch_card_id') or 0)
                if _cid > 0:
                    WORLD_STATE['default_catch_card'] = _cid
                    _persist(pid)
                print('[catch] 6576 默认星结卡 -> %d' % _cid, flush=True)
                return [(6576, b'')]
        except Exception as _epc:
            print('[catch] id=%d 处理失败 %s' % (mid, str(_epc)[:70]), flush=True)
            return [(mid, b'')]

    if mid == 11234 and _env_on('AZUR_TRYCREATE', '1'):
        # 兜底（AZUR_WORLD_COMBAT=0 时保持旧 11234 仅回 ACK）
        try:
            _rq = decode_req(11234, raw) or {}
            _ids = _rq.get('objs') or _rq.get(1) or req.get(1) or []
            if isinstance(_ids, int):
                _ids = [_ids]
            _k = (schema.DISPATCH.get(11234) or {}).get('rsp_key')
            if _k and _ids:
                _o = {'objs': [{'guid': int(u), 'agent_uid': int(u), 'is_new': True} for u in _ids]}
                _pb = pbcodec.encode(_k, _o)
                print('[world] 11234 TryCreateWorldObj %d 个 → 回 %dB' % (len(_ids), len(_pb)), flush=True)
                return [(11234, _pb)]
        except Exception as _e12:
            print('[world] 11234 构造失败 %s' % str(_e12)[:60], flush=True)
        return None
    # ===== 通用应答兜底（[R12] 下移至所有显式 handler 之后，避免 _B1_IDS 截胡 11234/10784/5900/5901）=====
    _GENERIC_ACK = {
        6110, 6111, 6105, 6113, 6115, 6116, 6540, 6552, 6071,
        9701, 9705, 10771, 9852, 9869, 9857, 6060, 9861, 9862, 9863,
        18002, 18004, 10428,
    }
    if mid in _B2_IDS:
        return None
    if mid in _B1_IDS:
        _GENERIC_ACK = set(_GENERIC_ACK) | _B1_IDS
    if mid in _GENERIC_ACK and os.environ.get('AZUR_GENERIC_ACK', '1') == '1':
        _k = (schema.DISPATCH.get(mid) or {}).get('rsp_key')
        if _k:
            try:
                _obj = filler.default_for(_k)
                _pb = pbcodec.encode(_k, _obj)
                print('[replay] 通用应答 id=%d → %d B' % (mid, len(_pb)), flush=True)
                return [(mid, _pb)]
            except Exception as _e:
                print('[replay] 通用应答失败 id=%d %s' % (mid, str(_e)[:50]), flush=True)
    if mid in (504, 5900, 10904, 9948):
        return [(mid, b'')]
    return None

def seal_reply(mid, pb, pid):
    """用当前会话 s2c 材料加密一条 S2C 消息"""
    mat = SESSION.get('mat_s2c')
    if not mat:
        return build_app(mid, pb, 0)
    if _env_on('AZUR_ECHO_SEQ'):
        # 回显请求的 seq/pushSeq（不自增），用于验证客户端是否按 seq 配对请求与应答
        seq = LAST_REQ['seq']; push = LAST_REQ['push']
    else:
        seq = SESSION.get('s2c_seq', 0)
        push = SESSION.get('push_seq', 3)
        SESSION['s2c_seq'] = seq + 1
        SESSION['push_seq'] = push + 1
    return gate_crypto.gcm_seal(mid, pb, mat, seq, push, pid, sig=SIG)

def seal_push(mid, pb, pid, push_seq):
    """[P0-1] 用当前会话材料封装一条**推送**帧：seq 恒 0，pushSeq 由调用方给。

    与 seal_reply 的区别只有一点 —— 推送不许回显请求 seq（AZUR_ECHO_SEQ 会把 LAST_REQ
    抄进每一帧，推送上就是错的形状：官服推送的 seq 一律是 0）。
    """
    mat = SESSION.get('mat_s2c')
    if not mat:
        return build_app(mid, pb, 0, push_seq=push_seq)
    return gate_crypto.gcm_seal(mid, pb, mat, 0, push_seq, pid, sig=SIG)

def synth_reply(mid, raw):
    """对进游戏链路的关键消息，现场合成（字段自洽，不依赖旧样本）"""
    import time as _t
    now = int(_t.time())
    if mid == 5001:      # 真实流程：CSEnterGame(5001) → 回 5014（含服务器公钥）
        total_len = int.from_bytes(raw[0:4], 'big') if len(raw) >= 4 else len(raw)
        plain = gate_crypto.weak_xor(raw, total_len)     # 先把弱混淆解开
        body = plain[HEADER_LEN:] if len(plain) >= HEADER_LEN else plain[7:]
        flds = pb_walk(body)
        cpub = flds.get(43) or b''
        cver = flds.get(41) or 0
        priv, spub = gate_crypto.x25519_keypair()
        global SESSION
        SESSION = {'priv': priv, 'spub': spub, 'cpub': cpub}
        if isinstance(cpub, (bytes, bytearray)) and len(cpub) == 32:
            c2s, s2c = gate_crypto.derive_session(priv, bytes(cpub), spub, client_side=False)
            SESSION['c2s'] = c2s
            SESSION['s2c'] = s2c
            print('[replay] 5001: cpub=%s cver=%d → 已派生会话密钥 c2s=%s s2c=%s'
                  % (bytes(cpub).hex()[:16], cver, c2s[:8].hex(), s2c[:8].hex()), flush=True)
        else:
            print('[replay] 5001: 没有 field43 client_public_key（len=%d）' % (len(cpub) if isinstance(cpub,(bytes,bytearray)) else -1), flush=True)
        k = (schema.DISPATCH.get(5014) or {}).get('rsp_key') or 'protocal.cs.SCEnterGameToken'
        _cry = 0 if os.environ.get('AZUR_PLAIN') == '1' else 1
        tok = {'crytype': _cry, 'crypto_version': 3,
               'server_public_key': (b'' if _cry == 0 else spub)}
        # [FIX-77] 删掉 server_param1 = spub 这个「双保险」。
        #   server_param1 是 string 字段，把 32 字节公钥塞进去等于发了一段二进制乱码。
        #   官方 5014 明文只有 14 字节（≈ crytype + crypto_version），根本没有第二份密钥；
        #   我们发 48 字节，多出来的 32 字节就是这个。
        #   Gemini 的反汇编分析确认 DeriveKey 只认 crypto_version==3 和
        #   长度恰好 32 的 server_public_key，多塞一份不影响判定，但也没用。
        #   AZUR_KEEP_PARAM1=1 可恢复旧行为。
        # 默认仍然保留（=1），保证「只测英雄数量」时不多一个变量；
        # 想对齐官方 38 字节形态时设 AZUR_KEEP_PARAM1=0。
        if _cry != 0 and os.environ.get('AZUR_KEEP_PARAM1', '1') == '1':
            try:
                tok['server_param1'] = spub
            except Exception:
                pass
        return build_app(5014, pbcodec.encode(k, tok), 0, push_seq=2)
    if mid == 5014:      # 客户端 hello → 回 SCEnterGameToken
        k = (schema.DISPATCH.get(5014) or {}).get('rsp_key') or 'protocal.cs.SCEnterGameToken'
        # 抓包实物：field4=crytype=1, field5=crypto_version=3, field7=32 字节 key material
        crytype = int(os.environ.get('AZUR_CRYTYPE', '0'))
        tok = {'crytype': crytype, 'crypto_version': 3,
               'server_public_key': os.urandom(32)}
        return build_app(5014, pbcodec.encode(k, tok), 0)
    if mid == 5011:      # CallbackStart
        k = (schema.DISPATCH.get(5011) or {}).get('rsp_key')
        if not k: return None
        # [FIX-52] player_id 必须是我们真正的 pid，不能写死 10001。
        #   客户端 Lua playerParser.lua: socket_5011 -> L_PlayerStore:setPlayerId(data.player_id)
        #   而 sceneParser.lua: socket_9103 里
        #     local playerId = L_PlayerStore:getPlayerId()
        #     if v.player_id == playerId then L_PlayerStore:rsp_syncPlayerMapInfo(v, ...) end
        #   —— 发 10001 的话，9103 里所有 player_id=1737186388 的条目**全被过滤掉**，
        #   自己的地图信息永远不同步（这直接决定角色能不能落到地上）。
        return build_app(5011, pbcodec.encode(k, p5011(int(os.environ.get('AZUR_PID', '1737186388')), now)), 0)
    if mid == 503:       # Ping → SCPing
        k = (schema.DISPATCH.get(503) or {}).get('rsp_key')
        if not k: return None
        req = decode_req(503, raw) or {}
        # [FIX-69] time_msec 必须发（proto3 里 0 会被省略）。
        #   官方 SCPing 回包 68 字节 = 19 字节明文，四个字段全在；
        #   我们发 61 字节 = 12 字节明文，少了 time_msec。
        #   实测客户端在「收到 503 回包后 44ms」就重登（83.099 回包 -> 83.143 重登），
        #   时间强相关，先按官方补齐再说。
        # [FIX-92] 同 world_reply：SCPing 必须 fixed32 且回显 client_ts
        return build_app(503, encode_scping(req.get('client_ts') or 0, now=now), 0)
    return None

def split_segments(data, off=0):
    """把一个 UDP 包拆成多个 KCP 段（客户端会把多个段打包进同一个 datagram）"""
    out = []
    i = off
    while len(data) - i >= kcp.HEADER:
        try:
            conv, cmd, frg, wnd, ts, sn, una, ln = struct.unpack_from("<IBBHIIII", data, i)
        except Exception:
            break
        # [FIX-87] 必须校验 cmd！否则「带 8 字节前缀的包」在 offset 0 也能凑出一段垃圾：
        #   conv=2483513143 / sn=16449618，接着触发 conv 重建 + rcv_nxt 顶到垃圾值，
        #   客户端之后所有真实段都被判 dup 丢掉 -> 它发的东西我们一条也解不出
        #   -> 界面永远停在加载 0%。2026-12-06 实测就是这么卡住的。
        if cmd not in (kcp.IKCP_CMD_PUSH, kcp.IKCP_CMD_ACK, kcp.IKCP_CMD_WASK, kcp.IKCP_CMD_WINS):
            break
        if frg > 127:
            break
        if ln > 65535 or i + kcp.HEADER + ln > len(data):
            break
        out.append({"conv": conv, "cmd": cmd, "frg": frg, "wnd": wnd, "ts": ts,
                    "sn": sn, "una": una, "len": ln,
                    "payload": data[i + kcp.HEADER:i + kcp.HEADER + ln]})
        i += kcp.HEADER + ln
    return out

class ReplayServer:
    def __init__(self, bind='0.0.0.0', port=2001, conv=1687949237):
        self.lib = load_lib()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((bind, port))
        # Windows: 抑制 ICMP 端口不可达导致的 WSAECONNRESET（否则 recvfrom 会抛 10054）
        try:
            import ctypes
            SIO_UDP_CONNRESET = 0x9800000C
            self.sock.ioctl(SIO_UDP_CONNRESET, False)
        except Exception:
            pass
        self.conv = conv
        # [FIX-36] 定时推送：官服的 6102/6517 是每约 2 秒推一次的周期性同步，
        #   不是一次性下发。这里用 socket 超时 + pending 列表实现最小定时器。
        self.pending = []
        try:
            self.sock.settimeout(0.2)
        except Exception:
            pass
        self.peers = {}
        self.log = []
        self.served = collections.Counter()
        self.miss = collections.Counter()
        print('[replay] listening %s:%d  conv=%d  ids=%d' % (bind, port, conv, len(self.lib)), flush=True)
        # [FIX-64] 启动自报生效配置。今天出过一次「我说改了其实没改」，
        #   日志里必须有一行能证明进程吃的是哪套参数。
        print('[replay] cfg MAP=%s POINT=%s OBJS=%s SPAWN=%s BEAT_MS=%s WM_CUT=%s HOME_FIRST=%s' % (
            os.environ.get('AZUR_MAP_ID', '-'), os.environ.get('AZUR_POINT_ID', '-'),
            os.environ.get('AZUR_ENTRY_OBJS', '-'), os.environ.get('AZUR_SPAWN_POS', '<table>'),
            os.environ.get('AZUR_HOME_BEAT_MS', '2000'), os.environ.get('AZUR_WM_CUT', '1'),
            os.environ.get('AZUR_HOME_FIRST', '0')), flush=True)

        # [FIX-82] 第二行自报：这四个开关默认关，日志里必须能证明它们到底开没开
        # [FIX-85] 把 SPAWN 解一遍写进日志：坐标口径最容易被两个人填反（预 ZigZag vs 真实值），
        #   这两行让你不用猜客户端会显示什么。
        try:
            _sp = os.environ.get('AZUR_SPAWN_POS', '').strip()
            if _sp:
                _v = [int(x) for x in _sp.split(',')]
                if len(_v) == 3:
                    def _zz(n):
                        return (n >> 1) ^ -(n & 1)
                    _real = [_zz(x) for x in _v]
                    print('[replay] SPAWN 发=%s → zigzag 解出 %s → 客户端 x/y/z=(%.2f, %.2f, %.2f)'
                          % (_sp, _real, _real[0] / 100.0, _real[1] / 100.0, _real[2] / 100.0),
                          flush=True)
                    if os.environ.get('AZUR_ZZ_POS', '0') == '1':
                        print('[replay] 注意：AZUR_ZZ_POS=1 时 AZUR_SPAWN_POS 必须填**真实厘米值**，'
                              '上面这行会显示成两倍关系', flush=True)
        except Exception as _esp:
            print('[replay] SPAWN 解析失败 %s' % str(_esp)[:60], flush=True)
        print('[replay] cfg2 ECHO_SEQ=%s P5011_MS=%s 9193=%s 5002=%s CRC_RAND=%s ZZ_POS=%s'
              % (os.environ.get('AZUR_ECHO_SEQ', '0'), os.environ.get('AZUR_5011_TIME_MS', '0'),
                 os.environ.get('AZUR_9193', '0'), os.environ.get('AZUR_5002', '0'),
                 os.environ.get('AZUR_CRC_RAND', '0'), os.environ.get('AZUR_ZZ_POS', '0')),
              flush=True)
        # [P0-1] 第三行必须能看见进场形状：reply=旧行为（批次塞应答）push=官服形状（seq 0 + pushSeq）
        print('[replay] cfg3 ENTRY_MODE=%s 9100_REPLY=%s PUSH_GAP=%sms PUSH_SEQ_START=%s'
              % (os.environ.get('AZUR_ENTRY_MODE', 'reply'),
                 os.environ.get('AZUR_9100_REPLY', 'none'),
                 os.environ.get('AZUR_PUSH_GAP_MS', '2'),
                 os.environ.get('AZUR_PUSH_SEQ_START', '117')), flush=True)
        print('[replay] cfg4 ALIVE=%s PSTATUS=%s REAL_ATTRS=%s AFTER9103=%s INTERACT_REAL=%s SILENT=%s'
              % (os.environ.get('AZUR_ALIVE_STATE', '0'),
                 os.environ.get('AZUR_PLAYER_STATUS', '0'),
                 os.environ.get('AZUR_REAL_ATTRS', '1'),
                 os.environ.get('AZUR_BATTLE_AFTER_9103', '1'),
                 os.environ.get('AZUR_OBJ_INTERACT_REAL', '1'),
                 sorted(SILENT_IDS)), flush=True)


    def peer(self, addr):
        if addr not in self.peers:
            self.peers[addr] = {'kcp': kcp.Kcp(self.conv), 'buf': bytearray(), 'conv': None,
                                'born': time.time(), 'last_up': time.time()}
        return self.peers[addr]

    def schedule(self, delay_s, fn):
        self.pending.append((time.time() + float(delay_s), fn))

    def _tick(self):
        self._beats()
        if not self.pending:
            return
        now = time.time()
        keep = []
        for due, fn in self.pending:
            if due <= now:
                try:
                    fn()
                except Exception as _e:
                    print('[replay] 定时任务失败 %s' % str(_e)[:60], flush=True)
            else:
                keep.append((due, fn))
        self.pending = keep

    def _start_beat(self, addr, p, pid):
        """官服每约 2 秒推 6102 HomeSync + 6517 PetInfoSync。空闲补偿。

        [FIX-57] 心跳改成「每轮扫描」而不是「挂定时器链」。旧实现把 beat 挂在
          schedule 列表上：① 只有 socket 超时才会被 _tick 消费，客户端持续发包
          时整段饿死（FIX-56 缓解了一半）；② 重登会换本地端口 = 新 peer，旧
          peer 的定时器还在往死地址推，真正活着的那条连只收到登录批次，之后
          10 秒静默 -> ReconnectPlugin:OnConnectBreak -> pageNetCommonTip。
          现在按 peer 记 last_beat，_tick 每轮对所有已登录 peer 补一次。
        """
        ms = int(os.environ.get('AZUR_HOME_BEAT_MS', '2000') or 0)
        # [FIX-67] 纯保活通道：HOME_BEAT 关掉后我们就不往客户端发任何东西，
        #   KCP 空闲 10 秒即判 deadlink（实测客户端 359.4s 停发，369.9s 重登）。
        #   官方空闲期一直在推 504（空 payload, 49 字节），我们也照发这个 ——
        #   语义未知但内容为空，不可能被客户端解析出错。
        ka = int(os.environ.get('AZUR_KEEPALIVE_MS', '0') or 0)
        if ms <= 0 and ka <= 0:
            return
        p['beat_ms'] = ms if ms > 0 else ka
        p['keepalive_only'] = (ms <= 0)
        p['beat_pid'] = pid
        p['last_beat'] = time.time()
        print('[replay] 周期同步已登记：6102+6517 每 %d ms  %s' % (ms, addr), flush=True)

    def _beats(self):
        now = time.time()
        for addr, p in list(self.peers.items()):
            # [FIX-81] 上行静默看门狗：断线攻坚最关键的一条 —— 10 秒窗口里
            #   客户端到底「还在发包」还是「停了」，决定是 ACK 问题还是判定问题。
            _lu = p.get('last_up') or p.get('born') or 0
            if p.get('up_count') and _lu and (now - _lu) > 5.0:
                _sil = now - _lu
                if int(_sil * 2) != p.get('sil_logged'):
                    p['sil_logged'] = int(_sil * 2)
                    _st = p['kcp'].stats if hasattr(p.get('kcp'), 'stats') else {}
                    print('[kcp] ⚠ 客户端上行静默 %.1fs  %s  rcv_nxt=%s una=%s sn=%s stats=%s'
                          % (_sil, addr, getattr(p.get('kcp'), 'rcv_nxt', '?'),
                             getattr(p.get('kcp'), 'una', '?'), getattr(p.get('kcp'), 'sn', '?'),
                             _st), flush=True)
            # [R0-stability] 空闲保活：只有在"确实 1000ms 没往这个 peer 发过任何帧"时才补一条 504。
            #   与旧实现（1 秒定时器 + 每 peer 各算一份）的区别：这里以 last_s2c 为闸门，
            #   客户端一发请求就会刷新 last_s2c，因此永远不会出现 4583 条刷屏那种事。
            _ika = int(os.environ.get('AZUR_IDLE_KA_MS', '0') or 0)
            if _ika > 0 and SESSION.get('enter9100_seen') and (now - _lu) < 5.0:
                if now - p.get('last_s2c', 0.0) >= _ika / 1000.0:
                    try:
                        _kp = p.get('beat_pid') or int(os.environ.get('AZUR_PID', '1737186388'))
                        self.send_payload(addr, p, seal_reply(504, b'', _kp))
                        print('[ika] %s 空闲 %.1fs → 补一条 504 保活'
                              % (addr[1], now - p.get('last_s2c', now)), flush=True)
                    except Exception as _e:
                        print('[ika] 保活失败 %s' % str(_e)[:50], flush=True)

            _ms = p.get('beat_ms')
            _pid = p.get('beat_pid')
            if not _ms or not _pid:
                continue
            if now - p.get('last_beat', 0.0) < _ms / 1000.0:
                continue
            p['last_beat'] = now
            if p.get('keepalive_only'):
                # [FIX-72] 保活消息可以换：504 是「谁也看不懂的空帧」，
                #   如果客户端只在「能派发到处理器的消息」上重置超时，504 就是无效保活。
                #   AZUR_KEEPALIVE_ID 可选 504 / 9103(玩家更新) / 5008(玩家数据)。
                _ka_id = int(os.environ.get('AZUR_KEEPALIVE_ID', '504') or 504)
                if _ka_id == 10901:
                    # [FIX-73] 官方一次会话里 AceData 推了 10 次（0.19/0.96/3.25/6.21s…），
                    #   频率仅次于 10009，而我们一次都没发过。
                    #   AceData{data:bytes, game_client_enable:bool} —— 先发最小合法包试探。
                    try:
                        _kace = (schema.DISPATCH.get(10901) or {}).get('rsp_key')
                        _acemode = os.environ.get('AZUR_ACE_MODE', 'flag')
                        if _acemode == 'empty':
                            _obj = {}
                        else:
                            _obj = {'game_client_enable': True}
                        _pb = pbcodec.encode(_kace, _obj)
                        self.send_payload(addr, p, seal_reply(10901, _pb, _pid))
                    except Exception as _e:
                        print('[replay] 保活10901失败 %s' % str(_e)[:50], flush=True)
                    continue
                if _ka_id == 9103:
                    try:
                        _k3 = (schema.DISPATCH.get(9103) or {}).get('rsp_key')
                        _mp = int(os.environ.get('AZUR_MAP_ID', '102') or 102)
                        _pt = int(os.environ.get('AZUR_POINT_ID', '10201') or 10201)
                        _bp, _ba = content.birth_pose(_pt, _mp)
                        _pov = os.environ.get('AZUR_SPAWN_POS', '').strip()
                        if _pov:
                            _vv = [int(float(x)) for x in _pov.split(',')]
                            if len(_vv) == 3:
                                _bp = {'x': _vv[0], 'y': _vv[1], 'z': _vv[2]}
                        _ar = content.area_id_for(_mp, _pt)
                        _ply = {'player_id': _pid,
                                'status': int(os.environ.get('AZUR_PLAYER_STATUS', '0') or 0), 'host': True,
                                'move': [{'pos': _bp, 'move_status': 1, 'angle': _ba,
                                          'area_id': _ar, 'is_ground': 1,
                                          'timestamp': int(time.time() * 1000)}]}
                        _pb = pbcodec.encode(_k3, {'cmd': 19, 'map_id': _mp, 'player_id': _pid,
                                                   'notify_id': _pid, 'area_id': _ar, 'area_line': 1,
                                                   'map_info': {'map_id': _mp, 'exist': True,
                                                                'area_id': _ar, 'area_line': 1,
                                                                'players': [_ply]}})
                        self.send_payload(addr, p, seal_reply(9103, _pb, _pid))
                    except Exception as _e:
                        print('[replay] 保活9103失败 %s' % str(_e)[:50], flush=True)
                    continue
                try:
                    _k504 = (schema.DISPATCH.get(504) or {}).get('rsp_key')
                    _pb504 = pbcodec.encode(_k504, {}) if _k504 else b''
                    self.send_payload(addr, p, seal_reply(504, _pb504, _pid))
                    print('[ka] %s 504 保活 sn=%d' % (addr[1], p['kcp'].sn), flush=True)
                except Exception as _e:
                    print('[replay] 保活发送失败 %s' % str(_e)[:50], flush=True)
                continue
            # [FIX-46] 6102 是按真表构造的富版本，别退回 8 字节空表。
            _pet_beat = (content.pet_sync_payload(_ensure_pets(_pid))
                         if _env_on('AZUR_STARTER_PETS', '1') else {'pet_infos': {}})
            for _m, _o in ((6102, content.home_sync_rich()),
                           (6517, _pet_beat)):
                _k = (schema.DISPATCH.get(_m) or {}).get('rsp_key')
                if not _k:
                    continue
                try:
                    self.send_payload(addr, p, seal_reply(_m, pbcodec.encode(_k, _o), _pid))
                except Exception as _e:
                    print('[replay] 心跳发送失败 %s' % str(_e)[:50], flush=True)

    def run(self):
        while True:
          try:
            self._run_once()
          except Exception as _e:
            import traceback as _tb
            print('[replay] run 循环异常已吞掉: %s' % str(_e)[:80], flush=True)
            _tb.print_exc()
            import time as _t; _t.sleep(0.05)

    def _run_once(self):
        while True:
            # [FIX-56] 定时器每轮都要跑。原来只在 recvfrom 超时（0.2s）时才调
            #   _tick()，客户端持续发包时 socket 永不超时 -> 2 秒心跳被饿死 ->
            #   客户端 10 秒收不到服务器数据就判链路断开
            #   （ReconnectPlugin:OnConnectBreak）-> 弹 pageNetCommonTip 并重登。
            #   实测：891s 之后心跳彻底停摆，899.6s 客户端停止发 503，
            #   910.3s 判定死亡重连 —— 时间线完全对得上。
            self._tick()
            try:
                data, addr = self.sock.recvfrom(65535)
            except ConnectionResetError:
                continue
            except OSError:
                continue
            p = self.peer(addr)
            # 客户端常在 KCP 段前加 8 字节前缀（实测 C2S 在 offset 8）
            seg = None
            segs_all = None
            used = 0
            order = [p.get('off', 0)] + [o for o in (0, 8, 4, 12, 16) ]
            for o in dict.fromkeys(order):
                if len(data) - o < kcp.HEADER:
                    continue
                cand = p['kcp'].parse(data[o:])
                if cand:
                    seg, used = cand, o
                    break
            if seg and p.get('off') != used:
                p['off'] = used
                p['prefix'] = data[:used]
                print('[replay] %s 前缀长度=%d prefix=%s' % (addr, used, data[:used].hex()), flush=True)
            if not seg:
                # [FIX-28] 这里原来有个致命 bug：即使 split_segments 成功解析出段，
                #   下面的 continue 依然会执行 —— 也就是「解析成功也照样丢弃」。
                #   实测客户端在进图之后会发若干个「8 字节前缀 + 多段」的包，
                #   日志里全是 "多段解析: 本包 N 段" 紧跟着 "收到未解析包"，然后被扔掉。
                #   参照同类的 Unity 大世界项目（Grasscutter 进场景是
                #   EnterSceneReady → SceneInitFinish → EnterSceneDone → PostEnterScene
                #   四步客户端驱动的握手，每一步服务端不回，加载条就停住），
                #   这些被丢掉的包很可能正是客户端在推进场景加载。
                # [FIX-84] 前缀长度不固定：逐个偏移试，绝不允许「一个包都没解析出来就丢掉」
                #   （丢一个段 = 不 ACK = 客户端重传到 dead_link，这正是 FIX-83 要抓的东西）
                # [FIX-87] 先在 8（官方 C2S 带 8 字节前缀）再退回 0；有多个候选时
                #   优先 conv 与当前会话一致的那个，避免被偏移错位解析出来的垃圾带偏。
                _cands = []
                for _off in (8, 0, 4, 12, 16):
                    _s = split_segments(data, _off)
                    if _s:
                        _cands.append((_off, _s))
                _segs = []
                if _cands:
                    _pick = None
                    if p.get('conv') is not None:
                        for _off, _s in _cands:
                            if _s[0]['conv'] == p['conv']:
                                _pick = (_off, _s); break
                    if _pick is None:
                        # 还不知道 conv：按「覆盖度」挑（真解析通常把整个 datagram 吃完），
                        # 并列时取偏移更小的
                        def _cover(_s):
                            return sum(kcp.HEADER + x['len'] for x in _s)
                        _pick = max(_cands, key=lambda t: (_cover(t[1]), -t[0]))
                    _off, _segs = _pick
                    if _off:
                        p['off_hits'] = p.get('off_hits') or {}
                        p['off_hits'][_off] = p['off_hits'].get(_off, 0) + 1
                if _segs:
                    # [FIX-58] 之前只处理第 1 段，剩下 N-1 段既不 input 也不回 ACK。
                    #   客户端那些「已发未确认」的段会一直占着它的发送窗口，窗口填满
                    #   后它再也发不出东西，10 秒后 ReconnectPlugin:OnConnectBreak
                    #   -> pageNetCommonTip。现在整包所有段按序 input。
                    segs_all = _segs
                    seg = _segs[0]
                    print('[replay] 多段解析: 本包 %d 段，全部处理（首段 sn=%d cmd=%d）'
                          % (len(_segs), seg['sn'], seg['cmd']), flush=True)
                else:
                    if p.get('unparsed', 0) < 5:
                        p['unparsed'] = p.get('unparsed', 0) + 1
                        print('[replay] %s 收到未解析包 len=%d head=%s' % (addr, len(data), data[:24].hex()), flush=True)
                    continue
            if segs_all is None:
                segs_all = [seg]
            p['last_up'] = time.time()
            p['up_count'] = p.get('up_count', 0) + 1
            _deliv_all = []
            for _sg in segs_all:
                # 采纳客户端本次会话的 conv（不同天/不同会话 conv 会变）
                # [FIX-87] 只有「首次」或「确凿的 PUSH」才允许换 conv 并重建 Kcp；
                #   一个来路不明的 ACK/WINS 也能触发重建的话，rcv_nxt 会被反复清零。
                if p['conv'] != _sg['conv'] and (p['conv'] is None or _sg['cmd'] == kcp.IKCP_CMD_PUSH):
                    p['conv'] = _sg['conv']
                    # 换 conv 必须重建 Kcp：新 conv 的 sn 从 0 开始，否则会被当成旧包丢弃
                    p['kcp'] = kcp.Kcp(_sg['conv'])
                    p['buf'] = bytearray()
                    print('[replay] %s 会话 conv=%d（已重置流）' % (addr, _sg['conv']), flush=True)
                if _sg['cmd'] == 82:
                    key = (_sg['conv'], _sg['sn'])
                    seen = p.setdefault('acks', set())
                    if key not in seen:
                        seen.add(key)
                        print('[replay] %s 收到 ACK conv=%d sn=%d una=%d' % (addr, _sg['conv'], _sg['sn'], _sg['una']), flush=True)
                # 重启后序号对齐：客户端 sn 远大于本地 rcv_nxt 时直接跳过去，否则会持续丢包
                # [FIX-87] 重同步只对 PUSH 生效，且跨度必须有界：
                #   原来任何段都能把 rcv_nxt 顶到垃圾值（实测跳到 16449618），
                #   之后客户端的真实 sn 全被判 dup 丢掉 —— 这就是「加载 0%」的现场。
                # [R25] 关键修复：rcv_nxt 同步仅允许发生在全新会话首包（rcv_nxt==0 且尚未收到任何 PUSH）！
                #   旧代码只要 _sg['sn'] > rcv_nxt 就立即跳过缺失 sn，导致战斗高频发包下只要 UDP 轻微乱序
                #   （如 10705 与 11100 错位 1ms），缺失的 10705 就会被永久当作 dup 丢弃、客户端永远收不到
                #   对应 dmg_inc_id 的 10706 回执 -> m_totalDamageIndexValue 永久残留 -> 同种怪在随机百分比锁血！
                try:
                    _r = p['kcp'].rcv_nxt
                    if _sg['cmd'] == kcp.IKCP_CMD_PUSH and _r == 0 and p['kcp'].stats['push'] == 0 and _sg['sn'] > 0:
                        if _sg['sn'] < 4096:
                            print('[replay] 首包序号对齐: rcv_nxt 0 -> %d' % _sg['sn'], flush=True)
                            p['kcp'].rcv_nxt = _sg['sn']
                        elif not p.get('resync_refused'):
                            p['resync_refused'] = 1
                            print('[replay] ⚠ 拒绝首包重同步：sn=%d 跨度过大（疑似解析错位）'
                                  % _sg['sn'], flush=True)
                except Exception:
                    pass
                _replies, _deliv = p['kcp'].input(_sg)
                # [FIX-83] 重传即证据：客户端把同一个 sn 又发回来，说明它没收到我们的 ACK。
                #   累计到它的 dead_link 上限时，内核自己把连接判死 -> CheckKcpHealth -> 断线。
                _rc = p['kcp'].retrans.get(_sg['sn'], 0)
                if _rc in (2, 5, 10, 20, 40):
                    print('[kcp] ⚠ 客户端重传 sn=%d 第 %d 次  rcv_nxt=%d una=%d（我们的 ACK 没被吃到）'
                          % (_sg['sn'], _rc, p['kcp'].rcv_nxt, p['kcp'].una), flush=True)
                # [DIAG-1] 记录对端确认水位。客户端如果一直在推进 una，说明我们的帧
                #   确实到了它手里，断线就是应用层（ReconnectPlugin 的定时器）判的；
                #   如果 una 卡住不动，说明我们的帧根本没被吃掉，问题在序号/加密。
                _old_una = p.get('una_seen', 0)
                if p['kcp'].una != _old_una:
                    p['una_seen'] = p['kcp'].una
                    print('[replay] %s 对端确认水位 una=%d（本端已发 sn=%d）'
                          % (addr, p['kcp'].una, p['kcp'].sn), flush=True)
                for r in _replies:
                    self.sock.sendto(r, addr)
                if _deliv:
                    _deliv_all.append(b''.join(_deliv))
            if not _deliv_all:
                continue
            p['buf'] += b''.join(_deliv_all)
            msgs, rest = split_stream(bytes(p['buf']))
            p['buf'] = bytearray(rest)
            for _m in msgs:
                mid, flag, raw = _m[0], _m[1], _m[2]
                # [FIX-100] 逐条设置：一个 datagram 里可能有多个请求，
                #   不能都用「最后一条」的 seq 去回答（这正是原来 ECHO_SEQ 没救回来的原因）
                LAST_REQ['seq'] = _m[3] if len(_m) > 3 else 0
                LAST_REQ['push'] = _m[4] if len(_m) > 4 else 0
                try:
                    rsp = self.on_message(addr, p, mid, flag, raw)
                except Exception as _e:
                    import traceback as _tb
                    print('[replay] on_message 异常已吞掉 id=%d: %s' % (mid, str(_e)[:80]), flush=True)
                    _tb.print_exc()
                    rsp = None
                if rsp:
                    self.send_payload(addr, p, rsp)   # on_message 返回值即要回的应用层消息
                # 登录后连推 5011（真服在 5014 之后 ~20ms 内就推了 5011/5015）
                if mid == 5001 and SESSION.get('s2c'):
                    try:
                        import hashlib, time as _t
                        pid = int(os.environ.get('AZUR_PID', '1737186388'))
                        shared = gate_crypto.x25519(SESSION['priv'], SESSION['cpub'])
                        now = int(_t.time())
                        tr = gate_crypto.build_transcript(SESSION['cpub'], SESSION['spub'])
                        sh = hashlib.sha256(tr).digest()
                        import hmac
                        def expand(prk, info, n=20):
                            out = b''; t = b''; i = 1
                            while len(out) < n:
                                t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
                                out += t; i += 1
                            return out[:n]
                        def extract(ikm, salt, info):
                            prk = hmac.new(salt or b'\x00'*32, ikm, hashlib.sha256).digest()
                            return expand(prk, info, 20)
                        tr2 = gate_crypto.build_transcript(SESSION['cpub'], SESSION['spub'])
                        sh2 = hashlib.sha256(tr2).digest()
                        tr3 = gate_crypto.build_transcript(SESSION['cpub'], SESSION['spub'])
                        tr_sw = gate_crypto.build_transcript(SESSION['spub'], SESSION['cpub'])   # 公钥对调
                        sh3 = hashlib.sha256(tr3).digest()
                        sh_sw = hashlib.sha256(tr_sw).digest()
                        if os.environ.get('AZUR_PLAIN') == '1':
                            # 明文模式：不做会话加密，直接 flag=0 + 弱混淆
                            pid = int(os.environ.get('AZUR_PID', '1737186388'))
                            now = int(_t.time())
                            pushed = 0
                            _ord = json.load(open(os.path.join(ROOT, 'out', 's2c_order.json'), encoding='utf-8'))
                            if os.environ.get('AZUR_SKIP5', '1') == '1':
                                _ord = [o for o in _ord if o['flag'] != 5]
                            for item in _ord:
                                mid2 = item['id']
                                if mid2 == 5014: continue
                                kk = (schema.DISPATCH.get(mid2) or {}).get('rsp_key')
                                obj = {}
                                if mid2 == 5011:
                                    obj = p5011(pid, now)
                                if mid2 == 5015:
                                    obj = {'enter_type': 1}
                                if mid2 == 5008 and os.environ.get('AZUR_NO_5008') != '1':
                                    obj = playerpack.player_data(pid, name=b'Tester',
                                                                 sex=2, now=int(now))
                                bodypb = b''
                                if kk:
                                    try: bodypb = pbcodec.encode(kk, obj)
                                    except Exception: bodypb = b''
                                fr = build_app(mid2, bodypb, 0, push_seq=3 + pushed)
                                self.send_payload(addr, p, fr)
                                _tk = int(os.environ.get('AZUR_TRICKLE', '0') or '0')
                                if _tk > 0:
                                    time.sleep(_tk / 1000.0)
                                pushed += 1
                                time.sleep(0.002)
                            print('[replay] 明文模式：推送 %d 条 flag=0 消息（无会话加密）' % pushed, flush=True)
                            return
                        def tr_of(dom_len, swap=False):
                            d = gate_crypto.DOMAIN[:dom_len]
                            t = bytearray(94)
                            t[1] = dom_len
                            t[2:2+dom_len] = d
                            t[29] = 3
                            a, b = (SESSION['spub'], SESSION['cpub']) if swap else (SESSION['cpub'], SESSION['spub'])
                            t[30:62] = a; t[62:94] = b
                            return bytes(t)
                        def hk(ikm, info, salt):
                            prk = hmac.new(salt if salt else b'\x00'*32, ikm, hashlib.sha256).digest()
                            return expand(prk, info, 20)
                        _t24 = tr_of(24, False)
                        cands = [('dom24 salt=sha s2c', hk(shared, gate_crypto.INFO_S2C, hashlib.sha256(_t24).digest()))]
                        idx = VARIANT_IDX[0] % len(cands)
                        nm, mat = cands[idx]
                        print('[replay] 使用密钥候选: %s (mat=%s)' % (nm, mat[:8].hex()), flush=True)
                        SESSION['mat_s2c'] = mat
                        SESSION['s2c_seq'] = 0
                        SESSION['push_seq'] = 3
                        try:
                            SESSION['mat_c2s'] = hk(shared, gate_crypto.INFO_C2S,
                                                    hashlib.sha256(tr_of(24, False)).digest())
                        except Exception:
                            SESSION['mat_c2s'] = None
                        # [FIX-8] 照抄官服顺序：5001 之前先推 37 条初始同步
                        #   官服实测 周四202612_1756_phase1：
                        #   10701(2170) 10400(426) 9900(5293) 6031(491) 9700(222)
                        #   11880(2810) 6517(3436) 10006(1149) 10006(3067) ... → 5001(3578)
                        #   私服此前一条都不推 → myPlayerData 建不出来
                        # [FIX-14] 按官服实测顺序发 5001 之前的整段初始同步。
                        #   两次官服抓包对齐后是 80 帧（见 out/pre5001_official.json）：
                        #     5014(63) 5011(73) 5015(51) 10701(2170) ... 然后 5001(4036)
                        #   其中很多帧 total 正好 49 = 25 头 + 24 GCM 开销，payload 为空。
                        if os.environ.get('AZUR_PUSH_5011', '1') == '1':
                            try:
                                _k5011 = (schema.DISPATCH.get(5011) or {}).get('rsp_key')
                                if _k5011:
                                    _pb5011 = pbcodec.encode(_k5011, p5011(pid))
                                    self.send_push(addr, p, 5011, _pb5011)
                                    print('[replay] 5011 playerId 同步已推送(先于5001) player_id=%d len=%d'
                                          % (pid, len(_pb5011)), flush=True)
                                _k5015 = (schema.DISPATCH.get(5015) or {}).get('rsp_key')
                                if _k5015:
                                    _pb5015 = pbcodec.encode(_k5015, {'enter_type': 1})
                                    self.send_push(addr, p, 5015, _pb5015)
                                    print('[replay] 5015 enter_type=1 已推送 len=%d' % len(_pb5015), flush=True)
                            except Exception as _e5011:
                                print('[replay] 5011/5015 推送失败 %s' % str(_e5011)[:80], flush=True)
                        # [FIX-14 回退] 默认关闭。实测这批帧顺序对了但**内容**不过关：
                        #   6102(HomeSync) 里 fabricated 的 buildId=1000/buildGuid=5000
                        #   → 客户端 "TDHomeBuilding is null" → HomeStore NRE
                        #   9900(RedPoint) → "RedDot batch aborted: IndexOutOfRange"
                        #   world map 帧 → "无法找到对应的worldMapData-200000-100" ×N
                        # 顺序可以照抄，数据不能瞎编。逐条补真内容后再按 AZUR_PRE5001_ONLY 开。
                        if os.environ.get('AZUR_PRE_5001_PUSH', '0') == '1':
                            _pre = 0
                            _sent = 0
                            try:
                                _items = prelogin.build()
                                _only = [x for x in (os.environ.get('AZUR_PRE5001_ONLY', '') or '').split(',') if x.strip()]
                                if _only:
                                    _oset = set(int(x) for x in _only if x.strip().isdigit())
                                    _items = [it for it in _items if it[0] in _oset]
                                    print('[pre5001] 只发指定 mid: %s' % sorted(_oset), flush=True)
                                _gap = float(os.environ.get('AZUR_PRE5001_GAP_MS', '0.5')) / 1000.0
                                for _m, _pb, _r in _items:
                                    try:
                                        if _m == 6031 and _env_on('AZUR_EQUIPMENT', '1'):
                                            _pb = _ornament_sync_pb(pid, full=True)
                                        _fr = seal_reply(_m, _pb, pid)
                                        self.send_payload(addr, p, _fr)
                                        _pre += 1
                                        if _pb:
                                            _sent += 1
                                        # 官服这 77 帧摊在约 40ms 内发完；留一点间隔避免一次塞爆接收窗
                                        if _gap > 0:
                                            time.sleep(_gap)
                                    except Exception as _ep:
                                        print('[pre5001] id=%d 发送失败 %s' % (_m, str(_ep)[:40]), flush=True)
                                print('[pre5001] 按官服顺序推送 %d/%d 条（其中有载荷 %d 条）'
                                      % (_pre, len(_items), _sent), flush=True)
                            except Exception as _epp:
                                print('[pre5001] prelogin 失败 %s' % str(_epp)[:80], flush=True)
                        k5 = (schema.DISPATCH.get(5001) or {}).get('rsp_key')
                        _cid = HERO_IDS[HERO_IDX[0] % len(HERO_IDS)]
                        HERO_IDX[0] += 1
                        print('[replay] 本次英雄 conf_id = %d' % _cid, flush=True)
                        _hero = {'guid': 1001, 'hero_lv': 1, 'hero_star': 1, 'conf_id': _cid,
                                 'wguid': 0, 'system_skill_levels': [1, 1, 1, 1],
                                 'oguid': [], 'favorability_lv': 1, 'favorability_exp': 0}
                        try:
                            _hn = int(os.environ.get('AZUR_HERO_COUNT', '1') or '1')
                            _all_ids = [int(r.get('id') or 0) for r in content.table('hero')][:_hn]
                            if 107001 not in _all_ids:
                                _all_ids.insert(0, 107001)
                        except Exception:
                            _all_ids = [107001, _cid]
                        # [实验2] 去掉 type=1（排除噪音），只留 name 的 & 前缀
                        _all_heros = []
                        for _i, _hc in enumerate(_all_ids):
                            _all_heros.append({'guid': 1000 + _i, 'conf_id': _hc,
                                               'hero_lv': 1, 'hero_star': 1,
                                               'wguid': 1000 + _i,
                                               'system_skill_levels': [1, 1, 1, 1],
                                               'oguid': [],
                                               'favorability_lv': 1, 'favorability_exp': 0})
                        _main_guid = _all_heros[0]['guid']
                        print('[replay] SCEnterGame 英雄数=%d conf_ids=%s main=%d' % (
                              len(_all_heros), [h['conf_id'] for h in _all_heros], _main_guid), flush=True)
                        # [B 方案] 基线 299B + 仅 heros[].type=1，其余同 FIX-1
                        print('[diagA] before _data: all_heros=%d main=%s cid=%s' % (len(_all_heros), _main_guid, _cid), flush=True)
                        # [FIX-10] 对齐 LurukaPS seedPlayer 的完整 PlayerData：
                        #   basic_info 缺 sex / wardrobe → 客户端建不出玩家模型
                        #   （rsp_syncPlayerInfo 读 basic_info.wardrobe，
                        #     playerManager_shit.createCustomPlayerModel 读 getSex()）
                        #   name 必须是裸 UTF-8（getIsNewPlayer 用 string.find(name,"&")==1，
                        #   实测 base64 编码的 name 不会命中 → 走"老玩家"分支，这正是我们要的）
                        save_store.load_world_state(pid, WORLD_STATE)
                        _data = playerpack.player_data(pid, name=b'Tester', sex=2, now=now)
                        _se_init = _ensure_soulessences(pid)
                        _orn_init = _ensure_ornaments(pid)
                        if _env_on('AZUR_EQUIPMENT', '1'):
                            _data['soulessence_infos'] = {'soulessences': _se_init}
                        # [R15/R16/R19/R20] 同步 WORLD_STATE（含存档恢复）的英雄/编队/背包/货币，保证 5001 与后续增量同源
                        if WORLD_STATE.get('heroes_pid') == int(pid) and WORLD_STATE.get('heroes'):
                            for _hh in WORLD_STATE['heroes']:
                                if isinstance(_hh, dict):
                                    _hh.setdefault('hero_star', 0)
                                    _hh.setdefault('hero_grade', 0)
                            _data['heros_info']['heros'] = WORLD_STATE['heroes']
                            _data['heros_info']['battle_infos'] = [
                                {
                                    'hero_id': _h['guid'],
                                    'hp': max(1, content.hero_battle_limits(
                                        _h['conf_id'], _h.get('hero_lv', 1), hero=_h,
                                        soulessences=_se_init, ornaments=_orn_init)[0]),
                                    'sp': content.hero_battle_limits(
                                        _h['conf_id'], _h.get('hero_lv', 1), hero=_h,
                                        soulessences=_se_init, ornaments=_orn_init)[1],
                                    'alive_state': int(os.environ.get('AZUR_ALIVE_STATE', '0') or 0),
                                    'time': 0,
                                    'rescue_val': 0,
                                }
                                for _h in WORLD_STATE['heroes']
                            ]
                        else:
                            WORLD_STATE['heroes'] = _data['heros_info']['heros']
                            WORLD_STATE['heroes_pid'] = int(pid)
                        if WORLD_STATE.get('gmgrs_pid') == int(pid) and WORLD_STATE.get('group_mgrs'):
                            _data['group_mgrs'] = WORLD_STATE['group_mgrs']
                        else:
                            WORLD_STATE['group_mgrs'] = _data['group_mgrs']
                            WORLD_STATE['gmgrs_pid'] = int(pid)
                        if WORLD_STATE.get('bag_pid') == int(pid) and WORLD_STATE.get('bag_items') is not None:
                            _topup_equip_materials(pid)
                            _topup_gacha_tickets(pid)
                            _topup_r27_test_items(pid)
                            if _env_on('AZUR_ENTRUST', '1'):
                                entrust_sys.ensure_state(WORLD_STATE)
                            _data['sbag_infos'] = {'items': WORLD_STATE['bag_items']}
                            _cu = WORLD_STATE.get('currencies') or {}
                            _data['attr_infos'] = content.attr_infos_payload(_cu)
                            _data['basic_info']['diamond'] = int(_cu.get(1) or 0)
                            _data['basic_info']['gold'] = int(_cu.get(2) or 0)
                        else:
                            WORLD_STATE['bag_items'] = _data['sbag_infos']['items']
                            _cu = {int(a['attr_id']): int(a['attr_val']) for a in (_data.get('attr_infos', {}).get('attrs') or [])}
                            WORLD_STATE['currencies'] = _cu
                            if _env_on('AZUR_ENTRUST', '1'):
                                entrust_sys.ensure_state(WORLD_STATE)
                                _data['attr_infos'] = content.attr_infos_payload(_cu)
                            WORLD_STATE['next_item_guid'] = max([int(it.get('guid') or 0) for it in WORLD_STATE['bag_items']] + [0]) + 1
                            WORLD_STATE['bag_pid'] = int(pid)
                            WORLD_STATE['equip_mats_seeded'] = True
                            WORLD_STATE['gacha_tickets_seeded'] = True
                        _main_guid = _data['heros_info']['heros'][0]['guid']
                        # [R32] 叠加持久化的个人资料/生日/改名/立牌/捏脸/时装/场景展示到 5001 basic_info
                        profile_social_sys.apply_profile_to_basic_info(
                            WORLD_STATE, _data['basic_info'],
                            heroes=_data['heros_info']['heros'], pets=WORLD_STATE.get('pets'))
                        print('[replay] 5001 data: heros=%d main=%d keys=%s' % (
                              len(_data['heros_info']['heros']), _main_guid,
                              sorted(_data.keys())), flush=True)
                        print('[diagB] after _data ok keys=%s' % sorted(_data.keys()), flush=True)
                        # [FIX-89] 手写编码，对齐官方 CSCore.proto 的 wire type（time/time_msec 是 fixed32）。
                        #   AZUR_5001_LEGACY=1 可一键回退到旧编码做 A/B。
                        try:
                            if _env_on('AZUR_5001_LEGACY'):
                                raise RuntimeError('legacy')
                            _pd = pbcodec.encode('protocal.cs.PlayerData', _data)
                            pb5 = encode_scentergame(_pd, pid, float(now),
                                                     req_seq=(LAST_REQ.get('seq') or 1),
                                                     ntf_seq=0,
                                                     token=('%016x' % int(pid)).encode())
                            print('[replay] 5001 手写编码: PlayerData=%d 总长=%d (fixed32 time/time_msec)'
                                  % (len(_pd), len(pb5)), flush=True)
                        except Exception as _e89:
                            print('[replay] 5001 手写编码回退 pbcodec: %s' % str(_e89)[:60], flush=True)
                            pb5 = pbcodec.encode(k5, {'data': _data, 'reconnect': False,
                                                      'time_zone': 8, 'time': now, 'time_msec': 0,
                                                      'player_id': pid, 'server_token': 'local-token',
                                                      'ntf_seq': 1, 'req_seq': 1, 'line_id': 1,
                                                      'server_id': 'local', 'node_id': 'node1',
                                                      'global_zone_id': 1})
                        # [DEBUG] 打印 5001 明文首 64 字节，验证 data(tag1) 是否存在
                        print('[debug5001] len=%d head=%s' % (len(pb5), pb5[:64].hex()), flush=True)
                        print('[debug5001] has tag1(data)=%s tag2(reconnect)=%s' % (
                              pb5[:1] == b'\x0a', b'\x10' in pb5[:200]), flush=True)
                        fr = gate_crypto.gcm_seal(5001, pb5, mat, 0, 4, pid, sig=_c2s_sig(raw))
                        self.send_payload(addr, p, fr)
                        # [FIX-98] 官方登录阶段就发 10006（属性），且早于 9100/9103；
                        #   C# 的 CheckHeroData 是按真实 GUID 在「地图实体装配之前」缓存的。
                        #   这里 5001 应答后立刻补一条，把属性塞进缓存。
                        try:
                            _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
                            _mh0 = next((h for h in _data['heros_info']['heros'] if int(h.get('guid') or 0) == int(_main_guid)), None)
                            _pb6 = pbcodec.encode(
                                _k6, content.hero_attr_sync_one(_main_guid, playerpack.MAIN_HERO_CONF, hero=_mh0,
                                                                soulessences=_se_init, ornaments=_orn_init))
                            self.send_push(addr, p, 10006, _pb6)
                            if _env_on('AZUR_EQUIPMENT', '1'):
                                self.send_push(addr, p, 6031, _ornament_sync_pb(pid, ornaments=_orn_init, full=True))
                            print('[replay] 5001 后立刻补 10006 英雄属性 %d B（早于 9103）' % len(_pb6), flush=True)
                        except Exception as _e6:
                            print('[replay] 5001 后补 10006 失败 %s' % str(_e6)[:60], flush=True)
                        # [R14/R31] 对齐官服抓包 L45-L64 与 LurukaPS game.js:2600-2620：
                        #   在 5001 后、9100 前推送外观与载具同步（9790/9813/9815/11901/6549/6592），走 seq=0 push。
                        #   [R31 关键修补] 11901 改用 _ensure_heroes(pid) + unlocked_cosmetics['39']（此前用 playerpack.hero_list
                        #   仅下发 199001 单英雄，缺失 108001 等全部角色皮肤导致「来自星海的礼赠」3D 展示页初始化异常黑屏！）
                        try:
                            _k9790 = (schema.DISPATCH.get(9790) or {}).get('rsp_key')
                            if _k9790:
                                _pb9790 = pbcodec.encode(_k9790, profile_social_sys.all_clothes_unlock_payload(WORLD_STATE))
                                self.send_push(addr, p, 9790, _pb9790)
                            _pb9813 = pbcodec.encode('protocal.cs.PresetWardrobeInfo',
                                                     profile_social_sys.preset_wardrobe_sync_payload(WORLD_STATE))
                            self.send_push(addr, p, 9813, _pb9813)
                            _pb9815 = pbcodec.encode('protocal.cs.PresetClothesInfo',
                                                     profile_social_sys.preset_clothes_sync_payload(WORLD_STATE))
                            self.send_push(addr, p, 9815, _pb9815)
                            _k11901 = (schema.DISPATCH.get(11901) or {}).get('rsp_key')
                            if _k11901:
                                _pb11901 = pbcodec.encode(_k11901, shop_mail_sys.hero_skins_sync_payload(
                                    WORLD_STATE, heroes=_ensure_heroes(pid)))
                                self.send_push(addr, p, 11901, _pb11901)
                            _pb6549 = pbcodec.encode('protocal.cs.SCPetSkinInfoSync',
                                                     shop_mail_sys.pet_skins_sync_payload(WORLD_STATE))
                            self.send_push(addr, p, 6549, _pb6549)
                            _pb6592 = pbcodec.encode('protocal.cs.SCVehicleDataSync',
                                                     shop_mail_sys.vehicle_sync_payload(WORLD_STATE))
                            self.send_push(addr, p, 6592, _pb6592)
                            _vattr = shop_mail_sys.vehicle_attr_sync_payload(WORLD_STATE)
                            if _vattr:
                                self.send_push(addr, p, 10006, pbcodec.encode('protocal.cs.SCHeroAttrInfoSync', _vattr))
                            print('[replay] 5001 后外观+载具已推: 9790/9813/9815(%dB)/11901/6549/6592' % len(_pb9815), flush=True)
                        except Exception as _eapp:
                            print('[replay] 5001 后外观四件套失败 %s' % str(_eapp)[:60], flush=True)
                        print('[replay] 候选 #%d/%d: %s' % (idx + 1, len(cands), nm), flush=True)
                        # ===== A 类纯推送（AZUR_PUSH_ALL=N 控制推前 N 条）=====
                        _pn = int(os.environ.get('AZUR_PUSH_ALL', '0') or '0')
                        if _pn > 0:
                            _built = pushpack.build_all(limit=_pn)
                            for _m, _pl in [(x[0], x[1]) for x in _built]:
                                try:
                                    self.send_payload(addr, p, seal_reply(_m, _pl, pid))
                                    seq_s2c += 1
                                except Exception:
                                    pass
                            print('[replay] A 类批量推送: %d 条' % len(_built), flush=True)
                        # ===== 登录推送包：按真服顺序一次推 36 条初始同步 =====
                        if LOGIN_PUSH_ENABLE:
                            _lp = 0
                            _lseq = int(os.environ.get('AZUR_SEQ3', '40')) + 3
                            _items = loginpack.build_all()
                            print('[replay] loginpack 模块=%s 条数=%d 样例=%s' % (
                                  getattr(loginpack, '__file__', '?'), len(_items),
                                  [(m, len(p)) for m, p, _r in _items[:5]]), flush=True)
                            for _lm, _lpb, _lreal in _items:
                                _ratio = float(os.environ.get('AZUR_LOGIN_MINRATIO', '0.6'))
                                if LOGIN_PUSH_IDS is not None and _lm not in LOGIN_PUSH_IDS:
                                    continue
                                if not _lpb or len(_lpb) < _lreal * _ratio:
                                    continue
                                try:
                                    self.send_payload(addr, p, seal_reply(_lm, _lpb, pid))
                                    _lseq += 1
                                    _lp += 1
                                except Exception:
                                    pass
                            print('[replay] 登录推送包已发 %d 条' % _lp, flush=True)
                        # ===== 登录批次补齐（真服实测 46 条里 49~99B 的这批）=====
                        if os.environ.get('AZUR_LOGIN_BATCH', '0') == '1':
                            _batch = [10400, 6602, 10772, 9900, 9907, 9865, 6601,
                                      18000, 9126, 6518, 11450, 19003, 6229, 9147, 9909,
                                      6031, 6580, 5104, 9616, 11600, 9512, 19002, 9700,
                                      11025, 11260, 6102, 11255, 11880, 18045, 18050,
                                      11862, 10740, 11001, 9942, 9949, 9951, 9790, 9813,
                                      6565, 9810, 9970]
                            _lim = int(os.environ.get('AZUR_BATCH_LIMIT', '0') or '0')
                            if _lim > 0:
                                _batch = _batch[:_lim]
                            _bs = 4
                            for _bm in _batch:
                                try:
                                    _bk = (schema.DISPATCH.get(_bm) or {}).get('rsp_key')
                                    if not _bk:
                                        continue
                                    _gen = {10400: content.activity_sync, 6073: content.shop_list,
                                            9700: content.gacha_info, 10006: content.hero_attr_sync,
                                            6517: content.pet_info_sync,
                                            6102: content.home_sync}.get(_bm)
                                    _obj = _gen() if _gen else filler.default_for(_bk)
                                    _bp = pbcodec.encode(_bk, _obj)
                                    _bf = seal_reply(_bm, _bp, pid)
                                    self.send_payload(addr, p, _bf)
                                    _bs += 1
                                except Exception:
                                    pass
                            print('[replay] 登录批次补齐: 发出 %d 条小消息' % (_bs - 4), flush=True)
                        # 世界物体生成：用 worldmap_1001.json 的真实 spawner（1000000/400000）
                        try:
                            if os.environ.get('AZUR_WORLD_PUSH', '0') != '1':
                                raise RuntimeError('world push disabled')
                            import time as _tw2
                            _objs = [
                                {'agent_uid': 1000000, 'agent_type': 1, 'lv': 1,
                                 'obj': {'obj_id': 1000000}, 'is_client_create': False},
                                {'agent_uid': 400000, 'agent_type': 1, 'lv': 1,
                                 'obj': {'obj_id': 400000}, 'is_client_create': False},
                            ]
                            _k64 = (schema.DISPATCH.get(11064) or {}).get('rsp_key') or 'protocal.cs.SCBatchObjAppear'
                            _p64 = pbcodec.encode(_k64, {'obj': _objs})
                            _f64 = gate_crypto.gcm_seal(11064, _p64, mat, 1, 4, pid, sig=SIG)
                            if os.environ.get('AZUR_WORLD_EXTRA', '0') == '1':
                                self.send_payload(addr, p, _f64)
                            print('[replay] 11064 BatchObjAppear 2 个物体 %d B' % len(_p64), flush=True)

                            _k34 = (schema.DISPATCH.get(11234) or {}).get('rsp_key') or 'protocal.cs.SCTryCreateWorldObj'
                            _p34 = pbcodec.encode(_k34, {'objs': [
                                {'guid': 1000000, 'agent_uid': 1000000, 'is_new': True},
                                {'guid': 400000, 'agent_uid': 400000, 'is_new': True}]})
                            _f34 = gate_crypto.gcm_seal(11234, _p34, mat, 2, 5, pid, sig=SIG)
                            if os.environ.get('AZUR_WORLD_EXTRA', '0') == '1':
                                self.send_payload(addr, p, _f34)
                            print('[replay] 11234 TryCreateWorldObj 2 条 %d B' % len(_p34), flush=True)
                        except Exception as _e:
                            print('[replay] 世界物体消息构造失败 %s' % str(_e)[:70], flush=True)
                        # 序章引导第一步（真服进世界前必发 SCGuideUpdate）
                        try:
                            _kg = (schema.DISPATCH.get(6701) or {}).get('rsp_key') or 'protocal.cs.SCGuideUpdate'
                            _pg = pbcodec.encode(_kg, {'id': 1001, 'sub_id': 1, 'complete': False})
                            _fg = gate_crypto.gcm_seal(6701, _pg, mat, 1, 4, pid, sig=SIG)
                            if os.environ.get('AZUR_WORLD_EXTRA', '0') == '1':
                                self.send_payload(addr, p, _fg)
                            print('[replay] 6701 GuideUpdate id=1001 sub=1 %d B' % len(_pg), flush=True)
                        except Exception as _e:
                            print('[replay] 6701 构造失败 %s' % str(_e)[:60], flush=True)
                        # ===== 顺序反转实验：登录后只主动发一条 9103(cmd=256) 换图命令 =====
                        if os.environ.get('AZUR_PROACTIVE_NOTIFY', '0') == '1':
                            try:
                                _k3 = (schema.DISPATCH.get(9103) or {}).get('rsp_key')
                                _me = {'player_id': pid, 'status': 0, 'host': True,
                                       'name': b'Tester',
                                       'move': [{'pos': {'x': -75120, 'y': 24940, 'z': 27400},
                                                 'angle': 0, 'area_id': 1, 'move_status': 1}],
                                       'group': {'heros': [107001], 'hero_mid': [107001]}}
                                _mi = {'map_id': 100, 'exist': True, 'area_id': 1, 'area_line': 1,
                                       'players': [_me], 'default_objs': [], 'del_objs': []}
                                # cmd=43 = WMCT_RETRACT（Lua ProtoEnum.lua 确认，触发 ClientTransferStartFlow）
                                _pb3 = pbcodec.encode(_k3, {'cmd': 43, 'notify_id': 1, 'map_id': 100,
                                                            'player_id': pid, 'area_id': 1,
                                                            'area_line': 1, 'map_info': _mi})
                                _seq3 = int(os.environ.get('AZUR_SEQ3', '40'))
                                self.send_payload(addr, p, seal_reply(9103, _pb3, pid))
                                print('[replay] 主动发 9103(cmd=43 WMCT_RETRACT) 转场命令 %d B' % len(_pb3), flush=True)
                                try:
                                    _k4b = (schema.DISPATCH.get(9104) or {}).get('rsp_key')
                                    _k5b = (schema.DISPATCH.get(9105) or {}).get('rsp_key')
                                    _mi4 = {'map_id': 100, 'exist': True, 'area_id': 1, 'area_line': 1,
                                            'players': [_me], 'default_objs': [], 'del_objs': []}
                                    _pb4b = pbcodec.encode(_k4b, _mi4)
                                    _pb5b = pbcodec.encode(_k5b, {'values': [100]})
                                    _s2 = int(os.environ.get('AZUR_SEQ3', '40'))
                                    self.send_payload(addr, p, seal_reply(9104, _pb4b, pid))
                                    self.send_payload(addr, p, seal_reply(9105, _pb5b, pid))
                                    print('[replay] 主动推 9104 %d B + 9105 %d B' % (len(_pb4b), len(_pb5b)), flush=True)
                                except Exception as _e45:
                                    print('[replay] 主动 9104/9105 失败 %s' % str(_e45)[:60], flush=True)
                            except Exception as _e3:
                                print('[replay] 主动 9103 失败 %s' % str(_e3)[:60], flush=True)
                        # 主动推世界（默认关闭：客户端本应先发 9100，再由我们应答）
                        try:
                            import time as _tw
                            _now_w = int(_tw.time())
                            _dchk = dict(_data)
                            print('[diag] _data keys=%s heros[0] keys=%s' % (
                                  sorted(_dchk.keys()),
                                  sorted(_dchk.get('heros_info',{}).get('heros',[{}])[0].keys())), flush=True)
                            _arr = [(5008, pbcodec.encode((schema.DISPATCH.get(5008) or {}).get('rsp_key'),
                                                          _dchk))]
                            _wm = {'creator_id': 0, 'map_id': 100, 'exist': True, 'area_id': 1,
                                   'area_line': 1,
                                   'players': [{'player_id': pid, 'name': b'Tester', 'lv': 1, 'sex': 1,
                                                'guid': 0,
                                                'group': {'heros': [107001], 'control': 107001,
                                                          'hero_mid': [107001]},
                                                'move': [{'pos': {'x': -75120, 'y': 24940, 'z': 27400},
                                                          'move_status': 0, 'angle': 60170, 'is_ground': 1}]}],
                                   'objs': [{'obj_id': 400000, 'active': True,
                                             'pos': {'x': -75120, 'y': 24940, 'z': 27400}}],
                                   'campaign_start': {'group_id': 1, 'difficulty': 1},
                                   'default_objs': [], 'del_objs': []}
                            _arr.append((9104, pbcodec.encode((schema.DISPATCH.get(9104) or {}).get('rsp_key'), _wm)))
                            _ntf = {'cmd': 0, 'creator_id': 0, 'map_id': 100, 'notify_id': 1,
                                    'player_id': pid, 'map_info': _wm, 'zone_id': 1,
                                    'area_id': 1, 'area_line': 1}
                            _arr.append((9103, pbcodec.encode((schema.DISPATCH.get(9103) or {}).get('rsp_key'), _ntf)))
                            _wseq = 2
                            for _m, _pb in (_arr if os.environ.get('AZUR_PROACTIVE', '0') == '1' else []):
                                _frw = seal_reply(_m, _pb, pid)
                                self.send_payload(addr, p, _frw)
                                _wseq += 1
                            print('[replay] 主动推世界: 5008+9104+9103(cmd=0) 共 3 条', flush=True)
                        except Exception as _e:
                            print('[replay] 主动推世界失败 %s' % str(_e)[:70], flush=True)
                        # ===== 加密批量推送（真服顺序，跳过 5014）=====
                        # 真服 5001 之后第一条就是 9871（GM 系统开关同步）
                        try:
                            _k71 = (schema.DISPATCH.get(9871) or {}).get('rsp_key') or 'protocal.cs.SCProtoGMSystemCloseSync'
                            # [FIX-15] 官服 9871 = 651 字节的系统表，不是空表。
                            #   空表容易被客户端理解成「没有数据」而不是「全部开启」。
                            # AZUR_9871_MODE=empty 可退回空表（万一客户端表现变差）
                            _m71 = os.environ.get('AZUR_9871_MODE', 'list')
                            _obj71 = content.system_close_sync() if _m71 != 'empty' else {'syslist': []}
                            _pb71 = pbcodec.encode(_k71, _obj71)
                            _fr71 = gate_crypto.gcm_seal(9871, _pb71, mat, 0, 3, pid, sig=SIG)
                            if os.environ.get('AZUR_PUSH_EXTRA', '1') == '1':
                                self.send_payload(addr, p, _fr71)
                            print('[replay] 追加 9871 GM 系统同步 %d B（官服 602B）' % len(_pb71), flush=True)
                        except Exception as _e:
                            print('[replay] 9871 构造失败 %s' % str(_e)[:60], flush=True)
                        # 真服 5001 之后紧随的公共消息（世界时间/卡池开放时间窗 90..94）
                        try:
                            import time as _t6
                            _now6 = int(_t6.time())
                            _k5200 = (schema.DISPATCH.get(5200) or {}).get('rsp_key') or 'protocal.cs.CommonTimeConf'
                            _gp5200 = gacha_sys.common_time_conf_payload(_now6) if _env_on('AZUR_GACHA', '1') else None
                            _obj5200 = shop_mail_sys.unified_common_time_conf_payload(_now6, gacha_payload=_gp5200)
                            _pb600 = pbcodec.encode(_k5200, _obj5200)
                            _fr6 = gate_crypto.gcm_seal(5200, _pb600, mat, 1, 4, pid, sig=SIG)
                            if os.environ.get('AZUR_PUSH_EXTRA', '0') == '1':
                                self.send_payload(addr, p, _fr6)
                            print('[replay] 追加 5200 CommonTimeConf %d B' % len(_pb600), flush=True)
                        except Exception as _e:
                            print('[replay] 5200 构造失败 %s' % str(_e)[:60], flush=True)
                        _bmode = os.environ.get('AZUR_BURST', '0')
                        if _bmode != '0':
                            _seq = 0
                            if _bmode == 'min':
                                _ord = [{'id': 5011}, {'id': 5015}, {'id': 5008}]
                            else:
                                _ord = json.load(open(os.path.join(ROOT, 'out', 's2c_order.json'), encoding='utf-8'))
                            # [FIX-74b] 数字 = 只发前 N 条（保守验证用），内容仍走 loginpack 真表
                            _use_real = (_bmode == 'real') or _bmode.isdigit()
                            if _bmode.isdigit():
                                _ord = _ord[:int(_bmode)]
                            if os.environ.get('AZUR_SKIP5', '1') == '1':
                                _ord = [o for o in _ord if o['flag'] != 5]
                            _tk = int(os.environ.get('AZUR_TRICKLE', '0') or '0')
                            for _it in _ord:
                                _m = _it['id']
                                if _m == 5014:
                                    continue
                                _pb = b''
                                _k = (schema.DISPATCH.get(_m) or {}).get('rsp_key')
                                _o = {}
                                if _m == 5011:
                                    _o = p5011(pid, now)
                                elif _m == 5015:
                                    _o = {'enter_type': 1}
                                elif _m == 5008:
                                    _o = playerpack.player_data(pid, name=b'Tester',
                                                                sex=2, now=int(now))
                                # [FIX-74] AZUR_BURST=2 时用 loginpack 按真表造内容，
                                #   而不是发空对象。AZUR_BURST=1 那版把 135 条几乎全是空包
                                #   一口气灌进去，客户端直接进不去世界了。
                                if _use_real:
                                    try:
                                        _pb = loginpack.build_for(_m)
                                    except Exception:
                                        _pb = b''
                                elif _k:
                                    try:
                                        _pb = pbcodec.encode(_k, _o)
                                    except Exception:
                                        _pb = b''
                                _fr = seal_reply(_m, _pb, pid)
                                self.send_payload(addr, p, _fr)
                                _seq += 1
                                if _tk > 0:
                                    time.sleep(_tk / 1000.0)
                            print('[replay] 加密批量推送完成: %d 条（含 5011/5015 真实字段）' % _seq, flush=True)
                    except Exception as e:
                        import traceback as _tb
                        print('[replay] 推送失败: %s' % str(e)[:90], flush=True)
                        print('[replay] TRACE: %s' % _tb.format_exc()[-600:], flush=True)

    HANDSHAKE = (5014, 5011, 5015, 10701, 11450, 9147, 9900, 9907)

    def send_push(self, addr, p, mid, pb_out):
        """[P0-1] 推一条 S2C 帧：seq=0，pushSeq 单调递增。

        官服实测（docs/131 §0）：进场批次是 C2S 9100 之后 29ms 起的一串 push，
        形状 seq:0 + pushSeq 117,118,119…（登录阶段已推过 116 条，编号接着走）。
        起点用 AZUR_PUSH_SEQ_START（默认 117），计数器挂在 peer 上，重登不复位。
        """
        pid = int(os.environ.get('AZUR_PID', '1737186388'))
        n = p.get('push_seq')
        if n is None:
            n = int(os.environ.get('AZUR_PUSH_SEQ_START', '117') or 117)
        p['push_seq'] = n + 1
        fr = seal_push(mid, pb_out, pid, n)
        self.send_payload(addr, p, fr)
        self.served[mid] += 1
        print('[push] #%d id=%d len=%d' % (n, mid, len(pb_out)), flush=True)
        return n

    def _acedata_payloads(self):
        """[P0-1d] 从重放样本库取 10902/10901 的明文 payload。

        官服实测（timeline.csv，t=129.9ms，紧跟 S2C 5001）：
            先由服务端推 S2C 10902(315B) + S2C 10901(531/162/417B)，
            客户端才在 t=950.2ms 发出 C2S 10904(51B) + 2×C2S 10900。
        我们从来没推过这三条 → 客户端从不发 10900（官服 127 次，我们 0 次）。
        样本库里的这三条来自 CBT3 flag=0 抓包（明文体），去掉 25 字节头 + 解弱 XOR 即可复用。
        """
        out = []
        for hid, want in ((10902, 1), (10901, 3)):
            for hx in self.lib.get(hid, [])[:want]:
                try:
                    total = int.from_bytes(hx[0:4], 'big')
                    plain = _weak_from7(hx, total)
                    out.append((hid, bytes(plain[HEADER_LEN:])))
                except Exception as _e:
                    print('[ace] 取样本 %d 失败 %s' % (hid, str(_e)[:40]), flush=True)
        return out

    def _schedule_acedata(self, addr, p, pid):
        """[P0-1d] 登录应答之后，按官服时序推 AceData 引导（AZUR_ACEDATA=1 才开）。"""
        if not _env_on('AZUR_ACEDATA'):
            return
        seq = self._acedata_payloads()
        if not seq:
            print('[ace] 样本库里没有 10902/10901，跳过', flush=True)
            return
        for i, (mid, pl) in enumerate(seq):
            self.schedule(0.02 + 0.01 * i,
                          (lambda a=addr, pp=p, m=mid, b=pl: self.send_push(a, pp, m, b)))
        print('[ace] AceData 引导已排程 %s（官服：10902 先、10901×3 后，全部早于 9100）'
              % [(m, len(b)) for m, b in seq], flush=True)

    def _after_9100(self, addr, p, pid):
        """[P0-1] 9100 之后的两件事：拨出暂存的进场批次、登记周期同步。"""
        global ENTRY_PUSH
        batch = ENTRY_PUSH
        ENTRY_PUSH = []
        if batch:
            gap = int(os.environ.get('AZUR_PUSH_GAP_MS', '2') or 2) / 1000.0
            for _i, (_m, _pb) in enumerate(batch):
                self.schedule(gap * _i,
                              (lambda a=addr, pp=p, m=_m, b=_pb: self.send_push(a, pp, m, b)))
            print('[push] entry %d 帧已排程 gap=%dms seq=0 pushSeq自%s id=%s'
                  % (len(batch), int(gap * 1000),
                     os.environ.get('AZUR_PUSH_SEQ_START', '117'), [_m for _m, _ in batch]), flush=True)
        try:
            # [R13/R32] 同步全量已解锁主角服装(9790)，配合 clothes_info 修编队页 avatarData nil 并保留全装扮解锁
            _k_cl = (schema.DISPATCH.get(9790) or {}).get('rsp_key')
            if _k_cl:
                _pb_cl = pbcodec.encode(_k_cl, profile_social_sys.all_clothes_unlock_payload(WORLD_STATE))
                self.schedule(0.15, (lambda a=addr, pp=p, b=_pb_cl: self.send_push(a, pp, 9790, b)))
            # [R13] 给其余已拥有英雄分帧推送 10006（每帧 1 英雄 ~1.2KB，间隔 15ms），
            #   修角色面板点第 2 个头像时 heroTotalProperty.lua:465 读不到属性报 nil 导致面板锁死。
            if _env_on('AZUR_ALL_HERO_ATTRS', '1'):
                _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
                _mguid = playerpack.main_guid(pid)
                _heroes = _ensure_heroes(pid)
                _souls = _ensure_soulessences(pid)
                _orns = _ensure_ornaments(pid)
                _others = [h for h in _heroes if int(h.get('guid') or 0) != int(_mguid)]
                if _k6 and _others:
                    for _idx, _h in enumerate(_others):
                        _pb6 = pbcodec.encode(
                            _k6, content.hero_attr_sync_one(
                                _h['guid'], _h['conf_id'], hero=_h,
                                soulessences=_souls, ornaments=_orns))
                        self.schedule(0.20 + 0.015 * _idx,
                                      (lambda a=addr, pp=p, b=_pb6: self.send_push(a, pp, 10006, b)))
                    print('[push] 全量英雄 10006 已排程 %d 个（起于 +200ms, 间隔 15ms）' % len(_others), flush=True)
            # [R15] 给初始奇波分帧推送 10006 (type=2) + 10009 (sp=100)，确保奇波面板/编队/出战全量就绪
            if _env_on('AZUR_STARTER_PETS', '1'):
                _k6 = (schema.DISPATCH.get(10006) or {}).get('rsp_key')
                _k9 = (schema.DISPATCH.get(10009) or {}).get('rsp_key')
                _pets = _ensure_pets(pid)
                _heroes = _ensure_heroes(pid)
                _hmap = {int(h['guid']): h for h in _heroes}
                _base_t = 0.20 + 0.015 * max(len(_heroes), 1) + 0.05
                if _k6 and _pets:
                    for _pidx, _pet in enumerate(_pets):
                        _oh = _hmap.get(int(_pet.get('hero_id') or 0))
                        _ha = content.hero_base_attrs(_oh['conf_id'], _oh.get('hero_lv', 1)) if _oh else None
                        _pb_p6 = pbcodec.encode(_k6, content.pet_attr_sync_one(_pet, _ha))
                        self.schedule(_base_t + 0.015 * _pidx,
                                      (lambda a=addr, pp=p, b=_pb_p6: self.send_push(a, pp, 10006, b)))
                    if _k9:
                        _pb_p9 = pbcodec.encode(_k9, {'infos': [
                            {'uuid': int(pt['guid']), 'sp': 100, 'reason': 1} for pt in _pets
                        ]})
                        self.schedule(_base_t + 0.015 * len(_pets),
                                      (lambda a=addr, pp=p, b=_pb_p9: self.send_push(a, pp, 10009, b)))
                    print('[push] 初始奇波 10006+10009 已排程 %d 只（起于 +%.0fms）'
                          % (len(_pets), _base_t * 1000), flush=True)
        except Exception as _eha:
            print('[push] 全量英雄 10006 排程失败 %s' % str(_eha)[:60], flush=True)
        try:
            self._start_beat(addr, p, pid)
        except Exception as _eb:
            print('[replay] 周期同步启动失败 %s' % str(_eb)[:60], flush=True)

    def send_payload(self, addr, p, payload):
        # ===== 全局闸门：客户端发出 9100 之前，只允许 1001/5014/5001/503/504 出站 =====
        try:
            _gmid = int.from_bytes(payload[5:7], 'big')
            # [FIX-14] 白名单扩展到官服实测的整段登录序列（prelogin.allow_set()）。
            #   之前只放 1001/5011/5014/5015/5001/503/504，导致 loginpack 的 36 条
            #   初始同步全被拦掉 —— 这正是 myPlayerData / 各 Store 建不出来的原因。
            if not SESSION.get('enter9100_seen') and _gmid not in _GATE_BASE:
                print('[gate] 拦截出站 id=%d（客户端尚未发 9100）' % _gmid, flush=True)
                return
        except Exception:
            pass
        try:
            _mid = int.from_bytes(payload[5:7], 'big')
            print('[S2C] %.3f %s id=%d len=%d' % (time.time(), addr[1], _mid, len(payload)), flush=True)
        except Exception:
            pass
        # 注意：抓包实测 S2C 方向没有 8 字节前缀（只有 C2S 有），所以回包不加前缀
        # [FIX-86] 大消息告警：worldmap_100 有 8974 行，一次性塞进一条 9103 会造成
        #   上百个分片，客户端窗口/我们的 MSS 都吃不消，必须分批。
        if len(payload) > 32768 and not p.get('big_warned'):
            p['big_warned'] = 1
            print('[replay] ⚠ 单条消息 %d 字节（id=%s），分片数 %d —— 建议把世界物体分批下发'
                  % (len(payload), int.from_bytes(payload[5:7], 'big'),
                     (len(payload) + MSS - 1) // MSS), flush=True)
        p['last_s2c'] = time.time()          # [R0-stability] 空闲保活用它判断"真的没东西发了"
        for seg in p['kcp'].send_fragmented(payload, MSS):
            self.sock.sendto(seg, addr)

    def on_message(self, addr, p, mid, flag, raw):
        # [FIX-60] 心跳登记不能只挂在 9100 上。实测重连后客户端只发 1001/5001、
        #   不再发 9100，于是新 peer 从头到尾没有任何主动推送；旧 peer 的 6102
        #   还在往死地址发（DIAG-1：旧 peer una 一路涨到 93，新 peer 只到 6）。
        #   客户端 10 秒收不到东西 -> OnConnectBreak -> 再重连 -> 死循环。
        if mid in (5001, 9100):
            try:
                self._start_beat(addr, p, int(os.environ.get('AZUR_PID', '1737186388')))
            except Exception:
                pass
        self.log.append({'ts': time.time(), 'addr': str(addr), 'id': mid, 'flag': flag, 'len': len(raw)})
        _pt = None
        if (flag & 4) and SESSION.get('c2s'):
            pt = gcm_open(raw, SESSION['c2s'])
            if pt is not None and (flag & 1):
                try:
                    _raw_lz4_len = len(pt)
                    pt = decompress_lz4(pt)
                    print('[replay] id=%d flag=%d LZ4 解压成功 %dB -> %dB' % (mid, flag, _raw_lz4_len, len(pt)), flush=True)
                except Exception as _elz:
                    print('[replay] id=%d flag=%d LZ4 解压失败: %s' % (mid, flag, str(_elz)[:60]), flush=True)
                    pt = None
            _pt = pt
            if pt is None:
                print('[replay] id=%d flag=%d 尝试解密 c2s 失败' % (mid, flag), flush=True)
            else:
                print('[replay] id=%d flag=%d 解密 c2s 成功 len=%d head=%s' % (mid, flag, len(pt), pt[:16].hex()), flush=True)
                try:
                    _walk = pb_walk(pt)
                    print('[DUMP_REQ] id=%d len=%d hex=%s' % (mid, len(pt), pt.hex()), flush=True)
                    if _walk:
                        print('[DUMP_REQ] id=%d 字段=%s' % (mid, str(_walk)[:400]), flush=True)
                except Exception as _e:
                    print('[DUMP_REQ] id=%d 解析失败 %s' % (mid, str(_e)[:60]), flush=True)
        print('[C2S] %.3f id=%-6d flag=%d len=%d' % (time.time(), mid, flag, len(raw)), flush=True)
        if mid == 1001:
            print('===== 新登录尝试 @%.3f =====' % time.time(), flush=True)
        # 世界层：已解密请求 → 业务应答 → 加密回包
        if _pt is not None:
            try:
                _inner = build_app(mid, _pt, 0)
            except Exception:
                _inner = raw
            _pid = int(os.environ.get('AZUR_PID', '1737186388'))
            wr = world_reply(mid, _inner, _pid)
            # [FIX-104] 归一化：world_reply 历史上有的分支直接返回 protobuf bytes，
            #   有的返回单个 (mid, pb) 元组 —— 直接 for 解包会抛
            #   TypeError: cannot unpack non-iterable int object（18030/18032 就是这样挂的）
            # [FIX-113] 归一化本身也变成开关：AZUR_REPLY_NORM=0 时恢复 12-06 的旧行为
            #   （world_reply 返回 bytes 就当作异常、不回包），用于二分是否是它让客户端重连。
            if _env_on('AZUR_REPLY_NORM', '0'):
                if isinstance(wr, (bytes, bytearray)):
                    wr = [(mid, bytes(wr))]
                elif isinstance(wr, tuple) and len(wr) == 2 and isinstance(wr[0], int):
                    wr = [wr]
                elif not wr:
                    wr = []
            else:
                if not isinstance(wr, list):
                    wr = []
            # [P0-1] 9100 的处理放在应答循环之前：push 模式下 wr 可能是空的（不回 9100），
            #   但批次与周期同步照样要起来。
            if mid == 9100:
                self._after_9100(addr, p, _pid)
                if not wr and os.environ.get('AZUR_ENTRY_MODE', 'reply') == 'push':
                    # push + 9100_REPLY=none 时不落入末尾兜底回空 9100
                    return
            if wr:
                for rsp_mid, pb_out in wr:
                    if rsp_mid == mid:
                        fr = seal_reply(rsp_mid, pb_out, _pid)
                        self.send_payload(addr, p, fr)
                        self.served[rsp_mid] += 1
                        print('[replay] %s id=%d → 加密应答 id=%d len=%d' % (addr, mid, rsp_mid, len(pb_out)), flush=True)
                    else:
                        # [R21] 官服抓包铁证：所有非同 mid 的伴随通知/同步帧（5008/10006/10009/10706/11063/11067/11031 等）
                        #   一律走 seq=0 + pushSeq 递增；只有 rsp_mid==mid 的直回才回显客户端请求的 seqNo。
                        self.send_push(addr, p, rsp_mid, pb_out)
                    if mid != 10705:
                        time.sleep(0.005)
                # [FIX-36] 周期同步已挪到 _after_9100()（push 模式下 wr 为空也要注册）
                return
            if mid in NO_EMPTY_REPLY_IDS:
                print('[replay] %s id=%-6d 官服无同id回包 → 静默' % (addr, mid), flush=True)
                return
        # 握手侦察模式：1001/5001 只记录不回复
        if mid == 5001:
            dump_handshake(mid, raw, 'entergame')
            if os.environ.get('AZUR_HS_PROBE') == '1':
                return
            # 回落：把 5001 当成握手请求，回 5014（v1 方案）
        if mid == 1001:
            _g = globals()
            _g['ADV_ON_LOGIN'] = _g.get('ADV_ON_LOGIN', 0) + 1
            VARIANT_IDX[0] = _g['ADV_ON_LOGIN'] - 1
            print('[replay] 第 %d 次登录尝试 → 候选 #%d' % (_g['ADV_ON_LOGIN'], VARIANT_IDX[0] % 12 + 1), flush=True)
            dump_handshake(mid, raw, 'login')
            if os.environ.get('AZUR_LOGIN_REPLY', '1') == '1':
                req = decode_req(1001, raw) or {}
                k = (schema.DISPATCH.get(1001) or {}).get('rsp_key')
                if k:
                    pid = int(os.environ.get('AZUR_PID', '1737186388'))
                    # guid 用真实账号 pid 试：客户端报过 "invalid SCLogin guid=1"
                    obj = {'open_id': req.get('open_id', '100000001'), 'pid': pid,
                           'server_token': req.get('server_token') or 'local-token',
                           'guid': pid, 'sign': SIG}
                    return build_app(1001, pbcodec.encode(k, obj), 0, push_seq=1)
            return
        # 1001 CSLogin → 合成 SCLogin（抓包里没有 S2C 1001，必须自己造）
        if mid == 1001:
            req = decode_req(1001, raw)
            open_id = (req or {}).get('open_id', 'local')
            pid = 10001
            rsp_key = (schema.DISPATCH.get(1001) or {}).get('rsp_key')
            # 只回 SCLogin。5014 必须等客户端先发 hello 再回，否则客户端报
            # "Gate ECDH Token arrived without a hello"
            if rsp_key:
                obj = {'open_id': open_id, 'pid': pid, 'server_token': 'local-token', 'guid': 1, 'sign': 0}
                self.send_payload(addr, p, build_app(1001, pbcodec.encode(rsp_key, obj), 0))
                self.served[1001] += 1
                print('[replay] %s id=1001 → 合成 SCLogin pid=%d open_id=%s' % (addr, pid, open_id), flush=True)
            return
        # 登录：按抓包顺序批量回放握手链（默认关闭，见 AUTO_HANDSHAKE）
        if AUTO_HANDSHAKE and mid == 1001 and not p.get('handshake_done'):
            p['handshake_done'] = True
            sent = []
            for hid in self.HANDSHAKE:
                for sample in self.lib.get(hid, [])[:1]:
                    self.send_payload(addr, p, sample)
                    self.served[hid] += 1
                    sent.append(hid)
            print('[replay] %s 握手链回放: %s' % (addr, sent), flush=True)
            return
        # [P0-1b] 官服不回包的 id：我们也闭嘴（不发送任何帧）
        if mid in SILENT_IDS:
            print('[replay] %s id=%-6d 官服不回包 → 静默' % (addr, mid), flush=True)
            return
        # 关键消息优先合成（比回放旧样本更可靠：字段自洽）
        syn = synth_reply(mid, raw)
        if syn is not None:
            self.send_payload(addr, p, syn)
            self.served[mid] += 1
            print('[replay] %s id=%-6d → 合成应答' % (addr, mid), flush=True)
            if mid == 5001:
                # [P0-1d] AceData 引导必须紧跟 5001（官服 t=129.9ms，客户端 t=950.2ms 才发 10904/10900）
                self._schedule_acedata(addr, p, int(os.environ.get('AZUR_PID', '1737186388')))
            return
        if flag & 8 or (flag & 4):
            _pid3 = int(os.environ.get('AZUR_PID', '1737186388'))
            fr = seal_reply(mid, b'', _pid3)
            self.send_payload(addr, p, fr)
            self.served[mid] += 1
            print('[replay] %s id=%-6d 加密空应答（不回放旧样本）' % (addr, mid), flush=True)
            return
        outs = self.lib.get(mid)
        if not outs:
            self.miss[mid] += 1
            rsp_key = (schema.DISPATCH.get(mid) or {}).get('rsp_key')
            if rsp_key:
                payload = build_app(mid, b'', 0)
                self.send_payload(addr, p, payload)
                print('[replay] %s id=%-6d 无样本（累计 %d）→ 已回空 %s' % (addr, mid, self.miss[mid], rsp_key), flush=True)
            else:
                print('[replay] %s id=%d 无样本（累计 %d）且无 rsp schema，跳过' % (addr, mid, self.miss[mid]), flush=True)
            return
        payload = b''.join(outs[:1])   # 先回一条样本
        self.served[mid] += 1
        self.send_payload(addr, p, payload)
        print('[replay] %s id=%-6d <- 回放 %d 字节' % (addr, mid, len(payload)), flush=True)

if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 2001
    conv = int(sys.argv[2]) if len(sys.argv) > 2 else 1687949237
    ReplayServer(port=port, conv=conv).run()


