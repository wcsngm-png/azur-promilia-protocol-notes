# -*- coding: utf-8 -*-
"""[R28] 奇波放生、因子突变、潜能训练、基因果、奇波图鉴、孵蛋与简易烹饪模块。

覆盖协议（对齐 refs/LurukaPS-main）：
  - 6512  CSProtoDelPet                  放生奇波（返还升级经验果/进化突破材料/每日放生奖励，推 6517 del_guids）
  - 6513  CSProtoDelEgg                  弃置奇波蛋（返还每日奖励）
  - 6539  CSProtoUseMutationTimes        奇波因子突变生成候选（消费 mutation_times，写入 mutation_info 推 6517）
  - 6544  CSProtoChoseMutation           奇波因子突变确认/放弃（is_accept 应用或丢弃 mutation_info 并更新 grade/skills）
  - 11913 CSProtoKiboTrain               奇波潜能训练（消费材料+副宠，按 pet_train 权重升级资质并返还副宠放生奖励）
  - 6523  CSProtoUseGeneFruitReq         使用基因果（给指定槽位安装/替换基因词条并更新 grade）
  - 11020 CSProtoPetHandbookInfoSync     奇波图鉴全量同步（根据已拥有/捕获过的奇波生成图鉴条目）
  - 11021 CSProtoPetHandbookRewardGet    奇波图鉴等级奖励一键领取
  - 11022 CSProtoPetHandbookColorfulSelect 奇波图鉴星彩展示切换
  - 6506  CSProtoHatchPetEgg             即时孵蛋（若持有奇波蛋则孵化为新奇波入箱并推 6517）
  - 10201 / 11012 CookRequest/SimpleCook 烹饪料理（按 food / products 扣食材直接产出食物入包）
"""
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import content
import pbcodec
import pet_catch

_PET_BY_ID = None
_PET_LV_BY_LV = None
_PET_RANK_BY_NEXT = None
_PET_TRAIN_ROWS = None
_PET_TRAIN_COST_BY_ID = None
_PET_LEARN_ENUM = None
_PET_DNA_BY_ID = None
_PET_DNA_POOL = None
_CI_BY_ID = None
_FOOD_BY_ID = None
_PRODUCTS_BY_ID = None
_HANDBOOK_MAIN = None


def _ensure_tables():
    global _PET_BY_ID, _PET_LV_BY_LV, _PET_RANK_BY_NEXT
    global _PET_TRAIN_ROWS, _PET_TRAIN_COST_BY_ID, _PET_LEARN_ENUM
    global _PET_DNA_BY_ID, _PET_DNA_POOL, _CI_BY_ID, _FOOD_BY_ID
    global _PRODUCTS_BY_ID, _HANDBOOK_MAIN
    if _PET_BY_ID is not None:
        return
    _PET_BY_ID = {int(r['id']): r for r in content.table('pet') if isinstance(r, dict) and r.get('id') is not None}
    _PET_LV_BY_LV = {int(r['lv']): r for r in content.table('pet_level') if isinstance(r, dict) and r.get('lv') is not None}
    _PET_RANK_BY_NEXT = {}
    for r in content.table('pet_rank'):
        if isinstance(r, dict) and r.get('nextPetId'):
            _PET_RANK_BY_NEXT[int(r['nextPetId'])] = r
    _PET_TRAIN_ROWS = [r for r in content.table('pet_train') if isinstance(r, dict)]
    _PET_TRAIN_COST_BY_ID = {int(r['id']): r for r in content.table('pet_train_cost') if isinstance(r, dict) and r.get('id') is not None}
    _PET_LEARN_ENUM = [r for r in content.table('pet_learningenum') if isinstance(r, dict)]
    _PET_LEARN_ENUM.sort(key=lambda r: int(r.get('id') or r.get('level') or 0))
    _PET_DNA_BY_ID = {int(r['id']): r for r in content.table('pet_dna') if isinstance(r, dict) and r.get('id') is not None}
    _PET_DNA_POOL = [r for r in content.table('pet_dnapool') if isinstance(r, dict) and r.get('dna') is not None]
    _CI_BY_ID = {int(r['id']): r for r in content.table('common_item') if isinstance(r, dict) and r.get('id') is not None}
    _FOOD_BY_ID = {int(r['id']): r for r in content.table('food') if isinstance(r, dict) and r.get('id') is not None}
    _PRODUCTS_BY_ID = {int(r['id']): r for r in content.table('products') if isinstance(r, dict) and r.get('id') is not None}
    _HANDBOOK_MAIN = [r for r in content.table('illustratedhandbook_main') if isinstance(r, dict)]


def _parse_rewards(s):
    out = []
    for tok in str(s or '').split('|'):
        ps = [p.strip() for p in tok.split('#')]
        if len(ps) >= 3 and ps[0].isdigit() and ps[1].isdigit() and ps[2].isdigit():
            tp, iid, num = int(ps[0]), int(ps[1]), int(ps[2])
            if iid > 0 and num > 0 and tp in (3, 10):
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


def _game_str(title, default=''):
    content._game_int(title, 0)
    return str((content._GAME_VALS or {}).get(title) or default)


def _recalc_pet_grade(pet):
    comps = pet.get('comprehension') or []
    genes = pet.get('gene_infos') or []
    pet['grade'] = 2800 + sum(int(c.get('level') or 1) * 120 for c in comps) + len(genes) * 180
    pet['gene_state'] = (len(genes) + 1) // 2 if genes else 0


# ===== 1. 6512 CSProtoDelPet & 6513 CSProtoDelEgg（放生奇波/弃蛋）=====

def compute_pet_release_rewards(pet):
    """对齐 LurukaPS pet-release.js：返还升级经验材料、进化突破材料。"""
    _ensure_tables()
    rewards = []
    exp_item_cnt = 0
    if content._game_int('PET_EXPERIENCE_RETURN', 1):
        base_lv = max(1, int(pet.get('base_lv') or 1))
        lv = max(base_lv, int(pet.get('lv') or 1))
        total_exp = int(pet.get('exp') or 0)
        for cur in range(base_lv, lv):
            row = _PET_LV_BY_LV.get(cur)
            if row:
                total_exp += int(row.get('exp') or 0)
        ratio = content._game_int('PET_RETURN_RATIO', 8000)
        refund = (total_exp * ratio) // 10000
        mat_ids = [int(x) for x in _game_str('PET_EXPITEMID', '').split('|') if x.strip().isdigit()]
        mats = []
        for mid in mat_ids:
            ci = _CI_BY_ID.get(mid)
            if ci and str(ci.get('useFunction') or '').strip().isdigit():
                e_val = int(ci['useFunction'])
                if e_val > 0:
                    mats.append((e_val, mid))
        mats.sort(reverse=True)
        for e_val, mid in mats:
            cnt = refund // e_val
            if cnt > 0:
                rewards.append({'itemtype': 3, 'itemid': mid, 'itemnum': cnt})
                exp_item_cnt += cnt
                refund -= cnt * e_val
    if content._game_int('PET_EVOLUTION_RETURNS', 1):
        cid = int(pet.get('config_id') or 0)
        rem = max(0, int(pet.get('rank') or 0))
        seen = set()
        while rem > 0 and cid in _PET_RANK_BY_NEXT and cid not in seen:
            seen.add(cid)
            prev = _PET_RANK_BY_NEXT[cid]
            rewards.extend(_parse_rewards(prev.get('rankBreakthroughItem')))
            cid = int(prev.get('petId') or 0)
            rem -= 1
    return rewards, (exp_item_cnt == 0)


def _daily_release_bonus(ws, kind, eligible_count, now=None):
    if eligible_count <= 0:
        return []
    now = int(now or time.time())
    prefix = 'PET_FREE' if kind == 'pet' else 'PET_FREEEGG'
    limit = content._game_int('%s_DAYLY_TIME' % prefix, 50)
    ledgers = ws.setdefault('release_ledgers', {})
    day_key = time.strftime('%Y-%m-%d', time.localtime(now))
    rec = ledgers.get(kind) or {'day': day_key, 'count': 0}
    if rec.get('day') != day_key:
        rec = {'day': day_key, 'count': 0}
    can = max(0, min(eligible_count, limit - int(rec.get('count') or 0)))
    if can <= 0:
        ledgers[kind] = rec
        return []
    parts = [int(x) for x in _game_str('%sREWARD' % prefix, '').split('|') if x.strip().isdigit()]
    if len(parts) >= 2 and parts[0] > 0 and parts[1] > 0:
        rec['count'] = int(rec.get('count') or 0) + can
        ledgers[kind] = rec
        return [{'itemtype': 3, 'itemid': parts[0], 'itemnum': parts[1] * can}]
    return []


def handle_del_pet(ws, req, pets, heroes, now=None):
    """处理 6512 CSProtoDelPet：校验非锁定/非出战/非坐骑，移除奇波并返还材料。
    返回 {'del_guids': [...], 'rewards': [...], 'rsp_pb': bytes}
    """
    _ensure_tables()
    raw_ids = req.get('pet_list') or []
    if isinstance(raw_ids, int):
        raw_ids = [raw_ids]
    req_set = []
    for g in raw_ids:
        gi = int(g or 0)
        if gi > 0 and gi not in req_set:
            req_set.append(gi)
    equipped_pets = {int(h.get('pet_id') or 0) for h in (heroes or []) if int(h.get('pet_id') or 0) > 0}
    mount_guid = int(ws.get('mount_guid') or 0)
    by_guid = {int(p.get('guid') or 0): p for p in (pets or [])}

    removed = []
    rewards = []
    eligible = 0
    for g in req_set:
        p = by_guid.get(g)
        if not p:
            continue
        cfg = _PET_BY_ID.get(int(p.get('config_id') or 0)) or {}
        if cfg and int(cfg.get('isRelease') if cfg.get('isRelease') is not None else 1) == 0:
            continue
        if p.get('is_lock') or p.get('can_not_release'):
            continue
        if int(p.get('hero_id') or 0) > 0 or g in equipped_pets:
            continue
        if int(p.get('roulette_pos') or 0) > 0 or g == mount_guid:
            continue
        rwds, bonus_ok = compute_pet_release_rewards(p)
        rewards.extend(rwds)
        if bonus_ok:
            eligible += 1
        removed.append(g)

    if removed:
        rem_set = set(removed)
        pets[:] = [p for p in pets if int(p.get('guid') or 0) not in rem_set]
        rewards.extend(_daily_release_bonus(ws, 'pet', eligible, now=now))
    merged = _merge_rewards(rewards)
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'del_guids': removed, 'rewards': merged, 'rsp_pb': rsp_pb}


def handle_del_egg(ws, req, now=None):
    """处理 6513 CSProtoDelEgg：移除未锁定奇波蛋并返还每日奖励。"""
    _ensure_tables()
    raw_ids = req.get('egg_list') or []
    if isinstance(raw_ids, int):
        raw_ids = [raw_ids]
    eggs = ws.setdefault('pet_eggs', [])
    by_g = {int(e.get('guid') or 0): e for e in eggs}
    removed = []
    for g in raw_ids:
        gi = int(g or 0)
        e = by_g.get(gi)
        if e and not e.get('lock_state') and not e.get('hatch_state'):
            removed.append(gi)
    if removed:
        rs = set(removed)
        eggs[:] = [e for e in eggs if int(e.get('guid') or 0) not in rs]
    rewards = _merge_rewards(_daily_release_bonus(ws, 'egg', len(removed), now=now))
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards],
        'src': 0,
    })
    return {'del_guids': removed, 'rewards': rewards, 'rsp_pb': rsp_pb}


# ===== 2. 6539 / 6544（奇波因子突变生成与确认/放弃）=====

def _pick_mutation_gene(pet):
    _ensure_tables()
    genes = list(pet.get('gene_infos') or [])
    existing_ids = {int(g.get('gene_id') or 0) for g in genes}
    # 槽位上限 4；未满追加，已满替换随机槽位
    if len(genes) < 4:
        pos = len(genes) + 1
    else:
        pos = random.randint(1, len(genes))
    pool = [int(r['dna']) for r in _PET_DNA_POOL if int(r['dna']) in _PET_DNA_BY_ID and int(r['dna']) not in existing_ids]
    if not pool:
        pool = [int(gid) for gid in _PET_DNA_BY_ID.keys() if int(gid) not in existing_ids]
    if not pool:
        return None
    return {'pos': pos, 'gene_id': random.choice(pool)}


def handle_use_mutation_times(ws, req, pets):
    """处理 6539 CSProtoUseMutationTimes：消耗 1 次突变机会生成候选基因 mutation_info。"""
    _ensure_tables()
    pguid = int(req.get('pet_guid') or 0)
    pet = next((p for p in (pets or []) if int(p.get('guid') or 0) == pguid), None)
    if not pet:
        return None
    cur_mut = pet.get('mutation_info') or {}
    if int(cur_mut.get('gene_id') or 0) > 0:
        return pet
    times = int(pet.get('mutation_times') or 0)
    if times <= 0:
        # 容错：若奇波尚未初始化突变次数（例如旧档），免费补给 1 次便于体验
        times = 1
    cand = _pick_mutation_gene(pet)
    if not cand:
        return None
    pet['mutation_times'] = max(0, times - 1)
    pet['mutation_info'] = cand
    return pet


def handle_chose_mutation(ws, req, pets):
    """处理 6544 CSProtoChoseMutation：is_accept=True 应用突变基因，False 放弃候选。"""
    _ensure_tables()
    pguid = int(req.get('pet_guid') or 0)
    accept = bool(req.get('is_accept'))
    pet = next((p for p in (pets or []) if int(p.get('guid') or 0) == pguid), None)
    if not pet:
        return None
    cand = pet.get('mutation_info') or {}
    c_pos = int(cand.get('pos') or 0)
    c_gid = int(cand.get('gene_id') or 0)
    if accept and c_pos > 0 and c_gid > 0:
        genes = [dict(g) for g in (pet.get('gene_infos') or [])]
        replaced = False
        for g in genes:
            if int(g.get('pos') or 0) == c_pos:
                g['gene_id'] = c_gid
                g['gene_lv'] = 1
                replaced = True
                break
        if not replaced:
            genes.append({'pos': c_pos, 'gene_id': c_gid, 'gene_lv': 1})
        genes.sort(key=lambda x: int(x.get('pos') or 0))
        pet['gene_infos'] = genes
        _recalc_pet_grade(pet)
    pet['mutation_info'] = {'pos': 0, 'gene_id': 0}
    return pet


# ===== 3. 11913 CSProtoKiboTrain（奇波潜能训练）=====

def handle_kibo_train(ws, pid, req, pets, heroes, spend_fn, now=None):
    """处理 11913 CSProtoKiboTrain：扣材料 + 消耗副宠，升级主宠指定资质等级并返还副宠放生奖励。"""
    _ensure_tables()
    t_guid = int(req.get('train_pet') or 0)
    p_guid = int(req.get('partner_train_pet') or 0)
    attr_id = int(req.get('choose_type') or 0)
    target = next((p for p in (pets or []) if int(p.get('guid') or 0) == t_guid), None)
    partner = next((p for p in (pets or []) if int(p.get('guid') or 0) == p_guid), None)
    if not target or not partner or t_guid == p_guid:
        return {'ok': False, 'del_guids': [], 'rewards': [], 'rsp_pb': pbcodec.encode('protocal.cs.SCPetTrainRsp', {'is_success': False, 'reward': {'rewards': []}})}
    equipped = {int(h.get('pet_id') or 0) for h in (heroes or []) if int(h.get('pet_id') or 0) > 0}
    if partner.get('is_lock') or p_guid in equipped or int(partner.get('roulette_pos') or 0) > 0:
        return {'ok': False, 'del_guids': [], 'rewards': [], 'rsp_pb': pbcodec.encode('protocal.cs.SCPetTrainRsp', {'is_success': False, 'reward': {'rewards': []}})}

    comps = [dict(c) for c in (target.get('comprehension') or [])]
    c_row = next((c for c in comps if int(c.get('attr_id') or 0) == attr_id), None)
    if not c_row:
        return {'ok': False, 'del_guids': [], 'rewards': [], 'rsp_pb': pbcodec.encode('protocal.cs.SCPetTrainRsp', {'is_success': False, 'reward': {'rewards': []}})}

    cur_lv = max(1, int(c_row.get('level') or 1))
    max_lv = max(10, len(_PET_LEARN_ENUM))
    cost_row = _PET_TRAIN_COST_BY_ID.get(min(cur_lv, max(_PET_TRAIN_COST_BY_ID.keys()) if _PET_TRAIN_COST_BY_ID else 1))
    costs = _parse_rewards((cost_row or {}).get('notRecommendAttributeCost'))
    changed_spend = False
    if costs and spend_fn is not None:
        ok, _, _ = spend_fn(pid, costs)
        if not ok:
            return {'ok': False, 'del_guids': [], 'rewards': [], 'rsp_pb': pbcodec.encode('protocal.cs.SCPetTrainRsp', {'is_success': False, 'reward': {'rewards': []}})}
        changed_spend = True

    # 按副宠资质和当前等级给出合理升阶结果（至少不降级，高概率 +1~+2）
    p_comp = next((c for c in (partner.get('comprehension') or []) if int(c.get('attr_id') or 0) == attr_id), None)
    p_lv = int((p_comp or {}).get('level') or cur_lv)
    new_lv = min(max_lv, max(cur_lv, min(max_lv, max(cur_lv + 1, (cur_lv + p_lv + 1) // 2))))
    if new_lv - 1 < len(_PET_LEARN_ENUM):
        new_val = int(_PET_LEARN_ENUM[new_lv - 1].get('InterA') or (int(c_row.get('value') or 100) + 20))
    else:
        new_val = int(round(int(c_row.get('value') or 100) * 1.08))
    c_row['level'] = new_lv
    c_row['value'] = new_val
    if new_lv >= max_lv:
        c_row['cur_exp'] = 0
    target['comprehension'] = comps
    _recalc_pet_grade(target)

    # 消耗副宠并返还副宠放生奖励
    rwds, bonus_ok = compute_pet_release_rewards(partner)
    pets[:] = [p for p in pets if int(p.get('guid') or 0) != p_guid]
    if bonus_ok:
        rwds.extend(_daily_release_bonus(ws, 'pet', 1, now=now))
    merged = _merge_rewards(rwds)
    rsp_pb = pbcodec.encode('protocal.cs.SCPetTrainRsp', {
        'is_success': True,
        'reward': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged]},
    })
    return {'ok': True, 'changed_spend': changed_spend, 'del_guids': [p_guid], 'rewards': merged, 'rsp_pb': rsp_pb, 'target': target}


# ===== 4. 6523 CSProtoUseGeneFruitReq（基因果）=====

def handle_use_gene_fruit(ws, pid, req, pets, spend_fn):
    """处理 6523 CSProtoUseGeneFruitReq：消耗 1 颗基因果，为指定槽位写入/替换基因词条。"""
    _ensure_tables()
    pguid = int(req.get('pet_id') or 0)
    item_id = int(req.get('item_id') or 0)
    slot_pos = max(1, int(req.get('slot_pos') or 1))
    pet = next((p for p in (pets or []) if int(p.get('guid') or 0) == pguid), None)
    ci = _CI_BY_ID.get(item_id)
    if not pet or not ci:
        return {'ok': False, 'pet': None}
    gene_id = 0
    uf = str(ci.get('useFunction') or '').strip()
    if uf.isdigit() and int(uf) in _PET_DNA_BY_ID:
        gene_id = int(uf)
    else:
        cand = _pick_mutation_gene(pet)
        gene_id = int((cand or {}).get('gene_id') or 0)
    if gene_id <= 0:
        return {'ok': False, 'pet': None}
    if spend_fn is not None:
        ok, _, _ = spend_fn(pid, [{'itemtype': 3, 'itemid': item_id, 'itemnum': 1}])
        if not ok:
            return {'ok': False, 'pet': None}
    genes = [dict(g) for g in (pet.get('gene_infos') or [])]
    found = False
    for g in genes:
        if int(g.get('pos') or 0) == slot_pos:
            g['gene_id'] = gene_id
            g['gene_lv'] = 1
            found = True
            break
    if not found:
        genes.append({'pos': slot_pos, 'gene_id': gene_id, 'gene_lv': 1})
    genes.sort(key=lambda x: int(x.get('pos') or 0))
    pet['gene_infos'] = genes
    _recalc_pet_grade(pet)
    return {'ok': True, 'pet': pet}


# ===== 5. 11020 / 11021 / 11022（奇波图鉴同步、领奖与星彩切换）=====

def ensure_pet_handbook(ws, pets):
    """根据当前拥有奇波更新 ws['pet_handbook']，返回 {pet_id: rec}。"""
    _ensure_tables()
    hb = ws.setdefault('pet_handbook', {})
    for p in (pets or []):
        cid = int(p.get('config_id') or 0)
        if cid <= 0 or cid not in _PET_BY_ID:
            continue
        rec = hb.get(cid)
        if rec is None:
            rec = {
                'pet_id': cid,
                'lv': 1,
                'exp': 100,
                'had': True,
                'rewarded_lv': 0,
                'colors': [],
                'colorfuls': [],
                'selected_colorful': 0,
                'obtain_count': 1,
            }
            hb[cid] = rec
        else:
            rec['had'] = True
            rec['lv'] = max(1, int(rec.get('lv') or 1))
            rec['obtain_count'] = max(1, int(rec.get('obtain_count') or 1))
        col = int(p.get('color') or 0)
        if col > 0 and col not in rec.setdefault('colors', []):
            rec['colors'].append(col)
        cfl = int(p.get('colorful') or 0)
        if cfl > 0 and cfl not in rec.setdefault('colorfuls', []):
            rec['colorfuls'].append(cfl)
    return hb


def pet_handbook_sync_payload(ws, pets):
    hb = ensure_pet_handbook(ws, pets)
    infos = []
    for cid in sorted(int(k) for k in hb.keys()):
        rec = hb.get(cid) or hb.get(str(cid)) or {}
        infos.append({
            'pet_id': int(cid),
            'lv': int(rec.get('lv') or 1),
            'exp': int(rec.get('exp') or 0),
            'colors': list(rec.get('colors') or []),
            'had': bool(rec.get('had', True)),
            'rewarded_lv': int(rec.get('rewarded_lv') or 0),
            'colorfuls': list(rec.get('colorfuls') or []),
            'selected_colorful': int(rec.get('selected_colorful') or 0),
            'obtain_count': int(rec.get('obtain_count') or 1),
        })
    return {'infos': infos}


def handle_pet_handbook_reward(ws, pets):
    """处理 11021 CSProtoPetHandbookRewardGet：一键领取所有已达成图鉴等级奖励。"""
    hb = ensure_pet_handbook(ws, pets)
    rewards = []
    changed = False
    for cid, rec in hb.items():
        lv = int(rec.get('lv') or 0)
        rew_lv = int(rec.get('rewarded_lv') or 0)
        if lv > rew_lv:
            delta = lv - rew_lv
            rewards.append({'itemtype': 10, 'itemid': 1, 'itemnum': 10 * delta})
            rewards.append({'itemtype': 10, 'itemid': 2, 'itemnum': 500 * delta})
            rec['rewarded_lv'] = lv
            changed = True
    merged = _merge_rewards(rewards)
    rsp_pb = pbcodec.encode('protocal.cs.SCPetHandbookRewardRsp', {
        'reward': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged], 'src': 0},
    })
    return {'changed': changed, 'rewards': merged, 'rsp_pb': rsp_pb}


def handle_pet_handbook_colorful(ws, req, pets):
    """处理 11022 CSProtoPetHandbookColorfulSelect。"""
    hb = ensure_pet_handbook(ws, pets)
    cid = int(req.get('pet_id') or 0)
    cfl = int(req.get('colorful_id') or 0)
    rec = hb.get(cid)
    if rec:
        rec['selected_colorful'] = cfl
    rsp_pb = pbcodec.encode('protocal.cs.SCPetHandbookColorfulSelectRsp', {
        'pet_id': cid,
        'colorful_id': cfl,
    })
    return {'changed': bool(rec), 'rsp_pb': rsp_pb}


# ===== 6. 6506 CSProtoHatchPetEgg（即时孵蛋） & 10201/11012 CookRequest（烹饪）=====

def handle_hatch_pet_egg(ws, pid, req, pets, pet_boxes):
    """处理 6506 CSProtoHatchPetEgg：若持有奇波蛋则直接孵化为 1 级奇波入箱。"""
    _ensure_tables()
    eguid = int(req.get('egg_guid') or 0)
    eggs = ws.setdefault('pet_eggs', [])
    egg = next((e for e in eggs if int(e.get('guid') or 0) == eguid), None)
    if not egg:
        return None
    pet_id = int(egg.get('pet_id') or egg.get('config_id') or 500001)
    if pet_id not in _PET_BY_ID:
        pet_id = 500001
    pet_cfg = _PET_BY_ID[pet_id]
    guid = pet_catch._alloc_pet_guid(pid, pets)
    box_id = pet_catch._alloc_box_slot(pets, pet_boxes)
    gene_infos = pet_catch._roll_gene_infos(pet_cfg, seed=guid)
    comp = pet_catch._roll_comprehension(seed=guid)
    new_pet = {
        'guid': guid, 'pet_name': b'', 'config_id': pet_id, 'feature': 1, 'color': 0,
        'comprehension': comp, 'inherent_skills': content._pet_initial_skills(pet_cfg),
        'lv': 1, 'rank': 1, 'exp': 0, 'base_lv': 1, 'favor_lv': 1, 'favor_val': 0,
        'is_lock': False, 'box_id': box_id, 'type': 1, 'satiety_val': 100, 'vitality': 100,
        'vitality_time': 0, 'hero_id': 0, 'roulette_pos': 0, 'speed': 100, 'mutation_times': 2,
        'gene_infos': gene_infos,
    }
    _recalc_pet_grade(new_pet)
    pets.append(new_pet)
    eggs[:] = [e for e in eggs if int(e.get('guid') or 0) != eguid]
    return new_pet


def handle_cook_request(ws, pid, req, spend_fn):
    """处理 10201 CSProtoCookRequest / 11012 CSProtoSimpleCookRequest：扣食材产出料理食物。"""
    _ensure_tables()
    cook_id = int(req.get('cook_id') or 0)
    cnt = max(1, min(99, int(req.get('cook_count') or 1)))
    mats = req.get('cook_material') or []
    costs = []
    for m in mats:
        if isinstance(m, dict):
            iid = int(m.get('item_id') or m.get('itemid') or 0)
            num = int(m.get('item_num') or m.get('itemnum') or 1)
            if iid > 0 and num > 0:
                costs.append({'itemtype': 3, 'itemid': iid, 'itemnum': num * cnt})
    # 从 products 或 food 表解析产出
    prod = _PRODUCTS_BY_ID.get(cook_id)
    out_rwds = []
    if prod and prod.get('rewardId'):
        for r in _parse_rewards(prod.get('rewardId')):
            out_rwds.append({'itemtype': r['itemtype'], 'itemid': r['itemid'], 'itemnum': r['itemnum'] * cnt})
    elif cook_id in _FOOD_BY_ID:
        out_rwds.append({'itemtype': 3, 'itemid': cook_id, 'itemnum': cnt})
    elif cook_id in _CI_BY_ID:
        out_rwds.append({'itemtype': 3, 'itemid': cook_id, 'itemnum': cnt})
    if not out_rwds:
        return {'ok': False, 'rewards': [], 'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0})}
    if costs and spend_fn is not None:
        ok, _, _ = spend_fn(pid, costs)
        if not ok:
            return {'ok': False, 'rewards': [], 'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0})}
    merged = _merge_rewards(out_rwds)
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
        'src': 0,
    })
    return {'ok': True, 'rewards': merged, 'rsp_pb': rsp_pb}
