# -*- coding: utf-8 -*-
"""[R21] 大世界捉宠（星结卡捕获）完整协议模块。

覆盖 OB1.0 实时捉宠全链路（对齐官服抓包 + refs/LurukaPS-main/src/handlers/pet-catch.js）：
  - 11030 CSProtoGetCatchPetInfo      -> 推 11031 SCGetCatchPetInfo (seq=0) + 回 11030 空帧
  - 11914 CSProtoKiboCatchProbability -> 回 11914 SCCatchPetProbability (probability=10000 必中)
  - 11223 CSProtoCatchPetCard         -> is_create=True 扣 1 张星结卡并分配 catch_key；False 退还未使用卡
  - 10714 CSProtoCatchPet             -> 创建真实奇波入箱、推 10009(野怪退场)+6517+10006(+6565)、回 10714 SCCatchPet
  - 11224 CSProtoCatchPetPlayOver     -> 回 11224 SCCatchPetPlayOver { tar_id }
  -  6576 CSProtoSetDefaultCatchCard  -> 记录默认星结卡 ID 并回 6576 空帧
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
import world_combat

_CATCH_CARDS = None
_CATCH_ITEM_BY_TYPE = None
_CATCH_WORLD_BY_KEY = None
_PET_BY_ID = None
_PET_CUST_BY_ID = None
_PET_DNA_BY_ID = None
_TV_IDS = None
_MOUNT_IDS = None
_REMAIN_HP_PCT = 20.0


def _ensure_tables():
    global _CATCH_CARDS, _CATCH_ITEM_BY_TYPE, _CATCH_WORLD_BY_KEY
    global _PET_BY_ID, _PET_CUST_BY_ID, _PET_DNA_BY_ID, _TV_IDS, _MOUNT_IDS, _REMAIN_HP_PCT
    if _PET_BY_ID is not None:
        return
    _CATCH_CARDS = {
        int(r['id']): r for r in content.table('common_item')
        if isinstance(r, dict) and r.get('id') is not None and int(r.get('type') or 0) == 410
    }
    _CATCH_ITEM_BY_TYPE = {
        int(r['type']): r for r in content.table('pet_catchitem')
        if isinstance(r, dict) and r.get('type') is not None
    }
    _CATCH_WORLD_BY_KEY = {}
    for r in content.table('pet_catchitem_world'):
        if not isinstance(r, dict) or r.get('type') is None:
            continue
        k = (int(r['type']), int(r.get('worldDifficultyPlus') or 1))
        ap = {}
        for tok in str(r.get('areaPlus') or '').split('|'):
            ps = tok.strip().split('#')
            if len(ps) == 2 and ps[0].isdigit() and ps[1].lstrip('-').isdigit():
                ap[int(ps[0])] = int(ps[1])
        _CATCH_WORLD_BY_KEY[k] = ap
    for g in content.table('game'):
        if isinstance(g, dict) and str(g.get('title') or '') == 'PET_STARLINK_STEP_REMAIN_HP':
            try:
                v = float(g.get('value') or 20)
                if 1.0 <= v < 95.0:
                    _REMAIN_HP_PCT = v
            except Exception:
                pass
            break
    _PET_BY_ID = {
        int(r['id']): r for r in content.table('pet')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _PET_CUST_BY_ID = {
        int(r['id']): r for r in content.table('pet_customized')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _PET_DNA_BY_ID = {
        int(r['id']): r for r in content.table('pet_dna')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _TV_IDS = {
        int(r['id']) for r in content.table('template_value')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _MOUNT_IDS = {
        int(r['id']) for r in content.table('mount')
        if isinstance(r, dict) and r.get('id') is not None
    }


def is_catch_card(item_id):
    _ensure_tables()
    return int(item_id or 0) in _CATCH_CARDS


def is_mountable_pet(pet_id):
    _ensure_tables()
    return int(pet_id or 0) in _MOUNT_IDS


def _is_already_captured(ws, map_id, tar_id):
    rt = world_combat._combat_rt(ws, map_id)
    ent = rt['entities'].get(int(tar_id))
    if ent and ent.get('captured'):
        return True
    cap = (ws.get('pet_capture_results') or {}).get(int(tar_id))
    if cap and int(cap.get('map_id') or 0) == int(map_id):
        # 若实体已满血重生则不算已捕获
        if ent and int(ent.get('alive_state') or 0) == 0 and int(ent.get('hp') or 0) > 0:
            return False
        return True
    return False


def resolve_catchable_enemy(ws, map_id, tar_id, for_preview=False):
    """解析野生奇波目标 -> dict {tar_id, defn, pet_id, customized_id, pet_cfg, cust_cfg} 或 None。"""
    _ensure_tables()
    tar_id = int(tar_id or 0)
    if tar_id <= 0:
        return None
    if for_preview and _is_already_captured(ws, map_id, tar_id):
        return None
    defn = world_combat.resolve_enemy(ws, map_id, tar_id)
    if not defn:
        return None
    enemy_cfg, pack_cfg = world_combat.enemy_and_pack_config(defn['config_id'], defn['pack_id'])
    if not enemy_cfg:
        return None
    if pack_cfg and int(pack_cfg.get('uncatchableType') or 0) == 1:
        return None
    raw_pet_id = int(enemy_cfg.get('petId') or 0)
    if raw_pet_id <= 0:
        return None
    customized_id = 0
    cust_cfg = None
    if int(enemy_cfg.get('petCategory') or 0) == 30:
        cust_cfg = _PET_CUST_BY_ID.get(raw_pet_id)
        if not cust_cfg:
            return None
        customized_id = raw_pet_id
        pet_id = int(cust_cfg.get('petId') or 0)
    else:
        pet_id = raw_pet_id
    pet_cfg = _PET_BY_ID.get(pet_id)
    if not pet_cfg or pet_id not in _TV_IDS:
        return None
    return {
        'tar_id': tar_id,
        'defn': defn,
        'enemy_cfg': enemy_cfg,
        'pack_cfg': pack_cfg,
        'pet_id': pet_id,
        'customized_id': customized_id,
        'pet_cfg': pet_cfg,
        'cust_cfg': cust_cfg,
    }


def _parse_pipe_ints(val):
    return [int(x) for x in str(val or '').split('|') if x.strip().lstrip('-').isdigit()]


def calculate_catch_probability(ws, map_id, card_id, resolved):
    """[R27] 按官服表计算星结卡动态捕获概率（万分比 0..10000，客户端除以 100 展示百分比）：
      - pet_catchitem: isFixed/fixedValue（必中卡 1000091=100%）、catchModulus（卡级 20..115）、*UpRate（连投递增加成）
      - pet_catchitem_world: 按 (card_type, world_diff_lv, area_id) 叠加区域/世界难度系数 areaPlus
      - pet.json: catchModulus（奇波基础捕获度 6000..20000）
      - 实时血量与等级: 压血至 PET_STARLINK_STEP_REMAIN_HP (20%) 最高提升至 2.5 倍；BOSS(1)/精英(2)/普通(3) 区分难度
    """
    _ensure_tables()
    if os.environ.get('AZUR_CATCH_GUARANTEED', '0') == '1':
        return 10000
    card_item = _CATCH_CARDS.get(int(card_id or 0))
    if not card_item or not resolved:
        return 0
    card_type = int(card_item.get('subId') or 1)
    ci = _CATCH_ITEM_BY_TYPE.get(card_type)
    if not ci:
        return 0
    if bool(ci.get('isFixed')):
        return max(0, min(10000, int(ci.get('fixedValue') or 10000)))

    diff_lv = max(1, min(7, int((ws or {}).get('world_diff_lv') or 1)))
    area_id = int((ws or {}).get('live_area_id') or 100004)
    area_plus = int((_CATCH_WORLD_BY_KEY.get((card_type, diff_lv)) or {}).get(area_id, 0))
    eff_card = float(int(ci.get('catchModulus') or 20) + area_plus)

    pet_cfg = resolved.get('pet_cfg') or {}
    pet_mod = float(int(pet_cfg.get('catchModulus') or 15000))
    defn = resolved.get('defn') or {}
    enemy_cfg = resolved.get('enemy_cfg') or {}
    target_lv = max(1, int(defn.get('level') or 1))
    enemy_type = int(enemy_cfg.get('enemyType') or 3)
    if defn.get('is_boss') or enemy_type == 1:
        type_mult = 0.45
        up_rates = _parse_pipe_ints(ci.get('bossUpRate'))
    elif enemy_type == 2:
        type_mult = 0.72
        up_rates = _parse_pipe_ints(ci.get('eliteUpRate'))
    else:
        type_mult = 1.0
        up_rates = _parse_pipe_ints(ci.get('normalUpRate'))

    # 实时血量系数：满血 1.0x，压血至 <= 20% 最高 2.5x（对齐 game.PET_STARLINK_STEP_REMAIN_HP=20）
    rt = world_combat._combat_rt(ws, map_id) if isinstance(ws, dict) else {'entities': {}}
    ent = rt['entities'].get(int(resolved['tar_id']))
    if ent:
        max_hp = max(1, int(ent.get('max_hp') or defn.get('max_hp') or 1))
        cur_hp = max(0, min(max_hp, int(ent.get('hp') if ent.get('hp') is not None else max_hp)))
    else:
        max_hp = max(1, int(defn.get('max_hp') or 1))
        cur_hp = max_hp
    hp_ratio = cur_hp / float(max_hp)
    span = max(0.05, (100.0 - _REMAIN_HP_PCT) / 100.0)
    missing_eff = min(1.0, max(0.0, (1.0 - hp_ratio) / span))
    hp_mult = 1.0 + 1.5 * missing_eff

    card_lv_ratio = eff_card / max(10.0, float(target_lv) + 12.0)
    rate = (pet_mod / 15000.0) * 0.28 * card_lv_ratio * hp_mult * type_mult

    # 同一目标连续投掷未中时的递增加成（按 pet_catchitem.*UpRate）
    attempts = int(((ws or {}).get('pet_catch_attempts') or {}).get(int(resolved['tar_id']), 0))
    if attempts > 0:
        up_bp = up_rates[min(diff_lv - 1, len(up_rates) - 1)] if up_rates else 10500
        if up_bp > 10000:
            rate = rate * ((up_bp / 10000.0) ** min(attempts, 10)) + 0.03 * min(attempts, 10)
        else:
            rate = rate + 0.02 * min(attempts, 10)

    return max(100, min(10000, int(round(rate * 10000.0))))


def _roll_gene_infos(pet_cfg, cust_cfg=None, seed=0):
    """按 pet_customized.dna 或 pet.dna 生成真实基因词条列表 NewGeneInfo[]。"""
    _ensure_tables()
    rng = random.Random(int(seed) & 0xFFFFFFFFFFFFFFFF)
    out = []
    if cust_cfg and cust_cfg.get('dna'):
        pos = 1
        for tok in str(cust_cfg['dna']).split('|'):
            tok = tok.strip()
            if tok.isdigit() and int(tok) in _PET_DNA_BY_ID:
                out.append({'pos': pos, 'gene_id': int(tok), 'gene_lv': 1})
                pos += 1
        return out
    pool = []
    for tok in str((pet_cfg or {}).get('dna') or '').split('|'):
        parts = tok.strip().split('#')
        if parts and parts[0].isdigit() and int(parts[0]) in _PET_DNA_BY_ID:
            pool.append(int(parts[0]))
    if pool:
        k = min(len(pool), rng.choice([1, 2]))
        chosen = rng.sample(pool, k)
        for idx, gid in enumerate(chosen, 1):
            out.append({'pos': idx, 'gene_id': gid, 'gene_lv': 1})
    return out


def _roll_comprehension(cust_cfg=None, seed=0):
    """按 pet_customized.petAttr 或 pet_learningenum 生成 6 项真实资质 Comprehension[]。"""
    rng = random.Random((int(seed) ^ 0x5A3C9E1B) & 0xFFFFFFFFFFFFFFFF)
    base = content._pet_initial_comprehension(level=5)
    lv_map = {}
    if cust_cfg and cust_cfg.get('petAttr'):
        for tok in str(cust_cfg['petAttr']).split('|'):
            parts = tok.strip().split('#')
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                lv_map[int(parts[0])] = max(1, min(10, int(parts[1])))
    out = []
    for c in base:
        aid = int(c['attr_id'])
        lv = lv_map.get(aid, rng.randint(4, 7))
        val = int(round(int(c['value']) * (0.85 + 0.05 * lv)))
        out.append({
            'attr_id': aid,
            'value': val,
            'level': lv,
            'cur_exp': 0,
            'init_level': lv,
        })
    return out


def _get_or_create_specimen(ws, map_id, resolved):
    """为指定野生目标生成并缓存一致的预览个体（保证 11031 预览与 10714 捕获属性完全一致）。"""
    previews = ws.setdefault('pet_catch_previews', {})
    tar_id = resolved['tar_id']
    cur = previews.get(tar_id)
    if (cur and cur.get('pet_id') == resolved['pet_id']
            and cur.get('map_id') == int(map_id)
            and cur.get('customized_id') == resolved['customized_id']):
        return cur
    seed = (tar_id ^ (resolved['pet_id'] << 13) ^ int(time.time() // 300))
    gene_infos = _roll_gene_infos(resolved['pet_cfg'], resolved['cust_cfg'], seed=seed)
    comprehension = _roll_comprehension(resolved['cust_cfg'], seed=seed)
    grade = 2800 + sum(int(c['level']) * 120 for c in comprehension) + len(gene_infos) * 180
    spec = {
        'tar_id': tar_id,
        'map_id': int(map_id),
        'pet_id': resolved['pet_id'],
        'customized_id': resolved['customized_id'],
        'grade': grade,
        'gene_infos': gene_infos,
        'comprehension': comprehension,
    }
    previews[tar_id] = spec
    if len(previews) > 128:
        oldest = next(iter(previews))
        previews.pop(oldest, None)
    return spec


def _alloc_pet_guid(pid, pets):
    pid_u32 = int(pid) & 0xFFFFFFFF
    used = {int(p.get('guid') or 0) for p in (pets or [])}
    seq = len(pets or []) + 1
    while True:
        g = (2 << 56) | (seq << 32) | pid_u32
        if g not in used:
            return g
        seq += 1


def _alloc_box_slot(pets, pet_boxes):
    """分配奇波小屋空闲格位（box*100 + 1..30），满时自动扩容小屋。"""
    used = {int(p.get('box_id') or 0) for p in (pets or []) if int(p.get('box_id') or 0) > 0}
    max_box = max([int(b.get('id') or 1) for b in (pet_boxes or [])] + [1])
    for b in range(1, max_box + 4):
        if b > max_box and isinstance(pet_boxes, list):
            pet_boxes.append({'id': b, 'box_name': (u'奇波小屋%d' % b).encode('utf-8')})
            max_box = b
        for s in range(1, 31):
            bid = b * 100 + s
            if bid not in used:
                return bid
    return (max_box + 1) * 100 + 1


# ===== 协议处理器 =====

def handle_get_catch_pet_info(ws, map_id, req):
    """11030 CSProtoGetCatchPetInfo -> 返回 [(11031, pb), (11030, b'')]。"""
    tar_ids = req.get('tar_id') or []
    if isinstance(tar_ids, int):
        tar_ids = [tar_ids]
    reason = int(req.get('reason') or 0)
    pet_len_id = int(req.get('pet_len_id') or 0)
    rows = []
    seen = set()
    for raw_id in tar_ids:
        tid = int(raw_id or 0)
        if tid <= 0 or tid in seen:
            continue
        seen.add(tid)
        resolved = resolve_catchable_enemy(ws, map_id, tid, for_preview=True)
        if not resolved:
            continue
        spec = _get_or_create_specimen(ws, map_id, resolved)
        rows.append({
            'uuid': tid,
            'grade': int(spec['grade']),
            'gene_size': len(spec['gene_infos']),
            'gene_infos': list(spec['gene_infos']),
            'rank': 1,
            'catch_pet_times': [],
            'pet_len_id': pet_len_id,
            'comprehension': list(spec['comprehension']),
        })
    pb11031 = pbcodec.encode('protocal.cs.SCGetCatchPetInfo', {
        'pets': rows,
        'reason': reason,
    })
    return [(11031, pb11031), (11030, b'')]


def handle_catch_probability(ws, map_id, req):
    """11914 CSProtoKiboCatchProbability -> 按官服表计算动态捕获万分比并返回 SCCatchPetProbability。"""
    card_id = int(req.get('cardId') or 0)
    obj_id = int(req.get('objId') or 0)
    prob = 0
    if is_catch_card(card_id):
        resolved = resolve_catchable_enemy(ws, map_id, obj_id, for_preview=True)
        if resolved is not None:
            prob = calculate_catch_probability(ws, map_id, card_id, resolved)
    return pbcodec.encode('protocal.cs.SCCatchPetProbability', {
        'cardId': card_id,
        'objId': obj_id,
        'probability': prob,
    })


def handle_catch_pet_card(ws, pid, req, spend_fn, grant_fn):
    """11223 CSProtoCatchPetCard：投掷前锁定/扣 1 张星结卡，或取消瞄准退还 1 张星结卡。
    返回 (rsp_pb, changed_item_id_or_0)。
    """
    cards = ws.setdefault('pet_catch_cards', {})
    item_id = int(req.get('item_id') or 0)
    is_create = bool(req.get('is_create'))
    client_param = int(req.get('client_param') or 0)
    catch_key = int(req.get('catch_key') or 0)

    if is_create:
        if not is_catch_card(item_id):
            return pbcodec.encode('protocal.cs.SCCatchPetCard', {
                'catch_key': 0, 'item_id': item_id, 'is_create': True, 'client_param': client_param,
            }), 0
        # 幂等：同一个 client_param 已有未消费预约则直接复用
        if client_param != 0:
            for k, rec in cards.items():
                if rec.get('state') == 'reserved' and int(rec.get('client_param') or 0) == client_param:
                    return pbcodec.encode('protocal.cs.SCCatchPetCard', {
                        'catch_key': int(k), 'item_id': int(rec['item_id']),
                        'is_create': True, 'client_param': client_param,
                    }), 0
        ok, _, _ = spend_fn(pid, [{'itemtype': 3, 'itemid': item_id, 'itemnum': 1}])
        if not ok:
            return pbcodec.encode('protocal.cs.SCCatchPetCard', {
                'catch_key': 0, 'item_id': item_id, 'is_create': True, 'client_param': client_param,
            }), 0
        nxt = int(ws.get('next_catch_key') or 1)
        while nxt in cards:
            nxt += 1
        ws['next_catch_key'] = nxt + 1
        cards[nxt] = {
            'item_id': item_id,
            'client_param': client_param,
            'state': 'reserved',
            'created_at': int(time.time()),
        }
        return pbcodec.encode('protocal.cs.SCCatchPetCard', {
            'catch_key': nxt, 'item_id': item_id, 'is_create': True, 'client_param': client_param,
        }), item_id

    # is_create=False：取消/回收未使用的星结卡预约
    rec = cards.get(catch_key)
    refunded_id = 0
    if rec:
        item_id = int(rec.get('item_id') or item_id)
        client_param = int(rec.get('client_param') or client_param)
        if rec.get('state') == 'reserved' and item_id > 0:
            grant_fn(pid, [{'itemtype': 3, 'itemid': item_id, 'itemnum': 1}])
            rec['state'] = 'refunded'
            refunded_id = item_id
    return pbcodec.encode('protocal.cs.SCCatchPetCard', {
        'catch_key': catch_key, 'item_id': item_id, 'is_create': False, 'client_param': client_param,
    }), refunded_id


def handle_catch_pet(ws, pid, map_id, req, pets, pet_boxes, spend_fn=None):
    """10714 CSProtoCatchPet：创建真实奇波入箱、令野怪退场并返回捕获结果。
    返回 dict: {
      'rsp_pb': bytes,
      'new_pet': dict | None,
      'retire_packets': [(mid, pb), ...],
      'changed_card_id': int,
    }
    """
    _ensure_tables()
    tar_id = int(req.get('tar_id') or 0)
    item_id = int(req.get('item_id') or 0)
    catch_key = int(req.get('catch_key') or 0)
    cards = ws.setdefault('pet_catch_cards', {})
    results = ws.setdefault('pet_capture_results', {})

    def _fail():
        return {
            'rsp_pb': pbcodec.encode('protocal.cs.SCCatchPet', {
                'tar_id': tar_id, 'success': False, 'guid': 0, 'rand_rate': 0.0,
                'rewards': {'rewards': []},
            }),
            'new_pet': None,
            'retire_packets': [],
            'changed_card_id': 0,
        }

    if not is_catch_card(item_id):
        return _fail()

    # 幂等重放：该 catch_key 已被消费（兼容成功与失败两种结果）
    rec = cards.get(catch_key) if catch_key > 0 else None
    if rec and rec.get('state') == 'used':
        old_guid = int(rec.get('result_guid') or 0)
        old_rate = float(rec.get('rand_rate') if rec.get('rand_rate') is not None else (1.0 if old_guid else 0.0))
        return {
            'rsp_pb': pbcodec.encode('protocal.cs.SCCatchPet', {
                'tar_id': tar_id, 'success': bool(old_guid), 'guid': old_guid, 'rand_rate': old_rate,
                'rewards': {'rewards': []},
            }),
            'new_pet': None,
            'retire_packets': [],
            'changed_card_id': 0,
        }

    # 幂等重放：该野生目标在当前刷新周期已被捕获
    if _is_already_captured(ws, map_id, tar_id):
        past = results.get(tar_id) or {}
        old_guid = int(past.get('guid') or 0)
        return {
            'rsp_pb': pbcodec.encode('protocal.cs.SCCatchPet', {
                'tar_id': tar_id, 'success': bool(old_guid), 'guid': old_guid, 'rand_rate': 1.0,
                'rewards': {'rewards': []},
            }),
            'new_pet': None,
            'retire_packets': [],
            'changed_card_id': 0,
        }

    resolved = resolve_catchable_enemy(ws, map_id, tar_id, for_preview=False)
    if not resolved:
        return _fail()

    changed_card_id = 0
    if rec and rec.get('state') == 'reserved':
        pass
    elif spend_fn is not None:
        # 兜底：若客户端未先发 11223 直接发 10714，尝试现场扣 1 张星结卡
        ok, _, _ = spend_fn(pid, [{'itemtype': 3, 'itemid': item_id, 'itemnum': 1}])
        if not ok:
            return _fail()
        changed_card_id = item_id
    else:
        return _fail()

    # [R27] 按官服动态概率真实判定捕获成功/失败！
    prob_bp = calculate_catch_probability(ws, map_id, item_id, resolved)
    rand_rate = prob_bp / 10000.0
    caught = (prob_bp >= 10000) or (random.randrange(10000) < prob_bp)
    attempts_map = ws.setdefault('pet_catch_attempts', {})
    if not caught:
        attempts_map[tar_id] = int(attempts_map.get(tar_id) or 0) + 1
        if rec:
            rec['state'] = 'used'
            rec['target_id'] = tar_id
            rec['result_guid'] = 0
            rec['rand_rate'] = rand_rate
        print('[catch] 10714 捕获失败 tar=%d card=%d prob=%.2f%% attempts=%d'
              % (tar_id, item_id, prob_bp / 100.0, attempts_map[tar_id]), flush=True)
        return {
            'rsp_pb': pbcodec.encode('protocal.cs.SCCatchPet', {
                'tar_id': tar_id,
                'success': False,
                'guid': 0,
                'rand_rate': rand_rate,
                'rewards': {'rewards': []},
            }),
            'new_pet': None,
            'retire_packets': [],
            'changed_card_id': changed_card_id,
        }

    attempts_map.pop(tar_id, None)
    spec = _get_or_create_specimen(ws, map_id, resolved)
    pet_id = resolved['pet_id']
    pet_cfg = resolved['pet_cfg']
    defn = resolved['defn']
    guid = _alloc_pet_guid(pid, pets)
    box_id = _alloc_box_slot(pets, pet_boxes)
    lv = max(1, min(60, int(defn.get('level') or 1)))
    # [R22] 反汇编 GameAssembly PetData.GetPetName (RVA 0x34e0e20) 实锤：
    #   pet_name 为空字节时，客户端自动按 config_id (+ color) 读取 TDPet.name / nameSp 官方中文本名！
    gene_infos = list(spec['gene_infos'])

    new_pet = {
        'guid': guid,
        'pet_name': b'',
        'config_id': pet_id,
        'feature': 1,
        'color': 0,
        'comprehension': list(spec['comprehension']),
        'inherent_skills': content._pet_initial_skills(pet_cfg),
        'lv': lv,
        'rank': 1,
        'exp': 0,
        'base_lv': lv,
        'favor_lv': 1,
        'favor_val': 0,
        'is_lock': False,
        'box_id': box_id,
        'type': 1,
        'satiety_val': 100,
        'vitality': 100,
        'vitality_time': 0,
        'hero_id': 0,
        'roulette_pos': 0,
        'grade': int(spec['grade']),
        'gene_state': (len(gene_infos) + 1) // 2 if gene_infos else 0,
        'gene_infos': gene_infos,
        'speed': 100,
        'catch_item': item_id,
    }
    if resolved['customized_id']:
        new_pet['customized_id'] = int(resolved['customized_id'])

    pets.append(new_pet)
    (ws.get('pet_catch_previews') or {}).pop(tar_id, None)
    if rec:
        rec['state'] = 'used'
        rec['target_id'] = tar_id
        rec['result_guid'] = guid
        rec['rand_rate'] = rand_rate
    results[tar_id] = {
        'guid': guid,
        'item_id': item_id,
        'pet_id': pet_id,
        'map_id': int(map_id),
        'time': int(time.time()),
    }
    retire_packets = world_combat.retire_captured_enemy(ws, map_id, tar_id)
    rsp_pb = pbcodec.encode('protocal.cs.SCCatchPet', {
        'tar_id': tar_id,
        'success': True,
        'guid': guid,
        'rand_rate': rand_rate,
        'rewards': {
            'rewards': [{'itemtype': 5, 'itemid': pet_id, 'itemnum': 1, 'guid': guid}],
        },
    })
    return {
        'rsp_pb': rsp_pb,
        'new_pet': new_pet,
        'retire_packets': retire_packets,
        'changed_card_id': changed_card_id,
    }


def handle_catch_play_over(req):
    """11224 CSProtoCatchPetPlayOver -> SCCatchPetPlayOver { tar_id }。"""
    tar_id = int(req.get('tar_id') or 0)
    return pbcodec.encode('protocal.cs.SCCatchPetPlayOver', {'tar_id': tar_id})
