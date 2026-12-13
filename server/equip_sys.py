# -*- coding: utf-8 -*-
"""[R20] 武器(星器/灵子 SoulEssence) 与 饰品(Ornament/Accessory) 完整装备系统。

覆盖全部 13 条装备养成与穿戴协议（对齐 refs/LurukaPS-main/src/handlers/hero-equipment.js）：
  武器(星器/灵子)：
    - 6046 CSProtoMoveSoulEssence     穿戴/替换/卸下
    - 6047 CSProtoComposeSoulEssence  经验材料与狗粮升级
    - 6048 CSProtoSetLockSoulEssence  锁定/解锁
    - 6049 CSProtoRankUpSoulEssence   突破升阶
    - 6050 CSProtoRisingStarSoulEssence 精炼升星（同名武器或精炼材料）
    - 6051 CSProtoDecomposeSoulEssence  分解返还材料
  饰品(Ornament)：
    - 6020 CSProtoMoveOrnament        穿戴/替换
    - 6027 CSProtoRemoveOrnament      单槽/全槽卸下
    - 6028 CSProtoQuickWear           一键穿戴（武器+5槽饰品）
    - 6021 CSProtoUpgradeOrnament     饰品强化升级
    - 6022 CSProtoSetLockOrnament     锁定/解锁
    - 6034 CSProtoOrnamentGradeUp     饰品升星（同名0星饰品消耗+强化材料返还）
    - 6035 CSProtoOrnamentInherit     饰品品质继承（高低品质互换）
    - 10205 CSProtoSmeltOrnament / 6023 CSProtoBreakDownOrnament 熔炼/分解

以及 10006 战斗属性模块计算：
  - module_type=1: hero_soulessence_bonuses(hero, soulessences)
  - module_type=2: hero_ornament_bonuses(hero, ornaments)
"""
import time
import content

SPECIAL_ATTR_IDS = content.SPECIAL_ATTR_IDS

_SE_BY_ID = None
_SE_VAL_BY_ID = None
_SE_RANK_BY_SE = None
_SE_GRADE_BY_SE = None
_SE_LV_BY_RARITY = None

_ACC_BY_ID = None
_ACC_MAIN_IDX = None
_ACC_LV_IDX = None
_ACC_SUB_ALL = None
_ACC_QUAL_BY_ID = None
_ACC_SET_BY_ID = None
_ACC_UPG_BY_RARITY = None


def _ensure_tables():
    global _SE_BY_ID, _SE_VAL_BY_ID, _SE_RANK_BY_SE, _SE_GRADE_BY_SE, _SE_LV_BY_RARITY
    global _ACC_BY_ID, _ACC_MAIN_IDX, _ACC_LV_IDX, _ACC_SUB_ALL, _ACC_QUAL_BY_ID, _ACC_SET_BY_ID, _ACC_UPG_BY_RARITY
    if _SE_BY_ID is None:
        _SE_BY_ID = {int(r['id']): r for r in content.table('soulessence') if isinstance(r, dict) and r.get('id') is not None}
    if _SE_VAL_BY_ID is None:
        _SE_VAL_BY_ID = {int(r['id']): r for r in content.table('soulessence_value') if isinstance(r, dict) and r.get('id') is not None}
    if _SE_RANK_BY_SE is None:
        _SE_RANK_BY_SE = {}
        for r in content.table('soulessence_rank'):
            if isinstance(r, dict) and r.get('relatedId') is not None:
                _SE_RANK_BY_SE.setdefault(int(r['relatedId']), []).append(r)
        for rows in _SE_RANK_BY_SE.values():
            rows.sort(key=lambda x: int(x.get('rank') or 0))
    if _SE_GRADE_BY_SE is None:
        _SE_GRADE_BY_SE = {}
        for r in content.table('soulessence_grade'):
            if isinstance(r, dict) and r.get('soulessenceId') is not None:
                _SE_GRADE_BY_SE.setdefault(int(r['soulessenceId']), []).append(r)
    if _SE_LV_BY_RARITY is None:
        _SE_LV_BY_RARITY = {}
        for r in content.table('soulessence_level'):
            if isinstance(r, dict) and r.get('rarity') is not None:
                _SE_LV_BY_RARITY.setdefault(int(r['rarity']), []).append(r)
        for rows in _SE_LV_BY_RARITY.values():
            rows.sort(key=lambda x: int(x.get('lv') or 0))

    if _ACC_BY_ID is None:
        _ACC_BY_ID = {int(r['id']): r for r in content.table('accessory') if isinstance(r, dict) and r.get('id') is not None}
    if _ACC_MAIN_IDX is None:
        _ACC_MAIN_IDX = {}
        for r in content.table('accessory_main'):
            if isinstance(r, dict) and r.get('groupId') is not None and r.get('level') is not None:
                _ACC_MAIN_IDX.setdefault((int(r['groupId']), int(r['level'])), []).append(r)
    if _ACC_LV_IDX is None:
        _ACC_LV_IDX = {}
        for r in content.table('accessory_level'):
            if isinstance(r, dict) and r.get('accessoryId') is not None and r.get('level') is not None:
                key = (int(r['accessoryId']), int(r['level']))
                if key not in _ACC_LV_IDX:
                    _ACC_LV_IDX[key] = r
    if _ACC_SUB_ALL is None:
        _ACC_SUB_ALL = [r for r in content.table('accessory_sub') if isinstance(r, dict) and int(r.get('parameter') or 0) > 0]
    if _ACC_QUAL_BY_ID is None:
        _ACC_QUAL_BY_ID = {int(r['id']): r for r in content.table('accessory_quality') if isinstance(r, dict) and r.get('id') is not None}
    if _ACC_SET_BY_ID is None:
        _ACC_SET_BY_ID = {int(r['id']): r for r in content.table('accessory_set') if isinstance(r, dict) and r.get('id') is not None}
    if _ACC_UPG_BY_RARITY is None:
        _ACC_UPG_BY_RARITY = {}
        for r in content.table('accessory_upgrade'):
            if isinstance(r, dict) and r.get('rarity') is not None:
                _ACC_UPG_BY_RARITY.setdefault(int(r['rarity']), []).append(r)
        for rows in _ACC_UPG_BY_RARITY.values():
            rows.sort(key=lambda x: int(x.get('grade') or 0))


def _game_str(title, default=''):
    v = content.game_const(title)
    return str(v) if v is not None and str(v).strip() != '' else str(default)


def _game_int(title, default=0):
    try:
        return int(_game_str(title, default))
    except Exception:
        return int(default)


def _merge_items(rows):
    merged = {}
    order = []
    for it in (rows or []):
        tp = int(it.get('itemtype') or 3)
        iid = int(it.get('itemid') or 0)
        num = int(it.get('itemnum') or 0)
        if iid <= 0 or num <= 0:
            continue
        key = (tp, iid)
        if key not in merged:
            order.append(key)
            merged[key] = {'itemtype': tp, 'itemid': iid, 'itemnum': num}
        else:
            merged[key]['itemnum'] += num
    return [merged[k] for k in order]


def _soulessence_valid(sid):
    _ensure_tables()
    cfg = _SE_BY_ID.get(int(sid))
    if not cfg:
        return False
    attr_id = int(cfg.get('attribute') or cfg.get('id') or 0)
    if (attr_id * 1000 + 1) not in _SE_VAL_BY_ID:
        return False
    ranks = _SE_RANK_BY_SE.get(int(sid)) or []
    return any(int(r.get('rank') or 0) == 1 for r in ranks)


def starter_soulessences():
    """构造初始测试星器/灵子仓库（Lv.1/rank=1/advance=1，覆盖全5职业 + 同名精炼副本 + R2/R3分解素材）。"""
    _ensure_tables()
    now = int(time.time())
    # 全 5 职业顶级 4★ 武器 + 同名精炼副本 + 2★/3★ 分解/狗粮武器
    preferred_r4 = [10071, 10076, 10154, 10083, 10146, 10240, 10241, 10239, 10238, 10237]
    preferred_dupes = [10071, 10076, 10154, 10083, 10146]
    preferred_r3 = [10001, 10008, 10011, 10018]
    preferred_r2 = [10014, 10015, 10034, 10047]
    picked = []
    for sid in preferred_r4 + preferred_dupes + preferred_r3 + preferred_r2:
        if _soulessence_valid(sid):
            picked.append(sid)
    if not picked:
        for sid in sorted(_SE_BY_ID.keys()):
            if _soulessence_valid(sid):
                picked.append(sid)
                if len(picked) >= 16:
                    break
    out = []
    for idx, sid in enumerate(picked, 1):
        out.append({
            'guid': 1000 + idx,
            'id': int(sid),
            'lv': 1,
            'wear_hero': 0,
            'advance': 1,
            'exp': 0,
            'lock': False,
            'rank': 1,
            'nums': 1,
            'zombie': False,
            'get_time': now,
        })
    return out


def _accessory_valid(aid):
    _ensure_tables()
    cfg = _ACC_BY_ID.get(int(aid))
    if not cfg:
        return False
    tp = int(cfg.get('type') or 0)
    if tp < 1 or tp > 5:
        return False
    if (int(cfg.get('mainAttr') or 0), 0) not in _ACC_MAIN_IDX:
        return False
    return (int(aid), 0) in _ACC_LV_IDX


def _sample_sub_attrs(seed_idx):
    """从 accessory_sub 取 2 条确定性合法副词条（OrnamentSecondAttr: type/key/val/sort）。"""
    _ensure_tables()
    if not _ACC_SUB_ALL:
        return []
    out = []
    used_keys = set()
    n = len(_ACC_SUB_ALL)
    for k in range(2):
        row = _ACC_SUB_ALL[(seed_idx * 3 + k * 7) % n]
        param = int(row.get('parameter') or 0)
        if param <= 0 or param in used_keys:
            continue
        used_keys.add(param)
        lo = int(row.get('minValue') or 1)
        hi = int(row.get('maxValue') or lo)
        val = (lo + hi) // 2 if hi >= lo else lo
        out.append({
            'type': int(row.get('type') or 1),
            'key': param,
            'val': int(val),
            'sort': k + 1,
        })
    return out


def starter_ornaments():
    """构造初始测试饰品仓库（Lv.0/grade=0，覆盖全部 5 槽位 + 15/16/7 号 4 件套装 + 同名多品质副本）。"""
    _ensure_tables()
    # (accessory_id, quality) — 同一 accessory_id 同时放低品质与高品质副本，方便测试 6034 升星 / 6035 继承 / 10205 熔炼
    specs = [
        # 1号槽（头部/项链，无套装）
        (1469611, 5), (1469611, 2), (1469611, 1),
        (1469311, 4), (1469311, 2),
        # 16号套装（2~5号槽，完整4件套 + 副本）
        (1466711, 5), (1466711, 3), (1466711, 1),
        (1466811, 5), (1466811, 2),
        (1466911, 4), (1466911, 2),
        (1467111, 5), (1467111, 2),
        # 15号套装（2~5号槽，完整4件套 + 副本）
        (1465911, 5), (1465911, 3),
        (1466011, 4), (1466011, 2),
        (1466111, 4), (1466111, 2),
        (1466411, 5), (1466411, 1),
        # 7号3★套装（2~5号槽，方便测低星饰品强化/熔炼）
        (1370111, 3), (1370211, 3), (1370311, 3), (1370411, 3),
    ]
    out = []
    guid = 7001
    for idx, (aid, qual) in enumerate(specs):
        if not _accessory_valid(aid):
            continue
        q = qual if qual in _ACC_QUAL_BY_ID else (max(_ACC_QUAL_BY_ID.keys()) if _ACC_QUAL_BY_ID else 1)
        out.append({
            'guid': guid,
            'id': int(aid),
            'lv': 0,
            'infos': _sample_sub_attrs(idx),
            'wear_hero': 0,
            'lock': False,
            'group': 0,
            'del': False,
            'score': 0,
            'grade': 0,
            'quality': int(q),
        })
        guid += 1
    if not out:
        # 兜底：若表里 ID 变动，从表里每个槽位挑 3 件合法饰品
        by_type = {t: [] for t in range(1, 6)}
        for aid in sorted(_ACC_BY_ID.keys()):
            tp = int(_ACC_BY_ID[aid].get('type') or 0)
            if tp in by_type and len(by_type[tp]) < 3 and _accessory_valid(aid):
                by_type[tp].append(aid)
        for tp in range(1, 6):
            for aid in by_type[tp]:
                for q in (4, 2):
                    out.append({
                        'guid': guid,
                        'id': int(aid),
                        'lv': 0,
                        'infos': _sample_sub_attrs(guid),
                        'wear_hero': 0,
                        'lock': False,
                        'group': 0,
                        'del': False,
                        'score': 0,
                        'grade': 0,
                        'quality': q if q in _ACC_QUAL_BY_ID else 1,
                    })
                    guid += 1
    return out


# ===== 10006 战斗属性与技能加成计算 =====

def hero_soulessence_bonuses(hero, soulessences):
    """计算 module_type=1（星器/灵子）属性(已乘特殊属性10000系数)与精炼技能。"""
    _ensure_tables()
    wguid = int((hero or {}).get('wguid') or 0)
    if wguid <= 0 or not soulessences:
        return {}, []
    soul = next((s for s in soulessences if int(s.get('guid') or 0) == wguid), None)
    if not soul:
        return {}, []
    sid = int(soul.get('id') or 0)
    cfg = _SE_BY_ID.get(sid)
    if not cfg:
        return {}, []
    lv = max(1, int(soul.get('lv') or 1))
    rank = max(1, int(soul.get('rank') or 1))
    adv = max(1, int(soul.get('advance') or 1))

    attrs = {}
    attr_base = int(cfg.get('attribute') or sid)
    vrow = _SE_VAL_BY_ID.get(attr_base * 1000 + lv)
    if vrow:
        for aid, val in content._parse_int_pairs(vrow.get('baseAttribute')):
            attrs[aid] = attrs.get(aid, 0) + int(val) * (10000 if aid in SPECIAL_ATTR_IDS else 1)
    rrow = next((r for r in (_SE_RANK_BY_SE.get(sid) or []) if int(r.get('rank') or 0) == rank), None)
    if rrow:
        for aid, val in content._parse_int_pairs(rrow.get('rankUpAttributeAll')):
            attrs[aid] = attrs.get(aid, 0) + int(val) * (10000 if aid in SPECIAL_ATTR_IDS else 1)

    skills = []
    seen_sk = set()
    grade_idx = max(0, adv - 1)
    for grow in (_SE_GRADE_BY_SE.get(sid) or []):
        if int(grow.get('grade') or 0) != grade_idx:
            continue
        sk_id = int(grow.get('skillId') or 0)
        sk_lv = max(1, int(grow.get('skillLv') or 1))
        if sk_id > 0 and sk_id not in seen_sk:
            seen_sk.add(sk_id)
            skills.append({'skill_id': sk_id, 'skill_lv': sk_lv, 'skill_slot': 0, 'type': 0})
    return attrs, skills


def hero_ornament_bonuses(hero, ornaments):
    """计算 module_type=2（饰品）属性与套装技能（对齐 LurukaPS hero-equipment.js:98-141）。"""
    _ensure_tables()
    oguids = [int(g or 0) for g in ((hero or {}).get('oguid') or []) if int(g or 0) > 0]
    if not oguids or not ornaments:
        return {}, []
    by_guid = {int(o.get('guid') or 0): o for o in ornaments}
    attrs = {}
    set_counts = {}
    for g in oguids:
        item = by_guid.get(g)
        if not item:
            continue
        aid = int(item.get('id') or 0)
        cfg = _ACC_BY_ID.get(aid)
        if not cfg:
            continue
        lv = max(0, int(item.get('lv') or 0))
        qrow = _ACC_QUAL_BY_ID.get(int(item.get('quality') or 0))
        qval = int(qrow.get('value') or 0) if qrow else 0
        for mrow in (_ACC_MAIN_IDX.get((int(cfg.get('mainAttr') or 0), lv)) or []):
            bi = str(mrow.get('battleInfo') or '').split('|')[0].strip()
            if not bi.isdigit():
                continue
            attr_id = int(bi)
            val = int(int(mrow.get('value') or 0) * (1.0 + qval / 10000.0))
            attrs[attr_id] = attrs.get(attr_id, 0) + val
        for sub in (item.get('infos') or []):
            k = int(sub.get('key') or 0)
            v = int(sub.get('val') or 0)
            if k > 0 and v != 0:
                attrs[k] = attrs.get(k, 0) + v
        set_id = int(cfg.get('setId') or 0)
        if set_id > 0:
            set_counts[set_id] = set_counts.get(set_id, 0) + 1

    skills = []
    seen_sk = set()
    for sid, cnt in set_counts.items():
        srow = _ACC_SET_BY_ID.get(sid)
        if not srow:
            continue
        for req_n, sk_id in content._parse_int_pairs(srow.get('skill')):
            if cnt >= req_n and sk_id > 0 and sk_id not in seen_sk:
                seen_sk.add(sk_id)
                skills.append({'skill_id': sk_id, 'skill_lv': 1, 'skill_slot': 0, 'type': 0})
    return attrs, skills


# ===== 武器(星器/灵子)操作实现 =====

def apply_move_soulessence(heroes, soulessences, hero_guid, soul_guid):
    """6046 CSProtoMoveSoulEssence：穿戴、替换或卸下(soul_guid=0)。返回 (changed_heroes, changed_souls) 或 None。"""
    hguid = int(hero_guid or 0)
    sguid = int(soul_guid or 0)
    hero = next((h for h in heroes if int(h.get('guid') or 0) == hguid), None)
    if hero is None:
        return None
    changed_heroes = [hero]
    changed_souls = []
    old_wguid = int(hero.get('wguid') or 0)

    if sguid == 0:
        if old_wguid:
            old_soul = next((s for s in soulessences if int(s.get('guid') or 0) == old_wguid), None)
            if old_soul is not None:
                old_soul['wear_hero'] = 0
                changed_souls.append(old_soul)
            hero['wguid'] = 0
        return changed_heroes, changed_souls

    target = next((s for s in soulessences if int(s.get('guid') or 0) == sguid), None)
    if target is None:
        return None
    if old_wguid == sguid and int(target.get('wear_hero') or 0) == hguid:
        return changed_heroes, [target]

    prev_owner_guid = int(target.get('wear_hero') or 0)
    prev_owner = next((h for h in heroes if int(h.get('guid') or 0) == prev_owner_guid and h is not hero), None)
    old_soul = next((s for s in soulessences if int(s.get('guid') or 0) == old_wguid and s is not target), None)

    if prev_owner is not None:
        # 互换武器（若原角色原本有旧武器且目标角色原本也有武器，则互换，否则置 0）
        if old_soul is not None:
            prev_owner['wguid'] = int(old_soul['guid'])
            old_soul['wear_hero'] = int(prev_owner['guid'])
            changed_souls.append(old_soul)
        else:
            prev_owner['wguid'] = 0
        changed_heroes.append(prev_owner)
    else:
        if old_soul is not None:
            old_soul['wear_hero'] = 0
            changed_souls.append(old_soul)

    # 清除其他可能残留指向 sguid 的英雄引用
    for other in heroes:
        if other is not hero and int(other.get('wguid') or 0) == sguid:
            other['wguid'] = 0
            if other not in changed_heroes:
                changed_heroes.append(other)
    hero['wguid'] = sguid
    target['wear_hero'] = hguid
    changed_souls.append(target)
    return changed_heroes, changed_souls


def apply_lock_soulessence(soulessences, guid=0, guids=None, lock=False):
    """6048 CSProtoSetLockSoulEssence：支持单 guid 或批量 guids 锁/解锁。"""
    targets = set()
    if int(guid or 0) > 0:
        targets.add(int(guid))
    for g in (guids or []):
        if int(g or 0) > 0:
            targets.add(int(g))
    changed = []
    for s in soulessences:
        if int(s.get('guid') or 0) in targets:
            s['lock'] = bool(lock)
            changed.append(s)
    return changed


def _soul_level_cap(soul):
    _ensure_tables()
    sid = int(soul.get('id') or 0)
    rk = max(1, int(soul.get('rank') or 1))
    ranks = _SE_RANK_BY_SE.get(sid) or []
    cur = next((r for r in ranks if int(r.get('rank') or 0) == rk), None)
    return int(cur.get('rankLevelLimit') or 30) if cur else 30


def plan_compose_soulessence(soulessences, guid, cost_guids=None, cost_items=None):
    """6047 CSProtoComposeSoulEssence：武器升级规划（对齐 LurukaPS hero-equipment.js:513-618）。"""
    _ensure_tables()
    target = next((s for s in soulessences if int(s.get('guid') or 0) == int(guid or 0)), None)
    if target is None or target.get('zombie'):
        return None
    cfg = _SE_BY_ID.get(int(target.get('id') or 0))
    if not cfg:
        return None
    levels = _SE_LV_BY_RARITY.get(int(cfg.get('rarity') or 2)) or []
    cur_lv = max(1, int(target.get('lv') or 1))
    cur_row = next((r for r in levels if int(r.get('lv') or 0) == cur_lv), None)
    if not cur_row:
        return None
    cap = min(_soul_level_cap(target), int(levels[-1].get('lv') or cur_lv))
    if cur_lv >= cap:
        return None

    allowed_exp_items = {int(x) for x in _game_str('SOULESSENCE_EXP_ITEM', '400000|400001|400002|400003').split('|') if x.strip().isdigit()}
    exp_ratio = _game_int('SOULESSENCE_EXP_RATIO', 8000) / 10000.0
    gold_ratio = _game_int('WEAPON_LEVELUP_GOLD', 1000) / 10000.0
    ci_by_id = {int(r['id']): r for r in content.table('common_item') if isinstance(r, dict) and r.get('id') is not None}

    costs = []
    consumed_guids = []
    seen_g = set()
    added_exp = 0
    gold_cost = 0

    for line in (cost_items or []):
        iid = int(line.get('id') or 0)
        num = int(line.get('num') or 0)
        if iid <= 0 or num <= 0 or (allowed_exp_items and iid not in allowed_exp_items):
            continue
        ci = ci_by_id.get(iid)
        try:
            unit_exp = int(str(ci.get('useFunction') or '0').split('|')[0]) if ci else 0
        except Exception:
            unit_exp = 0
        if unit_exp <= 0:
            continue
        costs.append({'itemtype': 3, 'itemid': iid, 'itemnum': num})
        added_exp += unit_exp * num
        gold_cost += int(unit_exp * gold_ratio) * num

    for cg in (cost_guids or []):
        cg = int(cg or 0)
        if cg <= 0 or cg == int(target['guid']) or cg in seen_g:
            continue
        mat = next((s for s in soulessences if int(s.get('guid') or 0) == cg), None)
        if mat is None or mat.get('lock') or mat.get('zombie') or int(mat.get('wear_hero') or 0) > 0:
            continue
        mcfg = _SE_BY_ID.get(int(mat.get('id') or 0))
        if not mcfg:
            continue
        mlvs = _SE_LV_BY_RARITY.get(int(mcfg.get('rarity') or 2)) or []
        mrow = next((r for r in mlvs if int(r.get('lv') or 0) == max(1, int(mat.get('lv') or 1))), None)
        base_exp = int(mcfg.get('reishiExp') or 0)
        m_all = int(mrow.get('exp_all') or 0) if mrow else 0
        mat_exp = base_exp + int((m_all + int(mat.get('exp') or 0)) * exp_ratio)
        if mat_exp <= 0:
            continue
        seen_g.add(cg)
        consumed_guids.append(cg)
        added_exp += mat_exp
        gold_cost += int(base_exp * gold_ratio)

    if added_exp <= 0:
        return None
    if gold_cost > 0:
        costs.append({'itemtype': 10, 'itemid': 2, 'itemnum': gold_cost})

    total_exp = int(cur_row.get('exp_all') or 0) + int(target.get('exp') or 0) + added_exp
    eligible = [r for r in levels if int(r.get('lv') or 0) <= cap and int(r.get('exp_all') or 0) <= total_exp]
    nxt = eligible[-1] if eligible else cur_row
    new_lv = int(nxt.get('lv') or cur_lv)
    new_exp = max(0, total_exp - int(nxt.get('exp_all') or 0))
    return {
        'target': target,
        'new_lv': new_lv,
        'new_exp': new_exp,
        'costs': _merge_items(costs),
        'consumed_guids': consumed_guids,
    }


def plan_rank_up_soulessence(soulessences, guid, player_lv=60):
    """6049 CSProtoRankUpSoulEssence：武器突破升阶（对齐 LurukaPS soul-rank.js）。"""
    _ensure_tables()
    target = next((s for s in soulessences if int(s.get('guid') or 0) == int(guid or 0)), None)
    if target is None or target.get('zombie'):
        return None
    sid = int(target.get('id') or 0)
    ranks = _SE_RANK_BY_SE.get(sid) or []
    cur_rk = max(1, int(target.get('rank') or 1))
    cur = next((r for r in ranks if int(r.get('rank') or 0) == cur_rk), None)
    if not cur or cur_rk >= int(ranks[-1].get('rank') or cur_rk):
        return None
    cap = int(cur.get('rankLevelLimit') or 0)
    if int(target.get('lv') or 1) < cap:
        return None
    costs = []
    coin = int(cur.get('rankUpCoin') or 0)
    if coin > 0:
        costs.append({'itemtype': 10, 'itemid': 2, 'itemnum': coin})
    for iid, num in content._parse_int_pairs(cur.get('rankUpItem')):
        if iid > 0 and num > 0:
            costs.append({'itemtype': 3, 'itemid': iid, 'itemnum': num})
    return {
        'target': target,
        'next_rank': cur_rk + 1,
        'costs': _merge_items(costs),
    }


def plan_rising_star_soulessence(heroes, soulessences, guid, material_guids=None, cost_items=None):
    """6050 CSProtoRisingStarSoulEssence：武器精炼升星（同名武器或精炼材料，对齐 LurukaPS soul-star.js）。"""
    _ensure_tables()
    target = next((s for s in soulessences if int(s.get('guid') or 0) == int(guid or 0)), None)
    if target is None or target.get('zombie'):
        return None
    sid = int(target.get('id') or 0)
    cfg = _SE_BY_ID.get(sid)
    if not cfg:
        return None
    max_adv = _game_int('SOULESSENCE_MAX_GRADE', 5)
    cur_adv = max(1, int(target.get('advance') or 1))
    if cur_adv >= max_adv:
        return None

    equipped_guids = {int(h.get('wguid') or 0) for h in heroes if int(h.get('wguid') or 0) > 0}
    consumed_guids = []
    seen_g = set()
    costs = []
    contrib = 0

    for mg in (material_guids or []):
        mg = int(mg or 0)
        if mg <= 0 or mg == int(target['guid']) or mg in seen_g:
            continue
        mat = next((s for s in soulessences if int(s.get('guid') or 0) == mg), None)
        if mat is None or int(mat.get('id') or 0) != sid:
            continue
        if mat.get('lock') or mat.get('zombie') or int(mat.get('wear_hero') or 0) > 0 or mg in equipped_guids:
            continue
        seen_g.add(mg)
        consumed_guids.append(mg)
        contrib += max(1, int(mat.get('advance') or 1))

    # 同时支持专属 gradeItem 与稀有度通用精炼石（SOULESSENCE_STAR_ITEM）
    allowed_star_items = set()
    if int(cfg.get('gradeItem') or 0) > 0:
        allowed_star_items.add(int(cfg['gradeItem']))
    rarity = int(cfg.get('rarity') or 0)
    for r_k, iid in content._parse_int_pairs(_game_str('SOULESSENCE_STAR_ITEM', '2#980001|3#980002|4#980003')):
        if r_k == rarity and iid > 0:
            allowed_star_items.add(iid)

    for line in (cost_items or []):
        iid = int(line.get('id') or 0)
        num = int(line.get('num') or 0)
        if iid <= 0 or num <= 0:
            continue
        if allowed_star_items and iid not in allowed_star_items:
            continue
        costs.append({'itemtype': 3, 'itemid': iid, 'itemnum': num})
        contrib += num

    if contrib <= 0:
        return None
    next_adv = min(max_adv, cur_adv + contrib)
    return {
        'target': target,
        'next_advance': next_adv,
        'consumed_guids': consumed_guids,
        'costs': _merge_items(costs),
    }


def plan_decompose_soulessence(heroes, soulessences, guids):
    """6051 CSProtoDecomposeSoulEssence：分解未强化/未锁定/非4★星器返还材料（对齐 LurukaPS soul-decompose.js）。"""
    _ensure_tables()
    equipped_guids = {int(h.get('wguid') or 0) for h in heroes if int(h.get('wguid') or 0) > 0}
    selected = []
    rewards = []
    seen = set()
    for g in (guids or []):
        g = int(g or 0)
        if g <= 0 or g in seen:
            continue
        item = next((s for s in soulessences if int(s.get('guid') or 0) == g), None)
        if item is None or item.get('lock') or item.get('zombie'):
            continue
        if int(item.get('wear_hero') or 0) > 0 or g in equipped_guids:
            continue
        cfg = _SE_BY_ID.get(int(item.get('id') or 0))
        if not cfg:
            continue
        if int(cfg.get('rarity') or 0) == 4 or int(item.get('lv') or 1) != 1 or int(item.get('advance') or 1) != 1:
            continue
        seen.add(g)
        selected.append(g)
        rewards.extend(content._parse_reward_tuples(cfg.get('decomposed')))
    if not selected:
        return None
    return {'selected': selected, 'rewards': _merge_items(rewards)}


# ===== 饰品(Ornament)操作实现 =====

def _ensure_hero_oguid(hero):
    og = list(hero.get('oguid') or [])
    while len(og) < 5:
        og.append(0)
    hero['oguid'] = [int(x or 0) for x in og[:5]]
    return hero['oguid']


def apply_move_ornament(heroes, ornaments, hero_guid, orn_guid):
    """6020 CSProtoMoveOrnament：穿戴/替换饰品（双向同步 Hero.oguid 与 Ornament.wear_hero）。"""
    _ensure_tables()
    hguid = int(hero_guid or 0)
    oguid = int(orn_guid or 0)
    hero = next((h for h in heroes if int(h.get('guid') or 0) == hguid), None)
    item = next((o for o in ornaments if int(o.get('guid') or 0) == oguid), None)
    if hero is None or item is None:
        return None
    cfg = _ACC_BY_ID.get(int(item.get('id') or 0))
    if not cfg:
        return None
    tp = int(cfg.get('type') or 0)
    if tp < 1 or tp > 5:
        return None
    slot = tp - 1

    changed_heroes = [hero]
    changed_orns = []
    for other in heroes:
        og = _ensure_hero_oguid(other)
        if oguid in og:
            other['oguid'] = [0 if x == oguid else x for x in og]
            if other not in changed_heroes:
                changed_heroes.append(other)

    og = _ensure_hero_oguid(hero)
    prev_guid = og[slot]
    if prev_guid and prev_guid != oguid:
        prev_orn = next((o for o in ornaments if int(o.get('guid') or 0) == prev_guid), None)
        if prev_orn is not None:
            prev_orn['wear_hero'] = 0
            changed_orns.append(prev_orn)
    og[slot] = oguid
    item['wear_hero'] = hguid
    changed_orns.append(item)
    return changed_heroes, changed_orns


def apply_remove_ornament(heroes, ornaments, hero_guid, slot_type=0, remove_all=False):
    """6027 CSProtoRemoveOrnament：单槽位或全槽位卸下饰品。"""
    hguid = int(hero_guid or 0)
    hero = next((h for h in heroes if int(h.get('guid') or 0) == hguid), None)
    if hero is None:
        return None
    og = _ensure_hero_oguid(hero)
    if remove_all:
        slots = [0, 1, 2, 3, 4]
    else:
        tp = int(slot_type or 0)
        if tp < 1 or tp > 5:
            return None
        slots = [tp - 1]
    changed_orns = []
    for sl in slots:
        g = og[sl]
        if g:
            item = next((o for o in ornaments if int(o.get('guid') or 0) == g), None)
            if item is not None:
                item['wear_hero'] = 0
                changed_orns.append(item)
            og[sl] = 0
    return [hero], changed_orns


def apply_quick_wear(heroes, soulessences, ornaments, hero_guid, soul_guid=0, orn_guids=None):
    """6028 CSProtoQuickWear：一键穿戴武器与最多 5 槽饰品。"""
    _ensure_tables()
    hguid = int(hero_guid or 0)
    hero = next((h for h in heroes if int(h.get('guid') or 0) == hguid), None)
    if hero is None:
        return None
    changed_heroes = [hero]
    changed_souls = []
    changed_orns = []

    if int(soul_guid or 0) > 0:
        res = apply_move_soulessence(heroes, soulessences, hguid, int(soul_guid))
        if res:
            for h in res[0]:
                if h not in changed_heroes:
                    changed_heroes.append(h)
            changed_souls.extend(res[1])

    for og in (orn_guids or []):
        if int(og or 0) <= 0:
            continue
        res = apply_move_ornament(heroes, ornaments, hguid, int(og))
        if res:
            for h in res[0]:
                if h not in changed_heroes:
                    changed_heroes.append(h)
            for o in res[1]:
                if o not in changed_orns:
                    changed_orns.append(o)
    return changed_heroes, changed_souls, changed_orns


def apply_lock_ornament(ornaments, guid, lock=False):
    """6022 CSProtoSetLockOrnament：锁定/解锁饰品。"""
    item = next((o for o in ornaments if int(o.get('guid') or 0) == int(guid or 0)), None)
    if item is None:
        return None
    item['lock'] = bool(lock)
    return item


def plan_upgrade_ornament(ornaments, guid):
    """6021 CSProtoUpgradeOrnament：饰品强化 +1 级（对齐 LurukaPS ornament-upgrade.js）。"""
    _ensure_tables()
    item = next((o for o in ornaments if int(o.get('guid') or 0) == int(guid or 0)), None)
    if item is None:
        return None
    aid = int(item.get('id') or 0)
    cur_lv = max(0, int(item.get('lv') or 0))
    cur_row = _ACC_LV_IDX.get((aid, cur_lv))
    nxt_row = _ACC_LV_IDX.get((aid, cur_lv + 1))
    if not cur_row or not nxt_row:
        return None
    costs = content._parse_reward_tuples(cur_row.get('item'))
    return {
        'target': item,
        'next_lv': cur_lv + 1,
        'costs': _merge_items(costs),
    }


def plan_ornament_grade_up(heroes, ornaments, target_guid, material_guids=None):
    """6034 CSProtoOrnamentGradeUp：饰品升星（同名 0 星未锁未装备副本 + 返还狗粮强化材料）。"""
    _ensure_tables()
    target = next((o for o in ornaments if int(o.get('guid') or 0) == int(target_guid or 0)), None)
    if target is None:
        return None
    aid = int(target.get('id') or 0)
    cfg = _ACC_BY_ID.get(aid)
    if not cfg:
        return None
    cur_grade = max(0, int(target.get('grade') or 0))
    upgs = _ACC_UPG_BY_RARITY.get(int(cfg.get('rarity') or 0)) or []
    nxt = next((r for r in upgs if int(r.get('grade') or 0) == cur_grade + 1), None)
    if not nxt:
        return None
    need_cnt = max(1, int(nxt.get('count') or 1))
    equipped = set()
    for h in heroes:
        for g in (h.get('oguid') or []):
            if int(g or 0) > 0:
                equipped.add(int(g))

    mids = [int(g or 0) for g in (material_guids or []) if int(g or 0) > 0]
    if len(mids) != need_cnt or len(set(mids)) != len(mids) or int(target['guid']) in mids:
        return None
    rewards = []
    for mg in mids:
        mat = next((o for o in ornaments if int(o.get('guid') or 0) == mg), None)
        if mat is None or int(mat.get('id') or 0) != aid:
            return None
        if mat.get('lock') or int(mat.get('wear_hero') or 0) > 0 or mg in equipped:
            return None
        if int(mat.get('grade') or 0) != 0:
            return None
        lrow = _ACC_LV_IDX.get((aid, max(0, int(mat.get('lv') or 0))))
        if lrow:
            rewards.extend(content._parse_reward_tuples(lrow.get('return_item')))

    costs = content._parse_reward_tuples(nxt.get('cost'))
    return {
        'target': target,
        'next_grade': cur_grade + 1,
        'consumed_guids': mids,
        'costs': _merge_items(costs),
        'rewards': _merge_items(rewards),
    }


def plan_ornament_inherit(heroes, ornaments, target_quality_guid, source_quality_guid):
    """6035 CSProtoOrnamentInherit：品质继承（高低品质互换，双件均保留，对齐 LurukaPS ornament-inherit.js）。"""
    _ensure_tables()
    candidate = next((o for o in ornaments if int(o.get('guid') or 0) == int(target_quality_guid or 0)), None)
    current = next((o for o in ornaments if int(o.get('guid') or 0) == int(source_quality_guid or 0)), None)
    if candidate is None or current is None or candidate is current:
        return None
    if int(candidate.get('id') or 0) != int(current.get('id') or 0):
        return None
    cq = int(candidate.get('quality') or 0)
    sq = int(current.get('quality') or 0)
    if cq <= sq or sq <= 0:
        return None
    equipped = {int(g) for h in heroes for g in (h.get('oguid') or []) if int(g or 0) > 0}
    if int(candidate.get('wear_hero') or 0) > 0 or int(candidate['guid']) in equipped:
        return None
    gold = _game_int('ACCESSORY_INHERIT_CURRENCY_COST', 1000)
    costs = [{'itemtype': 10, 'itemid': 2, 'itemnum': gold}] if gold > 0 else []
    return {
        'current': current,
        'candidate': candidate,
        'costs': costs,
    }


def plan_smelt_ornaments(heroes, ornaments, guids):
    """10205 CSProtoSmeltOrnament / 6023 CSProtoBreakDownOrnament：熔炼/分解返还强化材料+熔炼产物。"""
    _ensure_tables()
    equipped = {int(g) for h in heroes for g in (h.get('oguid') or []) if int(g or 0) > 0}
    selected = []
    rewards = []
    seen = set()
    for g in (guids or []):
        g = int(g or 0)
        if g <= 0 or g in seen:
            continue
        item = next((o for o in ornaments if int(o.get('guid') or 0) == g), None)
        if item is None or item.get('lock') or int(item.get('wear_hero') or 0) > 0 or g in equipped:
            continue
        aid = int(item.get('id') or 0)
        cfg = _ACC_BY_ID.get(aid)
        if not cfg:
            continue
        grade = max(0, int(item.get('grade') or 0))
        copies = 1
        upgs = _ACC_UPG_BY_RARITY.get(int(cfg.get('rarity') or 0)) or []
        for st in range(1, grade + 1):
            urow = next((r for r in upgs if int(r.get('grade') or 0) == st), None)
            if urow:
                copies += max(1, int(urow.get('count') or 1))
        lrow = _ACC_LV_IDX.get((aid, max(0, int(item.get('lv') or 0))))
        if lrow:
            rewards.extend(content._parse_reward_tuples(lrow.get('return_item')))
        base_ret = content._parse_reward_tuples(cfg.get('smeltReturn'))
        for r in base_ret:
            rewards.append({'itemtype': r['itemtype'], 'itemid': r['itemid'], 'itemnum': r['itemnum'] * copies})
        seen.add(g)
        selected.append(g)
    if not selected:
        return None
    return {'selected': selected, 'rewards': _merge_items(rewards)}
