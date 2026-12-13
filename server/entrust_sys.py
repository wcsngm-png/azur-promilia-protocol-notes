# -*- coding: utf-8 -*-
"""[R33] F3 委托面板第一批：主线委托(32关)、日常材料本(92关)、往厄残影周本(18关)、入门训练(32关)。

覆盖协议（严格对齐 refs/LurukaPS-main 与 OB1.0 真表）：
  - 登录全量同步 : 9516 EntrustInfoSync / 9517 EntrustStarRewardSync / 9518 OverStarRewardSync
                   11600 DungeonMaterialInfoSync / 11001 TeachInfoSync / 9512 MultiCampaignInfoSync
  - 进入与重开   : 9514 EnterEntrust / 9508 ReEnterEntrust / 9510 MultiCampaignCreate
                   11002 TeachStart / 9500 CampaignCreate / 9501 CampaignRestart / 11850 MultiCampaignRestart
  - 场景加载就绪 : 9506 EnterDungeonScene / 9509 StartDungeonClientOk / 9596 MultiCampaignPlayerLoaded
                   9602 MultiCampaignPlayerLoadFinish / 9604 MultiCampaignPlayerLoadingPageComplete
  - 战斗波次/结算: 9133 触发点/宝箱交互 / 10705 击杀推进波次与通关判定 / 9507 EndDungeonScene
                   9002 StaminaBoxSync / 9974 StaminaBoxGet / 9979 StaminaBoxGiveUp
                   9515 EntrustStarReward / 9569->9576 SetTeamOption / 9503 & 9511 Quit 退回大世界
"""
import copy
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import content
import pbcodec
import world_combat

_ENTRUSTS = None
_ENTRUST_REWARDS = None
_MATERIALS = None
_MATERIAL_BY_DUNGEON = None
_WEEKLIES = None
_WEEKLY_BY_DUNGEON = None
_DUNGEONS = None
_CITIES = None
_DSCENES = None
_BPOS = None
_SPAWNERS = None
_ENEMY_GROUPS = None
_ENEMY_PACKS = None
_CHESTS_BY_FILTER = None
_CHESTS_BY_ID = None
_TRAIN_TASKS = None
_BLUEPRINTS = None
_MAT_CONTRACTS = None
_STAGE_CACHE = {}
_TEACH_SCENE_CACHE = {}


def _ensure_tables():
    global _ENTRUSTS, _ENTRUST_REWARDS, _MATERIALS, _MATERIAL_BY_DUNGEON
    global _WEEKLIES, _WEEKLY_BY_DUNGEON, _DUNGEONS, _CITIES, _DSCENES
    global _BPOS, _SPAWNERS, _ENEMY_GROUPS, _ENEMY_PACKS, _CHESTS_BY_FILTER
    global _CHESTS_BY_ID, _TRAIN_TASKS, _BLUEPRINTS, _MAT_CONTRACTS
    if _ENTRUSTS is not None:
        return
    _ENTRUSTS = {int(r['id']): r for r in content.table('dungeon_entrust') if isinstance(r, dict) and r.get('id') is not None}
    _ENTRUST_REWARDS = {int(r['id']): r for r in content.table('dungeon_entrust_reward') if isinstance(r, dict) and r.get('id') is not None}
    _MATERIALS = {int(r['id']): r for r in content.table('dungeon_material') if isinstance(r, dict) and r.get('id') is not None}
    _MATERIAL_BY_DUNGEON = {int(r['dungeonId']): r for r in _MATERIALS.values() if r.get('dungeonId') is not None}
    _WEEKLIES = {int(r['id']): r for r in content.table('dungeon_weekly') if isinstance(r, dict) and r.get('id') is not None}
    _WEEKLY_BY_DUNGEON = {int(r['dungeonId']): r for r in _WEEKLIES.values() if r.get('dungeonId') is not None}
    _DUNGEONS = {int(r['id']): r for r in content.table('dungeon') if isinstance(r, dict) and r.get('id') is not None}
    _CITIES = {int(r['id']): r for r in content.table('world_city') if isinstance(r, dict) and r.get('id') is not None}
    _DSCENES = {int(r['id']): r for r in content.table('dungeon_scene') if isinstance(r, dict) and r.get('id') is not None}
    _BPOS = [r for r in content.table('world_borthpos') if isinstance(r, dict)]
    _SPAWNERS = {int(r['id']): r for r in content.table('world_spawner') if isinstance(r, dict) and r.get('id') is not None}
    _ENEMY_GROUPS = {int(r['id']): r for r in content.table('world_enemy_group') if isinstance(r, dict) and r.get('id') is not None}
    _ENEMY_PACKS = {int(r['id']): r for r in content.table('enemy_pack') if isinstance(r, dict) and r.get('id') is not None}
    _BLUEPRINTS = {int(r['id']): r for r in content.table('world_blueprint') if isinstance(r, dict) and r.get('id') is not None}
    _TRAIN_TASKS = {int(r['taskid']): r for r in content.table('train_task') if isinstance(r, dict) and r.get('taskid') is not None}
    _CHESTS_BY_FILTER = {}
    _CHESTS_BY_ID = {}
    for r in content.table('stamina_chest_drop'):
        if isinstance(r, dict) and r.get('id') is not None:
            _CHESTS_BY_ID[int(r['id'])] = r
            wf = str(r.get('worldFilter') or '')
            if wf:
                _CHESTS_BY_FILTER.setdefault(wf, []).append(r)
    _MAT_CONTRACTS = {}
    mfe_path = os.path.join(content.ROOT, 'refs', 'LurukaPS-main', 'configs', 'material-front-execution.json')
    if os.path.exists(mfe_path):
        try:
            md = json.load(open(mfe_path, 'r', encoding='utf-8'))
            for s in (md.get('scenes') or []):
                if isinstance(s, dict) and s.get('material_id'):
                    _MAT_CONTRACTS[int(s['material_id'])] = s
        except Exception:
            pass


def _parse_rewards(s, keep_all_types=False):
    out = []
    for tok in str(s or '').split('|'):
        ps = [p.strip() for p in tok.split('#')]
        if len(ps) >= 3 and ps[0].isdigit() and ps[1].isdigit() and ps[2].isdigit():
            tp, iid, num = int(ps[0]), int(ps[1]), int(ps[2])
            if iid > 0 and num > 0 and (keep_all_types or tp in (3, 10)):
                out.append({'itemtype': tp, 'itemid': iid, 'itemnum': num})
    return out


def _merge_rewards(rwds):
    m = {}
    for r in (rwds or []):
        k = (int(r.get('itemtype') or 3), int(r.get('itemid') or 0))
        num = int(r.get('itemnum') or 0)
        if k[1] <= 0 or num <= 0:
            continue
        if k not in m:
            m[k] = {'itemtype': k[0], 'itemid': k[1], 'itemnum': num}
        else:
            m[k]['itemnum'] += num
    return list(m.values())


def _parse_pos_cm(pos_str):
    parts = [p.strip() for p in str(pos_str or '0|0|0').split('|')]
    try:
        return {
            'x': int(round(float(parts[0]) * 100)) if len(parts) > 0 else 0,
            'y': int(round(float(parts[1]) * 100)) if len(parts) > 1 else 0,
            'z': int(round(float(parts[2]) * 100)) if len(parts) > 2 else 0,
        }
    except Exception:
        return {'x': 0, 'y': 0, 'z': 0}


def _borthpos_for_city(city_id):
    """[R33b] 按 OB1.0 world_borthpos.borthPoint ('x|y|z|rotX|rotY|rotZ') 解析副本出生点与朝向。"""
    cid = int(city_id)
    pt = next((p for p in _BPOS if int(p.get('cityId') or 0) == cid and int(p.get('mainPoint') or 0) == 1), None)
    if pt is None:
        pt = next((p for p in _BPOS if int(p.get('cityId') or 0) == cid), None)
    if not pt:
        return {'map_id': cid, 'point_id': 0, 'area_id': 100004 if cid == 100 else 0,
                'pos': {'x': 0, 'y': 0, 'z': 0}, 'angle': 0}
    raw_bp = str(pt.get('borthPoint') or pt.get('coordinate') or '0|0|0|0|0|0')
    vals = [p.strip() for p in raw_bp.split('|')]
    try:
        pos = {
            'x': int(float(vals[0]) * 100) if len(vals) > 0 else 0,
            'y': int(float(vals[1]) * 100) if len(vals) > 1 else 0,
            'z': int(float(vals[2]) * 100) if len(vals) > 2 else 0,
        }
        ang = int(float(vals[4])) if len(vals) > 4 else 0
    except Exception:
        pos = {'x': 0, 'y': 0, 'z': 0}
        ang = 0
    return {
        'map_id': cid,
        'point_id': int(pt.get('id') or 0),
        'area_id': 100004 if cid == 100 else int(pt.get('areaId') or 0),
        'pos': pos,
        'angle': ang,
    }


# ===== 1. 持久化状态与登录同步包 =====

def ensure_state(ws):
    _ensure_tables()
    st = ws.get('entrust')
    if not isinstance(st, dict):
        st = {}
        ws['entrust'] = st
    st.setdefault('records', {})
    st.setdefault('star_rewards', {})
    st.setdefault('material_records', {})
    st.setdefault('weekly_records', {})
    st.setdefault('teaching_records', [])
    st.setdefault('next_instance_id', 1)
    # 保障周本领奖次数货币(104)与体力(3)存在
    currs = ws.get('currencies')
    if isinstance(currs, dict):
        if 104 not in currs and '104' not in currs:
            currs[104] = 3
        if 3 not in currs and '3' not in currs:
            currs[3] = 240
    return st


def entrust_info_payload(ws):
    st = ensure_state(ws)
    data = []
    for k in sorted(st['records'].keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
        rec = st['records'][k]
        if not isinstance(rec, dict) or not int(rec.get('entrust_id') or 0):
            continue
        data.append({
            'entrust_id': int(rec['entrust_id']),
            'entrust_star': int(rec.get('entrust_star') or 0),
            'success_time': int(rec.get('success_time') or 0),
            'group_id': int(rec.get('group_id') or 0),
            'difficulty_id': int(rec.get('difficulty_id') or 0),
            'entrust_start_bit': int(rec.get('entrust_start_bit') or 0),
        })
    return {'data': data}


def entrust_star_reward_payload(ws):
    st = ensure_state(ws)
    data = []
    for k in sorted(st['star_rewards'].keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
        rec = st['star_rewards'][k]
        if isinstance(rec, dict) and int(rec.get('reward_id') or 0) > 0:
            data.append({
                'reward_id': int(rec['reward_id']),
                'reward_time': int(rec.get('reward_time') or 0),
            })
    return {'data': data}


def material_info_payload(ws):
    st = ensure_state(ws)
    infos = []
    for k in sorted(st['material_records'].keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
        rec = st['material_records'][k]
        if isinstance(rec, dict) and int(rec.get('material_id') or 0) > 0:
            infos.append({
                'material_id': int(rec['material_id']),
                'material_star': int(rec.get('material_star') or 0),
                'success_time': int(rec.get('success_time') or 0),
                'difficulty_id': int(rec.get('difficulty_id') or 0),
                'success_count': int(rec.get('success_count') or 1),
            })
    return {'infos': infos}


def weekly_multi_camp_payload(ws):
    st = ensure_state(ws)
    camps = []
    for k in sorted(st['weekly_records'].keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
        rec = st['weekly_records'][k]
        if isinstance(rec, dict) and int(rec.get('dungeon_id') or 0) > 0:
            camps.append({
                'dungeon_id': int(rec['dungeon_id']),
                'status': 6,
                'start_time': 0,
                'end_time': 0,
                'star': int(rec.get('star') or 0),
                'dungeon_scene_id': int(rec.get('map_id') or 0),
                'map_id': int(rec.get('map_id') or 0),
                'line_id': 1,
                'clearance_time': int(rec.get('clearance_time') or 0),
            })
    return {'camp': camps}


def teach_info_payload(ws):
    st = ensure_state(ws)
    return {'u32s': sorted({int(x) for x in (st.get('teaching_records') or []) if int(x or 0) > 0})}


def login_sync_packets(ws):
    """进图批次下发的 F3 委托全量同步包（9516/9517/9518/11600/11001/9512）。"""
    return [
        (9516, pbcodec.encode('protocal.cs.SCEntrustInfoSync', entrust_info_payload(ws))),
        (9517, pbcodec.encode('protocal.cs.SCEntrustStarRewardSync', entrust_star_reward_payload(ws))),
        (9518, pbcodec.encode('protocal.cs.OverStarRewardSync', {'data': []})),
        (11600, pbcodec.encode('protocal.cs.SCDungeonMaterialInfoSync', material_info_payload(ws))),
        (11001, pbcodec.encode('protocal.cs.CSRepeatedUint32', teach_info_payload(ws))),
        (9512, pbcodec.encode('protocal.cs.SCMultiCampaignInfoSync', weekly_multi_camp_payload(ws))),
    ]


# ===== 2. 关卡/场景/波次/宝箱解析 =====

def resolve_route(kind, eid):
    _ensure_tables()
    eid = int(eid or 0)
    if kind == 'entrust':
        row = _ENTRUSTS.get(eid)
        ftype = 1
        gid = int((row or {}).get('groupId') or 0)
    elif kind == 'material':
        row = _MATERIALS.get(eid)
        ftype = 4
        gid = int((row or {}).get('type') or 0)
    elif kind == 'weekly':
        row = _WEEKLIES.get(eid)
        ftype = 4
        gid = int((row or {}).get('dungeongroup') or 0)
    else:
        return None
    if not row:
        return None
    did = int(row.get('dungeonId') or 0)
    drow = _DUNGEONS.get(did)
    chests = _CHESTS_BY_FILTER.get('%d|%d' % (ftype, did)) or []
    chest = chests[0] if chests else None
    if not drow or not chest:
        return None
    cid = int(chest.get('worldmapcityid') or 0)
    city = _CITIES.get(cid)
    scene = _DSCENES.get(cid)
    if not city or not scene:
        return None
    return {
        'kind': kind,
        'id': eid,
        'group_id': gid,
        'row': row,
        'dungeon': drow,
        'dungeon_id': did,
        'chest': chest,
        'city': city,
        'city_type': int(city.get('type') or 2),
        'scene': scene,
        'map_id': cid,
        'point': _borthpos_for_city(cid),
    }


def get_stages(route):
    """解析副本全部阶段：[触发点(13), 敌群波次(50)..., 体力宝箱(30)]。"""
    key = (route['kind'], route['id'])
    if key in _STAGE_CACHE:
        return _STAGE_CACHE[key]
    cid = route['map_id']
    wm = content.table('worldmap_%d' % cid)
    wm_by_id = {int(r['id']): r for r in wm if isinstance(r, dict) and r.get('id') is not None}
    indexed = []
    for wr in wm:
        if not isinstance(wr, dict):
            continue
        ep = str(wr.get('expandParams') or '')
        tok = next((x for x in ep.split('|') if x.lower().startswith('autobattleindex#')), '')
        if not tok:
            continue
        parts = tok.split('#')
        if len(parts) >= 2 and parts[1].isdigit():
            idx = int(parts[1])
            sp = _SPAWNERS.get(int(wr.get('spawnerId') or 0)) or {}
            ot = int(sp.get('objectType') or 0)
            if ot in (13, 30, 50):
                indexed.append({'index': idx, 'type': ot, 'obj_id': int(wr['id']), 'row': wr})
    indexed.sort(key=lambda x: x['index'])
    if len(indexed) < 3 and route['kind'] == 'material' and route['id'] in _MAT_CONTRACTS:
        c = _MAT_CONTRACTS[route['id']]
        indexed = []
        for s in (c.get('stages') or []):
            oid = int(s['object_id'])
            if oid in wm_by_id:
                indexed.append({'index': int(s['index']), 'type': int(s['type']), 'obj_id': oid, 'row': wm_by_id[oid]})
        indexed.sort(key=lambda x: x['index'])
    if not indexed:
        # 兜底：从 worldmap 顺序提取 type=13 -> type=50 -> chest
        idx = 1
        for ot_want in (13, 50, 30):
            for wr in wm:
                sp = _SPAWNERS.get(int(wr.get('spawnerId') or 0)) or {}
                if int(sp.get('objectType') or 0) == ot_want:
                    indexed.append({'index': idx, 'type': ot_want, 'obj_id': int(wr['id']), 'row': wr})
                    idx += 1
    _STAGE_CACHE[key] = indexed
    return indexed


def _teaching_scene_enemy_counts(scene_id):
    counts = {}
    for wr in content.table('worldmap_%d' % int(scene_id)):
        if not isinstance(wr, dict):
            continue
        sp = _SPAWNERS.get(int(wr.get('spawnerId') or 0)) or {}
        if int(sp.get('objectType') or 0) != 50:
            continue
        eg = _ENEMY_GROUPS.get(int(wr.get('expandId') or 0)) or {}
        for tok in str(eg.get('enemyList') or '').split('|'):
            if not tok.strip().isdigit():
                continue
            ep = _ENEMY_PACKS.get(int(tok)) or {}
            eid = int(ep.get('enemyId') or 0)
            if eid > 0:
                counts[eid] = counts.get(eid, 0) + 1
    return counts


def resolve_teaching_route(task_id):
    """[R33b] 解析入门训练 train_task -> 完整有序教学场景列表（支持 1~2 阶段连续场景转移与试用编队）。"""
    _ensure_tables()
    tid = int(task_id or 0)
    if tid in _TEACH_SCENE_CACHE:
        return _TEACH_SCENE_CACHE[tid]
    tr = _TRAIN_TASKS.get(tid)
    if not tr:
        return None
    did = int(tr.get('dungeonId') or 0)
    drow = _DUNGEONS.get(did)
    if not drow:
        return None

    hi_map = {int(r['id']): r for r in content.table('hero_interim') if isinstance(r, dict) and r.get('id') is not None}
    hig_map = {int(r['id']): r for r in content.table('heropet_interim_group') if isinstance(r, dict) and r.get('id') is not None}
    preview_ids = [int(x) for x in str(tr.get('showTeamInterim') or '').split('|') if x.strip().isdigit()]
    wanted_heroes = [int((hi_map.get(pid_i) or {}).get('heroId') or 0) for pid_i in preview_ids]
    wanted_first = wanted_heroes[0] if wanted_heroes else 0

    expected = {}
    for tok in str(drow.get('enemy') or '').split('|'):
        ps = tok.split('#')
        if len(ps) >= 2 and ps[0].isdigit() and ps[1].isdigit():
            expected[int(ps[0])] = expected.get(int(ps[0]), 0) + int(ps[1])

    candidates = []
    fallback_scene = None
    for sc in _DSCENES.values():
        cid = int(sc['id'])
        city = _CITIES.get(cid)
        bp = _BLUEPRINTS.get(int(sc.get('blueprintId') or 0))
        if not city or int(city.get('type') or 0) != 2:
            continue
        if not bp or 'ast_teaching_dungeon_01' not in str(bp.get('path') or ''):
            continue
        if fallback_scene is None:
            fallback_scene = sc
        grp = hig_map.get(int(sc.get('trialsId') or 0)) or {}
        hero_ids = []
        for tok in str(grp.get('hero_id') or '').split('|'):
            ps = tok.split('#')
            if len(ps) >= 2 and ps[1].isdigit():
                hc = int((hi_map.get(int(ps[1])) or {}).get('heroId') or 0)
                if hc:
                    hero_ids.append(hc)
        if wanted_first and (not hero_ids or hero_ids[0] != wanted_first):
            continue
        ecounts = _teaching_scene_enemy_counts(cid)
        if expected and any((k not in expected or v > expected[k]) for k, v in ecounts.items()):
            continue
        if int(tr.get('groupType') or 0) == 1 and wanted_heroes and hero_ids != wanted_heroes:
            continue
        candidates.append({'scene': sc, 'heroes': hero_ids, 'counts': ecounts})

    selected = None
    if expected:
        for row in candidates:
            if row['counts'] == expected:
                selected = [row['scene']]
                break
        if selected is None:
            for a in candidates:
                for b in candidates:
                    if len(a['heroes']) < len(b['heroes']) and b['heroes'][:len(a['heroes'])] == a['heroes']:
                        merged = dict(a['counts'])
                        for k, v in b['counts'].items():
                            merged[k] = merged.get(k, 0) + v
                        if merged == expected:
                            selected = [a['scene'], b['scene']]
                            break
                if selected is not None:
                    break
    if not selected:
        selected = [candidates[0]['scene']] if candidates else ([fallback_scene] if fallback_scene else [])
    if not selected:
        return None

    scene_entries = []
    for sc in selected:
        scid = int(sc['id'])
        scene_entries.append({
            'scene': sc,
            'city': _CITIES[scid],
            'point': _borthpos_for_city(scid),
            'trial_group_id': int(sc.get('trialsId') or 0),
        })
    sc0 = scene_entries[0]
    cid0 = int(sc0['scene']['id'])
    route = {
        'kind': 'teaching',
        'id': tid,
        'group_id': int(drow.get('groupId') or 0),
        'difficulty': int(drow.get('dungeonGroupOrder') or 1),
        'row': tr,
        'dungeon': drow,
        'dungeon_id': did,
        'chest': None,
        'city': sc0['city'],
        'city_type': 2,
        'scene': sc0['scene'],
        'scenes': scene_entries,
        'map_id': cid0,
        'point': sc0['point'],
    }
    _TEACH_SCENE_CACHE[tid] = route
    return route


# ===== 3. 副本实体、敌群注册与同步包构造 =====

def _scene_mode_id(city_type, is_multi=0):
    """按 scene_mode 表把 world_city.type 映射为权威 SceneModeChange.mode（如 1->1, 2->6, 12->7）。"""
    ct = int(city_type or 1)
    mp = 1 if is_multi else 0
    for r in content.table('scene_mode'):
        if isinstance(r, dict) and int(r.get('sceneTypeId') or -1) == ct and int(r.get('isMultiPlay') or 0) == mp:
            return int(r['id'])
    return 1


def _wpos(pos):
    """按 AZUR_ZZ_POS 配置决定是否对 Position.x/y/z 预做 ZigZag（对齐 kcp_replay._wire_pos）。"""
    p = pos if isinstance(pos, dict) else {'x': 0, 'y': 0, 'z': 0}
    if os.environ.get('AZUR_ZZ_POS', '0') == '1':
        return {'x': int(p.get('x') or 0), 'y': int(p.get('y') or 0), 'z': int(p.get('z') or 0)}
    return {'x': pbcodec._zz(int(p.get('x') or 0)),
            'y': pbcodec._zz(int(p.get('y') or 0)),
            'z': pbcodec._zz(int(p.get('z') or 0))}


def _build_scene_objects_and_enemies(ws, run, route, now):
    """构建副本地图 WorldObj 列表，并向 world_combat 注册所有波次敌群实体（完整复用大世界真实战斗引擎）。"""
    cid = route['map_id']
    wm = content.table('worldmap_%d' % cid)
    stages = get_stages(route) if route['kind'] != 'teaching' else []
    stage_by_oid = {s['obj_id']: s for s in stages}
    cur_idx = int(run.get('stage_index') or (stages[0]['index'] if stages else 1))
    world_combat._ensure_tables()
    cmap = world_combat._combat_rt(ws, cid)
    entities = cmap['entities']

    objs = []
    active_group_oids = []
    for wr in wm:
        if not isinstance(wr, dict) or wr.get('id') is None:
            continue
        oid = int(wr['id'])
        sp = _SPAWNERS.get(int(wr.get('spawnerId') or 0)) or {}
        ot = int(sp.get('objectType') or 0)
        pos = _wpos(_parse_pos_cm(wr.get('position')))
        st = stage_by_oid.get(oid)
        if st:
            finished = st['index'] < cur_idx
            given_up = bool(run.get('chest_given_up'))
            active = (st['index'] == cur_idx or (st['type'] == 30 and finished)) and not (st['type'] == 30 and given_up)
            step = 1 if finished else 0
        else:
            finished = bool(wr.get('initialCompleteState'))
            active = True
            step = 1 if finished else 0

        obj = {
            'obj_id': oid,
            'active': active,
            'complete': finished,
            'pos': pos,
            'state_data': {'step': step, 'complete': finished},
            'time': int(run.get('start_time') or now),
            'next_time': 0,
        }
        if ot == 50:
            eg = _ENEMY_GROUPS.get(int(wr.get('expandId') or 0)) or {}
            packs = [int(x) for x in str(eg.get('enemyList') or '').split('|') if x.strip().isdigit()]
            monsters = []
            widxs = []
            for slot, ep_id in enumerate(packs):
                uid = (3 << 56) | (slot << 32) | oid
                ent = entities.get(uid)
                if ent is None:
                    edef = world_combat.resolve_enemy(ws, cid, uid)
                    if edef:
                        ent = dict(edef)
                    else:
                        ent = {
                            'guid': uid, 'kind': 3, 'slot': slot, 'obj_id': oid,
                            'group_id': int(wr.get('expandId') or 0), 'group_size': len(packs),
                            'pack_id': ep_id, 'config_id': ep_id, 'level': 10,
                            'max_hp': 5000, 'total_max_hp': 5000, 'phase_hps': [5000],
                            'is_boss': False, 'drop_id': '', 'level_step_drop': '',
                        }
                    dead = finished
                    ent['guid'] = uid
                    ent['uuid'] = uid
                    ent['phase'] = 0
                    ent['hp'] = 0 if dead else int(ent['max_hp'])
                    ent['sp'] = 0
                    ent['alive_state'] = 1 if dead else 0
                    ent['final_blow_guid'] = 0
                    ent['captured'] = False
                    ent['no_respawn'] = True
                    ent['no_world_drop'] = True
                    entities[uid] = ent
                if int(ent.get('hp') or 0) > 0:
                    widxs.append(slot)
                monsters.append({
                    'uid': uid, 'obj_type': 3, 'id': int(ent['config_id']),
                    'enemy_pack': int(ent['pack_id']), 'level': int(ent['level']),
                    'hp': int(ent['hp']),
                    'obj_key': {'obj_id': oid, 'obj_index': slot, 'group_id': int(wr.get('expandId') or 0)},
                    'move': {'pos': pos, 'move_status': 1, 'area_id': int(route['point'].get('area_id') or 0)},
                })
            obj['expand_data'] = {'battle_group': {'monsters': monsters, 'world_indexes': widxs}}
            # [R33c] 教学关无 autoBattleIndex 阶段表，敌群全灭时必须将 WorldObj.complete 置 True，客户端 ast_teaching_dungeon_01 蓝光传送阵才会激活！
            if route['kind'] == 'teaching' and monsters and not widxs:
                obj['active'] = False
                obj['complete'] = True
                obj['state_data'] = {'step': 1, 'complete': True}
            if obj['active'] and widxs:
                active_group_oids.append((oid, int(monsters[0]['level']) if monsters else 10, monsters))
        objs.append(obj)
    run['scene_objects'] = objs
    run['active_groups'] = [(oid, lv) for oid, lv, _ in active_group_oids]
    return objs, active_group_oids


def _campaign_info_payload(run):
    elapsed = (int(run['end_time']) - int(run['battle_start_time'])) if (run.get('end_time') and run.get('battle_start_time')) else 0
    rst = int(run.get('real_start_time') or 0)
    cur_map = int(run['map_id'])
    scene_ids = list(run.get('scenes') or [cur_map])
    if cur_map not in scene_ids:
        scene_ids.append(cur_map)
    done_scenes = set(int(x) for x in (run.get('completed_scenes') or []))
    scene_datas = []
    for sid in scene_ids:
        is_cur = (int(sid) == cur_map)
        is_done = (int(sid) in done_scenes) or (int(run.get('status') or 0) == 3)
        scene_datas.append({
            'scene_id': int(sid),
            'scene_status': 1 if is_done else 0,
            'cur_step': max(0, int(run.get('stage_index') or 1) - 1) if is_cur else 0,
            'objs': (run.get('scene_objects') or []) if is_cur else [],
        })
    return {
        'start_time': int(run.get('battle_start_time') or run.get('start_time') or 0),
        'real_start_time': rst,
        'status': int(run.get('status') or 2),
        'star': int(run.get('star_mask') or 0),
        'total_elapse_time': max(0, elapsed),
        'star_values': [],
        'win_values': [],
        'lose_values': [],
        'cur_scene_id': cur_map,
        'end_time': int(run.get('end_time') or 0),
        'dungeon_id': int(run['dungeon_id']),
        'dungeon_instance_id': int(run['dungeon_id']),
        'scene_datas': scene_datas,
    }


def _multi_campaign_info_payload(run, participants=1):
    st = int(run.get('status') or 2)
    if st == 2:
        wire_st = 3 if int(run.get('stage_index') or 1) > 1 else 2
    elif st == 3:
        wire_st = 4
    elif st == 4:
        wire_st = 5
    elif st == 5:
        wire_st = 6
    else:
        wire_st = 1
    bs = int(run.get('battle_start_time') or 0)
    et = int(run.get('end_time') or 0)
    return {
        'dungeon_id': int(run['dungeon_id']),
        'dungeon_player_num': int(participants),
        'status': wire_st,
        'start_time': bs * 1000,
        'end_time': et * 1000,
        'dungeon_scene_id': int(run['map_id']),
        'map_id': int(run['map_id']),
        'line_id': 1,
        'star': int(run.get('star_mask') or 0),
        'clearance_time': max(0, (et - bs) * 1000) if (et and bs) else 0,
    }


def _multi_base_info_payload(ws, pid, run, heroes, basic_info):
    ctrl = heroes[0] if heroes else {'guid': 1, 'conf_id': 199001, 'hero_lv': 1, 'hero_skin': 199001}
    hp, sp = content.hero_battle_limits(int(ctrl.get('conf_id') or 199001), int(ctrl.get('hero_lv') or 1), hero=ctrl)
    nm = basic_info.get('name') or b'Tester'
    nm_s = nm.decode('utf-8', errors='replace') if isinstance(nm, bytes) else str(nm)
    return {
        'dungeon_id': int(run['dungeon_id']),
        'dungeon_scene_id': int(run['map_id']),
        'player_list': [{
            'pid': int(pid),
            'data': {
                'name': nm_s,
                'lv': int(basic_info.get('lv') or 60),
                'wardrobe': basic_info.get('wardrobe') or {},
                'clothes': basic_info.get('clothes_info') or {},
            },
        }],
        'player_attr_list': [{
            'player_id': int(pid),
            'hero_id': int(ctrl.get('conf_id') or 199001),
            'hp': max(1, int(hp)),
            'max_hp': max(1, int(hp)),
            'sp': int(sp),
            'max_sp': max(1, int(sp)),
            'alive_state': 0,
        }],
        'team_option_list': [{'player_id': int(pid), 'stay': True}],
        'player_status_list': [{'player_id': int(pid), 'status': 1}],
    }


def _stamina_box_payload(run, route):
    if not run.get('battle_complete') or not route.get('chest'):
        return {'boxes': []}
    ch = route['chest']
    claimed = bool(run.get('chest_claimed'))
    given_up = bool(run.get('chest_given_up'))
    return {
        'boxes': [{
            'box_id': int(ch['id']),
            'finish_time': 0 if (claimed or given_up) else int(run.get('chest_ready_time') or run.get('end_time') or int(time.time())),
            'map_id': int(run['map_id']),
            'box_count': int(run.get('claim_times') or 1) if claimed else 0,
            'stage_type': 4 if route['kind'] in ('material', 'weekly') else 1,
            'stage_id': int(run['dungeon_id']),
        }]
    }


def _world_map_notify_pb(pid, map_id, cmd, objs, player_entry=None, area_id=0, campaign_start=None):
    mi = {
        'creator_id': int(pid),
        'map_id': int(map_id),
        'exist': True,
        'area_id': int(area_id or 0),
        'area_line': 1,
        'objs': objs or [],
    }
    if player_entry is not None:
        mi['players'] = [player_entry]
    obj = {
        'cmd': int(cmd),
        'creator_id': int(pid),
        'map_id': int(map_id),
        'player_id': int(pid),
        'notify_id': int(pid),
        'zone_id': 0,
        'client_trans_data': 0,
        'map_info': mi,
    }
    if campaign_start:
        obj['campaign_start'] = campaign_start
    return pbcodec.encode('protocal.cs.WorldMapNotify', obj)


def _active_enemy_battle_packets(ws, run, route, prev_oid=None):
    """推送当前激活波次的 10009 血量 + (多人副本)11063 AOI 出现 + 11067 战斗控制权。"""
    cid = route['map_id']
    cmap = world_combat._combat_rt(ws, cid)
    entities = cmap['entities']
    pkts = []
    infos = []
    active_oids = {int(oid) for oid, _ in (run.get('active_groups') or [])}
    active_ents = []
    for ent in entities.values():
        if int(ent.get('obj_id') or 0) in active_oids:
            uid = int(ent.get('guid') or ent.get('uuid') or 0)
            infos.append({
                'uuid': uid,
                'hp': int(ent['hp']),
                'sp': int(ent.get('sp') or 0),
                'alive_state': int(ent.get('alive_state') or (0 if int(ent['hp']) > 0 else 1)),
                'reason': 1,
            })
            if int(ent['hp']) > 0:
                active_ents.append(ent)
    if infos:
        pkts.append((10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {'infos': infos})))
    is_single = (route['city_type'] == 2)
    if not is_single:
        if prev_oid:
            for ent in entities.values():
                if int(ent.get('obj_id') or 0) == int(prev_oid):
                    puid = int(ent.get('guid') or ent.get('uuid') or 0)
                    if puid:
                        pkts.append((11068, pbcodec.encode('protocal.cs.SCControlChangeByDel', {'agent_uid': puid})))
                        pkts.append((11066, pbcodec.encode('protocal.cs.SCObjDisappear', {'agent_uid': puid})))
        for ent in active_ents:
            auid = int(ent.get('guid') or ent.get('uuid') or 0)
            _pinfo = None
            _phps = ent.get('phase_hps') or []
            if len(_phps) >= 2:
                _pidx = min(int(ent.get('phase') or 0), len(_phps) - 1)
                _php = int(_phps[_pidx])
                _pinfo = {'uuid': auid, 'phase': _pidx, 'base_hp': _php, 'extra_hp': 0, 'max_hp': _php}
            pkts.append((11063, world_combat.encode_sc_obj_appear(
                agent_uid=auid, agent_type=4,
                obj_id=int(ent.get('obj_id') or 0), obj_type=3, obj_index=int(ent.get('slot') or 0),
                unit_id=auid, hp=int(ent['hp']), sp=int(ent.get('sp') or 0),
                enemy_pack=int(ent.get('pack_id') or 0), mob_cfg_id=int(ent.get('config_id') or 0),
                lv=int(ent.get('level') or 10), phase_info=_pinfo,
            )))
            pkts.append((11067, pbcodec.encode('protocal.cs.SCControlChangeByAdd', {
                'agent_uid': auid, 'cli_data': {'uuid': auid},
            })))
        if run.get('battle_complete') and not run.get('chest_claimed') and not run.get('chest_given_up') and route.get('chest'):
            coid = int(route['chest']['worldmapid'])
            pkts.append((11063, world_combat.encode_sc_obj_appear(
                agent_uid=(8 << 56) | coid, agent_type=9,
                obj_id=coid, obj_type=0, obj_index=0, unit_id=(8 << 56) | coid,
            )))
    return pkts


def _sync_entrust_packets(ws, pid, run, route, heroes, basic_info):
    pkts = []
    active = int(run.get('status') or 0) in (2, 3, 4)
    if route['city_type'] == 2:
        pkts.append((9505, pbcodec.encode('protocal.cs.CampaignInfo', _campaign_info_payload(run))))
    else:
        if active:
            pkts.append((9567, pbcodec.encode('protocal.cs.MultiCampaignBaseInfo',
                                              _multi_base_info_payload(ws, pid, run, heroes, basic_info))))
        mi = _multi_campaign_info_payload(run, participants=1)
        pkts.append((9512, pbcodec.encode('protocal.cs.SCMultiCampaignInfoSync', {'camp': [mi]})))
        pkts.append((9513, pbcodec.encode('protocal.cs.MultiCampaignInfo', mi if active else {**mi, 'status': 1})))
    pkts.append((9590, pbcodec.encode('protocal.cs.SCPlayerDmgInfoSync', {
        'info': [{'player_id': int(pid), 'sum_dmg': int(run.get('damage_total') or 0)}]
    })))
    if run.get('battle_complete'):
        if route['kind'] == 'material':
            pkts.append((11600, pbcodec.encode('protocal.cs.SCDungeonMaterialInfoSync', material_info_payload(ws))))
        elif route['kind'] == 'entrust':
            pkts.append((9516, pbcodec.encode('protocal.cs.SCEntrustInfoSync', entrust_info_payload(ws))))
        elif route['kind'] == 'teaching':
            pkts.append((11001, pbcodec.encode('protocal.cs.CSRepeatedUint32', teach_info_payload(ws))))
        if route.get('chest'):
            pkts.append((9002, pbcodec.encode('protocal.cs.SCStaminaBoxSync', _stamina_box_payload(run, route))))
    return pkts


def _make_player_entry(pid, heroes, pos_wire, angle, area_id, now, basic_info=None, team_group=None):
    """[R33b] 构造完整 WorldMapPlayer（必须用 player_id + host + name + face + clothes_info，客户端才会定位并传送主角！）。"""
    if isinstance(team_group, dict) and team_group.get('heros'):
        grp = team_group
    else:
        g0 = int(heroes[0]['guid']) if heroes else 1
        hguids = [int(h['guid']) for h in heroes[:3]] if heroes else [g0]
        grp = {
            'heros': hguids, 'control': g0, 'hero_mid': hguids,
            'pets': [0] * len(hguids), 'pet_cfgid': [0] * len(hguids),
        }
    bi = basic_info if isinstance(basic_info, dict) else {}
    nm = bi.get('name') or b'Tester'
    if isinstance(nm, str):
        nm = nm.encode('utf-8')
    sex = int(bi.get('sex') or 2)
    face = bi.get('wardrobe') or content.wardrobe(sex=sex)
    clothes = bi.get('clothes_info') or content.default_clothes_info(sex=sex)
    return {
        'player_id': int(pid),
        'status': 0,
        'host': True,
        'mount_status': 0,
        'name': nm,
        'face': face,
        'clothes_info': clothes,
        'move': [{
            'pos': pos_wire, 'angle': int(angle or 0),
            'move_status': 1, 'area_id': int(area_id or 0),
            'is_ground': 1, 'timestamp': int(now * 1000),
        }],
        'group': grp,
    }


def _current_route_point(route, run):
    if route['kind'] == 'teaching' and route.get('scenes'):
        cur_m = int(run.get('map_id') or route['map_id'])
        for se in route['scenes']:
            if int(se['scene']['id']) == cur_m:
                return se['point']
    return route['point']


# ===== 4. 核心处理器：进副本 / 加载完成 / 触发与波次 / 试用编队 / 领宝箱 / 领星奖 / 重开 / 退出 =====

def start_dungeon(ws, pid, kind, eid, heroes, basic_info, restart=False, now=None, team_group=None):
    """统一入口：主线委托(entrust) / 日常材料本(material) / 周本(weekly) / 入门训练(teaching)。"""
    _ensure_tables()
    now = int(now or time.time())
    st = ensure_state(ws)
    route = resolve_teaching_route(eid) if kind == 'teaching' else resolve_route(kind, eid)
    if not route:
        return {'ok': False, 'packets': [], 'reason': 'route_not_found'}

    old_run = ws.get('entrust_run')
    return_world = (old_run.get('return_world') if isinstance(old_run, dict) and old_run.get('return_world') else {
        'map_id': int(ws.get('map_id') or 100),
        'pos': copy.deepcopy(ws.get('live_pos') or {'x': 0, 'y': 0, 'z': 0}),
        'angle': int(ws.get('live_angle') or 0),
        'area_id': int(ws.get('live_area_id') or 100004),
    })

    stages = get_stages(route) if kind != 'teaching' else []
    inst_id = int(st.get('next_instance_id') or 1)
    st['next_instance_id'] = inst_id + 1
    scene_ids = [int(s['scene']['id']) for s in route.get('scenes') or []] if kind == 'teaching' else [int(route['map_id'])]
    run = {
        'kind': kind,
        'entrust_id': int(route['id']),
        'dungeon_id': int(route['dungeon_id']),
        'map_id': int(route['map_id']),
        'scenes': scene_ids,
        'completed_scenes': [],
        'instance_id': inst_id,
        'status': 2,
        'stage_index': stages[0]['index'] if stages else 1,
        'star_mask': 0,
        'star': 0,
        'damage_total': 0,
        'start_time': now,
        'battle_start_time': now if kind == 'teaching' else 0,
        'real_start_time': now if kind == 'teaching' else 0,
        'battle_complete': False,
        'chest_claimed': False,
        'chest_given_up': False,
        'return_world': return_world,
    }
    ws['entrust_run'] = run
    ws['map_id'] = int(route['map_id'])
    ws.pop('combat_rt', None)

    objs, _ = _build_scene_objects_and_enemies(ws, run, route, now)
    pkts = [(10808, b'')]
    # [R33c] 若从上一关直接进入下一关/重开（如主线委托 1->2），先彻底关闭旧 Campaign 状态并清空旧体力宝箱，防止第二关结算面板被旧状态阻塞！
    if isinstance(old_run, dict):
        pkts.append((9002, pbcodec.encode('protocal.cs.SCStaminaBoxSync', {'boxes': []})))
        if int(old_run.get('dungeon_id') or 0) != int(route['dungeon_id']) or int(old_run.get('status') or 0) == 3:
            pkts.append((9505, pbcodec.encode('protocal.cs.CampaignInfo', {
                'status': 5 if int(old_run.get('status') or 0) == 3 else 1,
                'dungeon_id': int(old_run.get('dungeon_id') or 0),
                'cur_scene_id': int(old_run.get('map_id') or 0),
            })))
    else:
        pkts.append((9002, pbcodec.encode('protocal.cs.SCStaminaBoxSync', {'boxes': []})))
    if kind == 'teaching':
        pkts.append((11001, pbcodec.encode('protocal.cs.CSRepeatedUint32', teach_info_payload(ws))))
    elif route['city_type'] != 2:
        pkts.append((9513, pbcodec.encode('protocal.cs.MultiCampaignInfo',
                                          {'status': 1, 'dungeon_id': int(route['dungeon_id'])})))
    pkts.extend(_sync_entrust_packets(ws, pid, run, route, heroes, basic_info))

    pt = _current_route_point(route, run)
    cs_start = {'group_id': route['group_id'], 'difficulty': route.get('difficulty', 1)} if kind == 'teaching' else None
    cmd = 49 if (restart and old_run and int(old_run.get('map_id') or 0) == int(route['map_id'])) else 256
    pkts.append((9103, _world_map_notify_pb(
        pid, route['map_id'], cmd, objs,
        player_entry=_make_player_entry(pid, heroes, _wpos(pt['pos']), pt.get('angle') or 0,
                                        pt.get('area_id') or 0, now, basic_info=basic_info, team_group=team_group),
        area_id=pt.get('area_id') or 0,
        campaign_start=cs_start,
    )))
    pkts.append((11055, pbcodec.encode('protocal.cs.SceneModeChange', {'mode': _scene_mode_id(route['city_type'])})))
    # [R33b] 对齐 LurukaPS world.js:308：CutWorld 切图会清空前场景的 DungeonManager 缓存，9103 之后必须重绑 9505/9513
    if route['city_type'] == 2:
        pkts.append((9505, pbcodec.encode('protocal.cs.CampaignInfo', _campaign_info_payload(run))))
    else:
        mi = _multi_campaign_info_payload(run, participants=1)
        pkts.append((9513, pbcodec.encode('protocal.cs.MultiCampaignInfo', mi)))
    pkts.extend(_active_enemy_battle_packets(ws, run, route))
    return {'ok': True, 'packets': pkts, 'route': route, 'run': run}


def handle_enter_dungeon_scene(ws, pid, req, heroes, basic_info, now=None, team_group=None):
    """[R33b] 处理 9506 CSProtoEnterDungeonScene：支持多场景教学关通过传送阵切换下一场景，或单场景就绪重绑。"""
    now = int(now or time.time())
    run = ws.get('entrust_run')
    if not isinstance(run, dict):
        return []
    route = resolve_teaching_route(run['entrust_id']) if run['kind'] == 'teaching' else resolve_route(run['kind'], run['entrust_id'])
    if not route:
        return []
    req_sid = int((req or {}).get('scene_id') or 0)
    scenes = list(run.get('scenes') or [int(run['map_id'])])
    if req_sid > 0 and req_sid != int(run['map_id']) and req_sid in scenes:
        done = run.setdefault('completed_scenes', [])
        if int(run['map_id']) not in done:
            done.append(int(run['map_id']))
        run['map_id'] = req_sid
        run['stage_index'] = 1
        ws['map_id'] = req_sid
        ws.pop('combat_rt', None)
        # 同步构造新场景对象与出生点
        route_sub = dict(route)
        route_sub['map_id'] = req_sid
        pt = _current_route_point(route, run)
        route_sub['point'] = pt
        objs, _ = _build_scene_objects_and_enemies(ws, run, route_sub, now)
        pkts = [(10808, b''), (9505, pbcodec.encode('protocal.cs.CampaignInfo', _campaign_info_payload(run)))]
        pkts.append((9103, _world_map_notify_pb(
            pid, req_sid, 256, objs,
            player_entry=_make_player_entry(pid, heroes, _wpos(pt['pos']), pt.get('angle') or 0,
                                            pt.get('area_id') or 0, now, basic_info=basic_info, team_group=team_group),
            area_id=pt.get('area_id') or 0,
        )))
        pkts.append((11055, pbcodec.encode('protocal.cs.SceneModeChange', {'mode': _scene_mode_id(route['city_type'])})))
        pkts.append((9505, pbcodec.encode('protocal.cs.CampaignInfo', _campaign_info_payload(run))))
        pkts.extend(_active_enemy_battle_packets(ws, run, route_sub))
        return pkts
    return handle_scene_load_ready(ws, pid, heroes, basic_info, is_multi_finish=False, now=now)


def start_multi_campaign(ws, pid, req, heroes, basic_info, now=None, team_group=None):
    """处理 9510 CSProtoMultiCampaignCreate：按 dungeon_id 自动路由到日常材料本(92关)或周本(18关)。"""
    _ensure_tables()
    did = int((req or {}).get('dungeon_id') or 0)
    if did in _WEEKLY_BY_DUNGEON:
        return start_dungeon(ws, pid, 'weekly', int(_WEEKLY_BY_DUNGEON[did]['id']), heroes, basic_info, now=now, team_group=team_group)
    if did in _MATERIAL_BY_DUNGEON:
        return start_dungeon(ws, pid, 'material', int(_MATERIAL_BY_DUNGEON[did]['id']), heroes, basic_info, now=now, team_group=team_group)
    return {'ok': False, 'packets': [], 'reason': 'unknown_dungeon_id:%d' % did}


def handle_scene_load_ready(ws, pid, heroes, basic_info, is_multi_finish=False, now=None):
    """处理 9506/9509/9596/9602/9604：客户端副本场景加载完成后，推 9603 + 11055 + 活跃波次控制权。"""
    now = int(now or time.time())
    run = ws.get('entrust_run')
    if not isinstance(run, dict):
        return [(9603, pbcodec.encode('protocal.cs.CSUint32', {'u32': int(pid)}))] if is_multi_finish else []
    route = resolve_teaching_route(run['entrust_id']) if run['kind'] == 'teaching' else resolve_route(run['kind'], run['entrust_id'])
    if not route:
        return []
    _build_scene_objects_and_enemies(ws, run, route, now)
    pkts = _sync_entrust_packets(ws, pid, run, route, heroes, basic_info)
    if is_multi_finish:
        pkts.append((9603, pbcodec.encode('protocal.cs.CSUint32', {'u32': int(pid)})))
    pkts.append((11055, pbcodec.encode('protocal.cs.SceneModeChange', {'mode': _scene_mode_id(route['city_type'])})))
    pkts.extend(_active_enemy_battle_packets(ws, run, route))
    return pkts


def _settle_victory(ws, run, route, now):
    """结算通关：写入星级与通关记录（主线委托/材料本/周本/入门训练），返回首通/教学直发奖励。"""
    st = ensure_state(ws)
    run['battle_complete'] = True
    run['status'] = 3
    run['end_time'] = now
    run['chest_ready_time'] = now
    run['star_mask'] = 0b111
    run['star'] = 3
    direct_rewards = []
    kind = route['kind']
    eid = int(route['id'])
    if kind == 'material':
        old = st['material_records'].get(str(eid)) or {}
        st['material_records'][str(eid)] = {
            'material_id': eid,
            'material_star': int(old.get('material_star') or 0) | 0b111,
            'success_time': now,
            'difficulty_id': int(route['row'].get('diff') or 1),
            'success_count': int(old.get('success_count') or 0) + 1,
        }
    elif kind == 'weekly':
        old = st['weekly_records'].get(str(eid)) or {}
        bs = int(run.get('battle_start_time') or now)
        st['weekly_records'][str(eid)] = {
            'weekly_id': eid,
            'dungeon_id': int(route['dungeon_id']),
            'map_id': int(route['map_id']),
            'star': int(old.get('star') or 0) | 0b111,
            'success_count': int(old.get('success_count') or 0) + 1,
            'success_time': now,
            'clearance_time': max(1000, (now - bs) * 1000),
        }
    elif kind == 'entrust':
        old = st['records'].get(str(eid)) or {}
        st['records'][str(eid)] = {
            'entrust_id': eid,
            'entrust_star': max(3, int(old.get('entrust_star') or 0)),
            'success_time': int(old.get('success_time') or now),
            'group_id': int(route['group_id']),
            'difficulty_id': 0,
            'entrust_start_bit': int(old.get('entrust_start_bit') or 0) | 0b111,
        }
    elif kind == 'teaching':
        tlist = st.setdefault('teaching_records', [])
        if eid not in tlist:
            tlist.append(eid)
            direct_rewards.extend(_parse_rewards(route['row'].get('passReward'), keep_all_types=True))
    return _merge_rewards(direct_rewards)


def handle_dungeon_object_interact(ws, pid, obj_ids, heroes, basic_info, spend_fn=None, now=None, team_group=None):
    """在 9133 交互中接管副本内的触发点(type=13)、宝箱(type=30)与教学传送阵(type=303)。返回 (handled, packets, rewards)。"""
    run = ws.get('entrust_run')
    if not isinstance(run, dict) or int(ws.get('map_id') or 0) != int(run.get('map_id') or -1):
        return False, [], []
    now = int(now or time.time())
    if run['kind'] == 'teaching':
        _ensure_tables()
        cid = int(run['map_id'])
        wm = {int(r['id']): r for r in content.table('worldmap_%d' % cid) if isinstance(r, dict) and r.get('id') is not None}
        for oid in (obj_ids or []):
            oid = int(oid or 0)
            wr = wm.get(oid) or {}
            sp = _SPAWNERS.get(int(wr.get('spawnerId') or 0)) or {}
            ot = int(sp.get('objectType') or 0)
            if ot in (303, 13, 30) or int(wr.get('spawnerId') or 0) == 26003:
                route = resolve_teaching_route(run['entrust_id'])
                if not route:
                    return False, [], []
                scenes = list(run.get('scenes') or [cid])
                idx = scenes.index(cid) if cid in scenes else len(scenes) - 1
                if idx + 1 < len(scenes):
                    pkts = handle_enter_dungeon_scene(ws, pid, {'scene_id': scenes[idx + 1]},
                                                      heroes, basic_info, now=now, team_group=team_group)
                    return True, pkts, []
                done = run.setdefault('completed_scenes', [])
                if cid not in done:
                    done.append(cid)
                rwds = _settle_victory(ws, run, route, now) if not run.get('battle_complete') else []
                route_sub = dict(route); route_sub['map_id'] = cid; route_sub['point'] = _current_route_point(route, run)
                objs, _ = _build_scene_objects_and_enemies(ws, run, route_sub, now)
                pkts = _sync_entrust_packets(ws, pid, run, route_sub, heroes, basic_info)
                pkts.append((9103, _world_map_notify_pb(pid, cid, 47, objs, area_id=route_sub['point'].get('area_id') or 0)))
                return True, pkts, rwds
        return False, [], []
    route = resolve_route(run['kind'], run['entrust_id'])
    if not route:
        return False, [], []
    stages = get_stages(route)
    cur_idx = int(run.get('stage_index') or 1)
    for oid in (obj_ids or []):
        oid = int(oid or 0)
        pos = next((i for i, s in enumerate(stages) if s['obj_id'] == oid), -1)
        if pos < 0:
            continue
        stage = stages[pos]
        if stage['type'] == 13 and stage['index'] == cur_idx and pos + 1 < len(stages):
            run['stage_index'] = stages[pos + 1]['index']
            run['battle_start_time'] = now
            run['real_start_time'] = now
            objs, _ = _build_scene_objects_and_enemies(ws, run, route, now)
            pkts = _sync_entrust_packets(ws, pid, run, route, heroes, basic_info)
            pkts.append((11055, pbcodec.encode('protocal.cs.SceneModeChange', {'mode': _scene_mode_id(route['city_type'])})))
            pkts.append((9103, _world_map_notify_pb(pid, route['map_id'], 47, objs, area_id=route['point'].get('area_id') or 0)))
            pkts.extend(_active_enemy_battle_packets(ws, run, route))
            return True, pkts, []
        if stage['type'] == 30 and run.get('battle_complete') and not run.get('chest_claimed'):
            # 玩家直接与体力宝箱交互（兼容不走 9974 的旧触发路径）
            res = handle_stamina_box_get(ws, pid, {'box_id': int(route['chest']['id']), 'times': 1},
                                         heroes, basic_info, spend_fn=spend_fn, now=now)
            return True, res['packets'], res['rewards']
    return False, [], []


def handle_story_kill(ws, pid, req, heroes, basic_info, now=None):
    """[R33b] 处理 10799 CSProtoStoryKill：教学关脚本斩杀敌方实体并推进波次/通关。"""
    run = ws.get('entrust_run')
    if not isinstance(run, dict):
        return [], []
    cid = int(run['map_id'])
    now = int(now or time.time())
    guids = [int(x) for x in ((req or {}).get('guid') or []) if int(x or 0) > 0]
    rt = world_combat._combat_rt(ws, cid)
    infos = []
    kills = []
    for g in guids:
        ent = rt['entities'].get(g)
        if ent is not None and int(ent.get('hp') or 0) > 0:
            ent['hp'] = 0
            ent['alive_state'] = 1
            ent['died_at'] = now
            kills.append(ent)
            infos.append({'uuid': g, 'hp': 0, 'sp': 0, 'alive_state': 1, 'reason': 0})
    pkts = []
    if infos:
        pkts.append((10009, pbcodec.encode('protocal.cs.SCObjBattleInfoSync', {'infos': infos})))
    adv_pkts, rwds = advance_combat_on_kills(ws, pid, kills, 0, heroes, basic_info, now=now)
    pkts.extend(adv_pkts)
    return pkts, rwds


# ===== 4b. [R33b] 教学/剧情试用编队（5987 CSProtoTrialGroupChange -> 5988 CSTrialDatas）=====

def _trial_hero_guid(pid, interim_id):
    return (5 << 56) | (int(interim_id) << 32) | int(pid)


def _trial_pet_guid(pid, custom_id):
    return (9 << 56) | (int(custom_id) << 32) | int(pid)


def trial_datas_payload(ws):
    tg = ws.get('trial_group')
    if not isinstance(tg, dict):
        return {'trial_heros': [], 'trial_pets': []}
    return {
        'trial_heros': list(tg.get('heroes') or []),
        'trial_pets': list(tg.get('pets') or []),
    }


def _build_trial_hero_item(pid, cfg, sex=2):
    hid = int(cfg.get('heroId') or 199001)
    if int(cfg.get('heroType') or 0) == 1 and hid in (199001, 199002):
        hid = 199002 if int(sex or 2) == 1 else 199001
    lv = max(1, int(cfg.get('level') or 1))
    rank = int(cfg.get('rank') or 1)
    star = int(cfg.get('starLevel') or 0)
    guid = _trial_hero_guid(pid, int(cfg['id']))
    sk_lvs = [int(x) for x in str(cfg.get('skilllevel') or '').split('|') if x.strip().isdigit()]
    hero = content.build_hero_item(guid, hid, lv=lv, rank=rank, star=star) if hasattr(content, 'build_hero_item') else {
        'guid': guid, 'conf_id': hid, 'hero_lv': lv, 'hero_exp': 0, 'hero_rank': rank,
        'hero_star': star, 'hero_skin': hid, 'wguid': 0, 'pet_id': 0,
        'skill_infos': [{'skill_id': i + 1, 'skill_lv': slv} for i, slv in enumerate(sk_lvs)],
    }
    hero['guid'] = guid
    hero['conf_id'] = hid
    hero['hero_lv'] = lv
    hero['hero_rank'] = rank
    hero['hero_star'] = star
    return hero


def _build_trial_pet_item(pid, cfg, hero_guid=0):
    guid = _trial_pet_guid(pid, int(cfg['id']))
    pet_id = int(cfg.get('petId') or 500001)
    lv = max(1, int(cfg.get('level') or 1))
    return {
        'guid': guid,
        'config_id': pet_id,
        'pet_name': b'',
        'lv': lv,
        'exp': 0,
        'hero_id': int(hero_guid or 0),
        'box_id': 0,
        'is_lock': False,
        'favor_lv': 1,
        'favor_exp': 0,
        'comprehension': [],
        'inherent_skills': [],
        'gene_infos': [],
    }


def clear_trial_group(ws, gmgrs):
    """清理当前试用编队并恢复原 1 号编队，返回是否发生变更。"""
    tg = ws.pop('trial_group', None)
    if not isinstance(tg, dict):
        return False
    mgr = next((m for m in (gmgrs or []) if int(m.get('type') or 0) == 1), (gmgrs[0] if gmgrs else None))
    if isinstance(mgr, dict):
        mgr['groups'] = [g for g in (mgr.get('groups') or []) if int(g.get('id') or 0) != 0]
        mgr['cur_group'] = int(tg.get('previous_group') or 1)
    return True


def handle_trial_group_change(ws, pid, req, heroes, pets, gmgrs, basic_info, now=None):
    """[R33b] 处理 5987 CSProtoTrialGroupChange：按 heropet_interim_group 切换教学/剧情试用编队。"""
    _ensure_tables()
    now = int(now or time.time())
    is_open = bool((req or {}).get('open'))
    trial_id = int((req or {}).get('trial_id') or 0)
    mgr = next((m for m in (gmgrs or []) if int(m.get('type') or 0) == 1), (gmgrs[0] if gmgrs else None))
    if not isinstance(mgr, dict):
        return {'changed': False, 'trial_heroes': [], 'trial_pets': [], 'trial_group_payload': None}

    if not is_open:
        chg = clear_trial_group(ws, gmgrs)
        return {'changed': chg, 'trial_heroes': [], 'trial_pets': [], 'trial_group_payload': None}

    hi_map = {int(r['id']): r for r in content.table('hero_interim') if isinstance(r, dict) and r.get('id') is not None}
    pc_map = {int(r['id']): r for r in content.table('pet_customized') if isinstance(r, dict) and r.get('id') is not None}
    hig_map = {int(r['id']): r for r in content.table('heropet_interim_group') if isinstance(r, dict) and r.get('id') is not None}

    hero_specs = []
    pet_specs = []
    ctrl_interim_id = 0
    if trial_id > 0 and trial_id in hig_map:
        row = hig_map[trial_id]
        ctrl_interim_id = int(row.get('control') or 0)
        for tok in str(row.get('hero_id') or '').split('|'):
            ps = tok.split('#')
            if len(ps) == 2 and ps[1].isdigit():
                hero_specs.append((int(ps[0]) - 1 if int(ps[0]) > 0 else -1, int(ps[1])))
        for tok in str(row.get('pet_id') or '').split('|'):
            ps = tok.split('#')
            if len(ps) == 2 and ps[1].isdigit():
                pet_specs.append((int(ps[0]) - 1 if int(ps[0]) > 0 else -1, int(ps[1])))
    else:
        for item in ((req or {}).get('trial_heros') or []):
            if isinstance(item, dict) and int(item.get('id') or 0) > 0:
                hero_specs.append((int(item.get('pos', -1)), int(item['id'])))
        for item in ((req or {}).get('trial_pets') or []):
            if isinstance(item, dict) and int(item.get('id') or 0) > 0:
                pet_specs.append((int(item.get('pos', -1)), int(item['id'])))
        tc = (req or {}).get('trial_control')
        if isinstance(tc, dict) and int(tc.get('id') or 0) > 0:
            ctrl_interim_id = int(tc['id'])

    if not hero_specs:
        return {'changed': False, 'trial_heroes': [], 'trial_pets': [], 'trial_group_payload': None}

    sex = int((basic_info or {}).get('sex') or 2)
    trial_heroes = []
    slots = [{'hero_id': 0, 'pet_id': 0}, {'hero_id': 0, 'pet_id': 0}, {'hero_id': 0, 'pet_id': 0}]
    hero_by_interim = {}
    for pos, iid in hero_specs[:3]:
        cfg = hi_map.get(iid)
        if not cfg:
            continue
        h = _build_trial_hero_item(pid, cfg, sex=sex)
        trial_heroes.append(h)
        hero_by_interim[iid] = h
        slot_i = pos if (0 <= pos < 3 and slots[pos]['hero_id'] == 0) else next((i for i in range(3) if slots[i]['hero_id'] == 0), -1)
        if slot_i >= 0:
            slots[slot_i]['hero_id'] = int(h['guid'])

    trial_pets = []
    for idx_p, (pos, pcid) in enumerate(pet_specs[:3]):
        pcfg = pc_map.get(pcid)
        if not pcfg:
            continue
        slot_i = pos if (0 <= pos < 3) else idx_p
        hguid = slots[slot_i]['hero_id'] if (0 <= slot_i < 3) else 0
        pt = _build_trial_pet_item(pid, pcfg, hero_guid=hguid)
        trial_pets.append(pt)
        if 0 <= slot_i < 3:
            slots[slot_i]['pet_id'] = int(pt['guid'])
            for h in trial_heroes:
                if int(h['guid']) == hguid:
                    h['pet_id'] = int(pt['guid'])

    if not trial_heroes:
        return {'changed': False, 'trial_heroes': [], 'trial_pets': [], 'trial_group_payload': None}

    prev_grp = int((ws.get('trial_group') or {}).get('previous_group') or mgr.get('cur_group') or 1)
    if prev_grp == 0:
        prev_grp = 1
    ctrl_guid = int(hero_by_interim[ctrl_interim_id]['guid']) if ctrl_interim_id in hero_by_interim else int(trial_heroes[0]['guid'])
    ws['trial_group'] = {
        'previous_group': prev_grp,
        'trial_id': trial_id,
        'heroes': trial_heroes,
        'pets': trial_pets,
    }
    mgr['groups'] = [g for g in (mgr.get('groups') or []) if int(g.get('id') or 0) != 0]
    mgr['groups'].append({'id': 0, 'group_name': b'Trial', 'heros': slots, 'control': ctrl_guid})
    mgr['cur_group'] = 0

    hids = [int(s['hero_id']) for s in slots if int(s['hero_id'])]
    pids = [int(s['pet_id']) for s in slots if int(s['hero_id'])]
    pmap = {int(p['guid']): int(p['config_id']) for p in trial_pets}
    pcfg_ids = [pmap.get(pg, 0) if pg else 0 for pg in pids]
    tgrp = {'heros': hids, 'hero_mid': list(hids), 'pets': pids, 'pet_cfgid': pcfg_ids, 'control': ctrl_guid}
    return {'changed': True, 'trial_heroes': trial_heroes, 'trial_pets': trial_pets, 'trial_group_payload': tgrp}


def advance_combat_on_kills(ws, pid, kills, dmg_delta, heroes, basic_info, now=None):
    """在 10705 伤害/击杀后检查副本当前波次是否全灭，推进下一波或触发通关结算。"""
    run = ws.get('entrust_run')
    if not isinstance(run, dict) or int(ws.get('map_id') or 0) != int(run.get('map_id') or -1):
        return [], []
    if int(run.get('status') or 0) != 2:
        return [], []
    now = int(now or time.time())
    run['damage_total'] = int(run.get('damage_total') or 0) + max(0, int(dmg_delta or 0))
    route = resolve_teaching_route(run['entrust_id']) if run['kind'] == 'teaching' else resolve_route(run['kind'], run['entrust_id'])
    if not route:
        return [], []
    cmap = world_combat._combat_rt(ws, route['map_id'])
    entities = cmap['entities']

    if run['kind'] == 'teaching':
        # [R33b] 教学关当前场景所有怪阵亡：标记当前场景完成；若为最后一幕则结算通关并同步 9505/11001/9103(cmd=47)
        cid = int(run['map_id'])
        if entities and all(int(e.get('hp') or 0) <= 0 for e in entities.values()):
            done = run.setdefault('completed_scenes', [])
            if cid not in done:
                done.append(cid)
            scenes = list(run.get('scenes') or [cid])
            rwds = []
            if all(int(s) in done for s in scenes):
                rwds = _settle_victory(ws, run, route, now)
            route_sub = dict(route)
            route_sub['map_id'] = cid
            route_sub['point'] = _current_route_point(route, run)
            objs, _ = _build_scene_objects_and_enemies(ws, run, route_sub, now)
            pkts = _sync_entrust_packets(ws, pid, run, route_sub, heroes, basic_info)
            pkts.append((9103, _world_map_notify_pb(pid, cid, 47, objs, area_id=route_sub['point'].get('area_id') or 0)))
            return pkts, rwds
        return [], []

    stages = get_stages(route)
    cur_idx = int(run.get('stage_index') or 1)
    pos = next((i for i, s in enumerate(stages) if s['index'] == cur_idx), -1)
    if pos < 0 or stages[pos]['type'] != 50:
        return [], []
    stage = stages[pos]
    oid = stage['obj_id']
    wave_ents = [e for e in entities.values() if int(e.get('obj_id') or 0) == oid]
    if not wave_ents or any(int(e.get('hp') or 0) > 0 for e in wave_ents):
        return [], []

    # 当前波次全灭 -> 推进到下一阶段！
    direct_rwds = []
    if pos + 1 < len(stages):
        run['stage_index'] = stages[pos + 1]['index']
        if stages[pos + 1]['type'] == 30:
            direct_rwds = _settle_victory(ws, run, route, now)
    else:
        run['stage_index'] = stage['index'] + 1
        direct_rwds = _settle_victory(ws, run, route, now)

    objs, _ = _build_scene_objects_and_enemies(ws, run, route, now)
    pkts = _sync_entrust_packets(ws, pid, run, route, heroes, basic_info)
    pkts.append((11055, pbcodec.encode('protocal.cs.SceneModeChange', {'mode': _scene_mode_id(route['city_type'])})))
    pkts.append((9103, _world_map_notify_pb(pid, route['map_id'], 47, objs, area_id=route['point'].get('area_id') or 0)))
    pkts.extend(_active_enemy_battle_packets(ws, run, route, prev_oid=oid))
    return pkts, direct_rwds


def handle_end_dungeon_scene(ws, pid, req, heroes, basic_info, now=None):
    """[R33c] 处理 9507 CSProtoEndDungeonScene：
    多幕教学关（如角色试用关 301~309，scenes=[s1, s2]）在第一幕结束时仅标 scene_status=1 并保持 status=2，
    绝不提前置 status=3，确保客户端蓝光传送阵正常激活并切入第二幕！全部幕数完成后才置 status=3 结算通关。
    """
    now = int(now or time.time())
    run = ws.get('entrust_run')
    if not isinstance(run, dict):
        return {'changed': False, 'packets': [], 'rewards': []}
    route = resolve_teaching_route(run['entrust_id']) if run['kind'] == 'teaching' else resolve_route(run['kind'], run['entrust_id'])
    if not route:
        return {'changed': False, 'packets': [], 'rewards': []}
    res_code = int((req or {}).get('result') or 3)
    rwds = []
    cid = int(run['map_id'])
    if res_code == 3:
        if run['kind'] == 'teaching':
            done = run.setdefault('completed_scenes', [])
            if cid not in done:
                done.append(cid)
            scenes = [int(s) for s in (run.get('scenes') or [cid])]
            if all(s in done for s in scenes):
                if not run.get('battle_complete'):
                    rwds = _settle_victory(ws, run, route, now)
            else:
                # 还有后续教学幕：保持 status=2 让蓝光传送阵切入下一幕
                run['status'] = 2
        elif not run.get('battle_complete'):
            rwds = _settle_victory(ws, run, route, now)
    elif res_code in (1, 4) and not run.get('battle_complete'):
        run['status'] = res_code
        run['end_time'] = now
    route_sub = dict(route)
    route_sub['map_id'] = cid
    route_sub['point'] = _current_route_point(route, run)
    objs, _ = _build_scene_objects_and_enemies(ws, run, route_sub, now)
    pkts = _sync_entrust_packets(ws, pid, run, route_sub, heroes, basic_info)
    pkts.append((9103, _world_map_notify_pb(pid, cid, 47, objs, area_id=route_sub['point'].get('area_id') or 0)))
    return {'changed': True, 'packets': pkts, 'rewards': rwds}


def handle_stamina_box_get(ws, pid, req, heroes, basic_info, spend_fn=None, now=None):
    """处理 9974 CSProtoStaminaBoxGet：扣体力/周本次数并发放材料本/周本/主线委托宝箱奖励。"""
    _ensure_tables()
    now = int(now or time.time())
    run = ws.get('entrust_run')
    empty_rsp = pbcodec.encode('protocal.cs.SCStaminaReward', {
        'reward': {'rewards': [], 'src': 0},
        'extra_reward': {'rewards': [], 'src': 0},
    })
    if not isinstance(run, dict) or not run.get('battle_complete') or run.get('chest_claimed') or run.get('chest_given_up'):
        return {'ok': False, 'rewards': [], 'packets': [], 'rsp_pb': empty_rsp, 'spent_currs': set()}
    route = resolve_route(run['kind'], run['entrust_id'])
    if not route or not route.get('chest'):
        return {'ok': False, 'rewards': [], 'packets': [], 'rsp_pb': empty_rsp, 'spent_currs': set()}
    ch = route['chest']
    times = max(1, min(10, int((req or {}).get('times') or 1)))
    if route['kind'] == 'weekly' or int(ch.get('multimes') or 0) != 1:
        times = 1

    costs = [{'itemtype': c['itemtype'], 'itemid': c['itemid'], 'itemnum': c['itemnum'] * times}
             for c in _parse_rewards(ch.get('need'))]
    spent_currs = set()
    if costs and spend_fn is not None:
        ok, _, sc = spend_fn(pid, costs)
        if not ok:
            return {'ok': False, 'rewards': [], 'packets': [], 'rsp_pb': empty_rsp, 'spent_currs': set()}
        spent_currs |= set(sc or [])

    content._ensure_drop_indexes(100)
    rolled = []
    drop_id = int(ch.get('drop') or 0)
    star_mask = int(run.get('star_mask') or 0b111)
    chal_ids = [int(x) for x in str(route['row'].get('challengeReward') or '').split('|') if x.strip().isdigit()]
    for _ in range(times):
        if drop_id > 0:
            rolled.extend(content._roll_drop_pool(drop_id))
        if route['kind'] in ('material', 'weekly'):
            for bit_i, cid in enumerate(chal_ids):
                if (star_mask >> bit_i) & 1:
                    rolled.extend(content._roll_drop_pool(cid))
    # 兜底：若 drop 池解析为空，从 rewardDisplay 取展示奖励保证必有产出
    if not rolled:
        rolled.extend(_parse_rewards(ch.get('rewardDisplay')))
    # 体力宝箱附带星识经验（与体力消耗成比例）
    stam_cost = sum(c['itemnum'] for c in costs if c['itemtype'] == 10 and c['itemid'] == 3)
    if stam_cost > 0 and not any(r['itemtype'] == 10 and r['itemid'] == 10 for r in rolled):
        rolled.append({'itemtype': 10, 'itemid': 10, 'itemnum': stam_cost * 5})

    merged = _merge_rewards(rolled)
    run['chest_claimed'] = True
    run['claim_times'] = times
    stages = get_stages(route)
    if stages:
        run['stage_index'] = stages[-1]['index'] + 1
    objs, _ = _build_scene_objects_and_enemies(ws, run, route, now)
    pkts = _sync_entrust_packets(ws, pid, run, route, heroes, basic_info)
    pkts.append((9103, _world_map_notify_pb(pid, route['map_id'], 47, objs, area_id=route['point'].get('area_id') or 0)))
    rsp_pb = pbcodec.encode('protocal.cs.SCStaminaReward', {
        'reward': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged], 'src': 0},
        'extra_reward': {'rewards': [], 'src': 0},
    })
    return {'ok': True, 'rewards': merged, 'packets': pkts, 'rsp_pb': rsp_pb, 'spent_currs': spent_currs}


def handle_stamina_box_give_up(ws, pid, heroes, basic_info, now=None):
    """处理 9979 CSProtoStaminaBoxGiveUp：放弃当前体力宝箱。"""
    now = int(now or time.time())
    run = ws.get('entrust_run')
    if not isinstance(run, dict) or not run.get('battle_complete'):
        return []
    route = resolve_route(run['kind'], run['entrust_id'])
    if not route:
        return []
    run['chest_given_up'] = True
    stages = get_stages(route)
    if stages:
        run['stage_index'] = stages[-1]['index'] + 1
    objs, _ = _build_scene_objects_and_enemies(ws, run, route, now)
    pkts = _sync_entrust_packets(ws, pid, run, route, heroes, basic_info)
    pkts.append((9103, _world_map_notify_pb(pid, route['map_id'], 47, objs, area_id=route['point'].get('area_id') or 0)))
    return pkts


def handle_entrust_star_reward(ws, req, now=None):
    """处理 9515 CSProtoEntrustStarReward：领取主线委托分组星级里程碑奖励。"""
    _ensure_tables()
    now = int(now or time.time())
    st = ensure_state(ws)
    ids = []
    if int((req or {}).get('reward_id') or 0) > 0:
        ids.append(int(req['reward_id']))
    for x in ((req or {}).get('reward_id_list') or []):
        if int(x or 0) > 0 and int(x) not in ids:
            ids.append(int(x))
    rewards = []
    changed = False
    for rid in ids:
        if str(rid) in st['star_rewards']:
            continue
        row = _ENTRUST_REWARDS.get(rid)
        if not row:
            continue
        grp = int(row.get('dungeonEntrustGroup') or 0)
        need = int(row.get('starNum') or 0)
        total = sum(int(r.get('entrust_star') or 0) for r in st['records'].values()
                    if isinstance(r, dict) and int(r.get('group_id') or 0) == grp)
        if total < need:
            continue
        st['star_rewards'][str(rid)] = {'reward_id': rid, 'reward_time': now}
        rewards.extend(_parse_rewards(row.get('reward'), keep_all_types=True))
        changed = True
    merged = _merge_rewards(rewards)
    sync_pb = pbcodec.encode('protocal.cs.SCEntrustStarRewardSync', entrust_star_reward_payload(ws))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'changed': changed, 'rewards': merged, 'sync_pb': sync_pb, 'rsp_pb': rsp_pb}


def handle_restart_dungeon(ws, pid, heroes, basic_info, now=None, team_group=None):
    """处理 9501 CSProtoCampaignRestart / 11850 CSProtoMultiCampaignRestart：原地重新挑战当前副本。"""
    run = ws.get('entrust_run')
    if not isinstance(run, dict):
        return {'ok': False, 'packets': []}
    return start_dungeon(ws, pid, run['kind'], run['entrust_id'], heroes, basic_info, restart=True, now=now, team_group=team_group)


def handle_quit_dungeon(ws, pid, heroes, basic_info, now=None, team_group=None,
                        world_objs=None, unlocked_points=None, gmgrs=None):
    """[R33b] 处理 9503 CSProtoCampaignQuit / 9511 CSProtoMultiCampaignQuit：
    清理试用编队与副本态，使用原始线格式 return_world 坐标（不再二次 ZigZag）单次平滑切回大世界原位置。
    """
    now = int(now or time.time())
    run = ws.get('entrust_run')
    if not isinstance(run, dict):
        return {'ok': False, 'packets': []}
    route = resolve_teaching_route(run['entrust_id']) if run['kind'] == 'teaching' else resolve_route(run['kind'], run['entrust_id'])
    run['status'] = 5 if int(run.get('status') or 0) == 3 else 1
    run['end_time'] = int(run.get('end_time') or now)
    pkts = [(10808, b'')]
    if route:
        pkts.extend(_sync_entrust_packets(ws, pid, run, route, heroes, basic_info))
    pkts.append((9505, pbcodec.encode('protocal.cs.CampaignInfo', {
        'status': 1, 'dungeon_id': int(run['dungeon_id']), 'cur_scene_id': int(run['map_id']),
    })))
    pkts.append((9002, pbcodec.encode('protocal.cs.SCStaminaBoxSync', {'boxes': []})))
    # 退出教学/副本时清理试用编队并恢复主世界编队
    trial_cleared = clear_trial_group(ws, gmgrs)
    if trial_cleared:
        pkts.append((5988, pbcodec.encode('protocal.cs.CSTrialDatas', {'trial_heros': [], 'trial_pets': []})))
        if gmgrs:
            pkts.append((5008, pbcodec.encode('protocal.cs.PlayerData', {'group_mgrs': gmgrs})))

    # 清理副本态并还原大世界坐标与地图（ws['live_pos'] 已是线格式 ZigZag，绝不可再调 _wpos!）
    ret = run.get('return_world') or {'map_id': 100, 'pos': {'x': 0, 'y': 0, 'z': 0}, 'angle': 0, 'area_id': 100004}
    ret_map = int(ret.get('map_id') or 100)
    ws['map_id'] = ret_map
    ws['live_pos'] = copy.deepcopy(ret.get('pos') or {'x': 0, 'y': 0, 'z': 0})
    ws['live_angle'] = int(ret.get('angle') or 0)
    ws['live_area_id'] = int(ret.get('area_id') or 100004)
    ws.pop('combat_rt', None)
    ws.pop('entrust_run', None)

    if unlocked_points:
        pkts.append((9105, pbcodec.encode('protocal.cs.CSRepeatedUint32', {'u32s': sorted(int(x) for x in unlocked_points)})))

    ply = _make_player_entry(pid, heroes, ws['live_pos'], ws['live_angle'], ws['live_area_id'],
                             now, basic_info=basic_info, team_group=team_group)
    objs_out = list(world_objs or [])
    pkts.append((9103, _world_map_notify_pb(pid, ret_map, 256, objs_out, player_entry=ply, area_id=ws['live_area_id'])))
    city = _CITIES.get(ret_map) or {}
    pkts.append((11055, pbcodec.encode('protocal.cs.SceneModeChange', {'mode': _scene_mode_id(city.get('type') or 1)})))
    return {'ok': True, 'packets': pkts, 'return_map': ret_map, 'trial_cleared': trial_cleared}
