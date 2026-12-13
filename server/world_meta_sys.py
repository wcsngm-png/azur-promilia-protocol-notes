# -*- coding: utf-8 -*-
"""[R28] 主要等级系统：世界难度切换(11400/11401/11402)、地图探索度领奖(9124/9125)、体力同步与购买(9960/9962)。"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import content
import pbcodec

_DIFF_IDS = None
_EXPLORE_REWARDS_BY_MAP = None
_STAMINA_ROWS = None
_STAMINA_CURR_ID = None


def _ensure_tables():
    global _DIFF_IDS, _EXPLORE_REWARDS_BY_MAP, _STAMINA_ROWS, _STAMINA_CURR_ID
    if _DIFF_IDS is not None:
        return
    _DIFF_IDS = sorted(
        int(r['id']) for r in content.table('world_difficulty')
        if isinstance(r, dict) and r.get('id') is not None
    ) or [1, 2, 3, 4, 5, 6, 7]
    _EXPLORE_REWARDS_BY_MAP = {}
    for r in content.table('explore_map_reward'):
        if isinstance(r, dict) and r.get('mapId') is not None:
            _EXPLORE_REWARDS_BY_MAP.setdefault(int(r['mapId']), []).append(r)
    for mid in _EXPLORE_REWARDS_BY_MAP:
        _EXPLORE_REWARDS_BY_MAP[mid].sort(key=lambda x: int(x.get('exploreLevel') or 0))
    _STAMINA_ROWS = sorted(
        [r for r in content.table('stamina') if isinstance(r, dict) and r.get('id') is not None],
        key=lambda x: int(x['id']),
    )
    # 体力在 currency 表中常见为 id=11（若表里命名为体力/stamina 则优先匹配）
    _STAMINA_CURR_ID = 11
    for c in content.table('currency'):
        if isinstance(c, dict) and str(c.get('id') or '') in ('11', '3'):
            if int(c['id']) == 11:
                _STAMINA_CURR_ID = 11
                break


def _parse_rewards(s):
    out = []
    for tok in str(s or '').split('|'):
        ps = [p.strip() for p in tok.split('#')]
        if len(ps) >= 3 and ps[0].isdigit() and ps[1].isdigit() and ps[2].isdigit():
            tp, iid, num = int(ps[0]), int(ps[1]), int(ps[2])
            if iid > 0 and num > 0 and tp in (3, 10):
                out.append({'itemtype': tp, 'itemid': iid, 'itemnum': num})
    return out


# ===== 1. 世界难度切换（11400 / 11401 / 11402）=====

def world_difficulty_sync_payload(ws, map_id=100, send_type=0):
    _ensure_tables()
    diff = max(1, min(max(_DIFF_IDS), int(ws.get('world_diff_lv') or 1)))
    ws['world_diff_lv'] = diff
    seen_rp = set(int(x) for x in (ws.get('world_diff_redpoints') or []))
    rps = [{'id': d, 'status': 1 if d in seen_rp else 0} for d in _DIFF_IDS]
    return {
        'infos': [{
            'map_id': int(map_id or 100),
            'difficulty': diff,
            'redpoints_info': rps,
        }],
        'send_type': int(send_type),
    }


def handle_world_difficulty_switch(ws, req):
    _ensure_tables()
    mid = int(req.get('map_id') or ws.get('map_id') or 100)
    target = int(req.get('difficulty') or 1)
    if target not in _DIFF_IDS:
        target = max(1, min(max(_DIFF_IDS), target))
    ws['world_diff_lv'] = target
    pb = pbcodec.encode('protocal.cs.SCWorldDifficultyInfoSync',
                        world_difficulty_sync_payload(ws, map_id=mid, send_type=1))
    return [(11400, pb), (11401, b'')]


def handle_world_difficulty_redpoint(ws, req):
    ids = req.get('u32s') or []
    if isinstance(ids, int):
        ids = [ids]
    rps = set(int(x) for x in (ws.get('world_diff_redpoints') or []))
    for i in ids:
        if int(i or 0) > 0:
            rps.add(int(i))
    ws['world_diff_redpoints'] = sorted(rps)
    mid = int(ws.get('map_id') or 100)
    pb = pbcodec.encode('protocal.cs.SCWorldDifficultyInfoSync',
                        world_difficulty_sync_payload(ws, map_id=mid, send_type=1))
    return [(11400, pb), (11402, b'')]


# ===== 2. 地图探索度同步与领奖（9125 / 9124）=====

def _ensure_exploration(ws, now=None):
    _ensure_tables()
    now = int(now or time.time())
    exp_map = ws.setdefault('exploration', {})
    # 估算当前地图探索进度（已解锁传送点*120 + 已完成大世界宝箱/解谜*80 + 已完成Playable*100 + 星灵目*60 + 保底 600）
    pts_n = len(ws.get('unlocked_points') or [])
    wobj_n = sum(1 for v in (ws.get('world_objects') or {}).values() if isinstance(v, dict) and v.get('complete'))
    play_n = len(ws.get('playable_finishes') or {})
    oc_n = sum(int(v.get('submitted_count') or 0) for v in (ws.get('astraxiom') or {}).values() if isinstance(v, dict))
    computed_exp_100 = 600 + pts_n * 120 + wobj_n * 80 + play_n * 100 + oc_n * 60

    for mid, rows in _EXPLORE_REWARDS_BY_MAP.items():
        ent = exp_map.get(mid) or exp_map.get(str(mid))
        if not isinstance(ent, dict):
            ent = {'map_id': int(mid), 'lv': 1, 'exp': 0, 'time': now, 'rewards': []}
        if mid == 100:
            ent['exp'] = max(int(ent.get('exp') or 0), computed_exp_100)
        # 按 explore_map_reward.levelUpExp 折算当前探索等级
        rem = int(ent.get('exp') or 0)
        lv = 0
        for r in rows:
            need = max(1, int(r.get('levelUpExp') or 500))
            if rem >= need:
                rem -= need
                lv = max(lv, int(r.get('exploreLevel') or 0))
            else:
                break
        ent['lv'] = max(int(ent.get('lv') or 1), lv)
        ent['map_id'] = int(mid)
        ent['time'] = int(ent.get('time') or now)
        ent['rewards'] = list(ent.get('rewards') or [])
        exp_map[int(mid)] = ent
    return exp_map


def exploration_sync_payload(ws, login=True, map_id=None, now=None):
    exp_map = _ensure_exploration(ws, now=now)
    if map_id is not None and int(map_id) in exp_map:
        infos = [exp_map[int(map_id)]]
    else:
        infos = [exp_map[k] for k in sorted(exp_map.keys())]
    return {
        'map_info': [
            {
                'map_id': int(e['map_id']),
                'lv': int(e['lv']),
                'exp': int(e['exp']),
                'time': int(e['time']),
                'rewards': [int(x) for x in (e.get('rewards') or [])],
            }
            for e in infos
        ],
        'mission_info': [],
        'login': bool(login),
    }


def handle_explore_reward(ws, req, now=None):
    """处理 9124 CSProtoWorldMapExploreReward：一键领取指定地图所有已达标未领的探索等级奖励。"""
    _ensure_tables()
    mid = int(req.get('u32') or ws.get('map_id') or 100)
    exp_map = _ensure_exploration(ws, now=now)
    ent = exp_map.get(mid)
    rows = _EXPLORE_REWARDS_BY_MAP.get(mid) or []
    if not ent or not rows:
        return {'changed': False, 'rewards': [], 'sync_pb': b'', 'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0})}
    claimed = set(int(x) for x in (ent.get('rewards') or []))
    lv = int(ent.get('lv') or 0)
    rewards = []
    fresh_ids = []
    for r in rows:
        rid = int(r['id'])
        if int(r.get('exploreLevel') or 0) <= lv and rid not in claimed:
            rewards.extend(_parse_rewards(r.get('reward')))
            claimed.add(rid)
            fresh_ids.append(rid)
    if fresh_ids:
        ent['rewards'] = sorted(claimed)
    merged = {}
    for r in rewards:
        k = (r['itemtype'], r['itemid'])
        if k not in merged:
            merged[k] = dict(r)
        else:
            merged[k]['itemnum'] += r['itemnum']
    rlist = list(merged.values())
    sync_pb = pbcodec.encode('protocal.cs.SCExplorationSync', exploration_sync_payload(ws, login=False, map_id=mid, now=now))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rlist],
        'src': 0,
    })
    return {'changed': bool(fresh_ids), 'rewards': rlist, 'sync_pb': sync_pb, 'rsp_pb': rsp_pb}


# ===== 3. 体力同步与购买（9962 / 9960）=====

def refresh_stamina(ws, currencies, now=None):
    """按时间自然恢复体力（上限 240，每 360 秒恢复 1 点）。"""
    _ensure_tables()
    now = int(now or time.time())
    cap = content._game_int('STAMINA_MAX', 240)
    interval = max(60, content._game_int('STAMINA_RECOVERY_TIME', 360))
    cur = int(currencies.get(_STAMINA_CURR_ID, cap))
    last_ts = int(ws.get('stamina_ts') or 0)
    if last_ts <= 0:
        currencies[_STAMINA_CURR_ID] = max(cur, cap)
        ws['stamina_ts'] = now
        return True
    if cur < cap and now > last_ts:
        add = (now - last_ts) // interval
        if add > 0:
            currencies[_STAMINA_CURR_ID] = min(cap, cur + add)
            ws['stamina_ts'] = last_ts + add * interval
            return True
    elif cur >= cap:
        ws['stamina_ts'] = now
    return False


def handle_buy_stamina(ws, pid, currencies, spend_fn, now=None):
    """处理 9960 CSProtoBuyStamina：按 stamina 表档位扣星石买体力。"""
    _ensure_tables()
    now = int(now or time.time())
    refresh_stamina(ws, currencies, now=now)
    day_key = time.strftime('%Y-%m-%d', time.localtime(now))
    rec = ws.get('stamina_buy') or {'day': day_key, 'count': 0}
    if rec.get('day') != day_key:
        rec = {'day': day_key, 'count': 0}
    idx = int(rec.get('count') or 0)
    if not _STAMINA_ROWS or idx >= len(_STAMINA_ROWS):
        return {'ok': False, 'changed_currs': set()}
    row = _STAMINA_ROWS[idx]
    parts = [p.strip() for p in str(row.get('price') or '').split('|') if p.strip().isdigit()]
    cost = []
    if len(parts) >= 3:
        cost = [{'itemtype': int(parts[0]), 'itemid': int(parts[1]), 'itemnum': int(parts[2])}]
    if cost and spend_fn is not None:
        ok, _, cids = spend_fn(pid, cost)
        if not ok:
            return {'ok': False, 'changed_currs': set()}
    else:
        cids = set()
    gain = max(1, int(row.get('stamina') or 60))
    currencies[_STAMINA_CURR_ID] = int(currencies.get(_STAMINA_CURR_ID, 0)) + gain
    rec['count'] = idx + 1
    ws['stamina_buy'] = rec
    cids.add(_STAMINA_CURR_ID)
    return {'ok': True, 'changed_currs': cids, 'gain': gain}


# ===== 4. 主界面 ESC 轮播背景解锁与保存（19001 / 19002 / 19003，对齐 LurukaPS esc-background.js）=====

_ESC_BG_ROWS = None


def _ensure_esc_bg_table():
    global _ESC_BG_ROWS
    if _ESC_BG_ROWS is not None:
        return
    _ESC_BG_ROWS = {
        int(r['id']): r for r in content.table('esc_background')
        if isinstance(r, dict) and r.get('id') is not None
    }


def _empty_esc_slots():
    return [{'slot_id': i, 'background_id': 0} for i in range(1, 6)]


def _ensure_esc_background(ws, heroes=None):
    _ensure_esc_bg_table()
    eb = ws.get('esc_background')
    if not isinstance(eb, dict):
        eb = {'unlocked': [], 'tabs': {}, 'active_tab': 1}
        ws['esc_background'] = eb
    unlocked = set(int(x) for x in (eb.get('unlocked') or []) if int(x) in _ESC_BG_ROWS)
    # 拥有对应角色（全角色库）以及全部非限时角色/灵子/剧情背景均解锁，摆脱官服本地缓存
    owned_heroes = {int(h.get('conf_id') or 0) for h in (heroes or []) if isinstance(h, dict)}
    for bg_id, row in _ESC_BG_ROWS.items():
        if int(row.get('timelimit') or 0) != 0:
            continue
        rtype = int(row.get('resType') or 0)
        if rtype not in (1, 2, 4, 5):
            continue
        cond = str(row.get('unlockCondi') or '').strip()
        if cond.startswith('12023#') and owned_heroes:
            ps = cond.split('#')
            if len(ps) >= 2 and ps[1].isdigit() and int(ps[1]) not in owned_heroes:
                continue
        unlocked.add(bg_id)
    eb['unlocked'] = sorted(unlocked)
    tabs = eb.setdefault('tabs', {})
    for t in (1, 2, 3):
        tk = str(t)
        cur = tabs.get(tk)
        if not isinstance(cur, dict) or len(cur.get('slots') or []) != 5:
            tabs[tk] = {'tab_type': t, 'play_type': 1, 'slots': _empty_esc_slots()}
        else:
            cur['tab_type'] = t
            cur['play_type'] = int(cur.get('play_type') or 1) if int(cur.get('play_type') or 1) in (1, 2) else 1
    if int(eb.get('active_tab') or 1) not in (1, 2, 3):
        eb['active_tab'] = 1
    return eb


def esc_background_login_packets(ws, heroes=None):
    """生成登录推包列表：19003 解锁列表 + 3 个页签的 19002（当前激活页签排最后，对齐 esc-background.js:115）。"""
    eb = _ensure_esc_background(ws, heroes=heroes)
    out = [
        (19003, pbcodec.encode('protocal.cs.EscBackgroundUnlockInfo', {
            'unlock_bgs': list(eb['unlocked']),
        })),
    ]
    active = int(eb.get('active_tab') or 1)
    order = [t for t in (1, 2, 3) if t != active] + [active]
    for t in order:
        tab_data = eb['tabs'][str(t)]
        out.append((19002, pbcodec.encode('protocal.cs.EscBackgrounInfo', {
            'tab_type': int(tab_data['tab_type']),
            'play_type': int(tab_data['play_type']),
            'slots': [{'slot_id': int(s['slot_id']), 'background_id': int(s.get('background_id') or 0)}
                      for s in sorted(tab_data['slots'], key=lambda x: int(x['slot_id']))],
        })))
    return out


def handle_save_esc_background(ws, req, heroes=None):
    """处理 19001 CSProtoSaveEscBackgroundInfo：保存轮播页签/模式/槽位并回推 19003 + 19002 + 19001。"""
    eb = _ensure_esc_background(ws, heroes=heroes)
    tab_type = int(req.get('tab_type') or 1)
    if tab_type not in (1, 2, 3):
        tab_type = 1
    play_type = int(req.get('play_type') or 1)
    if play_type not in (1, 2):
        play_type = 1
    owned = set(eb['unlocked'])
    slot_map = {i: 0 for i in range(1, 6)}
    for s in (req.get('slots') or []):
        if not isinstance(s, dict):
            continue
        sid = int(s.get('slot_id') or 0)
        bid = int(s.get('background_id') or 0)
        if 1 <= sid <= 5:
            if bid == 0 or bid in owned:
                slot_map[sid] = bid
    saved_tab = {
        'tab_type': tab_type,
        'play_type': play_type,
        'slots': [{'slot_id': i, 'background_id': slot_map[i]} for i in range(1, 6)],
    }
    eb['tabs'][str(tab_type)] = saved_tab
    eb['active_tab'] = tab_type
    return [
        (19003, pbcodec.encode('protocal.cs.EscBackgroundUnlockInfo', {'unlock_bgs': list(eb['unlocked'])})),
        (19002, pbcodec.encode('protocal.cs.EscBackgrounInfo', saved_tab)),
        (19001, pbcodec.encode('protocal.cs.CSUint32', {'u32': 0})),
    ]
