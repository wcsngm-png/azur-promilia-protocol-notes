# -*- coding: utf-8 -*-
"""[R24] OB1.0 抽卡(星痕祈愿 / Gacha) 完整引擎（9700..9707 + 5200 开放时间窗）。

覆盖全部 5 个 OB1.0 卡池（表驱动读取 gacha / gacha_type / gacha_pool / gacha_guarantee /
gacha_add_reward / gacha_step / gacha_up_reward / common_item_change）：
  - 1001 (type=1): 限定角色池（90 硬保底、阶段奖励 9702、UP 累计奖励 9703）
  - 2001 (type=2): 限定武器/灵装池（80 硬保底）
  - 8001 (type=8): 新手 8 折 30 抽池（仅十连、8 折消耗 8 券、30 抽上限+保底 SSR）
  - 9001 (type=9): 常驻角色池（FIRST_FREE 首抽免费必出 aim 英雄、50 抽自选 SSR 9704、90 保底）
  - 10001 (type=10): 常驻武器定轨池（9707 定轨选定目标 SSR 武器、80 保底）

产物与副产物完整落盘到玩家状态（不空跑）：
  1) 新角色 (itemtype=1 未拥有) -> 生成真实 HeroItemInfo 加入 heroes + 推 5008 heros_info + 10006 + 10009
  2) 重复角色 (itemtype=1 已拥有) -> 按 hero.gradeUpItem 转化为命座碎片 (transform_item -> sbag_infos，
     第 2~7 次给命座碎片，第 8 次起满命不再给碎片并升档给高额副产物)
  3) 武器/灵装 (itemtype=9) -> 分配唯一 guid 创建真实 SoulEssence 加入 soulessences + 推 5008 soulessence_infos
  4) 副产物 (extra_item) -> 按 gacha_add_reward 表发放星辉(502001)/星尘(502000) 到 sbag_infos + 推 5008
  5) 抽卡券不足自动钻石补足 -> 按 common_item_change 表（160 钻 = 1 券，必要时 902/901 换 1）扣费
"""
import copy
import random
import time

import content
import playerpack

# 与 configs/reward-sources.json 对齐的官方奖励来源 ID
REWARD_SRC_STAGE = 139
REWARD_SRC_UP = 140
REWARD_SRC_SELF_CHOOSE = 141

# 与 configs/gacha-probability-models.json 对齐的软保底曲线
SOFT_PITY_PROFILES = {
    1: {'scale': 100000, 'base_mass': 800, 'hard_pity': 90, 'soft_start_after': 70, 'increment_mass': 200},
    9: {'scale': 100000, 'base_mass': 800, 'hard_pity': 90, 'soft_start_after': 70, 'increment_mass': 200},
    2: {'scale': 100000, 'base_mass': 1200, 'hard_pity': 80, 'soft_start_after': 60, 'increment_mass': 1200},
    10: {'scale': 100000, 'base_mass': 1200, 'hard_pity': 80, 'soft_start_after': 60, 'increment_mass': 1200},
}

# 默认发给测试账号的三种抽卡券规格（常驻券 / 限定角色券 / 限定武器券）
GACHA_TICKET_SPECS = (
    (501000, 500),
    (501001, 500),
    (501002, 500),
)

_CACHE = None


def _tables():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    gacha_by_id = {}
    for r in content.table('gacha'):
        if isinstance(r, dict) and r.get('gachaId') is not None:
            gacha_by_id[int(r['gachaId'])] = r
    gacha_type_by_id = {}
    for r in content.table('gacha_type'):
        if isinstance(r, dict) and r.get('id') is not None:
            gacha_type_by_id[int(r['id'])] = r
    gacha_pool_by_id = {}
    for r in content.table('gacha_pool'):
        if isinstance(r, dict) and r.get('gachaId') is not None:
            gacha_pool_by_id[int(r['gachaId'])] = r
    guarantee_by_id = {}
    for r in content.table('gacha_guarantee'):
        if isinstance(r, dict) and r.get('guaranteeId') is not None:
            guarantee_by_id[int(r['guaranteeId'])] = r
    add_rewards = [r for r in content.table('gacha_add_reward') if isinstance(r, dict)]
    step_by_id = {}
    for r in content.table('gacha_step'):
        if isinstance(r, dict) and r.get('stepId') is not None:
            step_by_id.setdefault(int(r['stepId']), []).append(r)
    for rows in step_by_id.values():
        rows.sort(key=lambda x: int(x.get('stepStage') or 0))
    up_by_id = {}
    for r in content.table('gacha_up_reward'):
        if isinstance(r, dict) and r.get('upRewardId') is not None:
            up_by_id.setdefault(int(r['upRewardId']), []).append(r)
    for rows in up_by_id.values():
        rows.sort(key=lambda x: int(x.get('upCount') or 0))
    hero_by_id = {int(r['id']): r for r in content.table('hero') if isinstance(r, dict) and r.get('id') is not None}
    se_by_id = {int(r['id']): r for r in content.table('soulessence') if isinstance(r, dict) and r.get('id') is not None}
    ci_by_id = {int(r['id']): r for r in content.table('common_item') if isinstance(r, dict) and r.get('id') is not None}
    change_rows = [r for r in content.table('common_item_change') if isinstance(r, dict)]

    _CACHE = {
        'gacha': gacha_by_id,
        'gacha_type': gacha_type_by_id,
        'gacha_pool': gacha_pool_by_id,
        'guarantee': guarantee_by_id,
        'add_reward': add_rewards,
        'step': step_by_id,
        'up_reward': up_by_id,
        'hero': hero_by_id,
        'soulessence': se_by_id,
        'common_item': ci_by_id,
        'item_change': change_rows,
    }
    return _CACHE


def _parse_rewards(text):
    """解析 'type#id#num|...' 格式奖励串为 [{itemtype, itemid, itemnum}]。"""
    out = []
    if not text:
        return out
    for seg in str(text).split('|'):
        seg = seg.strip()
        if not seg:
            continue
        parts = seg.split('#')
        if len(parts) < 3:
            continue
        try:
            tp, iid, num = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if tp > 0 and iid > 0 and num > 0:
            out.append({'itemtype': tp, 'itemid': iid, 'itemnum': num})
    return out


def _wire_reward_item(item, first_get=False):
    out = {
        'item_type': int(item['itemtype']),
        'item_id': int(item['itemid']),
        'item_num': int(item['itemnum']),
    }
    if first_get:
        out['first_get'] = True
    return out


def _identity(item):
    return (int(item['itemtype']), int(item['itemid']))


def _pool_rules(cfg):
    t = _tables()
    ids = []
    for seg in str(cfg.get('guaranteeId') or '').split('|'):
        seg = seg.strip()
        if seg:
            ids.append(int(seg))
    rules = [t['guarantee'][gid] for gid in ids if gid in t['guarantee']]
    rules.sort(key=lambda r: int(r.get('guaranteepoolId') or 0))
    return rules


def ensure_state(ws, pid=None):
    """初始化并规范化 ws['gacha'] 与 ws['hero_acq_counts']。"""
    g = ws.get('gacha')
    if not isinstance(g, dict):
        g = {'pools': {}, 'history': [], 'next_record_id': 1}
        ws['gacha'] = g
    pools = g.get('pools')
    if not isinstance(pools, dict):
        pools = {}
    # 规范化 JSON 读回后的字符串 key 为 int
    norm_pools = {}
    for k, v in pools.items():
        try:
            ik = int(k)
        except Exception:
            continue
        if isinstance(v, dict):
            norm_pools[ik] = v
    g['pools'] = norm_pools
    if not isinstance(g.get('history'), list):
        g['history'] = []
    try:
        nrid = int(g.get('next_record_id') or 1)
    except Exception:
        nrid = 1
    if nrid <= 0:
        nrid = 1
    for row in g['history']:
        if isinstance(row, dict):
            try:
                rid = int(row.get('record_id') or 0)
                if rid >= nrid:
                    nrid = rid + 1
            except Exception:
                pass
    g['next_record_id'] = nrid

    acq = ws.get('hero_acq_counts')
    norm_acq = {}
    if isinstance(acq, dict):
        for k, v in acq.items():
            try:
                ik, iv = int(k), int(v)
                if ik > 0 and iv > 0:
                    norm_acq[ik] = iv
            except Exception:
                pass
    ws['hero_acq_counts'] = norm_acq
    if pid is not None:
        ws['gacha_pid'] = int(pid)
    return g


def _ensure_pool_entry(ws, pool_id):
    t = _tables()
    pool_id = int(pool_id)
    cfg = t['gacha'].get(pool_id)
    if not cfg:
        return None, None
    g = ensure_state(ws)
    entry = g['pools'].get(pool_id)
    if not isinstance(entry, dict):
        entry = {
            'gacha_pool': {
                'pool_id': pool_id,
                'pool_draw_count': 0,
                'last_gacha_time': 0,
                'triggered_special_rules': [],
                'received_stage_count': 0,
                'draw_up_hero_count': 0,
                'received_up_count': 0,
                'received_self_choose': False,
                'aimed_item_ids': [],
                'received_self_choose_count': 0,
            },
            'pity': [],
            'gacha_type': int(cfg.get('gachaType') or 0),
            'inheritance_initialized': False,
            'last_record_id': 0,
        }
        g['pools'][pool_id] = entry

    gp = entry.setdefault('gacha_pool', {})
    gp['pool_id'] = pool_id
    gp['pool_draw_count'] = int(gp.get('pool_draw_count') or 0)
    gp['last_gacha_time'] = int(gp.get('last_gacha_time') or 0)
    gp['triggered_special_rules'] = [int(x) for x in (gp.get('triggered_special_rules') or [])]
    gp['received_stage_count'] = int(gp.get('received_stage_count') or 0)
    gp['draw_up_hero_count'] = int(gp.get('draw_up_hero_count') or 0)
    gp['received_up_count'] = int(gp.get('received_up_count') or 0)
    gp['received_self_choose'] = bool(gp.get('received_self_choose'))
    gp['aimed_item_ids'] = [int(x) for x in (gp.get('aimed_item_ids') or [])]
    gp['received_self_choose_count'] = int(gp.get('received_self_choose_count') or 0)
    entry['gacha_type'] = int(cfg.get('gachaType') or 0)

    # 对齐当前规则表里的所有 guaranteeId
    saved_pity = {int(p.get('pity_id') or 0): p for p in (entry.get('pity') or []) if isinstance(p, dict)}
    new_pity = []
    for r in _pool_rules(cfg):
        gid = int(r['guaranteeId'])
        sp = saved_pity.get(gid)
        if sp:
            new_pity.append({
                'pity_id': gid,
                'pity_count': int(sp.get('pity_count') or 0),
                'is_completed': bool(sp.get('is_completed')),
            })
        else:
            new_pity.append({'pity_id': gid, 'pity_count': 0, 'is_completed': False})
    entry['pity'] = new_pity
    return cfg, entry


def _snapshot_pool(ws, pool_id):
    cfg, entry = _ensure_pool_entry(ws, pool_id)
    if not entry:
        return None
    gp = dict(entry['gacha_pool'])
    gp['triggered_special_rules'] = list(gp['triggered_special_rules'])
    gp['aimed_item_ids'] = list(gp['aimed_item_ids'])
    return {
        'gacha_pool': gp,
        'pity': [dict(p) for p in entry['pity']],
    }


def _inherit_pity(ws, cfg, entry):
    if entry.get('inheritance_initialized'):
        return
    t = _tables()
    g = ensure_state(ws)
    gtype = int(cfg.get('gachaType') or 0)
    pid_cur = int(cfg['gachaId'])
    rules = _pool_rules(cfg)
    sources = []
    for other_id, src in g['pools'].items():
        if int(other_id) == pid_cur:
            continue
        ocfg = t['gacha'].get(int(other_id))
        otype = int(ocfg.get('gachaType') or 0) if ocfg else int(src.get('gacha_type') or 0)
        if otype != gtype:
            continue
        last_t = int((src.get('gacha_pool') or {}).get('last_gacha_time') or 0)
        if last_t <= 0:
            continue
        orules = _pool_rules(ocfg) if ocfg else []
        sources.append((int(src.get('last_record_id') or 0), last_t, int(other_id), src, orules))
    sources.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    pity_by_id = {p['pity_id']: p for p in entry['pity']}
    for r in rules:
        if int(r.get('isInheritable') or 0) != 1:
            continue
        for _, _, _, src, orules in sources:
            match = [
                orr for orr in orules
                if int(orr.get('isInheritable') or 0) == 1
                and int(orr.get('guaranteepoolId') or 0) == int(r.get('guaranteepoolId') or 0)
                and int(orr.get('guaranteeType') or 0) == int(r.get('guaranteeType') or 0)
            ]
            if len(match) == 1:
                src_p = next((p for p in (src.get('pity') or []) if int(p.get('pity_id') or 0) == int(match[0]['guaranteeId'])), None)
                if src_p:
                    tgt = pity_by_id.get(int(r['guaranteeId']))
                    if tgt:
                        tgt['pity_count'] = int(src_p.get('pity_count') or 0)
                        tgt['is_completed'] = bool(src_p.get('is_completed'))
                    break
    entry['inheritance_initialized'] = True


def _propagate_pity(ws, cfg, entry):
    t = _tables()
    gtype = int(cfg.get('gachaType') or 0)
    pid_cur = int(cfg['gachaId'])
    rules = _pool_rules(cfg)
    pity_by_id = {p['pity_id']: p for p in entry['pity']}
    changed = []
    for oid, ocfg in sorted(t['gacha'].items()):
        if oid == pid_cur or int(ocfg.get('gachaType') or 0) != gtype:
            continue
        _, oentry = _ensure_pool_entry(ws, oid)
        orules = _pool_rules(ocfg)
        opity_by_id = {p['pity_id']: p for p in oentry['pity']}
        did = False
        for r in rules:
            if int(r.get('isInheritable') or 0) != 1:
                continue
            target = next((
                orr for orr in orules
                if int(orr.get('isInheritable') or 0) == 1
                and int(orr.get('guaranteepoolId') or 0) == int(r.get('guaranteepoolId') or 0)
                and int(orr.get('guaranteeType') or 0) == int(r.get('guaranteeType') or 0)
            ), None)
            if not target:
                continue
            sp = pity_by_id.get(int(r['guaranteeId']))
            tp = opity_by_id.get(int(target['guaranteeId']))
            if sp and tp and (tp['pity_count'] != sp['pity_count'] or tp['is_completed'] != sp['is_completed']):
                tp['pity_count'] = sp['pity_count']
                tp['is_completed'] = sp['is_completed']
                did = True
        if did:
            oentry['inheritance_initialized'] = True
            changed.append(_snapshot_pool(ws, oid))
    return changed


def common_time_conf_payload(now=None):
    """构造 5200 CommonTimeConf，使全部 5 个抽卡池的 timelimit(90..94) 均处于开放窗口。"""
    t = _tables()
    now_i = int(now if now is not None else time.time())
    start_t = max(0, now_i - 86400)
    end_t = now_i + 86400 * 365
    seen = set()
    data_list = []
    for pid in sorted(t['gacha']):
        tl = int(t['gacha'][pid].get('timelimit') or 0)
        if tl > 0 and tl not in seen:
            seen.add(tl)
            data_list.append({
                'time_id': tl,
                'start_time': start_t,
                'end_time': end_t,
            })
    if 1 not in seen:
        data_list.insert(0, {'time_id': 1, 'start_time': start_t, 'end_time': end_t})
    return {'data_list': data_list}


def _reset_limited_pool_cycle(entry):
    """[R25] 一次性限次卡池（如新手 8 折 30 抽池 8001）抽满上限后循环重置，不关闭卡池。"""
    gp = entry['gacha_pool']
    gp['pool_draw_count'] = 0
    gp['triggered_special_rules'] = []
    for p in entry['pity']:
        p['pity_count'] = 0
        p['is_completed'] = False


def _loop_limited_enabled():
    import os
    return str(os.environ.get('AZUR_GACHA_LOOP_LIMIT', '1')).strip() not in ('', '0', 'false', 'False')


def gacha_info_payload(ws, pid=None):
    """构造 9700 SCGetGachaInfo（包含 5 个卡池实时保底、抽数与定轨状态）。"""
    t = _tables()
    ensure_state(ws, pid)
    loop_lim = _loop_limited_enabled()
    for pool_id in sorted(t['gacha']):
        cfg, entry = _ensure_pool_entry(ws, pool_id)
        lim = int(cfg.get('gachaLimit') or 0)
        if loop_lim and lim > 0 and entry['gacha_pool']['pool_draw_count'] >= lim:
            _reset_limited_pool_cycle(entry)
    for pool_id in sorted(t['gacha']):
        cfg, entry = _ensure_pool_entry(ws, pool_id)
        _inherit_pity(ws, cfg, entry)
    return {'gacha_pools': [_snapshot_pool(ws, pool_id) for pool_id in sorted(t['gacha'])]}


def _compile_pool(cfg):
    t = _tables()
    pool_id = int(cfg['gachaId'])
    pool_row = t['gacha_pool'].get(pool_id)
    if not pool_row:
        return None
    raw_rules = _pool_rules(cfg)
    compiled = []
    for r in raw_rules:
        buckets = []
        for token in str(r.get('gacha_pool_type_list') or '').split('|'):
            token = token.strip()
            if not token:
                continue
            parts = token.split('#')
            field = parts[0].strip()
            weight = int(parts[1]) if len(parts) > 1 and parts[1].strip() else 1
            items = _parse_rewards(pool_row.get(field))
            if items and weight > 0:
                buckets.append({'field': field, 'weight': weight, 'items': items})
        if not buckets:
            continue
        members = set()
        rarities = []
        for b in buckets:
            for it in b['items']:
                members.add(_identity(it))
                src = t['hero' if it['itemtype'] == 1 else 'soulessence'].get(it['itemid'])
                if src and src.get('rarity') is not None:
                    rarities.append(int(src['rarity']))
        compiled.append({
            'guaranteeId': int(r['guaranteeId']),
            'guaranteepoolId': int(r.get('guaranteepoolId') or 0),
            'guaranteeType': int(r.get('guaranteeType') or 0),
            'guaranteeCount': int(r.get('guaranteeCount') or 0),
            'probability_base': int(r.get('probability_base') or 0),
            'isInheritable': int(r.get('isInheritable') or 0),
            'isRepeatable': int(r.get('isRepeatable') or 0),
            'selfchoose': int(r.get('selfchoose') or 0),
            'buckets': buckets,
            'members': members,
            'minimum': min(rarities) if rarities else 2,
        })
    if not compiled:
        return None
    fallback = compiled[-1]
    scale = int(fallback['probability_base'] or 100000)
    threshold = 0
    for cr in compiled:
        forced_only = (cr['guaranteeCount'] == 1 and cr['isRepeatable'] == 0 and cr['probability_base'] == scale)
        if cr is fallback:
            mass = max(0, scale - threshold)
        elif forced_only:
            mass = 0
        else:
            mass = cr['probability_base']
        cr['probability_mass'] = mass
        cr['forced_only'] = forced_only
        threshold += mass
        cr['probability_threshold'] = 0 if forced_only else threshold

    # 绑定软保底模型
    gtype = int(cfg.get('gachaType') or 0)
    prof = SOFT_PITY_PROFILES.get(gtype)
    soft_model = None
    if prof:
        top_rules = [cr for cr in compiled if cr['minimum'] == 4 and cr['probability_mass'] > 0 and cr['isRepeatable'] == 1]
        if len(top_rules) == 1 and top_rules[0]['guaranteeCount'] == prof['hard_pity'] and scale == prof['scale']:
            soft_model = dict(prof)
            soft_model['rule_id'] = top_rules[0]['guaranteeId']

    return {
        'rules': compiled,
        'scale': scale,
        'pool_row': pool_row,
        'soft_model': soft_model,
    }


def _rules_for_draw(model, entry):
    sm = model['soft_model']
    if not sm:
        return model['rules']
    pity_map = {p['pity_id']: p for p in entry['pity']}
    cnt = int((pity_map.get(sm['rule_id']) or {}).get('pity_count') or 0)
    draw_num = cnt + 1
    hard = draw_num >= sm['hard_pity']
    extra = max(0, draw_num - sm['soft_start_after']) * sm['increment_mass']
    scale = model['scale']
    fallback_mass = model['rules'][-1]['probability_mass']
    extra = min(extra, fallback_mass)
    top_mass = scale if hard else (sm['base_mass'] + extra)

    out = []
    threshold = 0
    last_idx = len(model['rules']) - 1
    for idx, cr in enumerate(model['rules']):
        if hard:
            mass = scale if cr['guaranteeId'] == sm['rule_id'] else 0
        elif cr['guaranteeId'] == sm['rule_id']:
            mass = top_mass
        elif idx == last_idx:
            mass = max(0, cr['probability_mass'] - extra)
        else:
            mass = cr['probability_mass']
        threshold += mass
        copy_r = dict(cr)
        copy_r['probability_mass'] = mass
        copy_r['probability_threshold'] = 0 if cr['forced_only'] else threshold
        out.append(copy_r)
    return out


def _bag_add(ws, bag_items, item_id, qty, changed_bag_ids):
    item_id, qty = int(item_id), int(qty)
    if item_id <= 0 or qty <= 0:
        return
    slot = next((it for it in bag_items if int(it.get('itemid') or 0) == item_id and not int(it.get('deadtime') or 0)), None)
    if slot is None:
        ng = int(ws.get('next_item_guid') or 1)
        ws['next_item_guid'] = ng + 1
        bag_items.append({'guid': ng, 'itemid': item_id, 'itemnum': qty, 'itemtype': 3})
    else:
        slot['itemnum'] = int(slot.get('itemnum') or 0) + qty
    changed_bag_ids.add(item_id)


def _bag_spend(bag_items, item_id, qty, now, changed_bag_ids):
    item_id, need = int(item_id), int(qty)
    if need <= 0:
        return True
    for it in bag_items:
        if int(it.get('itemid') or 0) != item_id:
            continue
        dt = int(it.get('deadtime') or 0)
        if dt and dt <= now:
            continue
        have = int(it.get('itemnum') or 0)
        if have <= 0:
            continue
        take = min(have, need)
        it['itemnum'] = have - take
        need -= take
        changed_bag_ids.add(item_id)
        if need <= 0:
            return True
    return need <= 0


def _bag_count(bag_items, item_id, now):
    item_id = int(item_id)
    total = 0
    for it in bag_items:
        if int(it.get('itemid') or 0) != item_id:
            continue
        dt = int(it.get('deadtime') or 0)
        if dt and dt <= now:
            continue
        total += max(0, int(it.get('itemnum') or 0))
    return total


def _find_exchange_origin(target_type, target_id):
    t = _tables()
    for r in t['item_change']:
        outs = _parse_rewards(r.get('change'))
        if len(outs) == 1 and outs[0]['itemtype'] == target_type and outs[0]['itemid'] == target_id:
            if int(r.get('itemType') or 0) == 10 and int(r.get('itemId') or 0) > 0 and int(r.get('itemNum') or 0) > 0:
                return {
                    'curr_id': int(r['itemId']),
                    'curr_num': int(r['itemNum']),
                    'out_num': int(outs[0]['itemnum']),
                }
    return None


def _pay_tickets(ws, bag_items, currencies, ticket_id, fee, now, changed_bag_ids, changed_currs):
    """扣除抽卡券；若券不足，按 common_item_change 自动用钻石(curr=1，或 902/901 换 1)补齐差额。"""
    fee = int(fee)
    if fee <= 0:
        return True, None
    ticket_id = int(ticket_id)
    avail = _bag_count(bag_items, ticket_id, now)
    if avail < fee:
        shortage = fee - avail
        ex = _find_exchange_origin(3, ticket_id)
        if not ex:
            return False, 'exchange_missing'
        batches = (shortage + ex['out_num'] - 1) // ex['out_num']
        need_curr_id = ex['curr_id']
        need_curr_amt = batches * ex['curr_num']
        held = int(currencies.get(need_curr_id) or 0)
        if held < need_curr_amt:
            fb = _find_exchange_origin(10, need_curr_id)
            if not fb:
                return False, 'currency_not_enough'
            miss = need_curr_amt - held
            fb_batches = (miss + fb['out_num'] - 1) // fb['out_num']
            fb_cost = fb_batches * fb['curr_num']
            if fb['curr_id'] in (901, 902):
                bonus = int(currencies.get(902) or 0)
                paid = int(currencies.get(901) or 0)
                if bonus + paid < fb_cost:
                    return False, 'currency_not_enough'
                take_b = min(bonus, fb_cost)
                if take_b > 0:
                    currencies[902] = bonus - take_b
                    changed_currs.add(902)
                if fb_cost > take_b:
                    currencies[901] = paid - (fb_cost - take_b)
                    changed_currs.add(901)
            else:
                fb_held = int(currencies.get(fb['curr_id']) or 0)
                if fb_held < fb_cost:
                    return False, 'currency_not_enough'
                currencies[fb['curr_id']] = fb_held - fb_cost
                changed_currs.add(fb['curr_id'])
            currencies[need_curr_id] = held + fb_batches * fb['out_num']
            changed_currs.add(need_curr_id)
            held = currencies[need_curr_id]
        currencies[need_curr_id] = held - need_curr_amt
        changed_currs.add(need_curr_id)
        _bag_add(ws, bag_items, ticket_id, batches * ex['out_num'], changed_bag_ids)
    _bag_spend(bag_items, ticket_id, fee, now, changed_bag_ids)
    return True, None


def _duplicate_hero_shard(hero_cfg, acq_count, limit_to_progression):
    """按 hero.gradeUpItem 计算重复角色的命座转化碎片（第 2~7 次给碎片，第 8 次起满命停止转化）。"""
    t = _tables()
    slots = []
    for seg in str(hero_cfg.get('gradeUpItem') or '').split('|'):
        seg = seg.strip()
        if not seg:
            continue
        parts = seg.split('#')
        if len(parts) < 2:
            continue
        try:
            iid, num = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        if iid > 0 and num > 0 and iid in t['common_item']:
            slots.append({'itemtype': 3, 'itemid': iid, 'itemnum': num})
    if not slots:
        return None
    if limit_to_progression and acq_count > len(slots) + 1:
        return None
    return slots[0]


def _extra_byproducts(item_cat_type, rarity, acq_count):
    """按 gacha_add_reward 表查询本次抽卡产物对应的副产物列表（如星辉 502001 / 星尘 502000）。"""
    t = _tables()
    for r in t['add_reward']:
        if int(r.get('type') or 0) != int(item_cat_type):
            continue
        if int(r.get('rarity') or 0) != int(rarity):
            continue
        mn = int(r.get('minCount') or 0)
        mx = int(r.get('maxCount') or 0)
        if mn and acq_count < mn:
            continue
        if mx and acq_count > mx:
            continue
        return _parse_rewards(r.get('reward'))
    return []


def _next_soulessence_guid(soulessences):
    mx = 1000
    for se in (soulessences or []):
        g = int(se.get('guid') or 0)
        if g > mx:
            mx = g
    return mx + 1


def _grant_reward_list(ws, bag_items, currencies, rewards, changed_bag_ids, changed_currs):
    """发放普通道具/货币奖励，返回合并后的 CommonItem 列表。"""
    merged = {}
    order = []
    for it in (rewards or []):
        tp = int(it['itemtype'])
        iid = int(it['itemid'])
        num = int(it['itemnum'])
        if iid <= 0 or num <= 0:
            continue
        if tp == 10:
            currencies[iid] = int(currencies.get(iid) or 0) + num
            changed_currs.add(iid)
        elif tp == 3:
            _bag_add(ws, bag_items, iid, num, changed_bag_ids)
        key = (tp, iid)
        if key not in merged:
            order.append(key)
            merged[key] = {'itemtype': tp, 'itemid': iid, 'itemnum': num}
        else:
            merged[key]['itemnum'] += num
    return [merged[k] for k in order]


def _grant_gacha_item(ws, pid, item, heroes, soulessences, bag_items, currencies, now,
                      changed_bag_ids, changed_currs, new_heroes, new_soulessences, extra=True):
    """发放单抽核心产物（新角色/重复角色命座碎片/新武器）+ 副产物（星辉/星尘）。"""
    t = _tables()
    tp = int(item['itemtype'])
    iid = int(item['itemid'])
    transform = None
    first_get = False
    acq_count = 0
    delivered = []

    if tp == 1:
        hero_cfg = t['hero'].get(iid) or {}
        rarity = int(hero_cfg.get('rarity') or 3)
        owned = any(int(h.get('conf_id') or 0) == iid and not h.get('trail') for h in heroes)
        acq_map = ws['hero_acq_counts']
        prev = int(acq_map.get(iid) or (1 if owned else 0))
        acq_count = prev + 1
        acq_map[iid] = acq_count

        if owned:
            transform = _duplicate_hero_shard(hero_cfg, acq_count, limit_to_progression=extra)
            if transform:
                _bag_add(ws, bag_items, transform['itemid'], transform['itemnum'], changed_bag_ids)
                delivered.append(dict(transform))
        else:
            first_get = True
            h = playerpack.hero_item(iid, pid, hero_type=0)
            h['hero_lv'] = 1
            h['hero_exp'] = 0
            h['hero_rank'] = 1
            h['hero_star'] = 0
            h['hero_grade'] = 0
            h['hero_rank_reward'] = 0
            h['wguid'] = 0
            heroes.append(h)
            new_heroes.append(h)
            delivered.append({'itemtype': 1, 'itemid': iid, 'itemnum': 1})
        byproducts = _extra_byproducts(1, rarity, acq_count) if extra else []
    else:
        se_cfg = t['soulessence'].get(iid) or {}
        rarity = int(se_cfg.get('rarity') or 2)
        owned_before = any(int(se.get('id') or 0) == iid for se in soulessences)
        first_get = not owned_before
        se = {
            'guid': _next_soulessence_guid(soulessences),
            'id': iid,
            'lv': 1,
            'wear_hero': 0,
            'advance': 1,
            'exp': 0,
            'lock': False,
            'rank': 1,
            'nums': 1,
            'zombie': False,
            'get_time': int(now),
        }
        soulessences.append(se)
        new_soulessences.append(se)
        delivered.append({'itemtype': 9, 'itemid': iid, 'itemnum': 1})
        byproducts = _extra_byproducts(2, rarity, 0) if extra else []

    if byproducts:
        delivered.extend(_grant_reward_list(ws, bag_items, currencies, byproducts, changed_bag_ids, changed_currs))

    result = {
        'main_item': _wire_reward_item(item, first_get=first_get),
        'extra_item': [_wire_reward_item(b) for b in byproducts],
        'gacha_surprise': {'surprise_type': 0},
    }
    if transform:
        result['transform_item'] = _wire_reward_item(transform)
    return {
        'result': result,
        'delivered': delivered,
        'first_get': first_get,
        'rarity': rarity,
        'count': acq_count,
    }


def _weighted_pick(buckets, rand_fn):
    total = sum(int(b['weight']) for b in buckets)
    n = rand_fn(total)
    for b in buckets:
        n -= int(b['weight'])
        if n < 0:
            return b
    return buckets[-1]


def handle_draw(ws, pid, pool_id, draw_count, heroes, soulessences, bag_items, currencies, now=None, rand_fn=None):
    """处理 9701 CSProtoGachaDraw，返回 (reply_dict, meta_dict) 或 (None, error_str)。"""
    t = _tables()
    now_i = int(now if now is not None else time.time())
    if rand_fn is None:
        rand_fn = lambda m: random.randrange(m)

    pool_id = int(pool_id or 0)
    draw_count = int(draw_count or 0)
    if draw_count not in (1, 10):
        return None, 'invalid_draw_count'

    cfg, entry = _ensure_pool_entry(ws, pool_id)
    if not cfg or not entry:
        return None, 'unknown_pool'
    pool = entry['gacha_pool']
    model = _compile_pool(cfg)
    if not model:
        return None, 'pool_compile_failed'

    only_ten = int(cfg.get('onlyTenPull') or 0)
    if only_ten and draw_count != 10:
        return None, 'only_ten_pull'
    gacha_limit = int(cfg.get('gachaLimit') or 0)
    loop_lim = _loop_limited_enabled()
    if gacha_limit > 0 and pool['pool_draw_count'] >= gacha_limit:
        if loop_lim:
            _reset_limited_pool_cycle(entry)
        else:
            return None, 'gacha_limit_reached'
    if gacha_limit > 0 and pool['pool_draw_count'] + draw_count > gacha_limit:
        return None, 'gacha_limit_reached'

    gtype = int(cfg.get('gachaType') or 0)
    aimed = list(pool.get('aimed_item_ids') or [])
    if gtype == 10 and len(aimed) != 1:
        return None, 'aim_target_required'

    special_rules = [s.strip() for s in str(cfg.get('specialRule') or '').split('|') if s.strip()]
    ten_discount = int(cfg.get('tenPullDiscount') or 0)
    if 'FIRST_FREE' in special_rules and pool['pool_draw_count'] == 0:
        fee = 0 if draw_count == 1 else (draw_count - 1)
    elif draw_count == 10 and 0 < ten_discount <= 10:
        fee = (draw_count * ten_discount) // 10
    else:
        fee = draw_count

    gtype_cfg = t['gacha_type'].get(gtype) or {}
    cost_item = int(gtype_cfg.get('costItem') or 501000)

    changed_bag_ids = set()
    changed_currs = set()
    new_heroes = []
    new_soulessences = []

    ok, err = _pay_tickets(ws, bag_items, currencies, cost_item, fee, now_i, changed_bag_ids, changed_currs)
    if not ok:
        return None, err

    _inherit_pity(ws, cfg, entry)
    up_set = {_identity(it) for it in _parse_rewards(model['pool_row'].get('UP_hero_SSR'))}
    g = ensure_state(ws, pid)
    results = []

    for _ in range(draw_count):
        roll = rand_fn(model['scale'])
        pity_by_id = {p['pity_id']: p for p in entry['pity']}
        draw_rules = _rules_for_draw(model, entry)
        active = [
            r for r in draw_rules
            if r['isRepeatable'] == 1 or not pity_by_id[r['guaranteeId']]['is_completed']
        ]
        winner = None
        for r in active:
            p = pity_by_id[r['guaranteeId']]
            if (r['guaranteeCount'] > 0 and p['pity_count'] + 1 >= r['guaranteeCount']) or roll < r['probability_threshold']:
                winner = r
                break
        if winner is None:
            winner = active[-1]

        bucket = _weighted_pick(winner['buckets'], rand_fn)
        item = bucket['items'][rand_fn(len(bucket['items']))]
        if aimed and bucket['field'] == 'soulessence_SSR':
            hit = next((it for it in bucket['items'] if it['itemtype'] == 9 and it['itemid'] == aimed[0]), None)
            if hit:
                item = hit

        acq = _grant_gacha_item(
            ws, pid, item, heroes, soulessences, bag_items, currencies, now_i,
            changed_bag_ids, changed_currs, new_heroes, new_soulessences, extra=True,
        )
        results.append(acq['result'])
        pool['pool_draw_count'] += 1
        if _identity(item) in up_set:
            pool['draw_up_hero_count'] += 1

        for r in active:
            if r['guaranteeCount'] <= 0:
                continue
            p = pity_by_id[r['guaranteeId']]
            gt = r['guaranteeType']
            if gt == 1:
                qualified = _identity(item) in r['members']
            elif gt in (2, 3):
                qualified = acq['rarity'] >= r['minimum']
            else:
                qualified = (r['guaranteeId'] == winner['guaranteeId'])
            if qualified:
                p['pity_count'] = 0
                if r['isRepeatable'] == 0:
                    p['is_completed'] = True
                    if r['guaranteeId'] not in pool['triggered_special_rules']:
                        pool['triggered_special_rules'].append(r['guaranteeId'])
            else:
                p['pity_count'] += 1

        rid = int(g['next_record_id'])
        g['next_record_id'] = rid + 1
        g['history'].append({
            'record_id': rid,
            'pool_id': pool_id,
            'gacha_type': gtype,
            'gacha_time': now_i,
            'item': [_wire_reward_item(item)],
        })
        entry['last_record_id'] = rid

    pool['last_gacha_time'] = now_i
    # [R25] 一次性限次卡池（如 8001 新手 30 抽 8 折池）抽满一轮后自动重置为 0/30 并重新开放 30 抽保底，不结束卡池
    cycle_reset = False
    if gacha_limit > 0 and loop_lim and pool['pool_draw_count'] >= gacha_limit:
        _reset_limited_pool_cycle(entry)
        cycle_reset = True
    other_pools = _propagate_pity(ws, cfg, entry)
    reply = {
        'gacha_results': results,
        'pool_info': _snapshot_pool(ws, pool_id),
        'other_pool_infos': other_pools,
    }
    meta = {
        'fee': fee,
        'cost_item': cost_item,
        'changed_bag_ids': changed_bag_ids,
        'changed_currs': changed_currs,
        'new_heroes': new_heroes,
        'new_soulessences': new_soulessences,
        'cycle_reset': cycle_reset,
    }
    return reply, meta


def _claim_cumulative(ws, pool_id, table_key, group_field, order_field, thresh_field,
                      receipt_field, progress_field, reward_src, bag_items, currencies):
    t = _tables()
    cfg, entry = _ensure_pool_entry(ws, pool_id)
    if not cfg or not entry:
        return None, 'unknown_pool'
    group_id = int(cfg.get(group_field) or 0)
    if group_id <= 0:
        return None, 'feature_disabled'
    rows = t[table_key].get(group_id) or []
    pool = entry['gacha_pool']
    receipt = int(pool.get(receipt_field) or 0)
    progress = int(pool.get(progress_field) or 0)
    fresh = [r for r in rows if int(r.get(order_field) or 0) > receipt and int(r.get(thresh_field) or 0) <= progress]
    changed_bag_ids = set()
    changed_currs = set()
    raw_rewards = []
    for r in fresh:
        raw_rewards.extend(_parse_rewards(r.get('reward')))
    delivered = _grant_reward_list(ws, bag_items, currencies, raw_rewards, changed_bag_ids, changed_currs)
    if fresh:
        pool[receipt_field] = int(fresh[-1].get(order_field) or receipt)
    rewards_obj = {'rewards': delivered}
    if delivered:
        rewards_obj['src'] = int(reward_src)
    reply = {
        'rewards': rewards_obj,
        'gachaPool': _snapshot_pool(ws, pool_id)['gacha_pool'],
    }
    return reply, {'changed_bag_ids': changed_bag_ids, 'changed_currs': changed_currs}


def handle_step_reward(ws, pool_id, bag_items, currencies):
    """处理 9702 CSProtoGachaStep（抽卡阶段累计奖励）。"""
    return _claim_cumulative(
        ws, pool_id, 'step', 'stepId', 'stepStage', 'stepCount',
        'received_stage_count', 'pool_draw_count', REWARD_SRC_STAGE,
        bag_items, currencies,
    )


def handle_up_reward(ws, pool_id, bag_items, currencies):
    """处理 9703 CSProtoGachaUp（UP 角色累计抽中奖励）。"""
    return _claim_cumulative(
        ws, pool_id, 'up_reward', 'upReward', 'upCount', 'upCount',
        'received_up_count', 'draw_up_hero_count', REWARD_SRC_UP,
        bag_items, currencies,
    )


def handle_self_choose(ws, pid, pool_id, item_id, heroes, soulessences, bag_items, currencies, now=None):
    """处理 9704 CSProtoGachaGetNewPlayerHero（常驻池 50 抽自选 SSR 角色）。"""
    t = _tables()
    now_i = int(now if now is not None else time.time())
    pool_id = int(pool_id or 0)
    item_id = int(item_id or 0)
    cfg, entry = _ensure_pool_entry(ws, pool_id)
    if not cfg or not entry:
        return None, 'unknown_pool'
    threshold = int(cfg.get('selfChoose') or 0)
    if threshold <= 0:
        return None, 'no_self_choose'
    pool_row = t['gacha_pool'].get(pool_id) or {}
    allowed = _parse_rewards(pool_row.get('hero_SSR'))
    chosen = next((it for it in allowed if it['itemtype'] == 1 and it['itemid'] == item_id), None)
    if not chosen:
        return None, 'invalid_hero_choice'

    pool = entry['gacha_pool']
    loop_step = int(cfg.get('selfChooseLoop') or 0)
    claimed_cnt = int(pool.get('received_self_choose_count') or (1 if pool.get('received_self_choose') else 0))
    if claimed_cnt > 0 and loop_step <= 0:
        return {
            'rewards': {'rewards': []},
            'gachaPool': _snapshot_pool(ws, pool_id)['gacha_pool'],
        }, {'changed_bag_ids': set(), 'changed_currs': set(), 'new_heroes': [], 'new_soulessences': []}

    needed = threshold if claimed_cnt == 0 else (threshold + loop_step * claimed_cnt)
    if pool['pool_draw_count'] < needed:
        if claimed_cnt > 0:
            return {
                'rewards': {'rewards': []},
                'gachaPool': _snapshot_pool(ws, pool_id)['gacha_pool'],
            }, {'changed_bag_ids': set(), 'changed_currs': set(), 'new_heroes': [], 'new_soulessences': []}
        return None, 'threshold_not_reached'

    changed_bag_ids = set()
    changed_currs = set()
    new_heroes = []
    new_soulessences = []
    acq = _grant_gacha_item(
        ws, pid, chosen, heroes, soulessences, bag_items, currencies, now_i,
        changed_bag_ids, changed_currs, new_heroes, new_soulessences, extra=False,
    )
    pool['received_self_choose'] = True
    pool['received_self_choose_count'] = claimed_cnt + 1
    entry['self_choose_item_id'] = item_id
    reply = {
        'rewards': {'rewards': acq['delivered'], 'src': REWARD_SRC_SELF_CHOOSE},
        'gachaPool': _snapshot_pool(ws, pool_id)['gacha_pool'],
    }
    meta = {
        'changed_bag_ids': changed_bag_ids,
        'changed_currs': changed_currs,
        'new_heroes': new_heroes,
        'new_soulessences': new_soulessences,
    }
    return reply, meta


def handle_history(ws, gacha_type, cursor=0, select_num=20):
    """处理 9705 -> 9706 SCGachaHistoryNtf（分页倒序抽卡记录）。"""
    t = _tables()
    g = ensure_state(ws)
    gtype = int(gacha_type or 0)
    cursor_i = int(cursor or 0)
    limit = int(select_num or 20)
    limit = max(1, min(100, limit))

    matching = []
    for row in g['history']:
        if not isinstance(row, dict):
            continue
        rid = int(row.get('record_id') or 0)
        pid = int(row.get('pool_id') or 0)
        rtype = int(row.get('gacha_type') or (t['gacha'].get(pid, {}).get('gachaType') or 0))
        if rid <= 0 or rtype != gtype:
            continue
        items = []
        for it in (row.get('item') or []):
            if isinstance(it, dict):
                items.append({
                    'item_type': int(it.get('item_type') or 0),
                    'item_id': int(it.get('item_id') or 0),
                    'item_num': int(it.get('item_num') or 1),
                })
        matching.append((rid, {
            'record_id': rid,
            'pool_id': pid,
            'gacha_time': int(row.get('gacha_time') or 0),
            'item': items,
        }))

    matching.sort(key=lambda x: x[0], reverse=True)
    total = len(matching)
    if cursor_i > 0:
        remaining = [x for x in matching if x[0] < cursor_i]
    else:
        remaining = matching
    selected = remaining[:limit]
    has_more = len(remaining) > len(selected)
    next_cursor = selected[-1][0] if (has_more and selected) else 0
    return {
        'items': [x[1] for x in selected],
        'total_count': total,
        'next_cursor': next_cursor,
        'has_more': has_more,
    }


def handle_aim_target(ws, pool_id, item_id):
    """处理 9707 CSProtoGachaAimTarget（常驻武器池定轨选定目标）。"""
    pool_id = int(pool_id or 0)
    item_id = int(item_id or 0)
    cfg, entry = _ensure_pool_entry(ws, pool_id)
    if not cfg or not entry:
        return None, 'unknown_pool'
    allowed = _parse_rewards(cfg.get('selfChooseuplist'))
    if not allowed:
        return None, 'no_aim_target'
    if item_id != 0 and not any(it['itemid'] == item_id for it in allowed):
        return None, 'invalid_aim_target'
    pool = entry['gacha_pool']
    pool['aimed_item_ids'] = [item_id] if item_id > 0 else []
    return {'gacha_pool': _snapshot_pool(ws, pool_id)['gacha_pool']}, None
