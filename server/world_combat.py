# -*- coding: utf-8 -*-
"""[R20] 大世界野怪、世界 BOSS、真实战斗与大世界小型副本(Playable)模块。

对齐 refs/LurukaPS-main：
  - world-object-aoi.js   : 11234 TryCreateWorldObj / 11237 TryDeleteWorldObj / 9170 ClientQueryObjInfo / 9199->9200 DynamicObjInfos
  - enemy-state.js        : worldmap_<map> (objectType=50 固定怪/世界BOSS + objectType=51 随机群落) & kind=7 Playable 敌群 解析与血量公式
  - handlers/combat.js    : 10705 BattleInfoReduce -> 10009 ObjBattleInfoSync + 10706 BattleInfoReduceNtf + 击杀掉落
  - handlers/playable-*   : 9136 WorldObjEnemyInfo / 9400 PlayableSync / 9403 Start / 9406 Step / 9404 Finish / 9405 Cancel / 9409 ScoreReward

关键线格式修正（对照 OB1.0 work/il2cpp_out/dump.cs）：
  1) ObjAppearData 在 proto_index.json 缺失 tag 2 (obj_type, enum FightObjType) -> 本模块按 dump.cs 手写编码 11063 SCObjAppear；
  2) SCClientQueryObjInfo.data_list 在 proto_index.json 为 UNRESOLVED_36752 -> 本模块按 dump.cs 手写编码 9170。
"""
import json
import math
import os
import random
import struct
import time

import content
import pbcodec

RESPAWN_SECONDS = 180

_WM_CACHE = {}
_SPAWNER_BY_ID = None
_WEG_BY_ID = None
_WEGR_BY_ID = None
_EP_BY_ID = None
_ENEMY_BY_ID = None
_UP_BY_ID = None
_TV_BY_ID = None
_WDOL_IDX = None
_DROP_BY_ID = None
_PLAYABLE_BY_ID = None
_PLAYABLE_ENEMIES_BY_ID = None
_BOSS_CHEST_BY_ID = None
_BOSS_CHEST_BY_OBJ = None
_DUNGEON_BY_ID = None
_MULTI_INDEX_BY_ID = None

# 对齐 LurukaPS world-object-aoi.js:203-213（只有带 WorldItemServerInstanceComponent 的 spawner 走 agent_type=8）
_ITEM_OVERRIDES = {601}
_OTHER_OVERRIDES = {
    50, 53, 51, 52, 12, 302, 74, 308, 307, 70, 71, 305, 301, 14, 310, 311, 251, 252, 253,
    110, 114, 112, 113, 111, 117, 118, 119, 120, 122, 123, 116, 19, 164, 36, 82, 500, 600,
}


def _ensure_tables():
    global _SPAWNER_BY_ID, _WEG_BY_ID, _WEGR_BY_ID, _EP_BY_ID, _ENEMY_BY_ID
    global _UP_BY_ID, _TV_BY_ID, _WDOL_IDX, _DROP_BY_ID, _PLAYABLE_BY_ID, _PLAYABLE_ENEMIES_BY_ID
    global _BOSS_CHEST_BY_ID, _BOSS_CHEST_BY_OBJ, _DUNGEON_BY_ID, _MULTI_INDEX_BY_ID
    if _SPAWNER_BY_ID is None:
        _SPAWNER_BY_ID = {int(r['id']): r for r in content.table('world_spawner') if isinstance(r, dict) and r.get('id') is not None}
    if _WEG_BY_ID is None:
        _WEG_BY_ID = {int(r['id']): r for r in content.table('world_enemy_group') if isinstance(r, dict) and r.get('id') is not None}
    if _WEGR_BY_ID is None:
        _WEGR_BY_ID = {int(r['id']): r for r in content.table('world_enemy_group_random') if isinstance(r, dict) and r.get('id') is not None}
    if _EP_BY_ID is None:
        _EP_BY_ID = {int(r['id']): r for r in content.table('enemy_pack') if isinstance(r, dict) and r.get('id') is not None}
    if _ENEMY_BY_ID is None:
        _ENEMY_BY_ID = {int(r['id']): r for r in content.table('enemy') if isinstance(r, dict) and r.get('id') is not None}
    if _UP_BY_ID is None:
        _UP_BY_ID = {int(r['id']): r for r in content.table('unit_property') if isinstance(r, dict) and r.get('id') is not None}
    if _TV_BY_ID is None:
        _TV_BY_ID = {int(r['id']): r for r in content.table('template_value') if isinstance(r, dict) and r.get('id') is not None}
    if _WDOL_IDX is None:
        _WDOL_IDX = {}
        for r in content.table('world_difficulty_obj_level'):
            if not isinstance(r, dict):
                continue
            key = (int(r.get('mapid') or 0), int(r.get('groupid') or 0), int(r.get('difficultLv') or 1))
            if key not in _WDOL_IDX:
                _WDOL_IDX[key] = int(r.get('monsterLevel') or 1)
    if _DROP_BY_ID is None:
        _DROP_BY_ID = {}
        for r in content.table('drop'):
            if isinstance(r, dict) and r.get('dropId') is not None:
                _DROP_BY_ID.setdefault(int(r['dropId']), []).append(r)
    if _PLAYABLE_BY_ID is None:
        _PLAYABLE_BY_ID = {int(r['id']): r for r in content.table('playable') if isinstance(r, dict) and r.get('id') is not None}
    if _PLAYABLE_ENEMIES_BY_ID is None:
        _PLAYABLE_ENEMIES_BY_ID = {}
        pe_path = os.path.join(content.ROOT, 'refs', 'LurukaPS-main', 'configs', 'playable-enemies.json')
        if os.path.exists(pe_path):
            try:
                with open(pe_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                for p in (data.get('playables') or []):
                    if isinstance(p, dict) and p.get('id') is not None:
                        _PLAYABLE_ENEMIES_BY_ID[int(p['id'])] = p
            except Exception as e:
                print('[world_combat] 读取 playable-enemies.json 失败: %s' % str(e)[:60], flush=True)
    if _BOSS_CHEST_BY_ID is None:
        _BOSS_CHEST_BY_ID = {}
        _BOSS_CHEST_BY_OBJ = {}
        for r in content.table('boss_first_chest_drop'):
            if not isinstance(r, dict) or r.get('id') is None:
                continue
            cid = int(r['id'])
            wf = str(r.get('WorldFilter') or '').split('|')
            if len(wf) == 2 and wf[0].strip().isdigit() and wf[1].strip().isdigit():
                mid_f, oid_f = int(wf[0]), int(wf[1])
                rule = {
                    'id': cid,
                    'map_id': mid_f,
                    'object_id': oid_f,
                    'drop': int(r.get('drop') or 0),
                    'spawnerid': int(r.get('spawnerid') or 0),
                    'rewardDisplay': str(r.get('rewardDisplay') or ''),
                }
                _BOSS_CHEST_BY_ID[cid] = rule
                _BOSS_CHEST_BY_OBJ[(mid_f, oid_f)] = rule
    if _DUNGEON_BY_ID is None:
        _DUNGEON_BY_ID = {int(r['id']): r for r in content.table('dungeon') if isinstance(r, dict) and r.get('id') is not None}
    if _MULTI_INDEX_BY_ID is None:
        _MULTI_INDEX_BY_ID = {int(r['id']): r for r in content.table('dungeon_multi_index') if isinstance(r, dict) and r.get('id') is not None}


def _worldmap_idx(map_id):
    mid = int(map_id or 100)
    if mid not in _WM_CACHE:
        _WM_CACHE[mid] = {
            int(r['id']): r for r in content.table('worldmap_%d' % mid)
            if isinstance(r, dict) and r.get('id') is not None
        }
    return _WM_CACHE[mid]


def decode_guid(guid):
    g = int(guid or 0)
    return {
        'guid': g,
        'kind': (g >> 56) & 0xFF,
        'slot': (g >> 32) & 0xFFFFFF,
        'obj_id': g & 0xFFFFFFFF,
    }


def is_world_item_spawner(spawner_id):
    _ensure_tables()
    sp = _SPAWNER_BY_ID.get(int(spawner_id or 0))
    if not sp:
        return False
    ot = int(sp.get('objectType') or 0)
    bt = int(sp.get('basicType') or 0)
    return (ot in _ITEM_OVERRIDES) or (ot not in _OTHER_OVERRIDES and bt == 2)


def _pick_random_group_id(ws, map_id, obj_id, random_id, min_slots=0):
    """对 objectType=51 随机生态群落，从 world_enemy_group_random 确定性/缓存抽取 group_id。
    若客户端请求的 slot 超出已缓存 group 的长度，自动切换为候选池中覆盖该 slot 的 group。
    """
    _ensure_tables()
    cache = ws.setdefault('random_enemy_groups', {})
    key = '%d:%d' % (int(map_id), int(obj_id))
    row = _WEGR_BY_ID.get(int(random_id or 0))
    if not row:
        return int(cache.get(key) or 0)
    pool_str = str(row.get('enemyGroupRandom') or '')
    if row.get('conditionCompleteEnemyGroup'):
        pool_str = pool_str + '|' + str(row.get('conditionCompleteEnemyGroup'))
    candidates = []
    seen_g = set()
    for part in pool_str.split('|'):
        part = part.strip()
        if '#' not in part:
            continue
        rhs = part.split('#', 1)[1]
        nums = [int(x) for x in rhs.split(',') if x.strip().isdigit()]
        for i in range(0, len(nums) - 1, 2):
            gid, weight = nums[i], nums[i + 1]
            if gid > 0 and weight > 0 and gid in _WEG_BY_ID and gid not in seen_g:
                seen_g.add(gid)
                grp = _WEG_BY_ID[gid]
                plen = len([x for x in str(grp.get('enemyList') or '').split('|') if x.strip().isdigit()])
                candidates.append((gid, weight, plen))
    if not candidates:
        return 0
    if key in cache:
        cg = cache[key]
        cgrp = _WEG_BY_ID.get(cg)
        clen = len([x for x in str((cgrp or {}).get('enemyList') or '').split('|') if x.strip().isdigit()])
        if clen > min_slots:
            return cg
    # 优先选覆盖 min_slots 且权重最高的候选组
    fit = [c for c in candidates if c[2] > min_slots]
    pool = fit if fit else candidates
    pool.sort(key=lambda x: (-x[1], -x[2], x[0]))
    gid = pool[0][0]
    cache[key] = gid
    return gid


def _f32(val):
    """对齐 C# / JS Math.fround 的单精度 float32 舍入。"""
    return struct.unpack('<f', struct.pack('<f', float(val)))[0]


def _active_dungeon_row(ws, map_id):
    _ensure_tables()
    run = ws.get('entrust_run') if isinstance(ws, dict) else None
    if isinstance(run, dict) and int(run.get('map_id') or 0) == int(map_id):
        did = int(run.get('dungeon_id') or 0)
        if did in (_DUNGEON_BY_ID or {}):
            return _DUNGEON_BY_ID[did]
    return None


def _dungeon_hp_scale(dungeon, map_id, group_id, participants=1):
    """[R33c] 对齐 LurukaPS dungeon-enemy-scale.js：按 dungeon.difficultIndex + dungeon_multi_index 计算副本血量缩放（万分比，默认 10000）。"""
    if not isinstance(dungeon, dict):
        return 10000
    wm = _worldmap_idx(map_id)
    base_hp_scale = None
    for part in str(dungeon.get('difficultIndex') or '').split('|'):
        part = part.strip()
        if not part:
            continue
        vals = [int(x) for x in part.split('#') if x.strip().lstrip('-').isdigit()]
        if len(vals) < 3 or len(vals) % 2 != 1:
            continue
        oid = vals[0]
        wrow = wm.get(oid)
        if wrow and int(wrow.get('expandId') or 0) == int(group_id):
            for i in range(1, len(vals), 2):
                if vals[i] == 5:
                    base_hp_scale = vals[i + 1]
                    break
            break
    mi_id = int(dungeon.get('multiIndex') or 0)
    mi_row = (_MULTI_INDEX_BY_ID or {}).get(mi_id) if mi_id else None
    multi_hp_scale = None
    if mi_row:
        fld = ('simpleNum', 'doubleNum', 'tripleNum')[max(0, min(2, int(participants or 1) - 1))]
        for part in str(mi_row.get(fld) or '').split('|'):
            ps = [x.strip() for x in part.split('#')]
            if len(ps) == 2 and ps[0] == '5':
                try:
                    multi_hp_scale = float(ps[1])
                except Exception:
                    pass
                break
    if multi_hp_scale is not None:
        merged = _f32(multi_hp_scale)
        if base_hp_scale is not None:
            merged = _f32(_f32(_f32(base_hp_scale) / 10000.0) * merged)
        return int(merged)
    return int(base_hp_scale) if base_hp_scale is not None else 10000


def _enemy_level(pack, world_row, map_id, diff_lv=1, dungeon=None):
    _ensure_tables()
    param = int(pack.get('levelParameter') or 0)
    policy = int(pack.get('levelPolicy') or 0)
    if policy == 1 and world_row:
        area_s = str(world_row.get('worldAreaIds') or '').split('|')[0].strip()
        if area_s.isdigit():
            area_map = dict(content._parse_int_pairs(pack.get('levelAreaParameter')))
            if int(area_s) in area_map:
                param = area_map[int(area_s)]
    if policy == 3 and isinstance(dungeon, dict):
        # [R33c] 副本怪 levelPolicy=3：按 (mapid=0, groupid=param, difficultLv=dungeon.diffType) 查真表等级！
        dt = int(dungeon.get('diffType') or 1)
        lv = _WDOL_IDX.get((0, param, dt))
        if lv is not None and lv > 0:
            return lv
        slv = int(dungeon.get('showLevel') or 0)
        if slv > 0:
            return min(100, slv)
    if policy in (1, 4):
        lv = _WDOL_IDX.get((int(map_id), param, int(diff_lv)))
        if lv is None:
            lv = _WDOL_IDX.get((0, param, int(diff_lv)))
        if lv is not None and lv > 0:
            return lv
    elif policy == 2 and param > 0:
        return min(100, param)
    return max(1, min(100, param if 1 <= param <= 100 else 10))


def _enemy_max_hp(pack, enemy_row, level, hp_scale=10000):
    _ensure_tables()
    prop_id = int(pack.get('propertyId') or 0) or int(enemy_row.get('propertyId') or 0)
    prop = _UP_BY_ID.get(prop_id)
    tpl_type = int(pack.get('templateID') or 0) or int(enemy_row.get('enemyType') or 1)
    tpl_id = (3000 + tpl_type) * 1000 + int(level)
    base_tv = _TV_BY_ID.get(int(prop.get('baseAttributeId') or 0)) if prop else None
    grow_tv = _TV_BY_ID.get(tpl_id)
    if base_tv and grow_tv:
        b_map = dict(content._parse_int_pairs(base_tv.get('baseAttribute')))
        g_map = dict(content._parse_int_pairs(grow_tv.get('baseAttribute')))
        b5 = b_map.get(5, 0)
        g5 = g_map.get(5, 0)
        if b5 > 0 and g5 > 0:
            raw_hp = _f32(_f32(b5 * g5) / 10000.0)
            if int(hp_scale or 10000) != 10000:
                raw_hp = _f32(raw_hp * _f32(_f32(hp_scale) / 10000.0))
            hp = int(math.floor(raw_hp))
            if hp > 0:
                return hp
    return max(500, int(level) * 350)


def _parse_hp_phases(hp_index_str, total_max_hp):
    """[R23] 解析 enemy.hpIndex（如 '4|7'、'1|1'、'2|3'）为各阶段血量列表。
    单阶段怪返回 [total_max_hp]；多阶段怪按权重拆分且总和等于 total_max_hp。
    """
    total = max(1, int(total_max_hp or 1))
    parts = [int(x) for x in str(hp_index_str or '').split('|') if x.strip().isdigit() and int(x) > 0]
    if len(parts) < 2:
        return [total]
    s = sum(parts)
    out = []
    rem = total
    for idx, w in enumerate(parts):
        if idx == len(parts) - 1:
            hp = max(1, rem)
        else:
            hp = max(1, int(round(total * w / float(s))))
            rem = max(1, rem - hp)
        out.append(hp)
    return out


def resolve_enemy(ws, map_id, guid):
    """根据 uint64 GUID 解析官方野怪 / 世界 BOSS / Playable 敌人的完整定义。"""
    _ensure_tables()
    info = decode_guid(guid)
    kind, slot, obj_id = info['kind'], info['slot'], info['obj_id']
    if kind not in (3, 4, 7):
        return None

    pack_id = 0
    world_row = None
    group_id = 0
    group_size = 0
    is_boss = False

    if kind == 7:
        # Playable 战斗敌群：由 9136 WorldObjEnemyInfo 预先分配并缓存在 ws['playable_enemies']
        pe_map = ws.get('playable_enemies') or {}
        prefix = '%d:' % int(map_id)
        for k, entry in pe_map.items():
            if not str(k).startswith(prefix):
                continue
            for ent in (entry.get('entities') or []):
                if int(ent.get('uuid') or 0) == int(guid):
                    pack_id = int(ent.get('config_id') or 0)
                    group_id = int(ent.get('enemy_group') or 0)
                    group_size = sum(1 for e in (entry.get('entities') or [])
                                     if int(e.get('container') or 0) == int(ent.get('container') or 0))
                    break
            if pack_id:
                break
    elif kind == 3:
        wm = _worldmap_idx(map_id)
        world_row = wm.get(obj_id)
        if not world_row:
            return None
        sp = _SPAWNER_BY_ID.get(int(world_row.get('spawnerId') or 0))
        if not sp:
            return None
        ot = int(sp.get('objectType') or 0)
        if ot == 50:
            group_id = int(world_row.get('expandId') or 0)
        elif ot == 51:
            group_id = _pick_random_group_id(ws, map_id, obj_id, int(world_row.get('expandId') or 0), min_slots=slot)
        else:
            return None
        grp = _WEG_BY_ID.get(group_id)
        if not grp:
            return None
        packs = [int(x) for x in str(grp.get('enemyList') or '').split('|') if x.strip().isdigit()]
        if not packs:
            return None
        group_size = len(packs)
        if slot < 0 or slot >= len(packs):
            if ot == 51:
                pack_id = packs[slot % len(packs)]
            else:
                return None
        else:
            pack_id = packs[slot]
    else:
        return None

    if not pack_id:
        return None
    pack = _EP_BY_ID.get(pack_id)
    enemy_id = int(pack.get('enemyId') or pack_id) if pack else pack_id
    enemy_row = _ENEMY_BY_ID.get(enemy_id)
    if not enemy_row and pack and int(pack.get('specialCreateType') or 0) == 1:
        # [R22] 对齐 LurukaPS enemy-state.js:19：人形/特殊怪 specialCreateType==1 查 hero 表
        enemy_row = next((r for r in content.table('hero') if isinstance(r, dict) and int(r.get('id') or 0) == enemy_id), None)
    if not enemy_row:
        enemy_row = {'id': enemy_id, 'enemyType': 1, 'propertyId': int((pack or {}).get('propertyId') or 0)}
    dungeon_row = _active_dungeon_row(ws, map_id)
    level = _enemy_level(pack or {}, world_row, map_id, diff_lv=int(ws.get('world_diff_lv') or 1), dungeon=dungeon_row)
    hp_scale = _dungeon_hp_scale(dungeon_row, map_id, group_id, participants=1) if dungeon_row else 10000
    max_hp = _enemy_max_hp(pack or {}, enemy_row, level, hp_scale=hp_scale)
    phase_hps = _parse_hp_phases(enemy_row.get('hpIndex'), max_hp)
    # [R26] OB1.0 中 15 只大世界 BOSS（spawnerId=99013）的 enemyType=1（2=精英，3=普通）
    spawner_id = int((world_row or {}).get('spawnerId') or 0)
    is_boss = (spawner_id == 99013
               or int(enemy_row.get('enemyType') or 0) in (1, 4, 5, 6)
               or int(enemy_row.get('hpBarType') or 0) == 1)
    return {
        'guid': int(guid),
        'kind': kind,
        'slot': slot,
        'obj_id': obj_id,
        'group_id': group_id,
        'group_size': group_size,
        'pack_id': pack_id,
        'config_id': enemy_id,
        'level': level,
        'max_hp': phase_hps[0],
        'total_max_hp': max_hp,
        'phase_hps': phase_hps,
        'is_boss': is_boss,
        'drop_id': str((pack or {}).get('dropId') or ''),
        'level_step_drop': str((pack or {}).get('levelStepDrop') or ''),
    }


def roll_drop_ids(drop_ids):
    """[R26] 按官方 drop.json 权重分组掉落，递归展开 type=27 嵌套掉落池（对齐 content._roll_drop_pool）。"""
    _ensure_tables()
    content._ensure_drop_indexes(100)
    rewards = []
    for did in (drop_ids or []):
        d = int(did or 0)
        if d > 0:
            rewards.extend(content._roll_drop_pool(d))
    merged = {}
    for r in rewards:
        k = (int(r['itemtype']), int(r['itemid']))
        if k not in merged:
            merged[k] = dict(r)
        else:
            merged[k]['itemnum'] += int(r['itemnum'])
    return list(merged.values())


def roll_enemy_kill_drops(defn):
    """野怪/BOSS 击杀掉落：优先读 enemy_pack.dropId，补少量基础尤尼金币。"""
    drop_ids = []
    for tok in str(defn.get('drop_id') or '').split('|'):
        tok = tok.strip()
        if tok.isdigit() and int(tok) > 0:
            drop_ids.append(int(tok))
    rwds = roll_drop_ids(drop_ids)
    # 若该怪表内 dropId 为空，给与等级匹配的尤尼奖励，保证大世界刷怪必有反馈
    if not rwds:
        gold = max(50, int(defn.get('level') or 1) * (80 if defn.get('is_boss') else 20))
        rwds.append({'itemtype': 10, 'itemid': 2, 'itemnum': gold})
    return rwds


# ===== OB1.0 dump.cs 精确手写线编码（修复 proto_index 缺失字段） =====

def encode_sc_obj_appear(agent_uid, agent_type, obj_id, obj_type, obj_index,
                         unit_id=0, hp=0, sp=0, enemy_pack=0, mob_cfg_id=0, lv=0, phase_info=None):
    """手写 11063 SCObjAppear（严格按 OB1.0 dump.cs tag）：
      SCObjAppear: tag4 agent_uid, tag5 agent_type, tag6 obj(ObjAppearData), tag8 lv
      ObjAppearData: tag1 obj_id, tag2 obj_type (enum FightObjType!), tag3 repeated obj_data
      ObjAppearIndexData: tag1 obj_index, tag2 cli_battle_data(BattleEntitySyncInfo)
      BattleEntitySyncInfo: tag1 unit_id, tag9 fobj_base_data, tag10 mon_base_data
      FightObjBaseData: tag2 hp, tag3 sp
      MonsterBaseData: tag1 info(ObjBattlePhaseInfo), tag4 enemy_pack, tag5 mob_cfg_id
    """
    _v = content._pbvar
    _l = content._pblen
    def _v0(f, val):
        # proto2 Nullable 字段（如 obj_index=0, sp=0, hp=0）显式保留零值，确保 ShouldSerialize*() 返回 true
        return pbcodec._varint(f << 3) + pbcodec._varint(int(val))

    battle_pb = bytearray()
    battle_pb += _v(1, unit_id or agent_uid)
    if enemy_pack or mob_cfg_id or hp:
        fobj = bytearray()
        fobj += _v0(2, hp)
        fobj += _v0(3, sp)
        if fobj:
            battle_pb += _l(9, bytes(fobj))
        mon = bytearray()
        if isinstance(phase_info, dict):
            mon += _l(1, pbcodec.encode('protocal.cs.ObjBattlePhaseInfo', phase_info))
        mon += _v(4, enemy_pack)
        mon += _v(5, mob_cfg_id)
        if mon:
            battle_pb += _l(10, bytes(mon))

    idx_pb = bytearray()
    idx_pb += _v0(1, obj_index)
    idx_pb += _l(2, bytes(battle_pb))

    obj_pb = bytearray()
    obj_pb += _v(1, obj_id)
    obj_pb += _v(2, obj_type)
    obj_pb += _l(3, bytes(idx_pb))

    out = bytearray()
    out += _v(4, agent_uid)
    out += _v(5, agent_type)
    out += _l(6, bytes(obj_pb))
    if lv:
        out += _v(8, lv)
    return bytes(out)


def encode_client_query_obj_info(entries):
    """手写 9170 SCClientQueryObjInfo: tag1 repeated ClientQueryData { tag1 obj_id, tag2 state }。"""
    _v = content._pbvar
    _l = content._pblen
    out = bytearray()
    for e in (entries or []):
        row = bytearray()
        row += _v(1, int(e.get('obj_id') or 0))
        row += _v(2, int(e.get('state') or 0))
        out += _l(1, bytes(row))
    return bytes(out)


def _combat_rt(ws, map_id):
    rt = ws.get('combat_rt')
    if not isinstance(rt, dict) or int(rt.get('map_id') or 0) != int(map_id):
        rt = {
            'map_id': int(map_id),
            'entities': {},     # guid -> {guid, hp, max_hp, sp, alive_state, pack_id, config_id, level, died_at, ...}
            'aoi_active': set(),
            'aoi_seen': set(),
            'hatred': {'objects': {}, 'players': {}},
        }
        ws['combat_rt'] = rt
    rt.setdefault('hatred', {'objects': {}, 'players': {}})
    return rt


# ===== [R22] 10805 / 10806 / 10807 / 10809 怪物仇恨与入战状态同步（驱动怪物主动攻击 + 战斗血条显示） =====

def _clear_hatred(rt, obj_id, is_player=False):
    hatred = rt.setdefault('hatred', {'objects': {}, 'players': {}})
    key = 'players' if is_player else 'objects'
    oid = int(obj_id or 0)
    changed = oid in hatred[key]
    hatred[key].pop(oid, None)
    field = 'player_obj_ids' if is_player else 'target_obj_ids'
    for tbl in (hatred['objects'], hatred['players']):
        for k in list(tbl.keys()):
            rec = tbl[k]
            old_lst = rec.get(field) or []
            new_lst = [x for x in old_lst if int(x) != oid]
            if len(new_lst) != len(old_lst):
                rec[field] = new_lst
                changed = True
                if not rec.get('target_obj_ids') and not rec.get('player_obj_ids'):
                    tbl.pop(k, None)
    return changed


def clear_hatred_with_pushes(ws, map_id, obj_id, is_player=False):
    """[R23/R26] 清理指定实体的全部仇恨边，并生成对应的 10805/10806 (inc=False) 精确同步包。
    [R26] 对齐 LurukaPS world-combat.js:28-29, 144-160：单怪死亡/捕获/离开 AOI 时绝不推送全局 10808 {}，
      避免误清同场战斗中尚未完成仇恨注册的其他怪物的血条；全局 10808 仅在传送/摔落/复活 reset_all_hatred_packets 推送。
    """
    rt = _combat_rt(ws, map_id)
    hatred = rt.setdefault('hatred', {'objects': {}, 'players': {}})
    before = {
        'objects': {k: {'id': v['id'], 'target_obj_ids': list(v.get('target_obj_ids') or []),
                        'player_obj_ids': list(v.get('player_obj_ids') or [])}
                    for k, v in hatred['objects'].items()},
        'players': {k: {'id': v['id'], 'target_obj_ids': list(v.get('target_obj_ids') or []),
                        'player_obj_ids': list(v.get('player_obj_ids') or [])}
                    for k, v in hatred['players'].items()},
    }
    if not _clear_hatred(rt, obj_id, is_player=is_player):
        return []
    out = []
    for tbl_key, mid in (('objects', 10805), ('players', 10806)):
        for k, old in before[tbl_key].items():
            nxt = hatred[tbl_key].get(k)
            nxt_t = set((nxt or {}).get('target_obj_ids') or [])
            nxt_p = set((nxt or {}).get('player_obj_ids') or [])
            rm_t = [x for x in old['target_obj_ids'] if x not in nxt_t]
            rm_p = [x for x in old['player_obj_ids'] if x not in nxt_p]
            if rm_t or rm_p:
                out.append((mid, pbcodec.encode('protocal.cs.SCObjHatredChange', {
                    'inc': False,
                    'info': {'id': int(old['id']), 'target_obj_ids': rm_t, 'player_obj_ids': rm_p},
                })))
    return out


def completed_enemy_group(ws, map_id, guid):
    """[R26] 对齐 LurukaPS enemy-group-completion.js：检查同一敌群的所有槽位是否已全部击杀（不含捕获）。"""
    _ensure_tables()
    rt = _combat_rt(ws, map_id)
    g = int(guid or 0)
    kind = (g >> 56) & 0xFF
    if kind not in (3, 7):
        return None
    root = g & ~(0xFFFFFF << 32)
    defn0 = resolve_enemy(ws, map_id, root)
    count = int((defn0 or {}).get('group_size') or 0)
    if count < 1 or count > 256:
        return None
    members = []
    for slot in range(count):
        key = root | (slot << 32)
        expected = resolve_enemy(ws, map_id, key)
        ent = rt['entities'].get(key)
        if (not expected or not ent
                or int(ent.get('hp') or 0) != 0
                or int(ent.get('alive_state') or 0) != 1
                or ent.get('captured')):
            return None
        members.append(key)
    return {'root': root, 'obj_id': root & 0xFFFFFFFF, 'members': members}


def boss_first_chest_sync_payload(ws):
    """[R26] 构造 9121 SCWorldBossChestInfoNtf（已解锁/已领取的大世界 BOSS 首通宝箱列表）。"""
    ledger = ws.get('boss_first_chests') or {}
    infos = []
    for cid in sorted(int(k) for k in ledger.keys()):
        ent = ledger.get(cid) or ledger.get(str(cid)) or {}
        infos.append({'chest_id': int(cid), 'state': bool(ent.get('received'))})
    return {'chest_infos': infos}


def record_boss_first_clear(ws, map_id, guid, now=None):
    """[R26] 对齐 LurukaPS boss-first-chests.js：击杀大世界 BOSS 后解锁首通宝箱并推 9121(state=False)。"""
    _ensure_tables()
    g = int(guid or 0)
    if ((g >> 56) & 0xFF) != 3:
        return []
    oid = g & 0xFFFFFFFF
    rule = (_BOSS_CHEST_BY_OBJ or {}).get((int(map_id), oid))
    if not rule:
        return []
    ledger = ws.setdefault('boss_first_chests', {})
    cid = int(rule['id'])
    if cid in ledger or str(cid) in ledger:
        return []
    grp = completed_enemy_group(ws, map_id, g)
    if not grp:
        return []
    ledger[cid] = {
        'chest_id': cid,
        'map_id': int(map_id),
        'object_id': oid,
        'defeated_at': int(now or time.time()),
        'received': False,
    }
    print('[boss] 击杀世界BOSS obj=%d 解锁首通宝箱 chest_id=%d' % (oid, cid), flush=True)
    return [(9121, pbcodec.encode('protocal.cs.SCWorldBossChestInfoNtf', {
        'chest_infos': [{'chest_id': cid, 'state': False}],
    }))]


def handle_boss_first_chest_get(ws, map_id, chest_id, now=None):
    """[R26] 处理 9122 CSProtoWorldBossChestGetReq：领取世界 BOSS 首通宝箱掉落，返回 (after_pkts, rewards, rsp_pb)。"""
    _ensure_tables()
    cid = int(chest_id or 0)
    rule = (_BOSS_CHEST_BY_ID or {}).get(cid)
    if not rule:
        return [], [], pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0})
    ledger = ws.setdefault('boss_first_chests', {})
    ent = ledger.get(cid) or ledger.get(str(cid))
    if ent is None:
        # 容错：若客户端能点击到该首通宝箱（例如旧档已击败），自动补登记为待领状态
        ent = {
            'chest_id': cid,
            'map_id': int(rule['map_id']),
            'object_id': int(rule['object_id']),
            'defeated_at': int(now or time.time()),
            'received': False,
        }
        ledger[cid] = ent
    if ent.get('received'):
        p9121 = (9121, pbcodec.encode('protocal.cs.SCWorldBossChestInfoNtf', {
            'chest_infos': [{'chest_id': cid, 'state': True}],
        }))
        return [p9121], [], pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0})
    rewards = roll_drop_ids([rule['drop']]) if rule.get('drop') else []
    if not rewards and rule.get('rewardDisplay'):
        for tok in str(rule['rewardDisplay']).split('|'):
            parts = [p.strip() for p in tok.split('#')]
            if len(parts) == 3 and all(p.isdigit() for p in parts):
                tp, iid, num = int(parts[0]), int(parts[1]), int(parts[2])
                if tp in (3, 10) and iid > 0 and num > 0:
                    rewards.append({'itemtype': tp, 'itemid': iid, 'itemnum': num})
    ent['received'] = True
    ent['claimed_at'] = int(now or time.time())
    ledger[cid] = ent
    p9121 = (9121, pbcodec.encode('protocal.cs.SCWorldBossChestInfoNtf', {
        'chest_infos': [{'chest_id': cid, 'state': True}],
    }))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': int(r['itemid']), 'itemnum': int(r['itemnum']), 'itemtype': int(r['itemtype'])}
                    for r in rewards],
        'src': 0,
    })
    return [p9121], rewards, rsp_pb


def random_habitat_world_objs(ws, map_id, zigzag_pos=False):
    """[R26] 为地图上全部 objectType=51 随机生态群落（map 100 共 68 处）生成带
    expand_data.random_battle_group(record_group_id, world_indexes) 的 WorldObj 列表，
    供进图 9103(cmd=2) 分帧推送，触发客户端 RandomMonsterGroupIfValid 刷出全部随机群落野怪！
    """
    _ensure_tables()
    wm = _worldmap_idx(map_id)
    out = []
    for oid in sorted(wm.keys()):
        row = wm[oid]
        if int(row.get('initStatus') or 0) == 1 or int(row.get('isstory') or 0) == 1:
            continue
        sp = _SPAWNER_BY_ID.get(int(row.get('spawnerId') or 0))
        if not sp or int(sp.get('objectType') or 0) != 51:
            continue
        gid = _pick_random_group_id(ws, map_id, oid, int(row.get('expandId') or 0), min_slots=0)
        if not gid:
            continue
        grp = _WEG_BY_ID.get(gid) or {}
        packs = [int(x) for x in str(grp.get('enemyList') or '').split('|') if x.strip().isdigit()]
        if not packs:
            continue
        pos = None
        try:
            v = [float(x) for x in str(row.get('position') or '').split('|')]
            if len(v) >= 3:
                pos = {'x': int(round(v[0] * 100)), 'y': int(round(v[1] * 100)), 'z': int(round(v[2] * 100))}
                if zigzag_pos:
                    pos = {k: pbcodec._zz(val) for k, val in pos.items()}
        except Exception:
            pos = None
        obj = {
            'obj_id': int(oid),
            'active': True,
            'complete': False,
            'expand_data': {
                'random_battle_group': {
                    'record_group_id': int(gid),
                    'world_indexes': list(range(len(packs))),
                },
            },
        }
        if pos:
            obj['pos'] = pos
        out.append(obj)
    return out


def reset_all_hatred_packets(ws, map_id):
    """[R23] 传送/摔落复位/复活时彻底清空仇恨图，推 10808 SCWorldHatredSync 空帧触发客户端 ClearRelationGraph()。"""
    rt = _combat_rt(ws, map_id)
    rt['hatred'] = {'objects': {}, 'players': {}}
    return [(10808, b'')]


def handle_hatred_inc(ws, map_id, mid, req):
    """处理 10805 CSProtoObjHatredIncSync / 10806 CSProtoPlayerHatredIncSync：
      - 维护服务端仇恨图（对齐 LurukaPS world-combat.js:270-340）
      - 过滤已捕获/已死亡实体，回显 SCObjHatredChange { inc, info } 触发客户端 OnResRelationNodeChanged，
        令发现玩家的怪物正式进入攻击 AI 状态并亮起战斗血条！
    """
    rt = _combat_rt(ws, map_id)
    hatred = rt.setdefault('hatred', {'objects': {}, 'players': {}})
    inc = bool(req.get('inc'))
    info = req.get('info') if isinstance(req.get('info'), dict) else {}
    actor_id = int(info.get('id') or 0)
    raw_targets = info.get('target_obj_ids') or []
    raw_players = info.get('player_obj_ids') or []
    if isinstance(raw_targets, int):
        raw_targets = [raw_targets]
    if isinstance(raw_players, int):
        raw_players = [raw_players]

    def _is_retired(uid):
        ent = rt['entities'].get(int(uid))
        if ent and (ent.get('captured') or int(ent.get('alive_state') or 0) == 1):
            return True
        root = int(uid) & ~(0xFFFFFF << 32)
        return root in (rt.get('completed_relation_groups') or set())

    if actor_id <= 0 or _is_retired(actor_id):
        rsp = {'inc': False, 'info': {'id': actor_id, 'target_obj_ids': [], 'player_obj_ids': []}}
        return [(mid, pbcodec.encode('protocal.cs.SCObjHatredChange', rsp))]

    targets = []
    for x in raw_targets:
        xi = int(x or 0)
        if xi > 0 and xi not in targets and not (inc and _is_retired(xi)):
            targets.append(xi)
    players = []
    for x in raw_players:
        xi = int(x or 0)
        if xi > 0 and xi not in players:
            players.append(xi)

    tbl_key = 'players' if mid == 10806 else 'objects'
    tbl = hatred[tbl_key]
    prev = tbl.get(actor_id) or {'id': actor_id, 'target_obj_ids': [], 'player_obj_ids': []}
    if inc:
        nxt_t = list(dict.fromkeys(list(prev['target_obj_ids']) + targets))
        nxt_p = list(dict.fromkeys(list(prev['player_obj_ids']) + players))
    else:
        t_rm, p_rm = set(targets), set(players)
        nxt_t = [x for x in prev['target_obj_ids'] if x not in t_rm]
        nxt_p = [x for x in prev['player_obj_ids'] if x not in p_rm]
    if nxt_t or nxt_p:
        tbl[actor_id] = {'id': actor_id, 'target_obj_ids': nxt_t, 'player_obj_ids': nxt_p}
    else:
        tbl.pop(actor_id, None)

    rsp = {'inc': inc, 'info': {'id': actor_id, 'target_obj_ids': targets, 'player_obj_ids': players}}
    return [(mid, pbcodec.encode('protocal.cs.SCObjHatredChange', rsp))]


def handle_hatred_reset(ws, map_id, req):
    """处理 10807 CSProtoHatredResetSync -> SCHatredReset。"""
    rt = _combat_rt(ws, map_id)
    is_player = bool(req.get('is_player'))
    oid = int(req.get('obj_id') or 0)
    if oid > 0:
        _clear_hatred(rt, oid, is_player=is_player)
    return [(10807, pbcodec.encode('protocal.cs.SCHatredReset', {
        'is_player': is_player, 'obj_id': oid,
    }))]


def handle_hatred_reset_home(ws, map_id, req):
    """[R33c] 处理 10809 CSProtoHatredResetToHomeSync：
    对齐 LurukaPS world-combat.js:343（不强行 10009 满血重置）；
    且在副本/noEscape 战斗中禁止脱战回巢，防止打着打着拉扯出范围莫名脱战！
    """
    rt = _combat_rt(ws, map_id)
    oid = int(req.get('obj_id') or 0)
    ent = rt['entities'].get(oid) if oid > 0 else None
    # 副本怪（no_respawn=True）或配置了 noEscape=1 的敌群禁止中途脱战回巢
    if isinstance(ws.get('entrust_run'), dict) and int(ws['entrust_run'].get('map_id') or 0) == int(map_id):
        return []
    if ent:
        grp = (_WEG_BY_ID or {}).get(int(ent.get('group_id') or 0))
        if grp and int(grp.get('noEscape') or 0) == 1:
            return []
    if oid > 0:
        _clear_hatred(rt, oid, is_player=False)
    return [(10809, pbcodec.encode('protocal.cs.SCHatredResetToHome', {'obj_id': oid}))]


# ===== 11234 / 11237 / 9170 / 9199 AOI 处理 =====

def handle_try_create_world_obj(ws, map_id, req_guids, now=None):
    """处理 11234 CSProtoTryCreateWorldObj：返回 [(mid, pb_bytes), ...]。

    顺序严格对齐 LurukaPS world-object-aoi.js:496-539：
      1) 先发 11234 SCTryCreateWorldObj ACK（含 objs[{guid, agent_uid, is_new}]）
      2) 再按对象依次发 10009 (怪物血量/存活) -> 11063 (SCObjAppear) -> 11067 (SCControlChangeByAdd)
    """
    _ensure_tables()
    now = int(now or time.time())
    rt = _combat_rt(ws, map_id)
    wm = _worldmap_idx(map_id)

    ack_objs = []
    pushes = []
    seen_req = set()

    for raw_g in (req_guids or []):
        g = int(raw_g or 0)
        if g <= 0 or g in seen_req:
            continue
        seen_req.add(g)
        info = decode_guid(g)
        kind, slot, obj_id = info['kind'], info['slot'], info['obj_id']

        if kind in (3, 7):
            defn = resolve_enemy(ws, map_id, g)
            if not defn:
                continue
            ent = rt['entities'].get(g)
            # 超过复活冷却（180s）的大世界野怪/BOSS 自动满血重生（副本怪标记 no_respawn 永不重生）
            if ent is not None and ent.get('alive_state') == 1 and kind == 3 and not ent.get('no_respawn'):
                if (now - int(ent.get('died_at') or 0)) >= RESPAWN_SECONDS:
                    ent = None
                    _cap_res = ws.get('pet_capture_results')
                    if isinstance(_cap_res, dict):
                        _cap_res.pop(g, None)
            is_new = g not in rt['aoi_seen']
            if ent is None:
                ent = dict(defn)
                ent['phase'] = 0
                ent['hp'] = defn['max_hp']
                ent['sp'] = 0
                ent['alive_state'] = 0
                ent['final_blow_guid'] = 0
                ent['captured'] = False
                rt['entities'][g] = ent
            rt['aoi_active'].add(g)
            rt['aoi_seen'].add(g)
            ack_objs.append({'guid': g, 'agent_uid': g, 'is_new': is_new})

            # 10009 SCObjBattleInfoSync
            binfo = {
                'uuid': g,
                'hp': int(ent['hp']),
                'sp': int(ent.get('sp') or 0),
                'alive_state': int(ent.get('alive_state') or 0),
                'reason': 0,
            }
            if ent.get('final_blow_guid'):
                binfo['final_blow_guid'] = int(ent['final_blow_guid'])
            pushes.append((10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {'infos': [binfo]})))
            # 多阶段怪（enemy.hpIndex 含 '|'）在 11063 MonsterBaseData.info 中附带当前阶段血量信息
            _pinfo = None
            _phps = ent.get('phase_hps') or []
            if len(_phps) >= 2:
                _pidx = min(int(ent.get('phase') or 0), len(_phps) - 1)
                _php = int(_phps[_pidx])
                _pinfo = {'uuid': g, 'phase': _pidx, 'base_hp': _php, 'extra_hp': 0, 'max_hp': _php}
            # 11063 SCObjAppear（agent_type=4 敌方战斗单位）
            pushes.append((11063, encode_sc_obj_appear(
                agent_uid=g,
                agent_type=4,
                obj_id=obj_id,
                obj_type=kind,
                obj_index=slot,
                unit_id=g,
                hp=int(ent['hp']),
                sp=int(ent.get('sp') or 0),
                enemy_pack=int(defn['pack_id']),
                mob_cfg_id=int(defn['config_id']),
                lv=int(defn['level']),
                phase_info=_pinfo,
            )))
            # 11067 SCControlChangeByAdd（存活怪移交客户端 AI 控制）
            if int(ent['hp']) > 0:
                pushes.append((11067, pbcodec.encode('protocal.cs.SCControlChangeByAdd', {
                    'agent_uid': g,
                    'cli_data': {'uuid': g},
                })))
        elif kind in (26, 6):
            # 大世界交互物件 / Playable 物件（agent_type=8）
            if kind == 26:
                wrow = wm.get(obj_id)
                if not wrow or not is_world_item_spawner(wrow.get('spawnerId')):
                    continue
                appear_oid = obj_id
            else:
                appear_oid = 0
            is_new = g not in rt['aoi_seen']
            rt['aoi_active'].add(g)
            rt['aoi_seen'].add(g)
            ack_objs.append({'guid': g, 'agent_uid': g, 'is_new': is_new})
            pushes.append((11063, encode_sc_obj_appear(
                agent_uid=g,
                agent_type=8,
                obj_id=appear_oid,
                obj_type=kind,
                obj_index=slot,
                unit_id=g,
            )))
            pushes.append((11067, pbcodec.encode('protocal.cs.SCControlChangeByAdd', {
                'agent_uid': g,
                'cli_data': {'uuid': g},
            })))

    out = [(11234, pbcodec.encode('protocal.cs.SCTryCreateWorldObj', {'objs': ack_objs}))]
    out.extend(pushes)
    return out


def handle_try_delete_world_obj(ws, map_id, req_guids):
    """处理 11237 CSProtoTryDeleteWorldObj：释放 AOI 租约并推 11068 + 11066。"""
    rt = _combat_rt(ws, map_id)
    out = [(11237, b'')]
    for raw_g in (req_guids or []):
        g = int(raw_g or 0)
        if g <= 0:
            continue
        if g in rt['aoi_active']:
            rt['aoi_active'].discard(g)
            out.extend(clear_hatred_with_pushes(ws, map_id, g, is_player=False))
            out.append((11068, pbcodec.encode('protocal.cs.SCControlChangeByDel', {'agent_uid': g})))
            out.append((11066, pbcodec.encode('protocal.cs.SCObjDisappear', {'agent_uid': g})))
    return out


def handle_client_query_obj_info(ws, map_id, obj_ids):
    """处理 9170 CSProtoClientQueryObjInfo：按 worldmap_<map> 与已交互/持久化状态返回 0/1/2。"""
    _ensure_tables()
    wm = _worldmap_idx(map_id)
    interacted = ws.get('interacted_objs') or set()
    wobjs = ws.get('world_objects') or {}
    entries = []
    seen = set()
    for oid in (obj_ids or []):
        oid = int(oid or 0)
        if oid <= 0 or oid in seen:
            continue
        seen.add(oid)
        row = wm.get(oid)
        if not row:
            entries.append({'obj_id': oid, 'state': 0})
            continue
        sp = _SPAWNER_BY_ID.get(int(row.get('spawnerId') or 0))
        if not sp or int(sp.get('basicType') or 0) != 2:
            entries.append({'obj_id': oid, 'state': 0})
            continue
        rec = wobjs.get('%d:%d' % (int(map_id), oid))
        if rec is not None:
            done = bool(rec.get('complete'))
        else:
            done = (oid in interacted) or (int(row.get('initialCompleteState') or 0) == 1)
        entries.append({'obj_id': oid, 'state': 2 if done else 1})
    return encode_client_query_obj_info(entries)


def handle_dynamic_obj_infos_req(ws, map_id):
    """处理 9199 SCProtoDynamicObjInfosReq -> 推 9200 SCDynamicObjInfosSync。"""
    return pbcodec.encode('protocal.cs.SCDynamicObjInfosSync', {
        'map_id': int(map_id or 100),
        'objs': [],
    })


# ===== 10705 战斗伤害结算 / 死亡 / 掉落 =====

def _unzigzag32(val):
    """[R21] 解码 protobuf sint32 (DataFormat.ZigZag=1)。
    OB1.0 dump.cs: HurtInfo.hp_change [ProtoMember(4, DataFormat=1)] 与 real_damage [ProtoMember(21, DataFormat=1)]
    均为 sint32；pbcodec 索引将其标成 int32，故 decode 读出的是未解 ZigZag 的无符号 varint（如 -500 -> 999）。
    """
    u = int(val or 0) & 0xFFFFFFFF
    return (u >> 1) ^ -(u & 1)


def _zigzag32(val):
    """编码 32 位有符号整数为 protobuf sint32 ZigZag varint（供测试/构造使用）。"""
    v = int(val or 0)
    return ((v << 1) ^ (v >> 31)) & 0xFFFFFFFF


def enemy_and_pack_config(config_id, pack_id):
    """返回 (enemy_row, enemy_pack_row)，供大世界捉宠/战斗复用。"""
    _ensure_tables()
    return _ENEMY_BY_ID.get(int(config_id or 0)), _EP_BY_ID.get(int(pack_id or 0))


def retire_captured_enemy(ws, map_id, tar_id, now=None):
    """捉宠成功后将野生奇波标记为已退场（hp=0, alive_state=1, captured=True），返回 10009 同步包列表。"""
    now = int(now or time.time())
    rt = _combat_rt(ws, map_id)
    tar_id = int(tar_id or 0)
    ent = rt['entities'].get(tar_id)
    if ent is None:
        defn = resolve_enemy(ws, map_id, tar_id)
        if defn:
            ent = dict(defn)
            rt['entities'][tar_id] = ent
    if ent is not None:
        ent['hp'] = 0
        ent['alive_state'] = 1
        ent['died_at'] = now
        ent['captured'] = True
    out = clear_hatred_with_pushes(ws, map_id, tar_id, is_player=False)
    out.append((10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {
        'infos': [{
            'uuid': tar_id,
            'hp': 0,
            'sp': int((ent or {}).get('sp') or 0),
            'alive_state': 1,
            'reason': 0,
        }],
    })))
    return out


def _dict_lookup(dic, val):
    idx = int(val or 0)
    if idx <= 0:
        return 0
    if idx <= len(dic):
        return int(dic[idx - 1] or 0)
    return idx


def handle_battle_info_reduce(ws, map_id, req, heroes, now=None):
    """处理 10705 CSProtoBattleInfoReduce：
      - 按 uint64_dic 1-based 索引展开 hurt_info
      - [R21] 按 OB1.0 DataFormat.ZigZag (sint32) 正确解码 hurt_info.hp_change（修复打怪反加血导致不掉血/不显血条）
      - 扣减野怪/BOSS 血量（并支持英雄受击扣血但保留 1 HP 防大世界意外团灭）
      - 推送 10009 SCObjBattleInfoSync + 10706 SCProtoBattleInfoReduceNtf
      - 击杀野怪/BOSS 时返回掉落列表 rewards 与击杀日志 kills
    返回 dict: {'packets': [(mid, pb), ...], 'rewards': [...], 'kills': [...]}
    """
    now = int(now or time.time())
    rt = _combat_rt(ws, map_id)
    dic = [int(x or 0) for x in (req.get('uint64_dic') or [])]
    base_time = int(req.get('base_time') or 0)
    rows = req.get('battle_info') or []
    hero_by_guid = {int(h.get('guid') or 0): h for h in (heroes or [])}

    changed_10009 = {}
    phase_10010 = []
    hatred_clears = []
    ntf_hurts = []
    rewards = []
    kills = []
    dmg_total = 0

    for row in rows:
        if not isinstance(row, dict):
            continue
        hurt = row.get('hurt_info')
        if not isinstance(hurt, dict):
            continue
        from_id = _dict_lookup(dic, hurt.get('from_id'))
        tar_id = _dict_lookup(dic, hurt.get('tar_id'))
        if tar_id <= 0:
            continue
        # [R21] OB1.0 HurtInfo.hp_change 为 sint32 (DataFormat=1, ZigZag)，必须按 32 位 ZigZag 解码！
        #   如伤害 -500 在线上为 varint 999，若当普通 int32 会被错算成 +999 回血，导致野怪永远满血、血条不亮、打不死。
        raw_chg = _unzigzag32(hurt.get('hp_change')) if hurt.get('hp_change') is not None else 0
        # 若 hp_change 为 0 但上报了 cur_hp，不误伤
        if tar_id in hero_by_guid:
            h = hero_by_guid[tar_id]
            mhp, msp = content.hero_battle_limits(
                h['conf_id'], h.get('hero_lv', 1), hero=h,
                soulessences=ws.get('soulessences'), ornaments=ws.get('ornaments'))
            h_hp_map = ws.setdefault('hero_hp', {})
            cur_hp = int(h_hp_map.get(tar_id, mhp))
            if raw_chg != 0:
                cur_hp = max(1, min(mhp, cur_hp + raw_chg))
            h_hp_map[tar_id] = cur_hp
            changed_10009[tar_id] = {
                'uuid': tar_id, 'hp': cur_hp, 'sp': msp, 'alive_state': 0, 'reason': 0,
            }
            continue

        # 敌方目标（野怪 / BOSS / Playable 怪 / 任务怪）
        ent = rt['entities'].get(tar_id)
        if ent is None:
            defn = resolve_enemy(ws, map_id, tar_id)
            if defn:
                ent = dict(defn)
                ent['hp'] = defn['max_hp']
            else:
                # [R22] 兜底：若客户端上报了未在静态 worldmap 命中（如 kind=4 任务怪/动态怪）的敌方实体，
                #   按客户端当前 cur_hp - delta 反推最大血量，绝不静默丢弃伤害导致怪物无敌！
                _kind = (tar_id >> 56) & 0xFF
                if _kind in (1, 2, 5, 9):
                    continue
                _rep_hp = int(hurt.get('cur_hp') or 0)
                _inferred_max = max(1000, _rep_hp - raw_chg if raw_chg < 0 else _rep_hp)
                ent = {
                    'guid': tar_id, 'kind': _kind, 'slot': (tar_id >> 32) & 0xFFFFFF,
                    'obj_id': tar_id & 0xFFFFFFFF, 'group_id': 0, 'pack_id': 0,
                    'config_id': tar_id & 0xFFFFFFFF, 'level': 10,
                    'max_hp': _inferred_max, 'hp': _inferred_max,
                    'is_boss': False, 'drop_id': '', 'level_step_drop': '',
                }
            ent['sp'] = 0
            ent['alive_state'] = 0
            ent['final_blow_guid'] = 0
            ent['captured'] = False
            rt['entities'][tar_id] = ent

        # [R25] dmg_inc_id 幂等去重（对齐 LurukaPS combat-hurt-receipts.js）：
        #   重传包不重复扣血，但必须继续回推 10706 让客户端清理 pending DamageIndex。
        dmg_inc_id = int(hurt.get('dmg_inc_id') or 0)
        seen_dmg = rt.setdefault('seen_dmg_inc', {})
        is_dup_hurt = False
        if dmg_inc_id > 0:
            if dmg_inc_id in seen_dmg:
                is_dup_hurt = True
            else:
                seen_dmg[dmg_inc_id] = tar_id
                if len(seen_dmg) > 4096:
                    # 淘汰最早的 1024 条，避免长时战斗内存增长
                    for _old_k in list(seen_dmg.keys())[:1024]:
                        seen_dmg.pop(_old_k, None)

        prev_hp = int(ent.get('hp') or 0)
        phase_hps = ent.get('phase_hps') or [int(ent.get('max_hp') or prev_hp or 1)]
        cur_phase = min(int(ent.get('phase') or 0), len(phase_hps) - 1)
        max_hp = max(1, int(phase_hps[cur_phase]))
        rep_hp = int(hurt['cur_hp']) if hurt.get('cur_hp') is not None else None
        hp_locked = bool(hurt.get('hpLocked'))
        real_dmg = _unzigzag32(hurt.get('real_damage')) if hurt.get('real_damage') is not None else 0
        if hp_locked:
            print('[combat] 10705 hpLocked=True tar=%d cfg=%s phase=%d/%d hp=%d cur_hp=%s chg=%d real_dmg=%d'
                  % (tar_id, ent.get('config_id'), cur_phase, len(phase_hps), prev_hp, rep_hp, raw_chg, real_dmg),
                  flush=True)

        # [R25] 若客户端因残余预测值导致 LocalHp 归零而把 hp_change 截断为 0，
        #   但 real_damage 仍为真实负伤害且未触发剧情锁血(hpLocked=False)，使用 real_damage 兜底扣血防锁死！
        eff_chg = raw_chg
        if eff_chg == 0 and real_dmg < 0 and not hp_locked and prev_hp > 0:
            eff_chg = real_dmg
            print('[combat] 10705 hp_change=0 启用 real_damage=%d 兜底 tar=%d cfg=%s prev_hp=%d'
                  % (real_dmg, tar_id, ent.get('config_id'), prev_hp), flush=True)

        if is_dup_hurt:
            new_hp = prev_hp
        elif prev_hp == 0:
            new_hp = 0
        elif eff_chg != 0:
            new_hp = max(0, min(max_hp, prev_hp + eff_chg))
            # 容忍客户端/服务端浮点取整误差：若客户端本阶段已归零且服务端残血很小，直接归零避免卡 1 血锁死
            if rep_hp == 0 and eff_chg < 0 and not hp_locked and 0 < new_hp <= max(15, int(max_hp * 0.05)):
                new_hp = 0
        elif rep_hp is not None:
            new_hp = max(0, min(max_hp, rep_hp))
        else:
            new_hp = prev_hp

        if not is_dup_hurt and prev_hp > new_hp:
            dmg_total += (prev_hp - new_hp)

        # [R23] 多血条/多阶段怪（enemy.hpIndex 含 '|'，如 4|7=63.6%、1|1=50%、2|3=60%）：
        #   当前阶段血条打空时，必须推送 10010 CSProtoObjBattlePhaseInfoSync 切入下一阶段，否则客户端永远锁血！
        phase_advanced = False
        if prev_hp > 0 and new_hp == 0 and (cur_phase + 1) < len(phase_hps):
            next_phase = cur_phase + 1
            next_hp = max(1, int(phase_hps[next_phase]))
            ent['phase'] = next_phase
            ent['max_hp'] = next_hp
            ent['hp'] = next_hp
            ent['alive_state'] = 0
            phase_advanced = True
            phase_10010.append({
                'uuid': tar_id,
                'phase': next_phase,
                'base_hp': next_hp,
                'extra_hp': 0,
                'max_hp': next_hp,
                'from_id': int(from_id or 0),
            })
            print('[combat] 10010 多阶段切换 cfg=%s phase %d->%d next_hp=%d'
                  % (ent.get('config_id'), cur_phase, next_phase, next_hp), flush=True)

        died = (not phase_advanced) and (prev_hp > 0 and new_hp == 0)
        if not phase_advanced:
            ent['hp'] = new_hp
            ent['alive_state'] = 0 if new_hp > 0 else 1
        if died:
            ent['died_at'] = now
            if from_id:
                ent['final_blow_guid'] = from_id
            # [R33c] 对齐 LurukaPS combat.js + finishEnemyGroupRelations：
            #   单只怪阵亡时绝不下发 10805/10806(inc=False)（会打断客户端 RelationGraph 导致同场其余活怪与玩家中途脱战！），
            #   仅在整组敌群全灭时清理内存仇恨并下发一次 10807(is_player=False, obj_id=group_root)！
            _grp = completed_enemy_group(ws, map_id, tar_id)
            if _grp:
                done_grps = rt.setdefault('completed_relation_groups', set())
                groot = int(_grp['root'])
                if groot not in done_grps:
                    done_grps.add(groot)
                    for _mem in (_grp.get('members') or []):
                        _clear_hatred(rt, _mem, is_player=False)
                    hatred_clears.append((10807, pbcodec.encode('protocal.cs.SCHatredReset', {
                        'is_player': False,
                        'obj_id': groot,
                        'reason': 0,
                    })))
                hatred_clears.extend(record_boss_first_clear(ws, map_id, tar_id, now=now))
            kills.append(ent)
            if not ent.get('no_world_drop'):
                rewards.extend(roll_enemy_kill_drops(ent))

        binfo = {
            'uuid': tar_id,
            'hp': int(ent['hp']),
            'sp': int(ent.get('sp') or 0),
            'alive_state': ent['alive_state'],
            'reason': 0,
        }
        if ent.get('final_blow_guid'):
            binfo['final_blow_guid'] = int(ent['final_blow_guid'])
        changed_10009[tar_id] = binfo

        # 回写权威 cur_hp 放进 10706 SCProtoBattleInfoReduceNtf（让客户端移除 pending DamageIndex）
        h_copy = dict(hurt)
        h_copy['cur_hp'] = int(ent['hp']) if not phase_advanced else 0
        ntf_hurts.append({'hurt_info': h_copy})

    packets = []
    if changed_10009:
        packets.append((10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {
            'infos': list(changed_10009.values()),
        })))
    if phase_10010:
        packets.append((10010, pbcodec.encode('protocal.cs.SCObjBattlePhaseInfoSync', {
            'infos': phase_10010,
        })))
    if ntf_hurts:
        packets.append((10706, pbcodec.encode('protocal.cs.BattleInfoReduce', {
            'base_time': base_time,
            'uint64_dic': dic,
            'battle_info': ntf_hurts,
        })))
    if hatred_clears:
        packets.extend(hatred_clears)

    # 合并掉落
    merged = {}
    for r in rewards:
        k = (int(r['itemtype']), int(r['itemid']))
        if k not in merged:
            merged[k] = dict(r)
        else:
            merged[k]['itemnum'] += int(r['itemnum'])
    return {'packets': packets, 'rewards': list(merged.values()), 'kills': kills, 'dmg_total': dmg_total}


# ===== 大世界小型副本 / 挑战 Playable（9136 / 9400 / 9403 / 9404 / 9405 / 9406 / 9409） =====

def _playable_wire(run):
    return {
        'play_id': int(run['play_id']),
        'finish_step': int(run.get('finish_step') or 0),
        'sub_datas': list(run.get('sub_datas') or []),
        'status': int(run.get('status') or 1),
        'time': int(run.get('time') or 0),
    }


def playable_sync_payload(ws, map_id, all_sync=False, del_finish_plays=None):
    """构造 9400 PlayableSync（进入场景 all_sync=True；挑战中增量更新 all_sync=False）。"""
    mid = int(map_id or 100)
    runs = ws.get('playable_runs') or {}
    finishes = ws.get('playable_finishes') or {}
    stage_claims = ws.get('playable_stage_claims') or {}

    fin_list = [f for f in finishes.values() if int(f.get('map_id') or mid) == mid]
    plays = [_playable_wire(r) for r in runs.values()
             if int(r.get('map_id') or mid) == mid and int(r.get('status') or 0) != 3]
    step_flags = [
        {'play_id': int(pid), 'flag': int(ent.get('flag') or 0)}
        for pid, ent in stage_claims.items()
        if int(ent.get('map_id') or mid) == mid
    ]
    out = {
        'finish_plays': [int(f['play_id']) for f in fin_list],
        'plays': plays,
        'all_sync': bool(all_sync),
        'finish': [
            {'play_id': int(f['play_id']), 'score': int(f.get('score') or 0),
             'reward_info': int(f.get('reward_info') or 0)}
            for f in fin_list
        ],
        'step_flags': step_flags,
    }
    if del_finish_plays:
        out['del_finish_plays'] = [int(x) for x in del_finish_plays]
    return out


def handle_world_obj_enemy_info(ws, map_id, play_id, obj_id=0, now=None):
    """9136 CSProtoWorldObjEnemyInfo：为大世界小型副本/战斗挑战分配 kind=7 敌群 GUID。"""
    _ensure_tables()
    now = int(now or time.time())
    play_id = int(play_id or 0)
    obj_id = int(obj_id or 0)
    asset = (_PLAYABLE_ENEMIES_BY_ID or {}).get(play_id)
    if not asset:
        return {'play_id': play_id, 'monster_info': {'monsters': []}}
    cache = ws.setdefault('playable_enemies', {})
    key = '%d:%d:%d' % (int(map_id), obj_id, play_id)
    entry = cache.get(key)
    if not entry:
        monsters = []
        entities = []
        seq = int(ws.get('_playable_container_seq') or 1000)
        for grp in (asset.get('groups') or []):
            enemies = grp.get('enemies') or []
            if not enemies:
                continue
            seq += 1
            container = seq
            for slot, pack_id in enumerate(enemies):
                uuid = (7 << 56) | (slot << 32) | container
                monsters.append({
                    'uuid': uuid,
                    'index': int(grp.get('index') or 0),
                    'enemy_group': int(grp.get('enemy_group') or 0),
                })
                entities.append({
                    'uuid': uuid,
                    'config_id': int(pack_id),
                    'container': container,
                    'index': int(grp.get('index') or 0),
                    'enemy_group': int(grp.get('enemy_group') or 0),
                    'slot': slot,
                })
        ws['_playable_container_seq'] = seq
        entry = {'monsters': monsters, 'entities': entities, 'created_at': now}
        cache[key] = entry
    return {'play_id': play_id, 'monster_info': {'monsters': entry['monsters']}}


def handle_playable_start(ws, map_id, play_id, now=None):
    """9403 CSProtoPlayableStart：开启大世界小型挑战并推 9400(all_sync=False)。"""
    _ensure_tables()
    now = int(now or time.time())
    play_id = int(play_id or 0)
    row = _PLAYABLE_BY_ID.get(play_id)
    if not row:
        return [(9403, b'')]
    runs = ws.setdefault('playable_runs', {})
    finishes = ws.setdefault('playable_finishes', {})
    score_claims = ws.setdefault('playable_score_claims', {})

    prev = runs.get(play_id)
    fin = finishes.get(play_id)
    if prev and int(prev.get('map_id') or 0) == int(map_id) and int(prev.get('status') or 0) != 3:
        return [(9403, b'')]
    del_fin = []
    if fin:
        score_claims[play_id] = int(score_claims.get(play_id) or 0) | int(fin.get('reward_info') or 0)
        del finishes[play_id]
        del_fin = [play_id]
    # 清除旧 playable 敌群缓存，保证重试挑战满血刷怪
    pe_cache = ws.get('playable_enemies') or {}
    for k in [k for k in pe_cache if str(k).endswith(':%d' % play_id)]:
        del pe_cache[k]

    if not int(row.get('parentID') or 0):
        for oid in list(runs.keys()):
            orow = _PLAYABLE_BY_ID.get(int(oid))
            if not orow or int(orow.get('parentID') or 0) != play_id:
                del runs[oid]
    runs[play_id] = {
        'play_id': play_id,
        'map_id': int(map_id),
        'finish_step': 0,
        'sub_datas': [],
        'status': 1,
        'time': now,
        'prior_reward_info': int(score_claims.get(play_id) or 0),
    }
    p9400 = pbcodec.encode('protocal.cs.PlayableSync', playable_sync_payload(
        ws, map_id, all_sync=False, del_finish_plays=del_fin))
    return [(9400, p9400), (9403, b'')]


def handle_playable_step(ws, map_id, req, live_pos):
    """9406 CSProtoPlayableStep：推进步骤/子对象进度，发放 stepRewards，返回 (packets, rewards)。"""
    _ensure_tables()
    play_id = int(req.get('playId') or 0)
    row = _PLAYABLE_BY_ID.get(play_id)
    runs = ws.setdefault('playable_runs', {})
    run = runs.get(play_id)
    if not row:
        return [(9406, pbcodec.encode('protocal.cs.SCPlayableStep', {
            'play': {'play_id': play_id, 'finish_step': 0, 'status': 1, 'time': int(time.time())},
            'pos': live_pos, 'rewards': {'rewards': []}, 'drop_id': [],
        }))], []
    # [R26] 容错：若玩家在接近宝箱/杀怪期间触发了附近另一 Playable 导致 run 被顶掉（或重连后未重发 9403），
    #   自动补建运行态，避免 9406/9404/9409 链路断链导致解锁宝箱卡在原地无法开启！
    if not run:
        run = {
            'play_id': play_id,
            'map_id': int(map_id),
            'finish_step': 0,
            'sub_datas': [],
            'status': 1,
            'time': int(time.time()),
            'prior_reward_info': int((ws.get('playable_score_claims') or {}).get(play_id) or 0),
        }
        runs[play_id] = run

    req_step = max(1, int(row.get('stepMax') or 1))
    rewards = []
    drop_ids = []
    if req.get('is_step'):
        step = max(int(run.get('finish_step') or 0), int(req.get('finish_step') or 0))
        # stepRewards 格式: "step#dropId|..."
        sr_map = dict(content._parse_int_pairs(row.get('stepRewards')))
        did = sr_map.get(step, 0)
        stage_claims = ws.setdefault('playable_stage_claims', {})
        flag = int((stage_claims.get(play_id) or {}).get('flag') or 0)
        if did > 0 and not (flag & (1 << step)):
            rwds = roll_drop_ids([did])
            rewards.extend(rwds)
            drop_ids.append(did)
            stage_claims[play_id] = {'map_id': int(map_id), 'flag': flag | (1 << step)}
        run['finish_step'] = step
        run['status'] = 2 if step >= req_step else 1
    else:
        for sub in (req.get('sub_datas') or []):
            sid = int(sub.get('sub_id') or 0)
            nxt = {
                'sub_id': sid,
                'finish_step': int(sub.get('finish_step') or 0),
                'complete': bool(sub.get('complete')),
            }
            existing = next((s for s in run['sub_datas'] if int(s.get('sub_id') or 0) == sid), None)
            if existing is not None:
                existing.update(nxt)
            else:
                run['sub_datas'].append(nxt)

    p9400 = pbcodec.encode('protocal.cs.PlayableSync', playable_sync_payload(ws, map_id, all_sync=False))
    rsp_obj = {
        'play': _playable_wire(run),
        'pos': live_pos,
        'rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards]},
        'drop_id': drop_ids,
    }
    return [(9400, p9400), (9406, pbcodec.encode('protocal.cs.SCPlayableStep', rsp_obj))], rewards


def handle_playable_finish(ws, map_id, req, live_pos, now=None):
    """9404 CSProtoPlayableFinish：结算大世界挑战，写入 finish 记录并推 9400(all_sync=False)。"""
    _ensure_tables()
    now = int(now or time.time())
    play_id = int(req.get('playId') or 0)
    score = int(req.get('score') or 0)
    runs = ws.setdefault('playable_runs', {})
    finishes = ws.setdefault('playable_finishes', {})
    run = runs.get(play_id)
    if not run and play_id in _PLAYABLE_BY_ID:
        run = {
            'play_id': play_id,
            'map_id': int(map_id),
            'finish_step': max(1, int(_PLAYABLE_BY_ID[play_id].get('stepMax') or 1)),
            'sub_datas': [],
            'status': 2,
            'time': now,
            'prior_reward_info': int((ws.get('playable_score_claims') or {}).get(play_id) or 0),
        }
        runs[play_id] = run
    if run:
        if play_id not in finishes:
            finishes[play_id] = {
                'play_id': play_id,
                'map_id': int(map_id),
                'score': score,
                'reward_info': int(run.get('prior_reward_info') or 0),
                'finished_at': now,
            }
        else:
            finishes[play_id]['score'] = max(int(finishes[play_id].get('score') or 0), score)
        run['status'] = 3
    p9400 = pbcodec.encode('protocal.cs.PlayableSync', playable_sync_payload(ws, map_id, all_sync=False))
    rsp = pbcodec.encode('protocal.cs.SCPlayableFinish', {
        'playId': play_id,
        'reward': {'rewards': []},
        'drop_id': [],
        'pos': live_pos,
    })
    return [(9400, p9400), (9404, rsp)]


def handle_playable_cancel(ws, map_id, play_id):
    """9405 CSProtoPlayableCancel：取消当前大世界挑战并同步 9400(all_sync=False)。"""
    _ensure_tables()
    play_id = int(play_id or 0)
    runs = ws.setdefault('playable_runs', {})
    removed = {play_id}
    changed = True
    while changed:
        changed = False
        for oid in list(runs.keys()):
            orow = _PLAYABLE_BY_ID.get(int(oid))
            if orow and int(orow.get('parentID') or 0) in removed and int(oid) not in removed:
                removed.add(int(oid))
                changed = True
    for oid in removed:
        runs.pop(oid, None)
    p9400 = pbcodec.encode('protocal.cs.PlayableSync', playable_sync_payload(ws, map_id, all_sync=False))
    return [(9400, p9400), (9405, b'')]


def handle_playable_score_reward(ws, map_id, req):
    """9409 CSProtoPlayableScoreReward：按 playable.statusReward 与位掩码领奖，返回 (packets, rewards)。"""
    _ensure_tables()
    play_id = int(req.get('play_id') or 0)
    mask = int(req.get('reward_info') or 0)
    row = _PLAYABLE_BY_ID.get(play_id)
    finishes = ws.setdefault('playable_finishes', {})
    fin = finishes.get(play_id)
    if not row or not fin or mask <= 0:
        return [(9409, pbcodec.encode('protocal.cs.SCPlayableScoreRewardRsp', {
            'play_id': play_id, 'rewards': {'rewards': []}, 'drop_id': [],
        }))], []

    claimed = int(fin.get('reward_info') or 0)
    fresh = mask & ~claimed
    drop_tokens = [t.strip() for t in str(row.get('statusReward') or '').split('|')]
    awarded = []
    for idx, tok in enumerate(drop_tokens):
        bit = 1 << (idx + 1)
        if (fresh & bit) and tok.isdigit() and int(tok) > 0:
            awarded.append(int(tok))
    rewards = roll_drop_ids(awarded) if awarded else []
    out = []
    if fresh:
        fin['reward_info'] = claimed | fresh
        ws.setdefault('playable_score_claims', {})[play_id] = fin['reward_info']
        out.append((9400, pbcodec.encode('protocal.cs.PlayableSync', playable_sync_payload(ws, map_id, all_sync=False))))
    out.append((9409, pbcodec.encode('protocal.cs.SCPlayableScoreRewardRsp', {
        'play_id': play_id,
        'rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards]},
        'drop_id': awarded,
    })))
    return out, rewards
