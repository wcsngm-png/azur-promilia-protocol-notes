# -*- coding: utf-8 -*-
"""[R28/R29] 日常/周常活跃度、通行证(Battle Pass)、星之旅录(Journey)、成就与 F2 活动中心模块。

覆盖协议（对齐 refs/LurukaPS-main 与 OB1.0 真表）：
  1) 日常/周常活跃度 : 6601 DailyActiveInfoSync / 6600 GetActiveReward / 6702 GetActiveValueReward
  2) 通行证 BattlePass: 18000 Sync / 18001 GetLevelReward / 18002 GetTaskReward / 18003 GetAllTaskReward
                        18004 GetAllLevelReward / 18010 BuyLevel / 18011 SelectSoulEssence (+ 18005/18007)
  3) 成就系统         : 9900 AchievementSync / 9902 AchievementReward / 9905 GetAchievementPointReward
  4) 星之旅录(Journey): 11880 JourneySync / 9869 JourneyTaskFinish / 11881 ClientTrace
                        11882 ReceivePointReward / 11883 ReceiveSpecialReward / 11884 ShowStageWindow
  5) F2 活动中心      : 10400 ActivitySync / 10403 DailySign / 10405 ActivityReward / 10428 VersionSign
                        10430 FollowReward / 10431 ConditionOpen / 10432 AppShare
                        10772 NDayInfoSync / 10771 GetNDayReward
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import content
import pbcodec

_ACT_TASKS = None
_ACT_REWARDS = None
_BP_CONF = None
_BP_REWARDS = None
_BP_TASKS = None
_ACH_ROWS = None
_ACH_GROUPS = None
_ACH_AWARDS = None
_J_TABS = None
_J_TASKS = None
_J_TARGETS = None
_J_REFERENCED_TARGETS = None
_J_TARGET_OWNER = None
_J_POINT_REWARDS = None
_GAME_EVENTS = None
_GAME_EVENTS_REWARD = None
_ATTENDANCE_7D = None
_ATTENDANCE_VER = None
_FOLLOW_GROUP = None
_FOLLOW_ITEMS = None
_NDAY_GROUPS = None
_NDAY_TARGETS = None
_NDAY_REWARDS = None

# 视为已完成的前置主线任务 ID（与 content.task_sync 对齐）
_DONE_MAIN_TASKS = {
    106010, 106011, 106012, 106013, 106014, 106015, 106016, 106017,
    106022, 106023, 107016, 108016, 102019, 102025, 102035,
}


def _ensure_tables():
    global _ACT_TASKS, _ACT_REWARDS, _BP_CONF, _BP_REWARDS, _BP_TASKS
    global _ACH_ROWS, _ACH_GROUPS, _ACH_AWARDS, _J_TABS, _J_TASKS, _J_TARGETS
    global _J_REFERENCED_TARGETS, _J_TARGET_OWNER, _J_POINT_REWARDS
    global _GAME_EVENTS, _GAME_EVENTS_REWARD, _ATTENDANCE_7D, _ATTENDANCE_VER
    global _FOLLOW_GROUP, _FOLLOW_ITEMS, _NDAY_GROUPS, _NDAY_TARGETS, _NDAY_REWARDS
    if _ACT_TASKS is not None:
        return
    _ACT_TASKS = {int(r['id']): r for r in content.table('activity') if isinstance(r, dict) and r.get('id') is not None}
    _ACT_REWARDS = {int(r['id']): r for r in content.table('activity_reward') if isinstance(r, dict) and r.get('id') is not None}
    bps = [r for r in content.table('battle_pass') if isinstance(r, dict) and r.get('id') is not None]
    _BP_CONF = bps[0] if bps else {'id': 1001, 'rewardId': 1001, 'taskIdDay': 10011, 'taskIdWeek': 10012, 'taskIdForever': 10013}
    bp_rid = int(_BP_CONF.get('rewardId') or _BP_CONF.get('id') or 1001)
    _BP_REWARDS = {
        int(r['level']): r for r in content.table('battle_pass_reward')
        if isinstance(r, dict) and int(r.get('teamId') or 0) == bp_rid and r.get('level') is not None
    }
    _BP_TASKS = {int(r['id']): r for r in content.table('battle_pass_task') if isinstance(r, dict) and r.get('id') is not None}
    _ACH_ROWS = {int(r['id']): r for r in content.table('achievement') if isinstance(r, dict) and r.get('id') is not None}
    _ACH_GROUPS = {int(r['id']): r for r in content.table('achievement_group') if isinstance(r, dict) and r.get('id') is not None}
    _ACH_AWARDS = {int(r['id']): r for r in content.table('achievement_award') if isinstance(r, dict) and r.get('id') is not None}
    _J_TABS = sorted(
        [r for r in content.table('journey_tab') if isinstance(r, dict) and r.get('id') is not None],
        key=lambda x: int(x['id']),
    )
    _J_TASKS = {int(r['id']): r for r in content.table('journey_task') if isinstance(r, dict) and r.get('id') is not None}
    _J_TARGETS = {int(r['id']): r for r in content.table('journey_task_target') if isinstance(r, dict) and r.get('id') is not None}
    _J_TARGET_OWNER = {}
    for _tid, _trow in _J_TASKS.items():
        for _tok in str(_trow.get('param') or '').split('|'):
            if _tok.strip().isdigit():
                _sid = int(_tok.strip())
                if _sid in _J_TARGETS:
                    _J_TARGET_OWNER[_sid] = _tid
    _J_REFERENCED_TARGETS = [
        _J_TARGETS[_sid] for _sid in sorted(_J_TARGETS.keys())
        if _sid in _J_TARGET_OWNER
    ]
    _J_POINT_REWARDS = sorted(
        [r for r in content.table('journey_point_reward') if isinstance(r, dict) and r.get('id') is not None],
        key=lambda x: (int(x.get('point') or 0), int(x['id'])),
    )
    _GAME_EVENTS = [r for r in content.table('game_events') if isinstance(r, dict) and r.get('id') is not None]
    _GAME_EVENTS_REWARD = [r for r in content.table('game_events_reward') if isinstance(r, dict) and r.get('id') is not None]
    _ATTENDANCE_7D = sorted(
        [r for r in content.table('game_events_day_attendance') if isinstance(r, dict) and r.get('id') is not None],
        key=lambda x: int(x.get('date') or 0),
    )
    _ATTENDANCE_VER = sorted(
        [r for r in content.table('game_events_day_attendance_2d') if isinstance(r, dict) and r.get('id') is not None],
        key=lambda x: int(x.get('date') or 0),
    )
    _FOLLOW_GROUP = {int(r['id']): r for r in content.table('game_events_follow_group') if isinstance(r, dict) and r.get('id') is not None}
    _FOLLOW_ITEMS = {int(r['id']): r for r in content.table('game_events_follow') if isinstance(r, dict) and r.get('id') is not None}
    _NDAY_GROUPS = sorted(
        [r for r in content.table('seven_day_target_group') if isinstance(r, dict) and r.get('id') is not None],
        key=lambda x: int(x.get('day') or 0),
    )
    _NDAY_TARGETS = [r for r in content.table('seven_day_target') if isinstance(r, dict) and r.get('id') is not None]
    _NDAY_REWARDS = [r for r in content.table('seven_day_target_reward') if isinstance(r, dict) and r.get('id') is not None]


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
    for r in rwds:
        k = (int(r.get('itemtype') or 3), int(r.get('itemid') or 0))
        if k[1] <= 0 or int(r.get('itemnum') or 0) <= 0:
            continue
        if k not in m:
            m[k] = {'itemtype': k[0], 'itemid': k[1], 'itemnum': int(r['itemnum'])}
        else:
            m[k]['itemnum'] += int(r['itemnum'])
    return list(m.values())


def _period_keys(now=None):
    now = int(now or time.time())
    lt = time.localtime(now - 4 * 3600)  # 凌晨 04:00 跨日
    day_k = time.strftime('%Y-%m-%d', lt)
    week_k = time.strftime('%Y-W%W', lt)
    return day_k, week_k


def _day_num(now=None):
    now = int(now or time.time())
    return (now + 4 * 3600) // 86400  # 北京时间 UTC+8 减去 04:00 = +4h


def _cond_tokens(s):
    txt = str(s or '').strip()
    if not txt:
        return []
    sep = '#' if '#' in txt else '|'
    out = []
    for p in txt.split(sep):
        p = p.strip()
        if p.isdigit():
            out.append(int(p))
    return out


def _cond_kind(s):
    toks = _cond_tokens(s)
    return toks[0] if toks else 0


def _player_lv(ws):
    # 测试服默认账号等级（与 playerpack 默认 40 级保持一致，确保等级活动可体验）
    return int(ws.get('player_lv') or 40)


def _pet_species_count(ws):
    pets = ws.get('pets') or []
    return len({int(p.get('config_id') or 0) for p in pets if isinstance(p, dict) and int(p.get('config_id') or 0) > 0})


def _opened_chest_count(ws):
    wobjs = ws.get('world_objects') or {}
    return sum(1 for v in wobjs.values() if isinstance(v, dict) and v.get('complete'))


# ===== 统一事件计数钩子（供战斗/抽卡/抓宠/养成/开箱/消费调用，同时推进日常+周常+通行证）=====

def record_activity_event(ws, kind, delta=1, now=None):
    """记录玩家行为计数（11006 体力、12002 击杀、12072 开箱、13109 捉宠、15000 角色升级、
    15001 星赐升级、15002 奇波升级、15005 抽卡、15011 烹饪、15014 精英/Boss、15099 消费 等）。
    返回 True 表示计数有变化，调用方可即时推送 6601 + 18000。
    """
    if not isinstance(ws, dict) or int(delta or 0) <= 0:
        return False
    _ensure_tables()
    da = _ensure_daily_active(ws, now=now)
    k = str(int(kind))
    for name in ('day', 'week'):
        cnts = da[name].setdefault('counts', {})
        cnts[k] = int(cnts.get(k) or 0) + int(delta)
    bp = _ensure_battle_pass(ws, now=now)
    bp_cnts = bp.setdefault('counts', {})
    bp_cnts[k] = int(bp_cnts.get(k) or 0) + int(delta)
    return True


# ===== 1. 日常/周常活跃度（6601 / 6600 / 6702）=====

def _ensure_daily_active(ws, now=None):
    _ensure_tables()
    day_k, week_k = _period_keys(now)
    da = ws.setdefault('daily_active', {})
    if (da.get('day') or {}).get('period') != day_k:
        da['day'] = {'period': day_k, 'active': 0, 'counts': {'12001': 1}, 'claimed': [], 'value_rewards': []}
    else:
        da['day'].setdefault('counts', {})['12001'] = max(1, int(da['day']['counts'].get('12001') or 0))
    if (da.get('week') or {}).get('period') != week_k:
        da['week'] = {'period': week_k, 'active': 0, 'counts': {'12001': 1}, 'claimed': [], 'value_rewards': []}
    else:
        da['week'].setdefault('counts', {})['12001'] = max(1, int(da['week']['counts'].get('12001') or 0))
    return da


def _sync_active_value(p, ttype):
    """[R31] 权威活跃度 = 已领取日常/周常任务贡献之和（对齐 LurukaPS daily-active.js）。
    同时用 max(p['active'], claimed_sum) 保护历史存档不倒退，但不再把未领任务算进 active_value。
    """
    claimed_sum = 0
    for tid in (p.get('claimed') or []):
        row = _ACT_TASKS.get(int(tid))
        if row and int(row.get('taskType') or 1) == ttype:
            claimed_sum += int(row.get('reward') or 0)
    val = max(int(p.get('active') or 0), claimed_sum)
    p['active'] = val
    return val


def daily_active_sync_payload(ws, now=None):
    _ensure_tables()
    da = _ensure_daily_active(ws, now=now)
    groups = []
    for ttype, name in ((1, 'day'), (2, 'week')):
        p = da[name]
        claimed = set(int(x) for x in (p.get('claimed') or []))
        counts = p.get('counts') or {}
        t_infos = []
        for tid in sorted(_ACT_TASKS.keys()):
            row = _ACT_TASKS[tid]
            if int(row.get('taskType') or 1) != ttype:
                continue
            kind = _cond_kind(row.get('finishCondition'))
            para = max(1, int(row.get('para') or 1))
            val = min(para, int(counts.get(str(kind)) or counts.get(kind) or 0))
            if tid in claimed:
                status = 2  # 已领
            elif val >= para:
                status = 1  # 可领
            else:
                status = 0  # 进行中
            t_infos.append({'task_id': tid, 'task_value': val, 'task_status': status})
        groups.append({
            'task_infos': t_infos,
            'reward_ids': [int(x) for x in (p.get('value_rewards') or [])],
            'active_value': _sync_active_value(p, ttype),
            'task_type': ttype,
        })
    return {'group_infos': groups}


def handle_get_active_reward(ws, req, now=None):
    """处理 6600 CSProtoGetActiveReward：领取已完成的日常/周常任务活跃度与奖励，并联动通行证 15008/15009。"""
    _ensure_tables()
    da = _ensure_daily_active(ws, now=now)
    ids = req.get('u32s') or []
    if isinstance(ids, int):
        ids = [ids]
    rewards = []
    changed = False
    for raw_id in ids:
        tid = int(raw_id or 0)
        row = _ACT_TASKS.get(tid)
        if not row:
            continue
        name = 'day' if int(row.get('taskType') or 1) == 1 else 'week'
        p = da[name]
        if tid in p['claimed']:
            continue
        kind = _cond_kind(row.get('finishCondition'))
        para = max(1, int(row.get('para') or 1))
        val = int((p.get('counts') or {}).get(str(kind)) or 0)
        if val < para:
            continue
        p['claimed'].append(tid)
        p['active'] = int(p.get('active') or 0) + int(row.get('reward') or 0)
        rewards.extend(_parse_rewards(row.get('activityReward')))
        changed = True
    # 同步 15008(每日活跃) / 15009(每周活跃) 到通行证计数
    bp = _ensure_battle_pass(ws, now=now)
    bp.setdefault('counts', {})['15008'] = max(int(bp['counts'].get('15008') or 0), int(da['day'].get('active') or 0))
    bp['counts']['15009'] = max(int(bp['counts'].get('15009') or 0), int(da['week'].get('active') or 0))

    merged = _merge_rewards(rewards)
    sync_pb = pbcodec.encode('protocal.cs.PlayerActiveInfo', daily_active_sync_payload(ws, now=now))
    bp_pb = pbcodec.encode('protocal.cs.SCBattlePassSync', battle_pass_sync_payload(ws, now=now)) if changed else None
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'changed': changed, 'rewards': merged, 'sync_pb': sync_pb, 'bp_pb': bp_pb, 'rsp_pb': rsp_pb}


def handle_get_active_value_reward(ws, req, now=None):
    """[R31] 处理 6702 CSProtoGetActiveValueReward：领取活跃度宝箱里程碑奖励。

    关键协议修正（对齐 LurukaPS src/daily-active-rewards.js:36）：
      客户端发来的 request.u32 是 taskType（1=日常, 2=周常），**不是** activity_reward.id！
      之前把 u32 当成 reward id 查表，导致点日常任意档位都只查 id=1（最低 20 档），其余档位永远领不到！
      正确逻辑：按 taskType 遍历该类别下所有未领取且 requireActivity <= active_value 的档位一次性发放。
    """
    _ensure_tables()
    da = _ensure_daily_active(ws, now=now)
    u32 = int(req.get('u32') or 0)
    rewards = []
    changed = False
    if u32 in (1, 2):
        name = 'day' if u32 == 1 else 'week'
        p = da[name]
        cur_act = _sync_active_value(p, u32)
        claimed = set(int(x) for x in (p.get('value_rewards') or []))
        tier_rows = sorted(
            [r for r in _ACT_REWARDS.values() if int(r.get('taskType') or 1) == u32],
            key=lambda x: (int(x.get('requireActivity') or 0), int(x['id'])),
        )
        for row in tier_rows:
            rid = int(row['id'])
            req_act = int(row.get('requireActivity') or 0)
            if rid not in claimed and cur_act >= req_act:
                claimed.add(rid)
                rewards.extend(_parse_rewards(row.get('reward'), keep_all_types=True))
                changed = True
        p['value_rewards'] = sorted(claimed)
    elif u32 in _ACT_REWARDS:
        # 兼容兜底：仅当显式传入 reward_id (>2) 时按单档处理
        row = _ACT_REWARDS[u32]
        ttype = int(row.get('taskType') or 1)
        p = da['day' if ttype == 1 else 'week']
        cur_act = _sync_active_value(p, ttype)
        if u32 not in p['value_rewards'] and cur_act >= int(row.get('requireActivity') or 0):
            p['value_rewards'].append(u32)
            rewards.extend(_parse_rewards(row.get('reward'), keep_all_types=True))
            changed = True
    merged = _merge_rewards(rewards)
    sync_pb = pbcodec.encode('protocal.cs.PlayerActiveInfo', daily_active_sync_payload(ws, now=now))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'changed': changed, 'rewards': merged, 'sync_pb': sync_pb, 'rsp_pb': rsp_pb}


# ===== 2. 通行证 Battle Pass（18000..18011）=====

def _ensure_battle_pass(ws, now=None):
    _ensure_tables()
    day_k, week_k = _period_keys(now)
    bpid = int(_BP_CONF.get('id') or 1001)
    bp = ws.get('battle_pass')
    if not isinstance(bp, dict) or int(bp.get('id') or 0) != bpid:
        bp = {
            'id': bpid,
            'level': 1,
            'exp': 0,
            'curr_week_exp': 0,
            'pay_state': 0,  # 默认 0，支持通过本地模拟氪金体验解锁进阶(1)/豪华(2)
            'day_period': day_k,
            'week_period': week_k,
            'counts': {'12001': 1},
            'claimed_tasks': [],
            'recved_free': [],
            'recved_pay': [],
        }
        ws['battle_pass'] = bp
    else:
        bp.setdefault('counts', {})['12001'] = max(1, int(bp['counts'].get('12001') or 0))
    return bp


def _bp_add_exp(bp, add_exp):
    add_exp = max(0, int(add_exp or 0))
    if add_exp <= 0:
        return
    bp['exp'] = int(bp.get('exp') or 0) + add_exp
    bp['curr_week_exp'] = int(bp.get('curr_week_exp') or 0) + add_exp
    max_lv = max(_BP_REWARDS.keys()) if _BP_REWARDS else 70
    step = 1000
    while bp['exp'] >= step and bp['level'] < max_lv:
        bp['exp'] -= step
        bp['level'] += 1


def _bp_task_exp_val(row):
    for r in _parse_rewards(row.get('exp')):
        return int(r['itemnum'])
    return 300


def _bp_task_progress(ws, bp, row):
    toks = _cond_tokens(row.get('condition'))
    kind = toks[0] if toks else 0
    param = max(1, int(row.get('param') or 1))
    counts = bp.get('counts') or {}
    if kind == 15008:
        da = _ensure_daily_active(ws)
        return min(param, max(int(counts.get('15008') or 0), int(da['day'].get('active') or 0)))
    if kind == 15009:
        da = _ensure_daily_active(ws)
        return min(param, max(int(counts.get('15009') or 0), int(da['week'].get('active') or 0)))
    if kind == 2007 and len(toks) >= 2:
        return param if toks[1] in _DONE_MAIN_TASKS else 0
    if kind == 13111 and len(toks) >= 2:
        j = ws.get('journey') or {}
        return param if toks[1] in set(j.get('claimed_tasks') or []) else 0
    return min(param, int(counts.get(str(kind)) or counts.get(kind) or 0))


def battle_pass_sync_payload(ws, now=None):
    _ensure_tables()
    now = int(now or time.time())
    bp = _ensure_battle_pass(ws, now=now)
    t_day = int(_BP_CONF.get('taskIdDay') or 10011)
    t_week = int(_BP_CONF.get('taskIdWeek') or 10012)
    t_forever = int(_BP_CONF.get('taskIdForever') or 10013)
    claimed = set(int(x) for x in (bp.get('claimed_tasks') or []))
    day_l, week_l, forever_l = [], [], []
    for tid in sorted(_BP_TASKS.keys()):
        row = _BP_TASKS[tid]
        team = int(row.get('teamId') or 0)
        param = max(1, int(row.get('param') or 1))
        cur = param if tid in claimed else _bp_task_progress(ws, bp, row)
        # [R29] BattlePassTaskInfo.TaskState: 0=BEGIN, 1=FINISH, 2=REWARD
        if tid in claimed:
            st = 2
        elif cur >= param:
            st = 1
        else:
            st = 0
        entry = {'task_id': tid, 'curr_count': cur, 'state': st, 'end_time': now + 7 * 86400}
        if team == t_day:
            day_l.append(entry)
        elif team == t_week:
            week_l.append(entry)
        elif team == t_forever:
            forever_l.append(entry)
    return {
        'info': {
            'battlepass_id': int(bp['id']),
            'level': int(bp['level']),
            'exp': int(bp['exp']),
            'curr_week_exp': int(bp['curr_week_exp']),
            'day_task': day_l,
            'week_task': week_l,
            'forever_task': forever_l,
            'pay_state': int(bp.get('pay_state') or 0),
            'recved_free_rewards': [int(x) for x in (bp.get('recved_free') or [])],
            'recved_pay_rewards': [int(x) for x in (bp.get('recved_pay') or [])],
            'is_refund': False,
        },
        'week_end_time': now + 7 * 86400,
        'battlepass_end_time': now + 60 * 86400,
    }


def _bp_level_exp_pb(bp):
    return pbcodec.encode('protocal.cs.SCBattlePassLevelExpPaySync', {
        'battlepass_id': int(bp['id']),
        'level': int(bp['level']),
        'exp': int(bp['exp']),
        'curr_week_exp': int(bp['curr_week_exp']),
        'pay_state': int(bp.get('pay_state') or 0),
    })


def _bp_reward_sync_pb(bp):
    return pbcodec.encode('protocal.cs.SCBattlePassLevelRewardSync', {
        'recved_free_rewards': [int(x) for x in (bp.get('recved_free') or [])],
        'recved_pay_rewards': [int(x) for x in (bp.get('recved_pay') or [])],
    })


def handle_bp_get_level_reward(ws, req, all_levels=False):
    _ensure_tables()
    bp = _ensure_battle_pass(ws)
    cur_lv = int(bp['level'])
    paid = int(bp.get('pay_state') or 0) > 0
    rf = set(int(x) for x in (bp.get('recved_free') or []))
    rp = set(int(x) for x in (bp.get('recved_pay') or []))
    rewards = []
    changed = False
    if all_levels:
        levels = [lv for lv in sorted(_BP_REWARDS.keys()) if lv <= cur_lv]
        for lv in levels:
            row = _BP_REWARDS[lv]
            if lv not in rf:
                rewards.extend(_parse_rewards(row.get('commonReward'), keep_all_types=True))
                rf.add(lv)
                changed = True
            if paid and lv not in rp:
                rewards.extend(_parse_rewards(row.get('advancedReward'), keep_all_types=True))
                rp.add(lv)
                changed = True
    else:
        lv = int(req.get('level') or 0)
        is_paid = bool(req.get('is_paid'))
        row = _BP_REWARDS.get(lv)
        if row and lv <= cur_lv:
            if not is_paid and lv not in rf:
                rewards.extend(_parse_rewards(row.get('commonReward'), keep_all_types=True))
                rf.add(lv)
                changed = True
            elif is_paid and paid and lv not in rp:
                rewards.extend(_parse_rewards(row.get('advancedReward'), keep_all_types=True))
                rp.add(lv)
                changed = True
    bp['recved_free'] = sorted(rf)
    bp['recved_pay'] = sorted(rp)
    merged = _merge_rewards(rewards)
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'changed': changed, 'rewards': merged, 'sync_pkts': [(18007, _bp_reward_sync_pb(bp))], 'rsp_pb': rsp_pb}


def handle_bp_get_task_reward(ws, req, all_tasks=False):
    _ensure_tables()
    bp = _ensure_battle_pass(ws)
    claimed = set(int(x) for x in (bp.get('claimed_tasks') or []))
    target_ids = sorted(_BP_TASKS.keys()) if all_tasks else [int(req.get('task_id') or 0)]
    gained = 0
    changed = False
    for tid in target_ids:
        row = _BP_TASKS.get(tid)
        if not row or tid in claimed:
            continue
        param = max(1, int(row.get('param') or 1))
        if _bp_task_progress(ws, bp, row) >= param:
            claimed.add(tid)
            gained += _bp_task_exp_val(row)
            changed = True
    bp['claimed_tasks'] = sorted(claimed)
    if gained > 0:
        _bp_add_exp(bp, gained)
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': 50, 'itemnum': gained, 'itemtype': 10}] if gained > 0 else [],
        'src': 0,
    })
    return {
        'changed': changed,
        'sync_pkts': [(18005, _bp_level_exp_pb(bp)),
                      (18000, pbcodec.encode('protocal.cs.SCBattlePassSync', battle_pass_sync_payload(ws)))],
        'rsp_pb': rsp_pb,
    }


def handle_bp_buy_level(ws, pid, req, spend_fn):
    _ensure_tables()
    bp = _ensure_battle_pass(ws)
    cnt = max(1, min(70, int(req.get('u32') or 1)))
    max_lv = max(_BP_REWARDS.keys()) if _BP_REWARDS else 70
    add = min(cnt, max(0, max_lv - int(bp['level'])))
    changed = False
    if add > 0:
        cost = [{'itemtype': 10, 'itemid': 1, 'itemnum': 150 * add}]
        ok = True
        if spend_fn is not None:
            ok, _, _ = spend_fn(pid, cost)
        if ok:
            bp['level'] = int(bp['level']) + add
            changed = True
    return {'changed': changed, 'rsp_pb': _bp_level_exp_pb(bp)}


# ===== 3. 成就系统（9900 / 9902 / 9905）=====

def _ensure_achievements(ws, now=None):
    _ensure_tables()
    now = int(now or time.time())
    ach = ws.setdefault('achievements', {'claimed': [], 'last_point': 0, 'done': []})
    done = set(int(x) for x in (ach.get('done') or []))
    for aid in sorted(_ACH_ROWS.keys())[:30]:
        fc = str(_ACH_ROWS[aid].get('finishCondition') or '')
        if fc in ('2007#106013', '2007#106015', '2007#107016', '2007#108016', '12045#106010#185', '12045#106022#11'):
            done.add(aid)
    ach['done'] = sorted(done)
    return ach


def achievement_sync_payload(ws, now=None):
    _ensure_tables()
    now = int(now or time.time())
    ach = _ensure_achievements(ws, now=now)
    claimed = set(int(x) for x in (ach.get('claimed') or []))
    done = set(int(x) for x in (ach.get('done') or []))
    groups = [{'id': gid, 'is_reward': False} for gid in sorted(_ACH_GROUPS.keys())]
    items = []
    for aid in sorted(done | claimed):
        items.append({
            'id': aid,
            'achievement_id': aid,
            'is_reward': aid in claimed,
            'finish_time': now,
        })
    return {
        'groups': groups,
        'achievements': items,
        'last_achievement_award_point': int(ach.get('last_point') or 0),
    }


def handle_achievement_reward(ws, req, is_point=False, now=None):
    _ensure_tables()
    ach = _ensure_achievements(ws, now=now)
    claimed = set(int(x) for x in (ach.get('claimed') or []))
    done = set(int(x) for x in (ach.get('done') or []))
    rewards = []
    changed = False
    if not is_point:
        aid = int(req.get('u32') or 0)
        row = _ACH_ROWS.get(aid)
        if row and aid in done and aid not in claimed:
            claimed.add(aid)
            ach['claimed'] = sorted(claimed)
            rewards.append({'itemtype': 10, 'itemid': 1, 'itemnum': max(5, int(row.get('achPoint') or 5))})
            changed = True
    else:
        awid = int(req.get('u32') or 0)
        row = _ACH_AWARDS.get(awid)
        if row:
            pts = int(row.get('achiPoint') or 0)
            if pts > int(ach.get('last_point') or 0):
                ach['last_point'] = pts
                rewards.extend(_parse_rewards(row.get('reward')))
                changed = True
    merged = _merge_rewards(rewards)
    sync_pb = pbcodec.encode('protocal.cs.SCAchievementSync', achievement_sync_payload(ws, now=now))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'changed': changed, 'rewards': merged, 'sync_pb': sync_pb, 'rsp_pb': rsp_pb}


# ===== 4. 星之旅录 / 星原旅途（11880..11884 / 9869）=====

def _journey_claimed_points(c_targets):
    """[R31] 权威星原点数 = 所有已领取 target 的 completePoint 之和（对齐 LurukaPS journey.js:445）。"""
    return sum(int(_J_TARGETS[sid].get('completePoint') or 0) for sid in c_targets if sid in _J_TARGETS)


def _journey_target_val(ws, trow):
    """根据当前真实存档评估单个旅途目标进度（对齐 LurukaPS journey.js:251-299）。"""
    toks = _cond_tokens(trow.get('condition'))
    tp = max(1, int(trow.get('targetParam') or 1))
    if not toks:
        return tp
    kind = toks[0]
    heroes = [h for h in (ws.get('heroes') or []) if isinstance(h, dict)]
    pets = [p for p in (ws.get('pets') or []) if isinstance(p, dict)]
    souls = [s for s in (ws.get('soulessences') or []) if isinstance(s, dict)]
    orns = [o for o in (ws.get('ornaments') or []) if isinstance(o, dict)]
    if kind == 2004:
        return min(tp, _player_lv(ws))
    if kind in (2007, 12045) and len(toks) >= 2:
        return tp if toks[1] in _DONE_MAIN_TASKS else 0
    if kind == 12014:
        return min(tp, len(pets))
    if kind == 12046:
        return min(tp, _pet_species_count(ws))
    if kind == 12072:
        return min(tp, _opened_chest_count(ws))
    if kind == 13002 and len(toks) >= 2:
        req_lv = toks[1]
        return min(tp, sum(1 for h in heroes if int(h.get('hero_lv') or 1) >= req_lv))
    if kind == 12055 and len(toks) >= 2:
        req_rk = toks[1]
        return min(tp, sum(1 for h in heroes if int(h.get('hero_rank') or 1) >= req_rk))
    if kind == 12229 and len(toks) >= 2:
        req_fv = toks[1]
        return min(tp, sum(1 for h in heroes if int(h.get('favorability_lv') or 1) >= req_fv))
    if kind == 13006 and len(toks) >= 3:
        req_lv = toks[2]
        return min(tp, sum(1 for s in souls if int(s.get('lv') or 1) >= req_lv))
    if kind == 13035 and len(toks) >= 3:
        req_lv = toks[2]
        return min(tp, sum(1 for p in pets if int(p.get('lv') or 1) >= req_lv))
    if kind == 12235:
        return min(tp, sum(1 for h in heroes if int(h.get('wguid') or 0) > 0))
    if kind in (12212, 13005, 13036):
        return min(tp, len(orns))
    if kind == 12067 and len(toks) >= 3:
        itp, iid = toks[1], toks[2]
        if itp == 3:
            bag = ws.get('bag_items') or []
            if isinstance(bag, list):
                cnt = sum(int(it.get('itemnum') or 0) for it in bag if isinstance(it, dict) and int(it.get('itemid') or 0) == iid)
            elif isinstance(bag, dict):
                cnt = int(bag.get(str(iid)) or bag.get(iid) or 0)
            else:
                cnt = 0
            return min(tp, cnt)
        if itp == 10:
            cur = ws.get('currencies') or {}
            cnt = int(cur.get(iid) or cur.get(str(iid)) or 0)
            return min(tp, cnt)
    if kind == 13104 and len(toks) >= 2:
        em = ws.get('exploration') or {}
        exp_map = em.get(toks[1]) or em.get(str(toks[1])) or {}
        return min(tp, int(exp_map.get('lv') or 1))
    if kind == 15017:
        return min(tp, int((ws.get('home') or {}).get('level') or 1))
    da = ws.get('daily_active') or {}
    bp = ws.get('battle_pass') or {}
    val = int((bp.get('counts') or {}).get(str(kind)) or (da.get('week') or {}).get('counts', {}).get(str(kind)) or 0)
    return min(tp, val)


def _journey_task_sub_ids(task_row):
    return [int(x) for x in str(task_row.get('param') or '').split('|') if x.strip().isdigit() and int(x) in _J_TARGETS]


def _ensure_journey(ws):
    _ensure_tables()
    j = ws.setdefault('journey', {
        'claimed_tasks': [],
        'claimed_targets': [],
        'point_val': 0,
        'reward_index': 0,
        'trace_id': 20000,
        'window_show': 0,
    })
    # [R31] 脏档自愈：过滤非法 ID，且清除"claimed_tasks 中但子目标未领/未完"的畸形记录（修复 R29/R30 留下的 20000/20101 死锁）
    c_targets = sorted({int(x) for x in (j.get('claimed_targets') or []) if int(x) in _J_TARGETS})
    c_targets_set = set(c_targets)
    valid_tasks = []
    for raw_tid in (j.get('claimed_tasks') or []):
        tid = int(raw_tid or 0)
        trow = _J_TASKS.get(tid)
        if not trow:
            continue
        subs = _journey_task_sub_ids(trow)
        need = int(trow.get('needCompleteNum') or 0) or len(subs)
        done = sum(1 for sid in subs if sid in c_targets_set)
        if subs and done >= need:
            valid_tasks.append(tid)
    j['claimed_targets'] = c_targets
    j['claimed_tasks'] = sorted(set(valid_tasks))
    j['point_val'] = _journey_claimed_points(c_targets_set)
    # 校验位掩码上限（6 档 -> 最大 0x3F）
    max_mask = (1 << len(_J_POINT_REWARDS)) - 1 if _J_POINT_REWARDS else 0
    j['reward_index'] = int(j.get('reward_index') or 0) & max_mask
    return j


def journey_sync_payload(ws):
    """[R31] 生成完整 11880 SCJourneySync（严格对齐 LurukaPS src/journey.js:449-476）：
      - journey_group 使用 journey_tab.id (1..5)，不再误用 chapterTitle (10..50)
      - 完整下发全部 277 条 journey_task 与全部已引用的 journey_target
      - target_progress.condition_id 填真实 row.tokens[0]
      - point_val 按已领取 target 的 completePoint 权威求和
      - reward_index 为位掩码 (1 << idx)
    """
    _ensure_tables()
    j = _ensure_journey(ws)
    c_tasks = set(int(x) for x in (j.get('claimed_tasks') or []))
    c_targets = set(int(x) for x in (j.get('claimed_targets') or []))

    j_groups = [
        {'group_id': int(tab['id']), 'group_progress': [], 'group_is_unlock': True}
        for tab in _J_TABS
    ]

    # 先计算所有引用目标的真实进度与状态
    target_done = {}
    j_targets = []
    for trow in _J_REFERENCED_TARGETS:
        sid = int(trow['id'])
        toks = _cond_tokens(trow.get('condition'))
        cond_id = toks[0] if toks else 1
        tp = max(1, int(trow.get('targetParam') or 1))
        val = tp if sid in c_targets else _journey_target_val(ws, trow)
        is_comp = (sid in c_targets) or (val >= tp)
        target_done[sid] = is_comp
        status = 2 if sid in c_targets else (1 if is_comp else 0)
        j_targets.append({
            'target_id': sid,
            'target_progress': [{'condition_id': cond_id, 'condition_val': tp if is_comp else val}],
            'target_reward_status': status,
        })

    # 再生成全部 277 条 journey_task
    j_tasks = []
    for tid in sorted(_J_TASKS.keys()):
        trow = _J_TASKS[tid]
        subs = _journey_task_sub_ids(trow)
        need = int(trow.get('needCompleteNum') or 0) or len(subs)
        done_cnt = sum(1 for sid in subs if target_done.get(sid))
        is_comp = bool(subs) and done_cnt >= need
        t_status = 2 if tid in c_tasks else (1 if is_comp else 0)
        j_tasks.append({
            'task_id': tid,
            'task_progress': [],
            'task_is_unlock': True,
            'task_reward_status': t_status,
        })

    pts = _journey_claimed_points(c_targets)
    j['point_val'] = pts
    out = {
        'journey_group': j_groups,
        'journey_task': j_tasks,
        'journey_target': j_targets,
        'trace_id': int(j.get('trace_id') or 0),
        'reward_index': int(j.get('reward_index') or 0),
        'proposal_page': False,
        'point_val': pts,
        'window_show': int(j.get('window_show') or 0),
    }
    if isinstance(j.get('special_item'), dict) and int(j['special_item'].get('itemid') or 0) > 0:
        out['special_item'] = dict(j['special_item'])
    return out


def handle_journey_finish(ws, req):
    """[R31] 处理 9869 CSProtoJourneyTaskFinish（对齐 LurukaPS src/journey.js:477-532）：
      OB1.0 客户端 PageStarJourney.ReqCurPanelReward 发来的是当前展示的 task_id 列表（如 [20000]）！
      服务端必须把每个 task_id 展开到其下所有已完成且未领取的 target_id 逐个发放并累加点数；
      当且仅当该 task 所需子目标全部完成时，同时发放 taskReward 并记入 claimed_tasks。
      同时也兼容客户端直接传 target_id 的调用。
    """
    _ensure_tables()
    j = _ensure_journey(ws)
    ids = req.get('u32s') or []
    if isinstance(ids, int):
        ids = [ids]
    c_tasks = set(int(x) for x in (j.get('claimed_tasks') or []))
    c_targets = set(int(x) for x in (j.get('claimed_targets') or []))
    rewards = []
    changed = False

    def _try_claim_target(sid):
        nonlocal changed
        if sid in c_targets or sid not in _J_TARGETS:
            return
        trow = _J_TARGETS[sid]
        tp = max(1, int(trow.get('targetParam') or 1))
        if _journey_target_val(ws, trow) >= tp:
            c_targets.add(sid)
            rewards.extend(_parse_rewards(trow.get('reward'), keep_all_types=True))
            changed = True

    for raw_id in ids:
        oid = int(raw_id or 0)
        if oid in _J_TARGETS:
            _try_claim_target(oid)
        elif oid in _J_TASKS:
            trow = _J_TASKS[oid]
            subs = _journey_task_sub_ids(trow)
            for sid in subs:
                _try_claim_target(sid)
            need = int(trow.get('needCompleteNum') or 0) or len(subs)
            done_cnt = sum(
                1 for sid in subs
                if sid in c_targets or _journey_target_val(ws, _J_TARGETS[sid]) >= max(1, int(_J_TARGETS[sid].get('targetParam') or 1))
            )
            if oid not in c_tasks and subs and done_cnt >= need:
                c_tasks.add(oid)
                rewards.extend(_parse_rewards(trow.get('taskReward'), keep_all_types=True))
                changed = True

    j['claimed_targets'] = sorted(c_targets)
    j['claimed_tasks'] = sorted(c_tasks)
    j['point_val'] = _journey_claimed_points(c_targets)
    merged = _merge_rewards(rewards)
    sync_pb = pbcodec.encode('protocal.cs.SCJourneySync', journey_sync_payload(ws))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'changed': changed, 'rewards': merged, 'sync_pb': sync_pb, 'rsp_pb': rsp_pb}


def handle_journey_point_reward(ws):
    """[R31] 处理 11882 CSProtoJourneyReceivePointReward（对齐 LurukaPS journey-point-rewards.js）：
      reward_index 为位掩码（按 point 升序第 idx 档对应 bit 1 << idx），仅领 isBigReward == 0 的普通档位。
    """
    _ensure_tables()
    j = _ensure_journey(ws)
    c_targets = set(int(x) for x in (j.get('claimed_targets') or []))
    pts = _journey_claimed_points(c_targets)
    j['point_val'] = pts
    mask = int(j.get('reward_index') or 0)
    rewards = []
    changed = False
    for idx, row in enumerate(_J_POINT_REWARDS):
        if int(row.get('isBigReward') or 0) != 0:
            continue
        bit = 1 << idx
        if (mask & bit) == 0 and pts >= int(row.get('point') or 0):
            mask |= bit
            rewards.extend(_parse_rewards(row.get('reward'), keep_all_types=True))
            changed = True
    j['reward_index'] = mask
    merged = _merge_rewards(rewards)
    sync_pb = pbcodec.encode('protocal.cs.SCJourneySync', journey_sync_payload(ws))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'changed': changed, 'rewards': merged, 'sync_pb': sync_pb, 'rsp_pb': rsp_pb}


def handle_journey_special_reward(ws, req):
    """[R31] 处理 11883 CSProtoJourneyReceiveSpecialReward（对齐 LurukaPS journey-special-reward.js）：
      满 300 点后自选五星灵子宝箱，request.u32s = [itemid, itemtype]，写入 bit 1<<idx 与 special_item。
    """
    _ensure_tables()
    j = _ensure_journey(ws)
    u32s = req.get('u32s') or []
    if len(u32s) < 2:
        return {
            'changed': False, 'rewards': [],
            'sync_pb': pbcodec.encode('protocal.cs.SCJourneySync', journey_sync_payload(ws)),
            'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0}),
        }
    itemid, itemtype = int(u32s[0] or 0), int(u32s[1] or 0)
    c_targets = set(int(x) for x in (j.get('claimed_targets') or []))
    pts = _journey_claimed_points(c_targets)
    mask = int(j.get('reward_index') or 0)
    big = next(((idx, r) for idx, r in enumerate(_J_POINT_REWARDS) if int(r.get('isBigReward') or 0) == 1), None)
    rewards = []
    changed = False
    if big and itemid > 0 and itemtype > 0:
        idx, row = big
        bit = 1 << idx
        if (mask & bit) == 0 and pts >= int(row.get('point') or 0):
            mask |= bit
            j['reward_index'] = mask
            chosen = {'itemid': itemid, 'itemtype': itemtype, 'itemnum': 1}
            j['special_item'] = dict(chosen)
            rewards.append(chosen)
            changed = True
    sync_pb = pbcodec.encode('protocal.cs.SCJourneySync', journey_sync_payload(ws))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards],
        'src': 0,
    })
    return {'changed': changed, 'rewards': rewards, 'sync_pb': sync_pb, 'rsp_pb': rsp_pb}


# ===== 5. F2 活动中心（10400 ActivitySync / 10403 / 10405 / 10428 / 10430 / 10431 / 10432 / 10771 / 10772）=====

# 避免为未实现子系统的复杂活动构造空 subtype 导致客户端 NRE（对齐 LurukaPS activities.js:308）
_SKIP_ACTIVITY_TYPES = {8, 20, 40, 50, 60, 130}


def _ensure_f2_entry(ws, act_id, now=None):
    now = int(now or time.time())
    f2 = ws.setdefault('f2_activities', {})
    k = str(int(act_id))
    ent = f2.get(k)
    if not isinstance(ent, dict):
        ent = {
            'opened': now,
            'claims': [],
            'daily_sign': {'count': 0, 'time': 0, 'reward_count': 0},
            'version_sign': {'count': 0, 'time': 0, 'reward_count': 0},
            'follow': {'claimed_click_ids': [], 'claimed_sdk_ids': [], 'claimed_types': []},
            'quick_unlock_status': 0,
            'app_share_fetched': 0,
            'nday_claims': [],
            'nday_totals': [],
        }
        f2[k] = ent
    return ent


def _eval_event_condition(ws, cond_str, para, ent=None):
    toks = _cond_tokens(cond_str)
    if not toks:
        return max(1, int(para or 1))
    kind = toks[0]
    if kind == 2004:
        return _player_lv(ws)
    if kind == 2007 and len(toks) >= 2:
        return 1 if toks[1] in _DONE_MAIN_TASKS else 0
    if kind == 12046:
        return _pet_species_count(ws)
    if kind == 16083:
        # 简易签到：首日即算第 1 天
        return max(1, int(((ent or {}).get('daily_sign') or {}).get('count') or 1))
    if kind == 12072:
        return _opened_chest_count(ws)
    if kind == 33001:
        # 探索/奇具进度
        exp_map = ws.get('exploration') or {}
        return sum(int(v.get('exp') or 0) for v in exp_map.values() if isinstance(v, dict)) // 10
    da = ws.get('daily_active') or {}
    bp = ws.get('battle_pass') or {}
    return int((bp.get('counts') or {}).get(str(kind)) or (da.get('week') or {}).get('counts', {}).get(str(kind)) or 0)


def _roll_event_reward_row(row):
    """解析 game_events_reward 单行奖励（优先 reward 字段，若为空则从 dropId 滚落）。"""
    rwds = _parse_rewards(row.get('reward'), keep_all_types=True)
    if rwds:
        return rwds
    drop_str = str(row.get('dropId') or '').strip()
    if drop_str:
        content._ensure_drop_indexes(100)
        for tok in drop_str.split('|'):
            if tok.strip().isdigit():
                rwds.extend(content._roll_drop_pool(int(tok.strip())))
    return rwds


def activity_sync_payload(ws, now=None):
    """生成 10400 CSProtoActivitySync (ActivitySync)：完整驱动 F2 活动页面与常驻活动（含星之旅录 5001）。"""
    _ensure_tables()
    now = int(now or time.time())
    # [R31] 对齐 LurukaPS configs/activity-policy.json (2030-12-31 23:59:59 UTC+8 = 1924963199，uint32 安全)
    end_ts = 1924963199
    today = _day_num(now)
    confs = []
    activitys = []

    _env_skip = os.environ.get('AZUR_SKIP_EVENT_TYPES')
    if _env_skip is not None:
        _skip = set(int(x) for x in str(_env_skip).replace(' ', '').split(',') if x.strip().lstrip('-').isdigit())
    else:
        _skip = _SKIP_ACTIVITY_TYPES

    for row in _GAME_EVENTS:
        aid = int(row['id'])
        atype = int(row.get('type') or 0)
        if atype in _skip:
            continue
        confs.append({'activity_id': aid, 'start_time': 0, 'end_time': end_ts})
        ent = _ensure_f2_entry(ws, aid, now=now)
        data = {}
        if atype == 3:
            # 七日签到（2001 来自星海的礼赠）
            ds = ent.setdefault('daily_sign', {'count': 0, 'time': 0, 'reward_count': 0})
            max_days = max(1, len([x for x in _ATTENDANCE_7D if int(x.get('eventId') or 0) == int(row.get('systemId') or aid)]))
            if ds['count'] < max_days and (not ds.get('time') or _day_num(ds['time']) < today):
                ds['count'] = min(max_days, int(ds['count']) + 1)
                ds['time'] = now
            data['daily_sign'] = {
                'count': int(ds['count']),
                'time': int(ds['time']),
                'reward_count': int(ds.get('reward_count') or 0),
            }
        elif atype == 4:
            # 版本签到（2002 星临旅记）
            vs = ent.setdefault('version_sign', {'count': 0, 'time': 0, 'reward_count': 0})
            max_days = max(1, len([x for x in _ATTENDANCE_VER if int(x.get('eventId') or 0) == int(row.get('systemId') or aid)]))
            if vs['count'] < max_days and (not vs.get('time') or _day_num(vs['time']) < today):
                vs['count'] = min(max_days, int(vs['count']) + 1)
                vs['time'] = now
            data['version_sign'] = {
                'count': int(vs['count']),
                'time': int(vs['time']),
                'reward_count': int(vs.get('reward_count') or 0),
            }
        elif atype == 150:
            # 关注社媒有礼（15001）
            fl = ent.setdefault('follow', {'claimed_click_ids': [], 'claimed_sdk_ids': [], 'claimed_types': []})
            data['activity_follow'] = {
                'claimed_click_ids': [int(x) for x in (fl.get('claimed_click_ids') or [])],
                'claimed_sdk_ids': [int(x) for x in (fl.get('claimed_sdk_ids') or [])],
                'claimed_types': [int(x) for x in (fl.get('claimed_types') or [])],
            }

        claimed = set(int(x) for x in (ent.get('claims') or []))
        rwds_wire = []
        for rrow in _GAME_EVENTS_REWARD:
            if int(rrow.get('groupId') or 0) != aid:
                continue
            rid = int(rrow['id'])
            para = int(rrow.get('para') or 0)
            val = _eval_event_condition(ws, rrow.get('finishCondition'), para, ent=ent)
            if rid in claimed:
                st = 2  # ARS_REWARDED
            elif para <= 0 or val >= para:
                st = 1  # ARS_FINISH
            else:
                st = 0  # ARS_NONE
            rwds_wire.append({'id': rid, 'val': min(val, para) if para > 0 else val, 'state': st, 'flag': 0})

        # [R32] 与 task_sync(106010#78/127/148 + task_records) 双重保障所有 F2 活动及 2001 星海礼赠全部可见
        q_stat = 1 if int(ent.get('quick_unlock_status', 1)) != 0 else 1
        activitys.append({
            'id': aid,
            'time': int(ent.get('opened') or now),
            'data': data,
            'rewards': rwds_wire,
            'quick_unlock_status': q_stat,
            'event_closed_status': 0,
            'app_share_reward_fetched': int(ent.get('app_share_fetched') or 0),
            'status_flags': 0,
        })

    return {'activitys': activitys, 'confs': confs, 'del_activitys': []}


def handle_activity_get(ws, now=None, gacha_payload=None):
    """[R31] 处理 10401 CSProtoActivityGet（对齐 LurukaPS handlers/activities.js:71-100）：
    依次推送 5200 CommonTimeConf + 10400 ActivitySync + 10772 NDayInfoSync，并回 10401 SCActivityGet(confs)。
    """
    import shop_mail_sys
    snap = activity_sync_payload(ws, now=now)
    ct = shop_mail_sys.unified_common_time_conf_payload(now=now, gacha_payload=gacha_payload)
    pkts = [
        (5200, pbcodec.encode('protocal.cs.CommonTimeConf', ct)),
        (10400, pbcodec.encode('protocal.cs.ActivitySync', snap)),
    ]
    nd = nday_info_sync_payload(ws, now=now)
    if nd:
        pkts.append((10772, pbcodec.encode('protocal.cs.SCNDayInfoSync', nd)))
    rsp_pb = pbcodec.encode('protocal.cs.SCActivityGet', {'confs': snap['confs']})
    return {'push_pkts': pkts, 'rsp_pb': rsp_pb}


def nday_info_sync_payload(ws, now=None):
    """生成 10772 SCProtoNDayInfoSync（七日目标活动 70001）。"""
    _ensure_tables()
    now = int(now or time.time())
    row = next((r for r in _GAME_EVENTS if int(r.get('type') or 0) == 70), None)
    if not row:
        return None
    aid = int(row['id'])
    ent = _ensure_f2_entry(ws, aid, now=now)
    groups = [g for g in _NDAY_GROUPS if int(g.get('event_id') or 0) == aid]
    if not groups:
        return None
    max_day = max(int(g.get('day') or 1) for g in groups)
    unlock_day = min(max_day, max(1, _day_num(now) - _day_num(ent.get('opened') or now) + 1))
    group_day = {int(g['group']): int(g['day']) for g in groups}
    claimed = set(int(x) for x in (ent.get('nday_claims') or []))
    totals_claimed = set(int(x) for x in (ent.get('nday_totals') or []))

    targets = [t for t in _NDAY_TARGETS if int(t.get('group') or 0) in group_day]
    finished_ids = set(claimed)
    t_wires = {}
    for t in targets:
        if int(t.get('isTop') or 0):
            continue
        tid = int(t['id'])
        gday = group_day.get(int(t['group']), 1)
        param = max(1, int(t.get('param') or 1))
        val = _eval_event_condition(ws, t.get('condition'), param, ent=ent) if gday <= unlock_day else 0
        if gday <= unlock_day and val >= param:
            finished_ids.add(tid)
        st = 2 if tid in claimed else (1 if tid in finished_ids else 0)
        t_wires[tid] = {'id': tid, 'progress': min(param, val), 'state': st}

    for t in targets:
        if not int(t.get('isTop') or 0):
            continue
        tid = int(t['id'])
        grp = int(t['group'])
        sibs = [int(s['id']) for s in targets if int(s['group']) == grp and not int(s.get('isTop') or 0)]
        comp = bool(sibs) and all(s in finished_ids for s in sibs)
        if comp:
            finished_ids.add(tid)
        param = max(1, int(t.get('param') or 1))
        st = 2 if tid in claimed else (1 if comp else 0)
        t_wires[tid] = {'id': tid, 'progress': param if comp else 0, 'state': st}

    total_cnt = sum(1 for t in targets if (not int(t.get('isTop') or 0)) and int(t['id']) in finished_ids)
    total_infos = [
        {
            'id': int(r['id']),
            'state': 2 if int(r['id']) in totals_claimed else (1 if total_cnt >= int(r.get('count') or 1) else 0),
        }
        for r in _NDAY_REWARDS
    ]
    return {
        'unlock_day': unlock_day,
        'total_count': total_cnt,
        'target_infos': [t_wires[int(t['id'])] for t in targets if int(t['id']) in t_wires],
        'total_infos': total_infos,
    }


def handle_activity_daily_sign(ws, req, is_version=False, now=None):
    """处理 10403 ActivityDailySign（七日签到）与 10428 ActivityVersionSign（版本签到）。"""
    _ensure_tables()
    now = int(now or time.time())
    aid = int(req.get('u32') or (2002 if is_version else 2001))
    activity_sync_payload(ws, now=now)  # 确保当日签到次数已累加
    ent = _ensure_f2_entry(ws, aid, now=now)
    key = 'version_sign' if is_version else 'daily_sign'
    rows = _ATTENDANCE_VER if is_version else _ATTENDANCE_7D
    st = ent.setdefault(key, {'count': 1, 'time': now, 'reward_count': 0})
    rewards = []
    changed = False
    if int(st.get('reward_count') or 0) < int(st.get('count') or 0):
        for d in range(int(st['reward_count']) + 1, int(st['count']) + 1):
            rrow = next((x for x in rows if int(x.get('date') or 0) == d), None)
            if rrow:
                rewards.extend(_parse_rewards(rrow.get('reward'), keep_all_types=True))
        st['reward_count'] = int(st['count'])
        changed = True
    merged = _merge_rewards(rewards)
    import shop_mail_sys
    shop_mail_sys._record_cosmetic_rewards(ws, merged)
    cos_pkts = shop_mail_sys.cosmetic_sync_packets_for_rewards(ws, merged)
    return {
        'changed': changed,
        'rewards': merged,
        'cosmetic_pkts': cos_pkts,
        'sync_pb': pbcodec.encode('protocal.cs.ActivitySync', activity_sync_payload(ws, now=now)),
        'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {
            'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype'], **({'guid': r['guid']} if r.get('guid') else {})} for r in merged],
            'src': 0,
        }),
    }


def handle_activity_reward(ws, req, now=None):
    """处理 10405 CSProtoActivityReward：领取活动条目奖励（主线/等级/奇具/简易签到等）。"""
    _ensure_tables()
    now = int(now or time.time())
    aid = int(req.get('activity_id') or 0)
    ids = req.get('reward_id_list') or []
    if isinstance(ids, int):
        ids = [ids]
    ent = _ensure_f2_entry(ws, aid, now=now)
    claimed = set(int(x) for x in (ent.get('claims') or []))
    rewards = []
    changed = False
    for raw_rid in ids:
        rid = int(raw_rid or 0)
        if rid in claimed:
            continue
        rrow = next((x for x in _GAME_EVENTS_REWARD if int(x['id']) == rid and int(x.get('groupId') or 0) == aid), None)
        if not rrow:
            continue
        para = int(rrow.get('para') or 0)
        val = _eval_event_condition(ws, rrow.get('finishCondition'), para, ent=ent)
        if para > 0 and val < para:
            continue
        claimed.add(rid)
        rewards.extend(_roll_event_reward_row(rrow))
        changed = True
    ent['claims'] = sorted(claimed)
    merged = _merge_rewards(rewards)
    import shop_mail_sys
    shop_mail_sys._record_cosmetic_rewards(ws, merged)
    cos_pkts = shop_mail_sys.cosmetic_sync_packets_for_rewards(ws, merged)
    return {
        'changed': changed,
        'rewards': merged,
        'cosmetic_pkts': cos_pkts,
        'sync_pb': pbcodec.encode('protocal.cs.ActivitySync', activity_sync_payload(ws, now=now)),
        'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {
            'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype'], **({'guid': r['guid']} if r.get('guid') else {})} for r in merged],
            'src': 0,
        }),
    }


def handle_activity_follow_reward(ws, req, now=None):
    """处理 10430 CSProtoActivityFollowReward：领取关注社媒活动奖励。"""
    _ensure_tables()
    now = int(now or time.time())
    aid = int(req.get('activity_id') or 15001)
    fid = int(req.get('follow_id') or 0)
    ent = _ensure_f2_entry(ws, aid, now=now)
    fl = ent.setdefault('follow', {'claimed_click_ids': [], 'claimed_sdk_ids': [], 'claimed_types': []})
    fitem = _FOLLOW_ITEMS.get(fid)
    ftype = int((fitem or {}).get('type') or 2)
    rewards = []
    changed = False
    if ftype not in fl['claimed_types']:
        fl['claimed_types'].append(ftype)
        if fid and fid not in fl['claimed_click_ids']:
            fl['claimed_click_ids'].append(fid)
        grp = _FOLLOW_GROUP.get(aid) or next(iter(_FOLLOW_GROUP.values()), None)
        for tok in str((grp or {}).get('followReward') or '').split('|'):
            if tok.strip().isdigit():
                rrow = next((x for x in _GAME_EVENTS_REWARD if int(x['id']) == int(tok.strip())), None)
                if rrow:
                    rewards.extend(_roll_event_reward_row(rrow))
        changed = True
    merged = _merge_rewards(rewards)
    import shop_mail_sys
    shop_mail_sys._record_cosmetic_rewards(ws, merged)
    cos_pkts = shop_mail_sys.cosmetic_sync_packets_for_rewards(ws, merged)
    return {
        'changed': changed,
        'rewards': merged,
        'cosmetic_pkts': cos_pkts,
        'sync_pb': pbcodec.encode('protocal.cs.ActivitySync', activity_sync_payload(ws, now=now)),
        'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {
            'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype'], **({'guid': r['guid']} if r.get('guid') else {})} for r in merged],
            'src': 0,
        }),
    }


def handle_nday_reward(ws, req, now=None):
    """处理 10771 CSProtoGetNDayReward：领取七日目标单日分组奖励(type=0)或累计奖励(type=1)。"""
    _ensure_tables()
    now = int(now or time.time())
    row = next((r for r in _GAME_EVENTS if int(r.get('type') or 0) == 70), None)
    if not row:
        return {'changed': False, 'rewards': [], 'sync_pb': b'', 'nday_pb': b'',
                'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0})}
    aid = int(row['id'])
    ent = _ensure_f2_entry(ws, aid, now=now)
    snap = nday_info_sync_payload(ws, now=now) or {}
    rtype = int(req.get('reward_type') or 0)
    rparam = int(req.get('reward_param') or 0)
    claimed = set(int(x) for x in (ent.get('nday_claims') or []))
    totals_claimed = set(int(x) for x in (ent.get('nday_totals') or []))
    rewards = []
    changed = False
    if rtype == 0:
        # 1.0 客户端 reward_param 传 group 对应的 day（对齐 LurukaPS handlers/activities.js:226）
        grp = next((g for g in _NDAY_GROUPS if int(g.get('event_id') or 0) == aid and int(g.get('day') or 0) == rparam), None)
        state_by_id = {int(x['id']): int(x['state']) for x in (snap.get('target_infos') or [])}
        if grp:
            for t in _NDAY_TARGETS:
                tid = int(t['id'])
                if int(t.get('group') or 0) == int(grp['group']) and state_by_id.get(tid) == 1 and tid not in claimed:
                    claimed.add(tid)
                    rewards.extend(_parse_rewards(t.get('reward'), keep_all_types=True))
                    changed = True
    else:
        rrow = next((r for r in _NDAY_REWARDS if int(r['id']) == rparam), None)
        if rrow and rparam not in totals_claimed and int(snap.get('total_count') or 0) >= int(rrow.get('count') or 1):
            totals_claimed.add(rparam)
            rewards.extend(_parse_rewards(rrow.get('reward'), keep_all_types=True))
            changed = True
    ent['nday_claims'] = sorted(claimed)
    ent['nday_totals'] = sorted(totals_claimed)
    merged = _merge_rewards(rewards)
    return {
        'changed': changed,
        'rewards': merged,
        'sync_pb': pbcodec.encode('protocal.cs.ActivitySync', activity_sync_payload(ws, now=now)),
        'nday_pb': pbcodec.encode('protocal.cs.SCNDayInfoSync', nday_info_sync_payload(ws, now=now) or {}),
        'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {
            'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
            'src': 0,
        }),
    }
