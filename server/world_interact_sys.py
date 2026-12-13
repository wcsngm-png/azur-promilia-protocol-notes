# -*- coding: utf-8 -*-
"""[R27] 大世界建造/修复、升降梯、全解密与小游戏存档复位、星灵目供奉与探索探测模块。

完整覆盖 OB1.0 大世界互动与解密协议（对齐 refs/LurukaPS-main）：
  1) 大世界修复建造  : 9139 CSProtoWorldCommonRepair（common_world_repair 54 处断桥/残垣修复 + world_fsm 显隐切换 + 9103 cmd=2）
  2) 大世界采集建造  : 6526 CSProtoCollectBuildCreate / 6529 CSProtoCollectGetReward / 11931 CSProtoHomeCollectBuildSwitchProduct
                      （home_collection_world 19 处伐木场/采石场/矿场/元素祭坛建造、切产线、收菜 + 6102 SCHomeSync build_type=55）
  3) 升降梯/双段解密 : 9138 CSProtoWorldMapTakeElevator（含 ast_level_pet_puzzle_chest_double_02 18 处双段奇波解密与通用升降梯 + 9103 cmd=2）
  4) 解密/小游戏存档 : 9407 CSProtoPlayableUploadSaveData / 9408 CSProtoPlayableGetSaveData（缺失时必回 sub_id=0 占位释放客户端 waiter）
  5) 解密/小游戏复位 : 9410 CSProtoPlayableResetPosition（9103 cmd=19 move_status=1 精确复位至玩法起点）
  6) 机关虚拟状态    : 11058 CSProtoWorldObjCommonValueListSync（缓存 netSyncVirtualState#1 机关状态）
  7) 星灵目/神瞳系统 : 9148 SCProtoOculusSync / 9149 CSProtoOculusSubmit（explore_oculus_area & explore_oculus 阶段领奖）
  8) 大世界探测搜索  : 11075 CSProtoFindUnCompletedWorldObj / 11077 CSProtoWorldObjSearch
"""
import base64
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import content
import pbcodec

_REPAIR_BY_ID = None
_FSM_BY_ID = None
_HCW_BY_ID = None
_HBC_BY_GROUP_LV = None
_HBC_BY_ID = None
_PROD_COL_BY_ID = None
_HOME_DROP_BY_ID = None
_PLAYABLE_BY_ID = None
_OCULUS_AREAS = None
_OCULUS_STAGES = None
_FILTER_MARKS = None
_PLAYABLE_TRACK_BY_MARK = None
_ELEVATOR_RULES = None
_SPAWNER_BY_ID = None
_WM_CACHE = {}

_REPAIR_FSM_RE = re.compile(r'^(repair_obj|damage_obj|repair_point)_\d+$')


def _ensure_tables():
    global _REPAIR_BY_ID, _FSM_BY_ID, _HCW_BY_ID, _HBC_BY_GROUP_LV, _HBC_BY_ID
    global _PROD_COL_BY_ID, _HOME_DROP_BY_ID, _PLAYABLE_BY_ID
    global _OCULUS_AREAS, _OCULUS_STAGES, _FILTER_MARKS, _PLAYABLE_TRACK_BY_MARK
    global _ELEVATOR_RULES, _SPAWNER_BY_ID
    if _REPAIR_BY_ID is not None:
        return
    _REPAIR_BY_ID = {
        int(r['id']): r for r in content.table('common_world_repair')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _FSM_BY_ID = {
        int(r['id']): r for r in content.table('world_fsm')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _HCW_BY_ID = {
        int(r['id']): r for r in content.table('home_collection_world')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _HBC_BY_GROUP_LV = {}
    _HBC_BY_ID = {}
    for r in content.table('home_building_collection'):
        if isinstance(r, dict) and r.get('id') is not None:
            _HBC_BY_ID[int(r['id'])] = r
            _HBC_BY_GROUP_LV[(int(r.get('groupId') or 0), int(r.get('level') or 1))] = r
    _PROD_COL_BY_ID = {
        int(r['id']): r for r in content.table('products_collection')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _HOME_DROP_BY_ID = {
        int(r['id']): r for r in content.table('home_drop')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _PLAYABLE_BY_ID = {
        int(r['id']): r for r in content.table('playable')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _SPAWNER_BY_ID = {
        int(r['id']): r for r in content.table('world_spawner')
        if isinstance(r, dict) and r.get('id') is not None
    }

    # 星灵目/神瞳区域与阶段表
    _OCULUS_AREAS = {}
    for r in content.table('explore_oculus_area'):
        if not isinstance(r, dict) or r.get('regionid') is None:
            continue
        rid = int(r['regionid'])
        toks = _parse_rewards_str(r.get('reward'))
        iid = toks[0]['itemid'] if toks else 0
        _OCULUS_AREAS[rid] = {'id': int(r.get('id') or rid), 'regionid': rid, 'item_id': iid}
    _OCULUS_STAGES = {}
    for r in content.table('explore_oculus'):
        if not isinstance(r, dict) or r.get('regionid') is None:
            continue
        rid = int(r['regionid'])
        _OCULUS_STAGES.setdefault(rid, []).append(r)
    for rid in _OCULUS_STAGES:
        _OCULUS_STAGES[rid].sort(key=lambda x: int(x.get('lv') or 0))

    # 探索探测表
    _FILTER_MARKS = [r for r in content.table('world_filter_mark') if isinstance(r, dict)]
    _PLAYABLE_TRACK_BY_MARK = {}
    for r in content.table('playable_track'):
        if isinstance(r, dict) and r.get('markType') is not None and r.get('playableType') is not None:
            _PLAYABLE_TRACK_BY_MARK.setdefault(int(r['markType']), set()).add(int(r['playableType']))

    # 升降梯/双段解密规则
    _ELEVATOR_RULES = {}
    ep = os.path.join(content.ROOT, 'refs', 'LurukaPS-main', 'configs', 'world-elevator-rules.json')
    if os.path.exists(ep):
        try:
            with open(ep, 'r', encoding='utf-8') as f:
                data = json.load(f)
            for b in (data.get('blueprints') or []):
                if isinstance(b, dict) and b.get('path'):
                    _ELEVATOR_RULES[str(b['path']).strip().lower()] = list(b.get('target_steps') or [])
        except Exception:
            pass


def _wm_idx(map_id):
    mid = int(map_id or 100)
    if mid not in _WM_CACHE:
        _WM_CACHE[mid] = {
            int(r['id']): r for r in content.table('worldmap_%d' % mid)
            if isinstance(r, dict) and r.get('id') is not None
        }
    return _WM_CACHE[mid]


def _parse_rewards_str(s):
    out = []
    for tok in str(s or '').split('|'):
        ps = [p.strip() for p in tok.split('#')]
        if len(ps) >= 3 and ps[0].isdigit() and ps[1].isdigit() and ps[2].isdigit():
            tp, iid, num = int(ps[0]), int(ps[1]), int(ps[2])
            if iid > 0 and num > 0:
                out.append({'itemtype': tp, 'itemid': iid, 'itemnum': num})
    return out


def _expand_rewards_str(s):
    """解析 cost/reward 字符串，支持 type=27 嵌套掉落池递归展开。"""
    content._ensure_drop_indexes(100)
    raw = _parse_rewards_str(s)
    out = []
    for r in raw:
        if r['itemtype'] == 27:
            for _ in range(min(r['itemnum'], 16)):
                out.extend(content._roll_drop_pool(r['itemid']))
        elif r['itemtype'] in (3, 10):
            out.append(r)
    merged = {}
    for r in out:
        k = (int(r['itemtype']), int(r['itemid']))
        if k not in merged:
            merged[k] = dict(r)
        else:
            merged[k]['itemnum'] += int(r['itemnum'])
    return list(merged.values())


# ===== 1. 9139 CSProtoWorldCommonRepair（大世界修复建造：断桥/残垣/设施）=====

def _apply_repair_visuals(ws, map_id, obj_id, zigzag_pos=False):
    """对齐 LurukaPS world-repairs.js:31-59：切换主对象 + repair_obj/damage_obj/repair_point 显隐。"""
    _ensure_tables()
    wm = _wm_idx(map_id)
    records = ws.setdefault('world_objects', {})
    key = '%d:%d' % (int(map_id), int(obj_id))
    root = records.get(key)
    if not root or not (root.get('claims') or {}).get('repair'):
        return []
    row = wm.get(int(obj_id)) or {}
    sp = _SPAWNER_BY_ID.get(int(row.get('spawnerId') or 0)) or {}
    root['active'] = True
    root['complete'] = True
    sd = dict(root.get('state_data') or {})
    sd['step'] = 1
    sd['complete'] = True
    root['state_data'] = sd
    pos = content._parse_row_pos_cm(row)
    if pos:
        root['pos'] = pos
    records[key] = root

    out = [content._to_wire_world_obj(root, zigzag_pos=zigzag_pos)]
    fsm_id = int(row.get('fsm') or 0) or int(sp.get('fsm') or 0)
    fsm = _FSM_BY_ID.get(fsm_id) if fsm_id else None
    for tok in str((fsm or {}).get('intParam') or '').split('|'):
        if '#' not in tok:
            continue
        name, val = tok.split('#', 1)
        name = name.strip()
        if not _REPAIR_FSM_RE.match(name) or not val.strip().isdigit():
            continue
        sub_id = int(val.strip())
        if sub_id <= 0 or sub_id not in wm:
            continue
        skey = '%d:%d' % (int(map_id), sub_id)
        old = records.get(skey) or {}
        sub_row = wm[sub_id]
        srec = dict(old)
        srec['obj_id'] = sub_id
        srec['active'] = name.startswith('repair_obj_')
        srec['complete'] = False
        srec['state_data'] = {'step': 0, 'complete': False}
        spos = content._parse_row_pos_cm(sub_row)
        if spos:
            srec['pos'] = spos
        records[skey] = srec
        out.append(content._to_wire_world_obj(srec, zigzag_pos=zigzag_pos))
    return out


def handle_world_common_repair(ws, pid, map_id, req, spend_fn, zigzag_pos=False, now=None):
    """处理 9139 CSProtoWorldCommonRepair：扣材料 -> 切换 world_fsm 显隐 -> 发奖励。
    返回 dict: {'sync_objs': [...], 'rewards': [...], 'rsp_pb': bytes, 'changed_spend': bool}
    """
    _ensure_tables()
    now = int(now or time.time())
    repair_id = int(req.get('repair_id') or 0)
    obj_id = int(req.get('obj_id') or 0)
    cfg = _REPAIR_BY_ID.get(repair_id)
    records = ws.setdefault('world_objects', {})
    key = '%d:%d' % (int(map_id), obj_id)
    old = records.get(key)

    if not cfg or int(cfg.get('cityId') or 0) != int(map_id) or int(cfg.get('worldmapId') or 0) != obj_id:
        rsp = pbcodec.encode('protocal.cs.SCWorldMapCommonRepair', {
            'obj': content._to_wire_world_obj(old, zigzag_pos=False) if old else {'obj_id': obj_id},
            'rewards': {'rewards': []},
        })
        return {'sync_objs': [], 'rewards': [], 'rsp_pb': rsp, 'changed_spend': False}

    # 幂等重放：已修复则直接同步视觉，不二次扣材料/发奖
    if old and (old.get('complete') or (old.get('claims') or {}).get('repair')):
        sync_objs = _apply_repair_visuals(ws, map_id, obj_id, zigzag_pos=zigzag_pos)
        rsp = pbcodec.encode('protocal.cs.SCWorldMapCommonRepair', {
            'obj': content._to_wire_world_obj(records[key], zigzag_pos=False),
            'rewards': {'rewards': []},
        })
        return {'sync_objs': sync_objs, 'rewards': [], 'rsp_pb': rsp, 'changed_spend': False}

    costs = _parse_rewards_str(cfg.get('cost'))
    changed_spend = False
    if costs and spend_fn is not None:
        ok, _, _ = spend_fn(pid, costs)
        if not ok:
            rsp = pbcodec.encode('protocal.cs.SCWorldMapCommonRepair', {
                'obj': content._to_wire_world_obj(old, zigzag_pos=False) if old else {'obj_id': obj_id, 'complete': False},
                'rewards': {'rewards': []},
            })
            return {'sync_objs': [], 'rewards': [], 'rsp_pb': rsp, 'changed_spend': False}
        changed_spend = True

    rewards = _expand_rewards_str(cfg.get('reward'))
    claims = dict((old or {}).get('claims') or {})
    claims['repair'] = {'id': repair_id, 'time': now}
    rec = dict(old or {})
    rec['obj_id'] = obj_id
    rec['active'] = True
    rec['complete'] = True
    rec['time'] = now
    rec['state_data'] = {'step': 1, 'complete': True}
    rec['claims'] = claims
    records[key] = rec
    ws.setdefault('interacted_objs', set()).add(obj_id)

    sync_objs = _apply_repair_visuals(ws, map_id, obj_id, zigzag_pos=zigzag_pos)
    rsp = pbcodec.encode('protocal.cs.SCWorldMapCommonRepair', {
        'obj': content._to_wire_world_obj(records[key], zigzag_pos=False),
        'rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards]},
    })
    return {'sync_objs': sync_objs, 'rewards': rewards, 'rsp_pb': rsp, 'changed_spend': changed_spend}


# ===== 2. 6526 / 6529 / 11931（大世界采集建造：伐木场/矿场/采石场/元素祭坛）=====

def world_collection_home_builds(ws):
    """生成 6102 SCHomeSync.home_builds 中的 build_type=55 大世界采集设施列表。"""
    cols = ws.get('world_collections') or {}
    out = []
    for cid in sorted(int(k) for k in cols.keys()):
        ent = cols.get(cid) or cols.get(str(cid))
        if not isinstance(ent, dict):
            continue
        cbd = {
            'guid': int(ent.get('collect_id') or cid),
            'build_id': int(ent.get('build_id') or 0),
            'product_infos': list(ent.get('product_infos') or []),
            'start_time': int(ent.get('start_time') or 0),
            'pet_guid': int(ent.get('pet_guid') or 0),
            'items': list(ent.get('items') or []),
        }
        if ent.get('product_choose_id'):
            cbd['product_choose_id'] = int(ent['product_choose_id'])
        if ent.get('choose_time'):
            cbd['choose_time'] = int(ent['choose_time'])
        out.append({
            'guid': int(ent.get('guid') or (6000 + cid)),
            'build_type': 55,
            'collect_build_data': cbd,
        })
    return out


def handle_collect_build_create(ws, pid, req, spend_fn, now=None):
    """处理 6526 CSProtoCollectBuildCreate：大世界建造采集设施并更新 6102 SCHomeSync。"""
    _ensure_tables()
    now = int(now or time.time())
    collect_id = int(req.get('collect_id') or 0)
    world_row = _HCW_BY_ID.get(collect_id)
    if not world_row:
        return {'ok': False, 'changed_spend': False, 'entry': None}
    cols = ws.setdefault('world_collections', {})
    if collect_id in cols:
        return {'ok': True, 'changed_spend': False, 'entry': cols[collect_id]}
    bld = _HBC_BY_GROUP_LV.get((int(world_row.get('groupId') or 0), 1))
    if not bld:
        return {'ok': False, 'changed_spend': False, 'entry': None}

    costs = _parse_rewards_str(bld.get('material'))
    changed_spend = False
    if costs and spend_fn is not None:
        ok, _, _ = spend_fn(pid, costs)
        if not ok:
            return {'ok': False, 'changed_spend': False, 'entry': None}
        changed_spend = True

    used_guids = {int(v.get('guid') or 0) for v in cols.values() if isinstance(v, dict)}
    guid = 6001
    while guid in used_guids:
        guid += 1
    entry = {
        'guid': guid,
        'collect_id': collect_id,
        'build_id': int(bld['id']),
        'product_infos': [],
        'start_time': now,
        'pet_guid': 0,
        'items': [],
        'product_choose_id': 0,
        'choose_time': 0,
    }
    cols[collect_id] = entry
    return {'ok': True, 'changed_spend': changed_spend, 'entry': entry}


def handle_collect_switch_product(ws, req, now=None):
    """处理 11931 CSProtoHomeCollectBuildSwitchProduct：切换采集设施产线。"""
    now = int(now or time.time())
    bguid = int(req.get('build_guid') or 0)
    choose_id = int(req.get('product_choose_id') or 0)
    cols = ws.get('world_collections') or {}
    for ent in cols.values():
        if isinstance(ent, dict) and int(ent.get('guid') or 0) == bguid:
            ent['product_choose_id'] = choose_id
            ent['choose_time'] = now
            return True
    return False


def handle_collect_get_reward(ws, req, now=None):
    """处理 6529 CSProtoCollectGetReward：领取大世界采集设施产出。"""
    _ensure_tables()
    now = int(now or time.time())
    guids = req.get('guid') or []
    if isinstance(guids, int):
        guids = [guids]
    guids = {int(g) for g in guids if int(g or 0) > 0}
    cols = ws.get('world_collections') or {}
    rewards = []
    for ent in cols.values():
        if not isinstance(ent, dict) or int(ent.get('guid') or 0) not in guids:
            continue
        items = list(ent.get('items') or [])
        if items:
            for it in items:
                tp = int(it.get('item_type') or 3)
                iid = int(it.get('item_id') or 0)
                num = int(it.get('item_num') or 0)
                if iid > 0 and num > 0 and tp in (3, 10):
                    rewards.append({'itemtype': tp, 'itemid': iid, 'itemnum': num})
            ent['items'] = []
        ent['start_time'] = now
    merged = {}
    for r in rewards:
        k = (r['itemtype'], r['itemid'])
        if k not in merged:
            merged[k] = dict(r)
        else:
            merged[k]['itemnum'] += r['itemnum']
    rlist = list(merged.values())
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rlist],
        'src': 0,
    })
    return {'rewards': rlist, 'rsp_pb': rsp_pb}


# ===== 3. 9138 CSProtoWorldMapTakeElevator（升降梯 & 双段奇波解密机关）=====

def handle_take_elevator(ws, map_id, req, zigzag_pos=False, now=None):
    """对齐 LurukaPS handlers/world-elevator.js:17-55：推进升降梯/双段解密步进并前置推 9103(cmd=2)。"""
    _ensure_tables()
    now = int(now or time.time())
    obj_id = int(req.get('obj_id') or 0)
    floor = int(req.get('floor') or 0)
    wm = _wm_idx(map_id)
    row = wm.get(obj_id) or {}
    records = ws.setdefault('world_objects', {})
    key = '%d:%d' % (int(map_id), obj_id)
    old = records.get(key)
    old_step = int(((old or {}).get('state_data') or {}).get('step') or -1)
    changed = (old is None) or (old_step != floor) or (old.get('active') is None)
    rec = dict(old or {
        'obj_id': obj_id,
        'active': True,
        'complete': bool(int(row.get('initialCompleteState') or 0)),
        'time': now,
        'last_reward_step': 0,
        'state_data': {'step': 0, 'complete': False},
        'claims': {},
    })
    if rec.get('active') is None:
        rec['active'] = True
    sd = dict(rec.get('state_data') or {})
    sd['step'] = floor
    rec['state_data'] = sd
    pos = content._parse_row_pos_cm(row)
    if pos and not rec.get('pos'):
        rec['pos'] = pos
    records[key] = rec

    sync_objs = [content._to_wire_world_obj(rec, zigzag_pos=zigzag_pos)] if changed else []
    rsp_pb = pbcodec.encode('protocal.cs.SCWorldMapTakeElevator', {
        'obj': content._to_wire_world_obj(rec, zigzag_pos=False),
    })
    return {'sync_objs': sync_objs, 'rsp_pb': rsp_pb}


# ===== 4. 9407 / 9408（大世界解密/小游戏存档上传与读取）=====

def handle_playable_upload_save(ws, req):
    """处理 9407 CSProtoPlayableUploadSaveData：持久化解密/小游戏存档字节。"""
    key_id = int(req.get('key_id') or 0)
    rows = req.get('save_data') or []
    saves = ws.setdefault('playable_saves', {})
    for row in rows[:256]:
        if not isinstance(row, dict):
            continue
        pid_p = int(row.get('play_id') or 0)
        sid = int(row.get('sub_id') or 0)
        if pid_p <= 0 or sid <= 0:
            continue
        raw = row.get('save_data') or b''
        if isinstance(raw, str):
            raw_b = raw.encode('utf-8')
        else:
            raw_b = bytes(raw)
        if len(raw_b) > 65536:
            continue
        saves['%d:%d' % (pid_p, sid)] = {
            'play_id': pid_p,
            'sub_id': sid,
            'save_data_b64': base64.b64encode(raw_b).decode('ascii'),
        }
    return pbcodec.encode('protocal.cs.SCPlayableUploadSaveDataRsp', {'key_id': key_id})


def handle_playable_get_save(ws, req):
    """处理 9408 CSProtoPlayableGetSaveData：按 play_ids 返回存档；无存档时必回 sub_id=0 占位释放客户端 waiter！"""
    ids = req.get('play_ids') or []
    if isinstance(ids, int):
        ids = [ids]
    saves = ws.get('playable_saves') or {}
    by_play = {}
    for rec in saves.values():
        if isinstance(rec, dict) and rec.get('play_id'):
            by_play.setdefault(int(rec['play_id']), []).append(rec)
    out = []
    seen = set()
    for raw_id in ids[:256]:
        pid_p = int(raw_id or 0)
        if pid_p <= 0 or pid_p in seen:
            continue
        seen.add(pid_p)
        found = sorted(by_play.get(pid_p) or [], key=lambda r: int(r.get('sub_id') or 0))
        if found:
            for rec in found:
                try:
                    raw_b = base64.b64decode(rec.get('save_data_b64') or '')
                except Exception:
                    raw_b = b''
                out.append({'play_id': pid_p, 'sub_id': int(rec['sub_id']), 'save_data': raw_b})
        else:
            # 对齐 LurukaPS playable-saves.js:35：客户端按 play_id 分组后跳过 sub_id=0 并释放等待锁
            out.append({'play_id': pid_p, 'sub_id': 0, 'save_data': b''})
    return pbcodec.encode('protocal.cs.SCPlayableGetSaveDataRsp', {'save_data': out})


# ===== 5. 9410 CSProtoPlayableResetPosition（解密/小游戏复位传回起点）=====

def handle_playable_reset_position(ws, pid, map_id, req, wire_pos_fn, now=None):
    """对齐 LurukaPS playable-reset-position.js：查玩法基准点 + objectAoiRanges 偏移，推 9103(cmd=19, move_status=1)。"""
    _ensure_tables()
    now = int(now or time.time())
    play_id = int(req.get('play_id') or 0)
    object_id = int(req.get('object_id') or 0)
    row = _PLAYABLE_BY_ID.get(play_id)
    if not row:
        return []

    # 优先取 worldmap_<map> 上 expandId==play_id 的坐标，其次回落 playable.position
    wm = _wm_idx(map_id)
    origin = None
    for wr in wm.values():
        if int(wr.get('expandId') or 0) == play_id:
            sp = _SPAWNER_BY_ID.get(int(wr.get('spawnerId') or 0)) or {}
            if int(sp.get('objectType') or 0) == 101:
                try:
                    v = [float(x) for x in str(wr.get('position') or '').split('|')]
                    if len(v) >= 3 and (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) > 1e-8:
                        origin = v[:3]
                        break
                except Exception:
                    pass
    if origin is None:
        try:
            v = [float(x) for x in str(row.get('position') or '').split('|')]
            if len(v) >= 3:
                origin = v[:3]
        except Exception:
            origin = None
    if origin is None:
        return []

    # 解析 playable.objectAoiRanges 中指定 object_id 的偏移 ("idx#spawner#ox#oy#oz|...")
    off = [0.0, 0.0, 0.0]
    if object_id > 0:
        for tok in str(row.get('objectAoiRanges') or '').split('|'):
            ps = tok.split('#')
            if len(ps) >= 5 and ps[0].strip().isdigit() and int(ps[0]) == object_id:
                try:
                    off = [float(ps[2]), float(ps[3]), float(ps[4])]
                except Exception:
                    pass
                break

    dest = {
        'x': int((origin[0] + off[0]) * 100),
        'y': int((origin[1] + off[1]) * 100),
        'z': int((origin[2] + off[2]) * 100),
    }
    ws['live_pos'] = dict(dest)
    angle = int(ws.get('live_angle') or 0)
    area_id = int(ws.get('live_area_id') or 100004)
    mount = int(ws.get('mount_guid') or 0)
    status = int(ws.get('player_status') or 0)
    mount_status = int(ws.get('mount_status') or 0)
    mv = {
        'pos': wire_pos_fn(dest),
        'angle': angle,
        'area_id': area_id,
        'move_status': 1,
        'timestamp': int(now * 1000),
    }
    player = {
        'player_id': int(pid),
        'move': [mv],
        'status': status,
        'mount': mount,
        'mount_status': mount_status,
    }
    if mount:
        player['mount_move'] = mv
    pb9103 = pbcodec.encode('protocal.cs.WorldMapNotify', {
        'cmd': 19,
        'creator_id': int(pid),
        'map_id': int(map_id),
        'player_id': int(pid),
        'notify_id': int(pid),
        'zone_id': 0,
        'map_info': {
            'creator_id': int(pid),
            'map_id': int(map_id),
            'exist': True,
            'area_id': area_id,
            'players': [player],
        },
    })
    return [(9103, pb9103), (9410, b'')]


# ===== 6. 11058 CSProtoWorldObjCommonValueListSync（机关虚拟状态缓存）=====

def handle_world_obj_common_values(ws, map_id, req):
    """静默缓存客户端上报的机关通用键值（netSyncVirtualState#1），不产生多余回包。"""
    store = ws.setdefault('world_common_values', {})
    for row in (req.get('objs') or [])[:128]:
        if not isinstance(row, dict) or not row.get('uuid'):
            continue
        uid = int(row['uuid'])
        bucket = store.setdefault(uid, {})
        for kv in (row.get('value') or [])[:128]:
            if isinstance(kv, dict) and kv.get('key') is not None:
                bucket[int(kv['key'])] = kv.get('value')
    return []


# ===== 7. 9148 / 9149（星灵目 / 神瞳同步与供奉）=====

def oculus_item_for_map(map_id):
    _ensure_tables()
    area = _OCULUS_AREAS.get(int(map_id or 100))
    if not area or not area.get('item_id'):
        return None
    return {'itemtype': 3, 'itemid': int(area['item_id']), 'itemnum': 1}


def oculus_sync_payload(ws):
    _ensure_tables()
    saved = ws.get('astraxiom') or {}
    areas = []
    for rid in sorted(_OCULUS_AREAS.keys()):
        rec = saved.get(rid) or saved.get(str(rid)) or {}
        areas.append({
            'area_id': int(rid),
            'submitted_count': int(rec.get('submitted_count') or 0),
            'claimed_stage': int(rec.get('claimed_stage') or 0),
        })
    return {'areas': areas}


def handle_oculus_submit(ws, pid, req, spend_fn):
    """处理 9149 CSProtoOculusSubmit：扣星灵目 -> 推进供奉阶段 -> 发阶段奖励。"""
    _ensure_tables()
    area_id = int(req.get('area_id') or 0)
    count = int(req.get('count') or 0)
    area = _OCULUS_AREAS.get(area_id)
    stages = _OCULUS_STAGES.get(area_id) or []
    saved = ws.setdefault('astraxiom', {})
    cur = dict(saved.get(area_id) or saved.get(str(area_id)) or {'submitted_count': 0, 'claimed_stage': 0})
    if not area or not stages or count <= 0:
        rsp = pbcodec.encode('protocal.cs.SCOculusSubmitRsp', {
            'area': {'area_id': area_id, 'submitted_count': int(cur['submitted_count']),
                     'claimed_stage': int(cur['claimed_stage'])},
        })
        return {'rewards': [], 'rsp_pb': rsp, 'changed': False}

    total_cap = sum(int(s.get('oculusnum') or 0) for s in stages)
    remaining = max(0, total_cap - int(cur['submitted_count']))
    use_cnt = min(count, remaining)
    if use_cnt <= 0:
        rsp = pbcodec.encode('protocal.cs.SCOculusSubmitRsp', {
            'area': {'area_id': area_id, 'submitted_count': int(cur['submitted_count']),
                     'claimed_stage': int(cur['claimed_stage'])},
        })
        return {'rewards': [], 'rsp_pb': rsp, 'changed': False}

    if spend_fn is not None and area.get('item_id'):
        ok, _, _ = spend_fn(pid, [{'itemtype': 3, 'itemid': int(area['item_id']), 'itemnum': use_cnt}])
        if not ok:
            rsp = pbcodec.encode('protocal.cs.SCOculusSubmitRsp', {
                'area': {'area_id': area_id, 'submitted_count': int(cur['submitted_count']),
                         'claimed_stage': int(cur['claimed_stage'])},
            })
            return {'rewards': [], 'rsp_pb': rsp, 'changed': False}

    old_stage = int(cur['claimed_stage'])
    new_sub = int(cur['submitted_count']) + use_cnt
    acc = 0
    new_stage = old_stage
    rewards = []
    for st in stages:
        acc += int(st.get('oculusnum') or 0)
        lv = int(st.get('lv') or 0)
        if new_sub >= acc and lv > old_stage:
            new_stage = max(new_stage, lv)
            rewards.extend(_expand_rewards_str(st.get('reward')))

    cur['submitted_count'] = new_sub
    cur['claimed_stage'] = new_stage
    saved[area_id] = cur
    rsp = pbcodec.encode('protocal.cs.SCOculusSubmitRsp', {
        'area': {'area_id': area_id, 'submitted_count': new_sub, 'claimed_stage': new_stage},
    })
    return {'rewards': rewards, 'rsp_pb': rsp, 'changed': True}


# ===== 8. 11075 / 11077（大世界未完成目标探测 & 奇波蛋探索搜索）=====

def handle_find_uncompleted_obj(ws, map_id, req):
    """处理 11075 CSProtoFindUnCompletedWorldObj：按探测仪 item_id 返回最近未完成目标 obj_id。"""
    _ensure_tables()
    item_id = int(req.get('item_id') or 0)
    ci = next((r for r in content.table('common_item') if isinstance(r, dict) and int(r.get('id') or 0) == item_id), None)
    if not ci:
        return pbcodec.encode('protocal.cs.SCFindUnCompletedWorldObj', {'obj_id': 0})
    parts = [p.strip() for p in str(ci.get('useFunction') or '').split('|') if p.strip().isdigit()]
    if len(parts) < 2 or int(parts[0]) != int(map_id):
        return pbcodec.encode('protocal.cs.SCFindUnCompletedWorldObj', {'obj_id': 0})
    track = int(parts[1])
    tpl = next((r for r in _FILTER_MARKS if int(r.get('worldId') or 0) in (int(map_id), 0)
                and int(r.get('trackType') or 0) == track and int(r.get('showIf') or 0) == 0), None)
    wm = _wm_idx(map_id)
    wobjs = ws.get('world_objects') or {}
    pfin = ws.get('playable_finishes') or {}
    if tpl and int(tpl.get('markType') or 0) in _PLAYABLE_TRACK_BY_MARK:
        ots = _PLAYABLE_TRACK_BY_MARK[int(tpl['markType'])]
        cands = [r for r in wm.values() if int(r.get('isstory') or 0) != 1
                 and int((_SPAWNER_BY_ID.get(int(r.get('spawnerId') or 0)) or {}).get('objectType') or 0) in ots]
    else:
        ids = {int(r['worldmapId']) for r in _FILTER_MARKS
               if int(r.get('worldId') or 0) == int(map_id) and int(r.get('trackType') or 0) == track and r.get('worldmapId')}
        cands = [wm[i] for i in ids if i in wm and int(wm[i].get('isstory') or 0) != 1]

    ppos = ws.get('live_pos') or {'x': 0, 'y': 0, 'z': 0}
    best_oid, best_d = 0, None
    for row in cands:
        oid = int(row['id'])
        sp = _SPAWNER_BY_ID.get(int(row.get('spawnerId') or 0)) or {}
        ot = int(sp.get('objectType') or 0)
        rec = wobjs.get('%d:%d' % (int(map_id), oid))
        if rec and rec.get('active') is False:
            continue
        if ot == 101:
            eid = int(row.get('expandId') or 0)
            if not eid or eid in pfin:
                continue
        elif (rec and rec.get('complete')) or int(row.get('initialCompleteState') or 0) == 1:
            continue
        pos = content._parse_row_pos_cm(row)
        if not pos:
            continue
        d = (pos['x'] - int(ppos.get('x') or 0)) ** 2 + (pos['y'] - int(ppos.get('y') or 0)) ** 2 + (pos['z'] - int(ppos.get('z') or 0)) ** 2
        if best_d is None or d < best_d or (d == best_d and oid < best_oid):
            best_d, best_oid = d, oid
    return pbcodec.encode('protocal.cs.SCFindUnCompletedWorldObj', {'obj_id': int(best_oid)})


def handle_world_obj_search(ws, map_id, req, wire_pos_fn):
    """处理 11077 CSProtoWorldObjSearch：扫描范围内未拾取的奇波蛋(OT=31)。"""
    _ensure_tables()
    stype = int(req.get('search_type') or 1)
    limit = min(int(req.get('search_count') or 64) or 64, 64)
    rng_m = min(int(req.get('search_range') or 100) or 100, 200)
    r2 = (rng_m * 100) ** 2
    ppos = ws.get('live_pos') or {'x': 0, 'y': 0, 'z': 0}
    wm = _wm_idx(map_id)
    wobjs = ws.get('world_objects') or {}
    found = []
    if stype != 2:
        for oid, row in wm.items():
            sp = _SPAWNER_BY_ID.get(int(row.get('spawnerId') or 0)) or {}
            if int(sp.get('objectType') or 0) != 31:
                continue
            rec = wobjs.get('%d:%d' % (int(map_id), oid))
            if rec and (rec.get('complete') or rec.get('active') is False):
                continue
            pos = content._parse_row_pos_cm(row)
            if not pos:
                continue
            d = (pos['x'] - int(ppos.get('x') or 0)) ** 2 + (pos['y'] - int(ppos.get('y') or 0)) ** 2 + (pos['z'] - int(ppos.get('z') or 0)) ** 2
            if d <= r2:
                found.append((d, oid, {'obj_id': oid, 'pos': wire_pos_fn(pos), 'search_type': 1}))
    found.sort(key=lambda x: (x[0], x[1]))
    return pbcodec.encode('protocal.cs.SCWorldObjSearchRsp', {
        'search_type': stype,
        'results': [x[2] for x in found[:limit]],
    })
