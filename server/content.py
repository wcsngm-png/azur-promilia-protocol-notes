# -*- coding: utf-8 -*-
"""表驱动内容生成器：从官方配置表造真实消息体（不靠猜）

数据源：refs/PotRooms__AzurPromiliaData/NewTable/*.json
已实现：
  activity_sync(now)   → ActivitySync  (10400)
  shop_list(now)       → SCListShopItemsArray (6073)
  gacha_info()         → SCGetGachaInfo (9700)
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pbcodec

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# 表来源优先级：
#   1) AZUR_TABLES_DIR 指定的目录（X-Zero-L/AzurPromiliaData 解包出来的完整表，
#      格式 {columns, rows, texts}，rows 已经是 list[dict]）
#   2) refs/PotRooms__AzurPromiliaData/NewTable（旧 stub，hero 只有 18 行）
# 完整表实测：hero 28 行（isUsable=1 有 23 个）、world_borthpos 1418 行、
#             worldmap_100 8974 行、game 1208 条常量。
NEW_TBL = os.path.join(ROOT, "refs", "AzurPromiliaDataXZ", "CN", "tables")
TBL = os.environ.get("AZUR_TABLES_DIR") or (NEW_TBL if os.path.isdir(NEW_TBL) else
      os.path.join(ROOT, "refs", "PotRooms__AzurPromiliaData", "NewTable"))
_cache = {}
_text_cache = {}


def _load_rows(path):
    j = json.load(open(path, encoding="utf-8"))
    if isinstance(j, dict):
        if isinstance(j.get("rows"), list):
            return j["rows"], j.get("texts") or None
        return list(j.values()), None
    return j, None


def table(name):
    if name in _cache:
        return _cache[name]
    p = os.path.join(TBL, name + ".json")
    rows = []
    if os.path.exists(p):
        try:
            rows, texts = _load_rows(p)
            if texts:
                _text_cache[name] = texts
        except Exception as e:
            print("[tables] 读取 %s 失败: %s" % (name, str(e)[:60]), flush=True)
    _cache[name] = rows
    return rows


def game_const(title, default=None):
    """读 game 表的常量（AVATAR_HERO_ID_FEMALE / HOME_ID / INIT_SWITCHSCENE_ID ...）"""
    for row in table("game"):
        if (row.get("title") or row.get("id")) == title:
            v = row.get("value")
            return default if v is None else v
    return default


def text_of(name, key, lang="zh-CN"):
    """把表里的文本指针（'68723771703552'）解析成真实字符串"""
    t = _text_cache.get(name) or {}
    d = t.get(lang) or next(iter(t.values()), {}) if t else {}
    return d.get(str(key), key)

def _time_window(row, now):
    """从表行取时间窗（字符串 YYYYMMDD-HHMMSS 或空=永久）"""
    def parse(s):
        s = str(s or "").strip()
        if len(s) < 15:
            return 0
        try:
            import datetime
            return int(datetime.datetime.strptime(s, "%Y%m%d-%H%M%S").timestamp())
        except Exception:
            return 0
    st = parse(row.get("startTime"))
    et = parse(row.get("endTime"))
    if st and now < st:
        return None
    if et and now > et:
        return None
    return (st or 0, et or 0)

def activity_sync(now=None):
    if os.path.exists(os.path.join(DATA_DIR, 'activities.json')):
        return activity_sync_panel(now)
    """ActivitySync：activitys + confs（时间窗由服务端下发，客户端据此显示/隐藏活动）"""
    now = now or int(time.time())
    acts, confs = [], []
    for row in table("activity"):
        aid = int(row.get("id") or 0)
        if not aid:
            continue
        w = _time_window(row, now)
        if w is None:
            continue
        confs.append({"activity_id": aid, "start_time": w[0], "end_time": w[1]})
        acts.append({
            "id": aid,
            "time": 0,
            "data": {"sign": {"count": 0, "time": 0, "show": False}},
            "rewards": [{"id": int(row.get("reward") or 0), "val": 1, "flag": 0}],
            "quick_unlock_status": 0,
            "event_closed_status": 0,
            "status_flags": 0,
        })
    return {"activitys": acts, "confs": confs, "del_activitys": []}

def shop_list(now=None, limit=17):
    now = now or int(time.time())
    infos = []
    for idx, row in enumerate(table("shop")[:limit]):
        sid = int(row.get("id") or (idx + 1))
        w = _time_window(row, now) or (0, 0)
        infos.append({"shop_id": sid, "begin_time": w[0], "end_time": w[1]})
    return {"infos": infos}

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

def load_json(name, default=None):
    p = os.path.join(DATA_DIR, name)
    if not os.path.exists(p):
        return default
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default

def save_json(name, obj):
    """写回 work/server/data/<name>（GM 面板与邮件领取共用）"""
    obj = dict(obj or {})
    obj["updatedAt"] = int(time.time())
    p = os.path.join(DATA_DIR, name)
    os.makedirs(DATA_DIR, exist_ok=True)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return p


def gacha_info():
    """卡池：优先读 data/gacha.json（面板可改），否则用默认骨架"""
    conf = load_json("gacha.json") or {}
    pools = []
    now = int(time.time())
    for p in conf.get("pools", []):
        if not p.get("enabled"):
            continue
        w = p.get("window") or [0, 0]
        if w[1] and now > w[1]:
            continue
        pools.append({"gacha_pool": {"pool_id": int(p.get("pool_id") or 1),
                                     "pool_draw_count": 0, "last_gacha_time": 0},
                      "pity": []})
    if not pools:
        pools = [{"gacha_pool": {"pool_id": 1, "pool_draw_count": 0, "last_gacha_time": 0}, "pity": []}]
    return {"gacha_pools": pools}

def activity_sync_panel(now=None):
    """活动：优先读 data/activities.json（面板可改）"""
    now = now or int(time.time())
    conf = load_json("activities.json") or {}
    acts, confs = [], []
    for a in conf.get("activities", []):
        if not a.get("enabled"):
            continue
        w = a.get("window") or [0, 0]
        st, et = int(w[0] or 0), int(w[1] or 0)
        if st and now < st:
            continue
        if et and now > et:
            continue
        aid = int(a.get("id") or 0)
        if not aid:
            continue
        confs.append({"activity_id": aid, "start_time": st, "end_time": et})
        rewards = [{"id": int(r.get("id") or 0), "val": int(r.get("val") or 1), "flag": 0}
                   for r in (a.get("rewards") or [])]
        acts.append({"id": aid, "time": 0,
                     "data": {"sign": {"count": 0, "time": 0, "show": False}},
                     "rewards": rewards,
                     "quick_unlock_status": 0, "event_closed_status": 0,
                     "status_flags": 0})
    return {"activitys": acts, "confs": confs, "del_activitys": []}



SPECIAL_ATTR_IDS = frozenset((1, 3, 5, 201, 229, 230))
_TV_IDX = None
_TH_IDX = None
_UP_IDX = None


def _parse_attr_pairs(val):
    """解析表里的 'id#val|id#val' 属性串（对齐 LurukaPS battle.js:pairs）。"""
    res = {}
    if not val:
        return res
    for item in str(val).split('|'):
        if '#' not in item:
            continue
        k, v = item.split('#', 1)
        v = v.strip()
        if not v:
            continue
        try:
            res[int(k)] = float(v)
        except Exception:
            pass
    return res


def _hero_battle_row(conf_id):
    """对齐 LurukaPS battle.js:heroBattleConfig：优先 hero_clothing -> hero_battle_info。"""
    try:
        cid = int(conf_id)
    except Exception:
        return None
    try:
        cl = next((r for r in table('hero_clothing') if int(r.get('clothingid') or 0) == cid), None)
        if cl and cl.get('battleInfo'):
            bi_id = int(cl['battleInfo'])
            bi = next((r for r in table('hero_battle_info') if int(r.get('id') or 0) == bi_id), None)
            if bi:
                return bi
    except Exception:
        pass
    return None


def hero_skill_slots(conf_id=107001, skill_levels=None, grade_switches=None):
    """[R7/R12/R20] 技能槽位（UnitSkillInfo）：10006 的 modules[].sub_modules[].skills 挂的就是它。

    对齐 refs/LurukaPS-main/src/battle.js:48-99：
      1) 主角/换装英雄优先取 hero_clothing -> hero_battle_info（含 103#19900148 闪避槽与 homeSkillList）；
      2) 普攻 attackSkill -> skill_slot=1，skillList/aerialSkillList 按 slot#id；
      3) passiveSkillList / backupSkillList / homeSkillList -> slot=0；
      4) 若 hero_grade_effect.switchSkill 替换了技能，替换为目标 skill_id 并沿用原技能等级；
      5) skill_lv 按 skillSystem 索引映射到英雄技能等级（默认 1）。
    """
    try:
        row = next(r for r in table('hero') if int(r.get('id') or 0) == int(conf_id))
    except Exception:
        return []
    binfo = _hero_battle_row(conf_id)
    selected = binfo or row
    sys_skills = []
    for x in str(row.get('skillSystem') or '').split('|'):
        x = x.strip()
        if x.isdigit():
            sys_skills.append(int(x))
    lv_list = list(skill_levels) if skill_levels else []
    switches = dict(grade_switches or {})
    rev_switches = {int(v): int(k) for k, v in switches.items()}
    out, seen = [], set()

    def _lv_for(sid):
        canon = sid
        if binfo and (sid // 100) == int(binfo.get('id') or 0):
            canon = (int(binfo['id']) // 100) * 100 + (sid % 100)
        lookup = rev_switches.get(canon, canon)
        if lookup in sys_skills:
            idx = sys_skills.index(lookup)
            if idx < len(lv_list) and int(lv_list[idx] or 0) > 0:
                return int(lv_list[idx])
        return 1

    def add(sid, slot=0):
        try:
            sid = int(sid or 0)
        except Exception:
            return
        if not sid:
            return
        sid = int(switches.get(sid, sid))
        if (int(slot), sid) in seen:
            return
        seen.add((int(slot), sid))
        out.append({'skill_id': sid, 'skill_lv': _lv_for(sid), 'skill_slot': int(slot), 'type': 0})

    add(selected.get('attackSkill'), 1)
    for field in ('skillList', 'aerialSkillList'):
        for item in str(selected.get(field) or '').split('|'):
            item = item.strip()
            if not item:
                continue
            parts = item.split('#')
            slot = int(parts[0]) if len(parts) > 1 and parts[0].isdigit() else 0
            add(parts[-1], slot)
    for field in ('passiveSkillList', 'backupSkillList'):
        for item in str(selected.get(field) or '').split('|'):
            if item.strip():
                add(item.strip().split('#')[-1], 0)
    if binfo:
        for item in str(binfo.get('homeSkillList') or '').split('|'):
            if item.strip():
                add(item.strip().split('#')[-1], 0)
        # 皮肤技能对应的标准 skill_id（对齐 battle.js:92-97）
        bi_id = int(binfo.get('id') or 0)
        have_ids = {s['skill_id'] for s in out}
        for s in list(out):
            sid = s['skill_id']
            if bi_id and (sid // 100) == bi_id:
                canon = (bi_id // 100) * 100 + (sid % 100)
                if canon not in have_ids:
                    have_ids.add(canon)
                    add(canon, 0)
    return out


def hero_base_attrs(conf_id, lv=1):
    """按 LurukaPS battle.js:106-115 从 unit_property × template_hero 算全量 ~89 条基础属性。

    包含客户端移动/冲刺/能量/战斗必需的属性：
      1(ATK)、3(DEF)、5(MAXHP)、6(MAXSP)、35(SPEED=55000)、36(13000)、103(STEERINGSPEED)、110(SPR_SEC) 等。
    """
    global _TV_IDX, _TH_IDX, _UP_IDX
    try:
        if _TV_IDX is None:
            _TV_IDX = {int(r['id']): r for r in table('template_value') if r.get('id') is not None}
        if _TH_IDX is None:
            _TH_IDX = {int(r['id']): r for r in table('template_hero') if r.get('id') is not None}
        if _UP_IDX is None:
            _UP_IDX = {int(r['id']): r for r in table('unit_property') if r.get('id') is not None}
        hr = next((r for r in table('hero') if int(r.get('id') or 0) == int(conf_id)), None)
        if not hr:
            return None
        pr = _UP_IDX.get(int(hr.get('propertyId') or 0))
        lv_i = max(1, int(lv or 1))
        th = _TH_IDX.get(lv_i) or _TH_IDX.get(1)
        if not pr or not th:
            return None
        frow = _TV_IDX.get(int(pr.get('baseAttributeId') or 0))
        brow = _TV_IDX.get(int(th.get('baseAttribute') or 0))
        if not frow or not brow:
            return None
        factors = _parse_attr_pairs(frow.get('baseAttribute'))
        base = _parse_attr_pairs(brow.get('baseAttribute'))
        attrs = {}
        for k, bv in base.items():
            if k in factors:
                attrs[k] = int(bv * factors[k])
        return attrs if attrs else None
    except Exception:
        return None


def hero_battle_limits(conf_id, lv=1, hero=None, soulessences=None, ornaments=None):
    """计算英雄真实 (maxhp, maxsp)，确保 5001 / 10006 / 10009 三处血蓝上限完全一致。"""
    extra_hp = int(os.environ.get('AZUR_EXTRA_MAXHP', '5000') or 0)
    if str(os.environ.get('AZUR_REAL_ATTRS', '1')).strip() not in ('0', '', 'false', 'False'):
        attrs = hero_base_attrs(conf_id, lv)
        if attrs:
            if hero:
                rb_attrs, _ = hero_rune_bonuses(hero)
                for aid, val in rb_attrs.items():
                    attrs[aid] = int(attrs.get(aid, 0)) + int(val) * (10000 if aid in SPECIAL_ATTR_IDS else 1)
                gr_attrs = hero_grade_effects(hero)
                for aid, val in gr_attrs.items():
                    attrs[aid] = int(attrs.get(aid, 0)) + int(val) * (10000 if aid in SPECIAL_ATTR_IDS else 1)
                if soulessences or ornaments:
                    try:
                        import equip_sys as _eq
                        if soulessences:
                            _sa, _ = _eq.hero_soulessence_bonuses(hero, soulessences)
                            for aid, val in _sa.items():
                                attrs[aid] = int(attrs.get(aid, 0)) + int(val)
                        if ornaments:
                            _oa, _ = _eq.hero_ornament_bonuses(hero, ornaments)
                            for aid, val in _oa.items():
                                attrs[aid] = int(attrs.get(aid, 0)) + int(val)
                    except Exception:
                        pass
            hp = int((attrs.get(5, 0) / 10000.0) * (1.0 + attrs.get(1005, 0) / 10000.0) + attrs.get(2005, 0) + extra_hp)
            sp = max(0, int(attrs.get(6, 100)))
            return (max(1, hp), sp)
    maxhp = int(os.environ.get('AZUR_MAXHP', '10000') or 10000) + extra_hp
    return (max(1, maxhp), 100)


def hero_attr_sync_one(guid, conf_id, attr_count=8, lv=None, skill_levels=None, hero=None,
                       soulessences=None, ornaments=None):
    """发主控英雄 SCHeroAttrInfoSync（对齐 LurukaPS battle.js:100-186）。

    AZUR_REAL_ATTRS=1（默认）：使用 unit_property × template_hero 的全量 ~89 条真实属性 +
      突破符文加成(module 0) + 星器灵子(module 1) + 饰品装备(module 2) + 定弦加成(module 10) + 图腾(module 12)。
    """
    if hero is not None:
        if lv is None:
            lv = int(hero.get('hero_lv') or 1)
        if skill_levels is None:
            skill_levels = list(hero.get('system_skill_levels') or [])
    if lv is None:
        try:
            _pjson = load_json('player.json', {}) or {}
            lv = int(_pjson.get('hero_lv') or os.environ.get('AZUR_HERO_LV') or 1)
        except Exception:
            lv = 1
    if skill_levels is None:
        try:
            _pjson = load_json('player.json', {}) or {}
            _sklv = max(1, int(_pjson.get('skill_lv') or os.environ.get('AZUR_SKILL_LV') or 1))
            skill_levels = [_sklv] * 8
        except Exception:
            skill_levels = None

    use_real = str(os.environ.get('AZUR_REAL_ATTRS', '1')).strip() not in ('0', '', 'false', 'False')
    _extra_hp = int(os.environ.get('AZUR_EXTRA_MAXHP', '5000') or 0)
    _ATTR = hero_base_attrs(conf_id, lv) if use_real else None
    _rune_skills = {}
    _grade_attrs = {}
    _grade_switches = {}
    _soul_attrs, _soul_skills = {}, []
    _orn_attrs, _orn_skills = {}, []
    if hero is not None and use_real:
        _rb_attrs, _rune_skills = hero_rune_bonuses(hero)
        if _ATTR is not None:
            for _aid, _val in _rb_attrs.items():
                _ATTR[_aid] = int(_ATTR.get(_aid, 0)) + int(_val) * (10000 if _aid in SPECIAL_ATTR_IDS else 1)
        _gd = hero_grade_details(hero)
        _grade_attrs = _gd['attrs']
        _grade_switches = _gd['switches']
        if soulessences or ornaments:
            try:
                import equip_sys as _eq
                if soulessences:
                    _soul_attrs, _soul_skills = _eq.hero_soulessence_bonuses(hero, soulessences)
                if ornaments:
                    _orn_attrs, _orn_skills = _eq.hero_ornament_bonuses(hero, ornaments)
            except Exception:
                pass
    if _ATTR is not None:
        if _extra_hp:
            _ATTR[2005] = int(_ATTR.get(2005, 0)) + _extra_hp
    else:
        _maxhp = int(os.environ.get('AZUR_MAXHP', '10000') or 10000)
        _ATTR = {1: 500 * 10000, 2: 5000, 3: 200 * 10000, 4: 2000,
                 5: _maxhp * 10000,
                 6: 100, 7: 500, 8: 15000, 35: 55000, 36: 13000, 103: 1350, 110: 4170,
                 1005: 0,
                 2005: _extra_hp}

    # attr_val 在官方 proto 里是 sint64（ZigZag），proto_index 标成 int64，需预 ZigZag
    def _zz64(n):
        n = int(n)
        return ((n << 1) ^ (n >> 63)) & 0xFFFFFFFFFFFFFFFF

    eff_skill_levels = list(skill_levels) if skill_levels else None
    if eff_skill_levels is not None and _rune_skills:
        for _sl, _add in _rune_skills.items():
            while len(eff_skill_levels) <= _sl:
                eff_skill_levels.append(1)
            eff_skill_levels[_sl] = int(eff_skill_levels[_sl] or 1) + int(_add)

    _skills = (hero_skill_slots(conf_id, skill_levels=eff_skill_levels, grade_switches=_grade_switches)
               if str(os.environ.get('AZUR_ATTR_SKILLS', '1')).strip() not in ('0', '', 'false', 'False')
               else [])
    subs = [{"sub_module_id": 0,
             "attrs": {"attrs": [{"attr_id": _a, "attr_val": _zz64(_v)}
                                 for _a, _v in sorted(_ATTR.items())]},
             "skills": {"skills": _skills}}]
    modules = [{"module_type": 0, "sub_modules": subs}]
    if use_real:
        # 对齐 LurukaPS battle.js:145-185：显式推送子模块 1(灵子)/2(装备)/10(星赐/定弦)/12(图腾)
        soul_wire = [{"attr_id": int(_a), "attr_val": _zz64(_v)} for _a, _v in sorted(_soul_attrs.items())]
        orn_wire = [{"attr_id": int(_a), "attr_val": _zz64(_v)} for _a, _v in sorted(_orn_attrs.items())]
        grade_wire = [
            {"attr_id": int(_a), "attr_val": _zz64(int(_v) * (10000 if int(_a) in SPECIAL_ATTR_IDS else 1))}
            for _a, _v in sorted(_grade_attrs.items())
        ]
        modules.append({"module_type": 1, "sub_modules": [
            {"sub_module_id": 0, "attrs": {"attrs": soul_wire}, "skills": {"skills": _soul_skills}}
        ]})
        modules.append({"module_type": 2, "sub_modules": [
            {"sub_module_id": 0, "attrs": {"attrs": orn_wire}, "skills": {"skills": _orn_skills}}
        ]})
        modules.append({"module_type": 10, "sub_modules": [
            {"sub_module_id": 0, "attrs": {"attrs": grade_wire}, "skills": {"skills": []}}
        ]})
        modules.append({"module_type": 12, "sub_modules": [
            {"sub_module_id": 0, "attrs": {"attrs": []}, "skills": {"skills": []}}
        ]})
    return {"heros": [{"hero_guid": int(guid), "hero_conf_id": int(conf_id),
                       "type": 1,
                       "modules": modules}]}

def hero_attr_sync(hero_count=18, attr_count=8):
    """SCHeroAttrInfoSync：18 英雄 × 8 属性（真服 697~2341B）"""
    rows = table('hero')
    ids = [int(r.get('id') or 0) for r in rows][:hero_count]
    heros = []
    for i, cid in enumerate(ids):
        subs = [{'sub_module_id': 1,
                 'attrs': {'attrs': [{'attr_id': a + 1, 'attr_val': 100 + a}
                                      for a in range(attr_count)]}}]
        heros.append({'hero_guid': 1000 + i, 'hero_conf_id': cid, 'type': 1,
                      'modules': [{'module_type': 1, 'sub_modules': subs}]})
    return {'heros': heros}


# ===== [P0-GM] 邮件（手写 protobuf）=====
# 为什么手写：proto_index 里 SCListMails.mails / SCMailClaim.results 是 UNRESOLVED_38200/38193，
# 线类型不可判定，pbcodec 编不了。但 MailView / Rewards / CommonItem 的字段是全的，
# 所以按官方字段号手写，配合 AZUR_MAIL=1 开关单独验证，不影响别的流程。

def _pbv(v):
    out = bytearray(); v = int(v) & 0xFFFFFFFFFFFFFFFF
    while True:
        b = v & 0x7F; v >>= 7
        out.append(b | (0x80 if v else 0))
        if not v:
            return bytes(out)

def _pblen(f, data):
    return _pbv((f << 3) | 2) + _pbv(len(data)) + data

def _pbvar(f, v):
    v = int(v)
    return b'' if v == 0 else _pbv(f << 3) + _pbv(v)

def _common_item_pb(it):
    b = bytearray()
    b += _pbvar(1, it.get('itemid') or it.get('item_id') or 0)
    b += _pbvar(2, it.get('itemnum') or it.get('item_num') or 0)
    if it.get('itemtype') or it.get('item_type'):
        b += _pbvar(5, it.get('itemtype') or it.get('item_type'))
    if it.get('guid'):
        b += _pbvar(7, it['guid'])
    return bytes(b)

def _rewards_pb(items, src=0, seq=0):
    b = bytearray()
    for it in (items or []):
        b += _pblen(1, _common_item_pb(it))
    b += _pbvar(2, src)
    b += _pbvar(3, seq)
    return bytes(b)


def _pb_fields(data):
    """最小 protobuf 线解析器：按顺序产出 (tag, wt, val_or_bytes)，用于手写 proto 编解码。"""
    out = []
    i, n = 0, len(data)
    while i < n:
        key, i = pbcodec._read_varint(data, i)
        tag, wt = key >> 3, key & 7
        if wt == 0:
            v, i = pbcodec._read_varint(data, i)
            out.append((tag, wt, v))
        elif wt == 1:
            out.append((tag, wt, data[i:i + 8])); i += 8
        elif wt == 2:
            ln, i = pbcodec._read_varint(data, i)
            out.append((tag, wt, data[i:i + ln])); i += ln
        elif wt == 5:
            out.append((tag, wt, data[i:i + 4])); i += 4
        else:
            break
    return out


# 对齐 LurukaPS handlers/world-objects.js:27-47：采集资源 -> 最终掉落表 id
_COLLECTION_FINAL_DROPS = {
    650010: 44001, 650020: 44003, 650030: 44004,
    650170: 41091, 650180: 41092, 650190: 41001,
    650270: 43012, 650290: 43001, 650291: 43001,
    650310: 43004, 650320: 43005, 650340: 43002,
    650560: 42091, 650890: 41093, 650910: 44002,
    651004: 41095, 651006: 41094, 651013: 43011, 651014: 43011,
}
_WM_IDX = {}
_SP_IDX = None
_COL_BY_SP = None
_DROP_BY_ID = None


def _ensure_drop_indexes(map_id):
    global _SP_IDX, _COL_BY_SP, _DROP_BY_ID
    if _SP_IDX is None:
        _SP_IDX = {int(r['id']): r for r in table('world_spawner') if r.get('id')}
        _COL_BY_SP = {}
        for c in table('world_collecting'):
            for sid in str(c.get('spawnerId') or '').split('|'):
                if sid.strip().isdigit():
                    _COL_BY_SP.setdefault(int(sid.strip()), []).append(c)
        _DROP_BY_ID = {}
        for d in table('drop'):
            did = int(d.get('dropId') or 0)
            if did:
                _DROP_BY_ID.setdefault(did, []).append(d)
    mid = int(map_id or 100)
    if mid not in _WM_IDX:
        _WM_IDX[mid] = {int(r['id']): r for r in table('worldmap_%d' % mid) if r.get('id')}


def _roll_drop_pool(drop_id, _depth=0, _stack=()):
    """[R17] 对齐 LurukaPS world-objects.js:drops：支持 dropGroupId 权重抽取与 type=27 嵌套掉落池递归展开。"""
    did = int(drop_id or 0)
    if did <= 0 or _depth > 8 or did in _stack or did not in _DROP_BY_ID:
        return []
    import random as _rnd
    groups = {}
    for dr in _DROP_BY_ID[did]:
        gid = int(dr.get('dropGroupId') or 0)
        groups.setdefault(gid, []).append(dr)
    out = []
    next_stack = _stack + (did,)
    for gid in sorted(groups.keys()):
        choices = groups[gid]
        weights = [max(0, int(r.get('weight') or 0)) for r in choices]
        total = sum(weights)
        if total <= 0:
            continue
        draw = _rnd.randrange(total)
        sel = choices[-1]
        for r, w in zip(choices, weights):
            draw -= w
            if draw < 0:
                sel = r
                break
        t = int(sel.get('type') or 0)
        iid = int(sel.get('itemId') or 0)
        mn = max(0, int(sel.get('minValue') or 0))
        mx = max(mn, int(sel.get('maxValue') or mn))
        cnt = _rnd.randint(mn, mx) if mx > mn else mn
        if t == 0 or iid <= 0 or cnt <= 0:
            continue
        if t == 27:  # 嵌套掉落池
            for _ in range(min(cnt, 16)):
                out.extend(_roll_drop_pool(iid, _depth + 1, next_stack))
        elif t in (3, 10):  # 3=common_item, 10=currency（跳过未实例化的 33 装备配方）
            out.append({'itemtype': t, 'itemid': iid, 'itemnum': cnt})
    merged = {}
    for r in out:
        key = (r['itemtype'], r['itemid'])
        if key in merged:
            merged[key]['itemnum'] += r['itemnum']
        else:
            merged[key] = dict(r)
    return list(merged.values())


_BP_BY_ID = None
_PET_PUZZLE_BP_PATHS = None


def _ensure_blueprint_indexes():
    global _BP_BY_ID, _PET_PUZZLE_BP_PATHS
    if _BP_BY_ID is None:
        _BP_BY_ID = {int(r['id']): r for r in table('world_blueprint') if isinstance(r, dict) and r.get('id') is not None}
    if _PET_PUZZLE_BP_PATHS is None:
        _PET_PUZZLE_BP_PATHS = set()
        p_path = os.path.join(ROOT, 'refs', 'LurukaPS-main', 'configs', 'pet-puzzle-rules.json')
        if os.path.exists(p_path):
            try:
                with open(p_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                for b in (data.get('blueprints') or []):
                    if isinstance(b, dict) and b.get('path'):
                        _PET_PUZZLE_BP_PATHS.add(str(b['path']).strip().lower())
            except Exception:
                pass


def _is_pet_puzzle_obj(row, sp):
    _ensure_blueprint_indexes()
    bp_id = int((row or {}).get('blueprint') or 0) or int((sp or {}).get('blueprint') or 0)
    bp = _BP_BY_ID.get(bp_id) if bp_id else None
    path = str((bp or {}).get('path') or '').strip().lower()
    if path and path in _PET_PUZZLE_BP_PATHS:
        return True
    ot = int((sp or {}).get('objectType') or 0)
    return ot in (18, 161, 162, 163)


def _is_chest_or_switch_obj(row, sp):
    _ensure_blueprint_indexes()
    ot = int((sp or {}).get('objectType') or 0)
    if ot in (32, 34, 35, 81):
        return True
    bp_id = int((row or {}).get('blueprint') or 0) or int((sp or {}).get('blueprint') or 0)
    bp = _BP_BY_ID.get(bp_id) if bp_id else None
    path = str((bp or {}).get('path') or '').strip().lower()
    return 'treasure_chest' in path


def _sanitize_state_data(sd, depth=0):
    if not isinstance(sd, dict) or depth >= 8:
        return {}
    out = {}
    if sd.get('step') is not None:
        out['step'] = max(0, int(sd['step']))
    if sd.get('cur_hp') is not None:
        out['cur_hp'] = max(0, int(sd['cur_hp']))
    if 'complete' in sd and sd.get('complete') is not None:
        out['complete'] = bool(sd['complete'])
    ch = sd.get('children')
    if isinstance(ch, list) and ch:
        out['children'] = [_sanitize_state_data(c, depth + 1) for c in ch[:64] if isinstance(c, dict)]
    return out


def _parse_row_pos_cm(row):
    try:
        v = [float(x) for x in str((row or {}).get('position') or '').split('|')]
        if len(v) >= 3:
            return {'x': int(round(v[0] * 100)), 'y': int(round(v[1] * 100)), 'z': int(round(v[2] * 100))}
    except Exception:
        pass
    return None


def _to_wire_world_obj(record, zigzag_pos=False):
    wire = {'obj_id': int(record['obj_id'])}
    if 'active' in record and record['active'] is not None:
        wire['active'] = bool(record['active'])
    if 'complete' in record and record['complete'] is not None:
        wire['complete'] = bool(record['complete'])
    if record.get('time'):
        wire['time'] = int(record['time'])
    if record.get('last_reward_step'):
        wire['last_reward_step'] = int(record['last_reward_step'])
    if isinstance(record.get('state_data'), dict) and record['state_data']:
        wire['state_data'] = _sanitize_state_data(record['state_data'])
    pos = record.get('pos')
    if isinstance(pos, dict) and all(k in pos for k in ('x', 'y', 'z')):
        if zigzag_pos:
            wire['pos'] = {k: pbcodec._zz(int(pos[k])) for k in ('x', 'y', 'z')}
        else:
            wire['pos'] = {k: int(pos[k]) for k in ('x', 'y', 'z')}
    return wire


def saved_world_objs_for_map(ws, map_id=100, zigzag_pos=False):
    """[R26] 返回当前地图已持久化的世界对象状态列表（用于进图 9103 同步已开宝箱/解谜/破坏物）。"""
    if not isinstance(ws, dict):
        return []
    records = ws.get('world_objects') or {}
    prefix = '%d:' % int(map_id or 100)
    out = []
    for k, rec in records.items():
        if not str(k).startswith(prefix) or not isinstance(rec, dict) or not rec.get('obj_id'):
            continue
        out.append(_to_wire_world_obj(rec, zigzag_pos=zigzag_pos))
    return out


def resolve_world_obj_drops(map_id, obj_id):
    """[R13/R17] 按 worldmap_<map>.statusReward -> drop(含 type=27 嵌套) -> resourceId -> world_collecting 计算 9133 真实掉落。"""
    try:
        _ensure_drop_indexes(map_id)
        row = _WM_IDX.get(int(map_id or 100), {}).get(int(obj_id or 0))
        if not row:
            return [], []
        spid = int(row.get('spawnerId') or 0)
        sp = _SP_IDX.get(spid) or {}
        res_id = int(sp.get('resourceId') or 0)
        rewards = []
        drop_ids = []
        # 1) 宝箱/奇波解谜/大世界机关的主掉落字段：worldmap_<map>.statusReward（对齐 world-objects.js:261）
        sr_raw = str(row.get('statusReward') or '').strip()
        if sr_raw:
            sr_ids = [int(x) for x in sr_raw.split('|') if x.strip().isdigit() and int(x) > 0]
            if sr_ids:
                did = sr_ids[-1]
                rolled = _roll_drop_pool(did)
                if rolled:
                    drop_ids.append(did)
                    rewards.extend(rolled)
        # 2) 采集物最终掉落映射：resourceId -> drop 表（如 650560 -> 42091）
        if not rewards:
            did = _COLLECTION_FINAL_DROPS.get(res_id) or int(row.get('dropId') or sp.get('dropId') or 0)
            if did and did in _DROP_BY_ID:
                rolled = _roll_drop_pool(did)
                if rolled:
                    drop_ids.append(did)
                    rewards.extend(rolled)
        # 3) 其次匹配 world_collecting（如 sp=11420 -> 314002）
        if not rewards and spid in _COL_BY_SP:
            for c in _COL_BY_SP[spid]:
                iid = int(c.get('itemId') or 0)
                itype = int(c.get('itemType') or 3)
                if iid > 0:
                    rewards.append({'itemtype': itype, 'itemid': iid, 'itemnum': 1})
        # 4) 宝箱/可破坏物/解谜保底（修正 itemtype=10 货币 尤尼 id=2，原 itemtype=1 为英雄无效；
        #    [R26] 跳过纯锁链开关 OT=81 无 statusReward 的对象，避免给无奖励开关发空气奖励）
        if not rewards and int(sp.get('objectType') or 0) in (12, 18, 30, 32, 34, 35, 101, 161, 162, 163):
            rewards.append({'itemtype': 10, 'itemid': 2, 'itemnum': 100})
        return rewards, drop_ids
    except Exception:
        return [], []


def world_obj_interact_rsp(req_body, map_id=100, ws=None, out_sync_objs=None, zigzag_pos=False):
    """[R12/R13/R16/R26] 按 WorldMap.proto:670-694 与 LurukaPS world-objects.js:230-470 实现 SCWorldMapObjInteract（9133）。

    [R26] 关键修复（解决击杀周围怪解锁的宝箱互动后卡在原地无法开启/多阶段谜题状态不同步）：
      1) schema.py 已补齐 WorldObj.StateData，不再静默剥离 tag 7 state_data；
      2) 严禁在客户端发 complete=False（如第 1 阶段解封/解谜）时强行覆盖 wobj['complete']=True；
      3) 维护 ws['world_objects']['map:oid'] 每对象状态与 claims 去重，支持宝箱/谜题两阶段交互与采集物多段采集；
      4) 完成宝箱（OT=32/34/35/81, keepOnComplete=0）、破坏物（OT=12, keepOnComplete=0）、谜题（OT=18/161/162/163）时
         正确计算 active=bool(row.keepOnComplete) 并通过 out_sync_objs 前置推送 9103(cmd=2) 触发客户端 SetStateComplete。
    """
    _ensure_drop_indexes(map_id)
    _ensure_blueprint_indexes()
    now_ts = int(time.time())
    wm = _WM_IDX.get(int(map_id or 100), {})
    records = ws.setdefault('world_objects', {}) if isinstance(ws, dict) else {}

    rsp_all = bytearray()
    n_objs = 0
    all_rewards = []
    interacted_obj_ids = []
    for tag, wt, val in _pb_fields(req_body or b''):
        if tag != 1 or wt != 2:
            continue
        n_objs += 1
        obj_raw = b''
        pos_raw = b''
        itype = 0
        ttype = 0
        obj_id = 0
        for st, swt, sval in _pb_fields(val):
            if st == 1 and swt == 2:
                obj_raw = sval
            elif st == 2 and swt == 2:
                pos_raw = sval
            elif st == 3 and swt == 0:
                itype = int(sval)
            elif st == 5 and swt == 0:
                ttype = int(sval)

        rwds = []
        drop_ids = []
        if obj_raw:
            try:
                wobj = pbcodec.decode('protocal.cs.WorldObj', obj_raw)
                if isinstance(wobj, dict) and wobj.get('obj_id'):
                    obj_id = int(wobj['obj_id'])
                    interacted_obj_ids.append(obj_id)
                    row = wm.get(obj_id) or {}
                    spid = int(row.get('spawnerId') or 0)
                    sp = _SP_IDX.get(spid) or {}
                    ot = int(sp.get('objectType') or 0)
                    is_tp = bool(teleporter_for_obj(obj_id, map_id))
                    is_puzzle = _is_pet_puzzle_obj(row, sp)
                    is_chest_sw = _is_chest_or_switch_obj(row, sp)
                    is_two_stage = is_puzzle or is_chest_sw

                    key = '%d:%d' % (int(map_id or 100), obj_id)
                    old = records.get(key) or {
                        'obj_id': obj_id,
                        'complete': bool(int(row.get('initialCompleteState') or 0)),
                        'last_reward_step': 0,
                        'state_data': {'step': 0, 'complete': False},
                        'claims': {},
                    }
                    old_complete = bool(old.get('complete'))
                    old_active = old.get('active', True)
                    old_sd = _sanitize_state_data(old.get('state_data'))
                    old_step = int(old_sd.get('step') or 0)

                    incoming_sd = _sanitize_state_data(wobj.get('state_data'))
                    step = int(incoming_sd.get('step') if 'step' in incoming_sd else old_step)
                    full = bool(wobj.get('complete'))
                    stage = bool(incoming_sd.get('complete'))
                    stage_advanced = step > old_step

                    # 合并 state_data（完整保留 step / complete / cur_hp / children）
                    merged_sd = dict(old_sd)
                    merged_sd.update(incoming_sd)
                    if is_puzzle and 'children' not in incoming_sd:
                        merged_sd.pop('children', None)

                    # [R26] 严禁在客户端未完成(full=False)时强行置 complete=True！
                    #   仅传送点在交互时直接激活完成；其余多阶段宝箱/谜题/采集物严格尊重 old_complete | full。
                    new_complete = True if is_tp else (old_complete or full)

                    # 计算 active：传送点恒为 True；宝箱/谜题/破坏物/星灵目(OT=37)完成时按 keepOnComplete 决定是否退场
                    keep_on_complete = bool(int(row.get('keepOnComplete') or 0))
                    if is_tp:
                        new_active = True
                    elif new_complete and (is_two_stage or ot in (12, 37)):
                        new_active = keep_on_complete
                    else:
                        new_active = old_active

                    # 解析奖励并按阶段去重发放
                    sr_raw = str(row.get('statusReward') or '').strip()
                    drops = [int(x) for x in sr_raw.split('|') if x.strip().isdigit() and int(x) > 0]
                    claims = dict(old.get('claims') or {})
                    astraxiom_presentation = False
                    # 两阶段宝箱/谜题：单掉落只在 full=True（真正开箱）发放；多段 statusReward 允许中间段发放
                    claim = full or ((not is_two_stage) and stage) or (is_two_stage and stage and len(drops) > 1 and 0 < step < len(drops))

                    if drops:
                        if claim and not old_complete:
                            idx = (len(drops) - 1) if full else max(0, min(len(drops) - 1, step - 1))
                            dkey = 'drop:%d' % idx
                            if not claims.get(dkey):
                                did = drops[idx]
                                rolled = _roll_drop_pool(did)
                                if rolled:
                                    drop_ids = [did]
                                    rwds = rolled
                                elif ot in (18, 32, 34, 35, 161, 162, 163):
                                    rwds = [{'itemtype': 10, 'itemid': 2, 'itemnum': 100}]
                                claims[dkey] = True
                            if full:
                                claims['complete'] = True
                    elif ot == 37 and full and not old_complete and not claims.get('complete'):
                        # [R27] 星灵目/神瞳拾取（对齐 world-objects.js:348-370）：发星灵目入包，9133 奖励列表留空由原生飘字表现
                        import world_interact_sys as _wis
                        _oc = _wis.oculus_item_for_map(map_id)
                        if _oc:
                            rwds = [_oc]
                            claims['complete'] = True
                            astraxiom_presentation = True
                    else:
                        # 采集物/普通拾取（无 statusReward）
                        res_id = int(sp.get('resourceId') or 0)
                        is_collect = (res_id in _COLLECTION_FINAL_DROPS) or (spid in _COL_BY_SP)
                        stage_key = 'step:%d' % step
                        if is_collect:
                            if not full and (stage or stage_advanced) and not claims.get(stage_key):
                                rwds, drop_ids = resolve_world_obj_drops(map_id, obj_id)
                                claims[stage_key] = True
                            elif full and not claims.get('complete'):
                                rwds, drop_ids = resolve_world_obj_drops(map_id, obj_id)
                                claims['complete'] = True
                        elif claim and not old_complete and not claims.get('complete' if full else stage_key):
                            rwds, drop_ids = resolve_world_obj_drops(map_id, obj_id)
                            claims['complete' if full else stage_key] = True

                    row_pos = _parse_row_pos_cm(row)
                    rec_pos = row_pos or (wobj.get('pos') if isinstance(wobj.get('pos'), dict) else old.get('pos'))
                    record = {
                        'obj_id': obj_id,
                        'active': bool(new_active),
                        'complete': bool(new_complete),
                        'time': int(old.get('time') or now_ts) if old_complete else now_ts,
                        'last_reward_step': max(int(old.get('last_reward_step') or 0), step),
                        'state_data': merged_sd,
                        'claims': claims,
                    }
                    if rec_pos:
                        record['pos'] = rec_pos
                    records[key] = record
                    if isinstance(ws, dict) and new_complete:
                        ws.setdefault('interacted_objs', set()).add(obj_id)

                    # 回包中的 WorldObj 保持原客户端坐标格式（不二次 ZigZag），完整携带 state_data
                    rsp_wobj = dict(wobj)
                    rsp_wobj['obj_id'] = obj_id
                    rsp_wobj['active'] = bool(new_active)
                    rsp_wobj['complete'] = bool(new_complete)
                    rsp_wobj['time'] = record['time']
                    rsp_wobj['last_reward_step'] = record['last_reward_step']
                    if merged_sd:
                        rsp_wobj['state_data'] = merged_sd
                    obj_raw = pbcodec.encode('protocal.cs.WorldObj', rsp_wobj)

                    # [R26/R27] 完成状态或可见性变化时，通知 9103(cmd=2) 同步客户端 ServerMap 与 MapObjSyncComponent
                    if out_sync_objs is not None and not is_tp:
                        if (new_complete and not old_complete) or (new_active != old_active):
                            if is_two_stage or (ot in (12, 37) and not keep_on_complete):
                                out_sync_objs.append(_to_wire_world_obj(record, zigzag_pos=zigzag_pos))
            except Exception as _e9133:
                print('[content] 9133 状态机解析异常 obj=%s: %s' % (obj_id, str(_e9133)[:80]), flush=True)
        all_rewards.extend(rwds)
        entry = bytearray()
        if obj_raw:
            entry += _pblen(1, obj_raw)
        if pos_raw:
            entry += _pblen(2, pos_raw)
        entry += _pblen(3, _rewards_pb([] if astraxiom_presentation else rwds, src=0))
        for did in drop_ids:
            entry += _pbvar(4, did)
        entry += _pbvar(5, itype)
        entry += _pbvar(6, ttype)
        rsp_all += _pblen(1, bytes(entry))
    return bytes(rsp_all), n_objs, all_rewards, interacted_obj_ids

def mail_view_pb(m, now=None):
    """MailView：1 mail_id / 2 create_time / 3 sender_id / 4 template_id /
       6 title / 7 content / 8 reward(Rewards) / 9 visible_time / 10 expire_time"""
    now = int(now or time.time())
    b = bytearray()
    b += _pbvar(1, m.get('id') or 1)
    b += _pbvar(2, m.get('create_time') or now)
    b += _pblen(3, (m.get('sender') or 'GM').encode('utf-8'))
    b += _pbvar(4, m.get('template_id') or 1)
    b += _pblen(6, (m.get('title') or 'GM 邮件').encode('utf-8'))
    b += _pblen(7, (m.get('content') or '').encode('utf-8'))
    b += _pblen(8, _rewards_pb(m.get('items')))
    b += _pbvar(9, 0)
    b += _pbvar(10, m.get('expire_time') or (now + 30 * 86400))
    return bytes(b)

def sc_list_mails_pb(mails, version=1, now=None):
    """SCListMails：1 repeated MailView / 4 mailbox_version / 5 summary"""
    b = bytearray()
    for m in mails:
        b += _pblen(1, mail_view_pb(m, now))
    b += _pbvar(4, version)
    summ = bytearray()
    summ += _pbvar(1, len(mails))                       # total_visible_count
    summ += _pbvar(2, len(mails))                       # unread_count
    summ += _pbvar(4, version)                          # mailbox_version
    summ += _pbvar(5, len(mails))                       # unclaimed_reward_mail_count
    b += _pblen(5, bytes(summ))
    return bytes(b)

def sc_mailbox_summary_pb(count, version=1):
    summ = bytearray()
    summ += _pbvar(1, count) + _pbvar(2, count) + _pbvar(4, version) + _pbvar(5, count)
    return _pblen(1, bytes(summ))


def home_sync_rich(ws=None):
    """按真表构造一份接近官服体量的 SCHomeSync（[R27] 合并已建造的大世界 build_type=55 采集设施）。"""
    builds = []
    try:
        for r in table("home_building")[:int(os.environ.get("AZUR_HOME_BUILDS", "16") or 0)]:  # 默认 16 栋，约 272 字节
            builds.append({"build_id": int(r.get("id") or 0),
                           "total_num": 1, "used_num": 1, "unlock": True})
    except Exception:
        pass
    home_builds = []
    if isinstance(ws, dict) and ws.get("world_collections"):
        try:
            import world_interact_sys as _wis
            home_builds.extend(_wis.world_collection_home_builds(ws))
        except Exception:
            pass
    _hname = b"Home"
    if isinstance(ws, dict) and isinstance(ws.get("profile"), dict) and ws["profile"].get("home_name"):
        _hn = ws["profile"]["home_name"]
        _hname = _hn.encode("utf-8") if isinstance(_hn, str) else bytes(_hn)
    out = {
        "home_lv": 1,
        "home_name": _hname,
        "builds": builds,
        "home_builds": home_builds,
        "buff_builds": [],
        "shortcut_bars": [],
        "formula": [],
        "wishlist": [],
        "tree": {"stage": 1, "process": 0, "is_new": True},
        "home_hub": {},
        "technology": {"level": 1, "point": 0, "totalPoint": 0},
        "home_level_new_base": {"level": 1, "exp": 0},
    }
    return out

def pet_info_sync(pet_count=12, gene_count=12):
    """SCPetInfoSync：用 pet.json + pet_dna.json 造真实宠物列表（真服 1877~2532B）"""
    pets_rows = table('pet')
    genes = [int(r.get('id') or 0) for r in table('pet_dna') if r.get('id')]
    out = []
    for i, row in enumerate(pets_rows[:pet_count]):
        cid = int(row.get('id') or 0)
        out.append({
            'guid': 3000 + i,
            'config_id': cid,
            'lv': 1,
            'exp': 0,
            'rank': 1,
            'feature': 0,
            'vitality': 100,
            'vitality_time': 0,
            'is_lock': False,
            'gene_state': 1 if gene_count else 0,
            # [FIX-9] PetSkillInfo 字段名对齐 proto：skill_id / skill_lv / skill_slot / type
            #   原代码 'level' 是错的（应为 skill_lv），且缺 skill_slot
            #   petState.lua:712  v.skill_slot >= petNormalSkill[1]  → skill_slot 为 nil 会崩
            'inherent_skills': [{'skill_id': 1000 + k, 'skill_lv': 1, 'skill_slot': k + 1, 'type': 0}
                                for k in range(4)],
            'comprehension': [],
            'gene_infos': [{'pos': k, 'gene_id': g, 'gene_lv': 1}
                           for k, g in enumerate(genes[:gene_count])],
        })
    return {'pet_infos': {'pets': out}, 'free_reward_num': 0, 'last_free_time': 0}


# ===== [R15] 真实初始奇波（对齐 LurukaPS pets.js / skills.js / battle.js）=====
STARTER_PET_IDS = (500022, 500026, 500001, 500004, 500006, 500023, 500025)
STARTER_PET_NAMES = {
    500022: u'\u971c\u5203\u72fc',       # 霜刃狼（可骑乘）
    500026: u'\u78a7\u7fbd\u7075\u9f99', # 碧羽灵龙（可骑乘）
    500001: u'\u8fc5\u72fc',             # 迅狼
    500004: u'\u6c50\u7075\u5076',       # 汐灵偶
    500006: u'\u706b\u7075\u5076',       # 火灵偶
    500023: u'\u82d7\u9e21',             # 苗鸡（可骑乘）
    500025: u'\u62c9\u52a0\u91ce\u732a', # 拉加野猪（可骑乘）
}
_PET_SKILL_IDS = None
_PET_BY_ID = None
_MOUNT_IDS = None


def _pet_initial_skills(pet_row):
    """对齐 LurukaPS skills.js:initialPetSkills：只下发 skill.json 中真实存在的技能，避免 skillTpl.lua:30 nil。"""
    global _PET_SKILL_IDS
    if _PET_SKILL_IDS is None:
        _PET_SKILL_IDS = {int(r['id']) for r in table('skill') if isinstance(r, dict) and r.get('id') is not None}
    slots = {}

    def _add(slot, sid):
        slot, sid = int(slot), int(sid)
        if slot > 0 and sid > 0 and slot not in slots and sid in _PET_SKILL_IDS:
            slots[slot] = {'skill_id': sid, 'skill_lv': 1, 'skill_slot': slot, 'type': 1}

    for tok in str(pet_row.get('breakSkillList') or '').split('|'):
        if '#' in tok:
            try:
                a, b = tok.split('#', 1)
                _add(int(a), int(b))
            except Exception:
                pass
    for field in ('signatureSkillList', 'skillList', 'normalAttackList'):
        raw = str(pet_row.get(field) or '').strip()
        if not raw:
            continue
        choices = []
        for tok in raw.split('|'):
            parts = [p.strip() for p in tok.split('#') if p.strip()]
            if len(parts) == 3:
                try:
                    sl, sid, w = int(parts[0]), int(parts[1]), int(parts[2])
                    if sl > 0 and sid > 0 and w > 0:
                        choices.append((sl, sid, w))
                except Exception:
                    pass
        if field == 'signatureSkillList':
            selected = choices[:1]
        elif field == 'skillList':
            selected = choices[:int(pet_row.get('skillListCount') or 0)]
        else:
            seen = {}
            for item in reversed(choices):
                if item[0] not in seen:
                    seen[item[0]] = item
            selected = list(seen.values())
        for idx, (sl, sid, _w) in enumerate(selected):
            slot = 206 if field == 'signatureSkillList' else (idx + 1 if field == 'skillList' else sl)
            _add(slot, sid)
    return list(slots.values())


def _pet_initial_comprehension(level=5):
    """按 pet_learningenum + pet_talent_upgrade 生成 6 维初始资质（对齐 pet-comprehension.js）。"""
    upgrades = {}
    for r in table('pet_talent_upgrade'):
        if isinstance(r, dict) and r.get('attrId') is not None and r.get('level') is not None:
            upgrades[(int(r['attrId']), int(r['level']))] = r
    out = []
    for row in table('pet_learningenum'):
        aid = int(row.get('attributeEnum') or 0)
        if not aid:
            continue
        u = upgrades.get((aid, int(level))) or upgrades.get((aid, 3)) or {}
        ia = int(u.get('InterA') or 100)
        ib = int(u.get('InterB') or ia)
        val = (ia + ib) // 2
        out.append({
            'attr_id': aid,
            'value': val,
            'level': int(level),
            'cur_exp': 0,
            'init_level': int(level),
        })
    return out


def starter_pets(pid, conf_ids=None, lv=None):
    """构造一组可直接用于编队、大世界跟宠、奇波技能与坐骑测试的真实奇波列表。"""
    global _PET_BY_ID, _MOUNT_IDS, _TV_IDX
    if _PET_BY_ID is None:
        _PET_BY_ID = {int(r['id']): r for r in table('pet') if isinstance(r, dict) and r.get('id') is not None}
    if _MOUNT_IDS is None:
        _MOUNT_IDS = {int(r['id']) for r in table('mount') if isinstance(r, dict) and r.get('id') is not None}
    if _TV_IDX is None:
        _TV_IDX = {int(r['id']): r for r in table('template_value') if isinstance(r, dict) and r.get('id') is not None}
    if lv is None:
        try:
            _pjson = load_json('player.json', {}) or {}
            lv = int(_pjson.get('hero_lv') or os.environ.get('AZUR_HERO_LV') or 1)
        except Exception:
            lv = 1
    lv = max(1, min(int(lv), 80))
    if (5001000 + lv) not in _TV_IDX:
        lv = 1
    ids = list(conf_ids) if conf_ids else list(STARTER_PET_IDS)
    pid_u32 = int(pid) & 0xFFFFFFFF
    out = []
    for idx, cid in enumerate(ids):
        cid = int(cid)
        cfg = _PET_BY_ID.get(cid)
        if not cfg or cid not in _TV_IDX:
            continue
        # 对齐 LurukaPS pet-guid.js: ((2 << 56) | (index << 32) | ownerId)
        guid = (2 << 56) | ((idx + 1) << 32) | pid_u32
        name = STARTER_PET_NAMES.get(cid) or (u'\u5947\u6ce2%d' % (idx + 1))
        # [R15] 4 只可骑乘奇波预置到坐骑轮盘 1~4 号位，便于直接测试骑乘与切坐骑
        _rpos = {500022: 1, 500026: 2, 500023: 3, 500025: 4}.get(cid, 0)
        pet = {
            'guid': guid,
            'pet_name': name.encode('utf-8'),
            'config_id': cid,
            'feature': 1,
            'color': 0,
            'comprehension': _pet_initial_comprehension(level=5),
            'inherent_skills': _pet_initial_skills(cfg),
            'lv': lv,
            'rank': 1,
            'exp': 0,
            'base_lv': 1,
            'favor_lv': 1,
            'favor_val': 0,
            'is_lock': False,
            'box_id': 101 + idx,
            'type': 1,
            'satiety_val': 100,
            'vitality': 100,
            'vitality_time': 0,
            'hero_id': 0,
            'roulette_pos': _rpos,
            'grade': 3500,
            'gene_state': 0,
            'gene_infos': [],
        }
        if cid in _MOUNT_IDS:
            pet['speed'] = 100
        out.append(pet)
    return out


def pet_sync_payload(pets, del_guids=None):
    """构造 6517 SCPetInfoSync 载荷（含图鉴 record_pets 及 [R28] 放生/消耗的 del_guids）。"""
    pets = list(pets or [])
    pinfo = {'pets': pets}
    if del_guids:
        pinfo['guid'] = [int(g) for g in del_guids if int(g or 0) > 0]
    return {
        'pet_infos': pinfo,
        'free_reward_num': 0,
        'last_free_time': 0,
        'record_pets': sorted({int(p.get('config_id') or 0) for p in pets if p.get('config_id')}),
    }


def pet_box_sync(boxes=None):
    """构造 6547 CSPetBoxInfoSync 载荷（支持动态多小屋与改名）。"""
    if not boxes:
        boxes = [{'id': 1, 'box_name': u'\u5947\u6ce2\u5c0f\u5c4b1'.encode('utf-8')}]
    return {'box_infos': list(boxes)}


def pet_attr_sync_one(pet, hero_attr_map=None):
    """构造单只奇波的 10006 SCHeroAttrInfoSync（type=2，module_type=4/5/12，对齐 LurukaPS battle.js:309-428）。"""
    global _TV_IDX
    if _TV_IDX is None:
        _TV_IDX = {int(r['id']): r for r in table('template_value') if isinstance(r, dict) and r.get('id') is not None}
    cid = int(pet.get('config_id') or 0)
    lv = max(1, int(pet.get('lv') or 1))
    brow = _TV_IDX.get(cid)
    grow = _TV_IDX.get(5001000 + lv) or _TV_IDX.get(5001001)
    attrs = {}
    if brow and grow:
        base = _parse_attr_pairs(brow.get('baseAttribute'))
        factors = _parse_attr_pairs(grow.get('baseAttribute'))
        for aid, bv in base.items():
            if aid in factors:
                attrs[aid] = bv * factors[aid]
        hobby_row = next((r for r in table('pet_hobby') if int(r.get('id') or 0) == int(pet.get('feature') or 1)), None)
        hobby = _parse_attr_pairs(hobby_row.get('baseAttribute')) if hobby_row else {}
        bi_map = {int(r.get('attrVal') or 0): r for r in table('battle_info') if isinstance(r, dict) and r.get('attrVal')}
        comp_map = {int(c.get('attr_id') or 0): float(c.get('value') or 100) for c in (pet.get('comprehension') or [])}
        for row in table('pet_learningenum'):
            aid = int(row.get('attributeEnum') or 0)
            if not aid:
                continue
            n = float(attrs.get(aid, 0.0))
            apt = comp_map.get(aid, 100.0)
            is_ratio = int((bi_map.get(aid) or {}).get('isRatio') or 0) == 1
            if is_ratio:
                attrs[aid] = n + float(hobby.get(aid, 0.0)) + apt
            else:
                attrs[aid] = ((n * float(hobby.get(aid, 100.0))) / 100.0) * apt / 100.0
        for aid, sval in pet_soul_attributes(pet).items():
            attrs[aid] = float(attrs.get(aid, 0.0)) + float(sval) * (10000.0 if aid in SPECIAL_ATTR_IDS else 1.0)
        if hero_attr_map:
            favor = next((r for r in table('pet_favorability')
                          if int(r.get('level') or 0) == int(pet.get('favor_lv') or 1)), None)
            if favor:
                eff = int(favor.get('levelEffect') or 0)
                groups = {}
                for r in bi_map.values():
                    ag = str(r.get('attrGroup') or '').strip()
                    if '|' in ag:
                        try:
                            gid, gidx = [int(x) for x in ag.split('|', 1)]
                            groups.setdefault(gid, [0, 0, 0])
                            if 1 <= gidx <= 3:
                                groups[gid][gidx - 1] = int(r['attrVal'])
                        except Exception:
                            pass
                inh_rows = table('pet_attributeinheritance')
                inh_by_av = {int(r.get('attrVal') or 0): r for r in inh_rows if isinstance(r, dict)}
                for r in inh_rows:
                    av = int(r.get('attrVal') or 0)
                    pav = int(r.get('petAttrVal') or 0)
                    if not av or not pav:
                        continue
                    gids = groups.get(av)
                    if gids and gids[0] != av:
                        continue
                    aid0 = gids[0] if gids else av
                    pct_id = gids[1] if gids and len(gids) > 1 else 0
                    ext_id = gids[2] if gids and len(gids) > 2 else 0
                    scale = 10000.0 if aid0 in SPECIAL_ATTR_IDS else 1.0
                    raw = (float(hero_attr_map.get(aid0, 0)) * (1.0 + float(hero_attr_map.get(pct_id, 0)) / 10000.0)
                           + float(hero_attr_map.get(ext_id, 0)))
                    disp = int(raw // scale) if aid0 == 5 else int(round(raw / scale))
                    ext_adj = int((inh_by_av.get(ext_id) or {}).get('adjustment') or 0)
                    adj = int(r.get('adjustment') or 0)
                    inh = int(((disp + adj + ext_adj) * eff) // 10000) * (10000 if pav in SPECIAL_ATTR_IDS else 1)
                    attrs[pav] = float(attrs.get(pav, 0.0)) + inh
    else:
        attrs = {1: 500 * 10000, 3: 200 * 10000, 5: 10000 * 10000, 6: 100, 35: 55000, 36: 13000}

    def _zz64(n):
        n = int(n)
        return ((n << 1) ^ (n >> 63)) & 0xFFFFFFFFFFFFFFFF

    mod4_attrs = [{'attr_id': int(k), 'attr_val': _zz64(int(v))} for k, v in sorted(attrs.items())]
    modules = [
        {
            'module_type': 4,
            'sub_modules': [{
                'sub_module_id': 0,
                'attrs': {'attrs': mod4_attrs},
                'skills': {'skills': list(pet.get('inherent_skills') or [])},
            }],
        },
        {
            'module_type': 5,
            'sub_modules': [{'sub_module_id': 0, 'attrs': {'attrs': []}, 'skills': {'skills': []}}],
        },
        {
            'module_type': 12,
            'sub_modules': [{'sub_module_id': 0, 'attrs': {'attrs': []}, 'skills': {'skills': []}}],
        },
    ]
    return {
        'heros': [{
            'hero_guid': int(pet['guid']),
            'hero_conf_id': cid,
            'type': 2,
            'modules': modules,
        }],
    }


def kibo_duel_sync_payload(duel_groups=None, use_slot=1, num_slots=5, pet_slots=8):
    """构造 10740 CSProtoKiboDuelGroupInfoSync (PlayerKiboDuelBase) 载荷。"""
    saved = dict(duel_groups or {})
    groups = []
    for slot in range(1, int(num_slots) + 1):
        if slot in saved:
            groups.append(saved[slot])
        else:
            groups.append({
                'slot': slot,
                'pet_guids': [{'id': 0, 'guid': 0, 'is_trial': False} for _ in range(int(pet_slots))],
                'hero': 0,
                'hero_skills': [],
                'duel_id': 0,
                'index': 0,
            })
    return {
        'use_slot': int(use_slot or 1),
        'groups': groups,
        'records': [],
        'area_infos': [],
        'unlock_skills': [],
    }


# ===== [R16/R19] 道具、货币、坐骑鞍具与大世界传送点目录 =====
STARTER_CURRENCIES = {
    1: 500000,   # 钻石/星辉（镜像 basic_info.diamond）
    2: 5000000,  # 尤尼/金币（镜像 basic_info.gold）
    3: 240,      # 体力
    22: 100,     # 联结力
    101: 10000,  # 奇波徽记
    103: 50000,  # 帕米建筑队票券
    700: 6000,   # 星芒粒子 02~10（全部 9 系角色突破符文装备货币，满上限 6000）
    701: 6000,
    702: 6000,
    703: 6000,
    704: 6000,
    705: 6000,
    706: 6000,
    707: 6000,
    708: 6000,
}

STARTER_BAG_SPECS = (
    (100000, 100),  # 无垢水滴（体力药）
    (306000, 200),  # 红果（坐骑零食袋食物, type=355, satietyScore>0）
    (306001, 200),  # 清月果（坐骑零食袋食物）
    # 10× 角色升级经验结晶
    (400000, 500),  # 微光的星脉结晶
    (400001, 500),  # 清莹的星脉结晶
    (400002, 300),  # 纯澈的星脉结晶
    (400003, 150),  # 纯粹的星脉结晶
    # 10× 奇波升级经验果
    (402000, 500),  # 浅甜星语果
    (402001, 300),  # 微甜星语果
    (402002, 200),  # 清甜星语果
    (402003, 100),  # 甘甜星语果
    # 10× 奇波源脉注能通用材料 + 7 只初始奇波种属源脉材料
    (1720001, 500), (1720002, 300), (1720003, 200), (1720004, 100),
    (2200001, 200), (2200002, 200), (2200003, 200), (2200004, 200),
    (2200012, 200), (2200020, 200), (2200024, 200),
    # 10× 奇波资质果（pet_feed_item type=1）与奇波进化材料
    (1700001, 200), (1700002, 200), (1700003, 200),
    (1700004, 200), (1700005, 200), (1700006, 200),
    (499001, 50),
    # 星结卡与基础采集物
    (1000001, 100), # 普通的星结卡
    (1000002, 100), # 奇特的星结卡
    (1000003, 50),  # 珍贵的星结卡
    (302001, 100),  # 破损的兽皮
    # [R24] 抽卡券（常驻 / 限定角色 / 限定武器）
    (501000, 500),
    (501001, 500),
    (501002, 500),
)

# 狼嚎平原(100004) 默认解锁：主节点 10050（清迷雾）+ 次级传送点 1001454；
# 保留 1001453（狼嚎平原内）及 10051~10054 等其余传送点未解锁，供测试正常激活与清雾。
DEFAULT_UNLOCKED_POINTS = (10001, 10050, 1001454)

_MOUNT_BY_ID = None
_SADDLE_IDS = None
_TELEPORTER_BY_OBJ = None
_TELEPORTER_BY_POINT = None


def starter_currencies():
    return dict(STARTER_CURRENCIES)


def attr_infos_payload(currencies):
    return {
        'attrs': [
            {'attr_id': int(k), 'attr_val': int(v)}
            for k, v in sorted((currencies or {}).items())
            if int(k) > 0
        ]
    }


def equipment_material_specs():
    """[R20] 武器(星器/灵子)精炼与饰品强化所需全部真实材料列表 [(itemid, qty), ...]。"""
    specs = {}
    # 武器通用精炼材料（SOULESSENCE_STAR_ITEM: 2#980001|3#980002|4#980003）及专属 gradeItem
    for tok in str(game_const('SOULESSENCE_STAR_ITEM') or '2#980001|3#980002|4#980003').split('|'):
        parts = [int(x) for x in tok.split('#') if x.strip().isdigit()]
        if len(parts) >= 2 and parts[1] > 0:
            specs[parts[1]] = max(specs.get(parts[1], 0), 50)
    for r in table('soulessence'):
        if isinstance(r, dict):
            gi = int(r.get('gradeItem') or 0)
            if gi > 0:
                specs[gi] = max(specs.get(gi, 0), 50)
    for r in table('soulessence_rank'):
        if isinstance(r, dict):
            for tok in str(r.get('rankUpItem') or '').split('|'):
                parts = [int(x) for x in tok.split('#') if x.strip().isdigit()]
                if len(parts) >= 2 and parts[0] > 0:
                    specs[parts[0]] = max(specs.get(parts[0], 0), 200)
    # 饰品强化材料（accessory_level.item）
    for r in table('accessory_level'):
        if isinstance(r, dict):
            for tok in str(r.get('item') or '').split('|'):
                parts = [int(x) for x in tok.split('#') if x.strip().isdigit()]
                if len(parts) == 3 and parts[0] == 3 and parts[1] > 0:
                    specs[parts[1]] = max(specs.get(parts[1], 0), 300)
    return sorted(specs.items())


def starter_bag_items():
    """基于 common_item 真表构造初始背包道具（含 10× 养成/突破符文/合成素材/星赐碎片/武器饰品养成素材）。"""
    valid_ids = {int(r['id']) for r in table('common_item') if isinstance(r, dict) and r.get('id') is not None}
    qty_by_id = {}
    order = []

    def _seed(cid, num):
        cid = int(cid)
        if cid not in valid_ids or num <= 0:
            return
        if cid not in qty_by_id:
            order.append(cid)
            qty_by_id[cid] = int(num)
        else:
            qty_by_id[cid] = max(qty_by_id[cid], int(num))

    for cid, num in STARTER_BAG_SPECS:
        _seed(cid, num)
    # 角色突破符文(talent_rune.runeItem) + 合成底层素材 + 角色星赐碎片(hero.gradeUpItem)
    for r in table('talent_rune'):
        if isinstance(r, dict) and r.get('runeItem'):
            _seed(int(r['runeItem']), 200)
    for r in table('talent_rune_compose'):
        if isinstance(r, dict):
            for tok in str(r.get('items') or '').split('|'):
                parts = [int(x) for x in tok.split('#') if x.strip().isdigit()]
                if len(parts) == 3 and parts[0] == 3:
                    _seed(parts[1], 300)
    for h in table('hero'):
        if isinstance(h, dict) and int(h.get('isUsable') or 0) == 1:
            for tok in str(h.get('gradeUpItem') or '').split('|'):
                parts = [int(x) for x in tok.split('#') if x.strip().isdigit()]
                if parts:
                    _seed(parts[0], 50)
    # [R20] 武器精炼 & 饰品强化材料
    for cid, num in equipment_material_specs():
        _seed(cid, num)

    items = []
    for guid, cid in enumerate(order, 1):
        items.append({
            'guid': guid,
            'itemid': cid,
            'itemnum': qty_by_id[cid],
            'itemtype': 3,
        })
    return items


def _ensure_mount_tables():
    global _MOUNT_BY_ID, _SADDLE_IDS
    if _MOUNT_BY_ID is None:
        _MOUNT_BY_ID = {int(r['id']): r for r in table('mount') if isinstance(r, dict) and r.get('id') is not None}
    if _SADDLE_IDS is None:
        _SADDLE_IDS = {int(r['id']) for r in table('mount_saddle') if isinstance(r, dict) and r.get('id') is not None}


def mount_can_fly(config_id):
    _ensure_mount_tables()
    row = _MOUNT_BY_ID.get(int(config_id or 0))
    if not row:
        return False
    modes = [int(x) for x in str(row.get('moveType') or '').split('|') if x.strip().isdigit()]
    return any(m in (2, 5, 6) for m in modes)


def mount_default_move_type(config_id):
    """取 mount.json 的 defaultMoveType（如 苗鸡=5 滑翔，霜刃狼/碧羽灵龙=1 陆行），规避 WmpmstDefault 报错。"""
    _ensure_mount_tables()
    row = _MOUNT_BY_ID.get(int(config_id or 0))
    return int(row.get('defaultMoveType') or 1) if row else 1


# ===== [R17] NPC 商店目录与 Shop.proto 手写线编码（避开 proto_index UNRESOLVED_39334）=====
_SHOP_BY_ID = None
_SHOP_SLOT_BY_ID = None
_GOODS_BY_ID = None


def _ensure_shop_tables():
    global _SHOP_BY_ID, _SHOP_SLOT_BY_ID, _GOODS_BY_ID
    if _SHOP_BY_ID is None:
        _SHOP_BY_ID = {int(r['shopId']): r for r in table('shop') if isinstance(r, dict) and r.get('shopId') is not None}
    if _SHOP_SLOT_BY_ID is None:
        _SHOP_SLOT_BY_ID = {int(r['slotId']): r for r in table('shop_slot') if isinstance(r, dict) and r.get('slotId') is not None}
    if _GOODS_BY_ID is None:
        _GOODS_BY_ID = {int(r['goodsId']): r for r in table('goods') if isinstance(r, dict) and r.get('goodsId') is not None}


def _parse_reward_triples(text):
    out = []
    for tok in str(text or '').split('|'):
        tok = tok.strip()
        if not tok:
            continue
        parts = [p.strip() for p in tok.split('#')]
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            it, iid, num = int(parts[0]), int(parts[1]), int(parts[2])
            if it > 0 and iid > 0 and num > 0:
                out.append({'itemtype': it, 'itemid': iid, 'itemnum': num})
    return out


def shop_goods_entry(shop_id, slot_id):
    """查询商店指定货位对应的 goods 行、价格列表与奖励列表。"""
    _ensure_shop_tables()
    shop = _SHOP_BY_ID.get(int(shop_id or 0))
    slot = _SHOP_SLOT_BY_ID.get(int(slot_id or 0))
    if not shop or not slot:
        return None
    goods = _GOODS_BY_ID.get(int(slot.get('slotParam') or 0))
    if not goods:
        return None
    return {
        'shop': shop,
        'slot': slot,
        'goods': goods,
        'costs': _parse_reward_triples(goods.get('costId')),
        'rewards': _parse_reward_triples(goods.get('item')),
    }


def shop_info_pb(shop_id, purchases=None):
    """按 Shop.proto 编码 ShopInfo: 1=shop_id, 2=repeated ShopItem, 4=begin_time, 5=end_time。"""
    _ensure_shop_tables()
    sid = int(shop_id or 0)
    shop = _SHOP_BY_ID.get(sid)
    purchases = purchases or {}
    out = bytearray()
    out += _pbvar(1, sid)
    if shop:
        for tok in str(shop.get('goodsList') or '').split('|'):
            tok = tok.strip()
            if not tok.isdigit():
                continue
            slot_id = int(tok)
            sl = _SHOP_SLOT_BY_ID.get(slot_id)
            if not sl:
                continue
            g = _GOODS_BY_ID.get(int(sl.get('slotParam') or 0))
            if not g:
                continue
            gid = int(g['goodsId'])
            store_num = max(0, int(g.get('goodsNum') or 0))
            bought = int(purchases.get((sid, slot_id), 0))
            item_pb = bytearray()
            item_pb += _pbvar(1, slot_id)
            item_pb += _pbvar(2, gid)
            item_pb += _pbvar(3, store_num)
            if bought:
                item_pb += _pbvar(4, bought)
            out += _pblen(2, bytes(item_pb))
    return bytes(out)


def sc_shop_info_sync_pb(shop_id, purchases=None):
    """编码 6072 SCShopInfoSync: 1=shop_id, 2=shop_info。"""
    sid = int(shop_id or 0)
    return _pbvar(1, sid) + _pblen(2, shop_info_pb(sid, purchases=purchases))


def sc_list_shop_array_pb(shop_ids, purchases=None):
    """编码 6073 SCListShopItemsArray: 1=repeated ShopInfo。"""
    out = bytearray()
    seen = set()
    for sid in (shop_ids or []):
        sid = int(sid or 0)
        if sid <= 0 or sid in seen:
            continue
        seen.add(sid)
        out += _pblen(1, shop_info_pb(sid, purchases=purchases))
    return bytes(out)


# ===== [R18] 坐骑零食袋（6562/6566/6567）与角色/奇波升级（6001/6509）表驱动辅助 =====
_GAME_VALS = None
_FOOD_BY_ID = None
_CI_BY_ID = None


def _game_int(title, default=0):
    global _GAME_VALS
    if _GAME_VALS is None:
        _GAME_VALS = {str(r.get('title') or ''): r.get('value')
                      for r in table('game') if isinstance(r, dict) and r.get('title')}
    raw = _GAME_VALS.get(title)
    try:
        return int(raw) if raw is not None and str(raw).strip() != '' else int(default)
    except Exception:
        return int(default)


def is_valid_mount_snack(item_id):
    """校验是否为可放入坐骑零食袋的食物（common_item.type==355 且 food.satietyScore>0，对齐 snack-bags.js:74）。"""
    global _FOOD_BY_ID, _CI_BY_ID
    if _FOOD_BY_ID is None:
        _FOOD_BY_ID = {int(r['id']): r for r in table('food') if isinstance(r, dict) and r.get('id') is not None}
    if _CI_BY_ID is None:
        _CI_BY_ID = {int(r['id']): r for r in table('common_item') if isinstance(r, dict) and r.get('id') is not None}
    iid = int(item_id or 0)
    ci = _CI_BY_ID.get(iid)
    fd = _FOOD_BY_ID.get(iid)
    return bool(ci and int(ci.get('type') or 0) == 355 and fd and int(fd.get('satietyScore') or 0) > 0)


def default_snack_bags():
    """初始化坐骑零食袋(type=1)与角色零食袋(type=2)，各 4 槽，带 game.json 默认自动进食阈值。"""
    return {
        1: {
            'type': 1,
            'num': _game_int('SATIETY_AUTOMATIC_USE_MOUNT', 31),
            'items': [{'item_id': 0, 'item_num': 0} for _ in range(4)],
        },
        2: {
            'type': 2,
            'num': _game_int('SATIETY_AUTOMATIC_USE_ROLE', 67),
            'items': [{'item_id': 0, 'item_num': 0} for _ in range(4)],
        },
    }


def snack_bags_payload(bags):
    """构造 6567 CSProtoAllSnackBagInfoSync (AllSnackBagInfo)。"""
    bags = bags or default_snack_bags()
    out = []
    for btype in (1, 2):
        b = bags.get(btype) or default_snack_bags()[btype]
        slots = [{'item_id': int(s.get('item_id') or 0), 'item_num': int(s.get('item_num') or 0)}
                 for s in (b.get('items') or [])[:4]]
        while len(slots) < 4:
            slots.append({'item_id': 0, 'item_num': 0})
        out.append({'type': btype, 'items': slots, 'num': int(b.get('num') or 0)})
    return {'bags': out}


def decode_set_snack_bag_num(body):
    """手写解码 6566 CSSetSnackBagNum（CSCore.proto: repeated info{1:bag_type, 2:num}）。"""
    out = []
    for tag, wt, val in _pb_fields(body or b''):
        if tag == 1 and wt == 2:
            bt, num = 0, 0
            for st, swt, sval in _pb_fields(val):
                if st == 1 and swt == 0:
                    bt = int(sval)
                elif st == 2 and swt == 0:
                    num = int(sval)
            if bt in (1, 2):
                out.append((bt, num))
    return out


def level_cap_for(kind, player_lv=60):
    """对齐 LurukaPS progression.js:maximumLevel，按 hero_level / pet_level 查玩家当前等级对应上限。"""
    rows = sorted(table('hero_level' if kind == 'hero' else 'pet_level'),
                  key=lambda r: int(r.get('lv') or 0))
    cap = 1
    plv = max(1, int(player_lv or 1))
    for r in rows:
        lv = int(r.get('lv') or 0)
        if lv <= 1:
            continue
        cond = [int(x) for x in str(r.get('condition') or '').split('|') if x.strip().isdigit()]
        if len(cond) == 2 and cond[0] == 2004 and plv < cond[1]:
            break
        cap = lv
    return cap


def compute_level_up(kind, cur_lv, cur_exp, items_req, player_lv=60):
    """计算 6001 LvUpHero / 6509 LvUpPet 的升级结果与金币消耗（对齐 progression.js）。
    返回 dict: {new_lv, new_exp, gain, gold_cost, costs: [(item_id, count), ...]} 或 None。
    """
    global _CI_BY_ID
    if _CI_BY_ID is None:
        _CI_BY_ID = {int(r['id']): r for r in table('common_item') if isinstance(r, dict) and r.get('id') is not None}
    is_hero = (kind == 'hero')
    if is_hero:
        allowed = {400000, 400001, 400002, 400003}
    else:
        raw_ids = str((_GAME_VALS or {}).get('PET_EXPITEMID') or '402000|402001|402002|402003')
        _game_int('PET_LEVELUP_GOLD', 0)
        raw_ids = str(_GAME_VALS.get('PET_EXPITEMID') or '402000|402001|402002|402003')
        allowed = {int(x) for x in raw_ids.split('|') if x.strip().isdigit()}
    agg = {}
    for entry in (items_req or []):
        iid = int(entry.get('item_id') or 0)
        num = int(entry.get('item_num') or 0)
        if iid > 0 and num > 0 and iid in allowed:
            agg[iid] = agg.get(iid, 0) + num
    if not agg:
        return None
    gain = 0
    for iid, cnt in agg.items():
        ci = _CI_BY_ID.get(iid)
        exp_u = int(str((ci or {}).get('useFunction') or '0').split('|')[0] or 0)
        if exp_u <= 0:
            return None
        gain += exp_u * cnt
    cap = level_cap_for(kind, player_lv=player_lv)
    lv = int(cur_lv or 1)
    exp = int(cur_exp or 0)
    if gain <= 0 or lv >= cap:
        return None
    rows = table('hero_level' if is_hero else 'pet_level')
    by_lv = {int(r.get('lv') or 0): int(r.get('exp') or 0) for r in rows if isinstance(r, dict)}
    exp += gain
    while lv < cap:
        need = by_lv.get(lv, 0)
        if need <= 0 or exp < need:
            break
        exp -= need
        lv += 1
    if lv >= cap:
        exp = 0
    ratio = _game_int('HERO_LEVELUP_GOLD' if is_hero else 'PET_LEVELUP_GOLD', 2000 if is_hero else 0)
    gold_cost = (gain * ratio) // 10000
    return {
        'new_lv': lv,
        'new_exp': exp,
        'gain': gain,
        'gold_cost': gold_cost,
        'costs': [{'itemtype': 3, 'itemid': k, 'itemnum': v} for k, v in agg.items()]
                 + ([{'itemtype': 10, 'itemid': 2, 'itemnum': gold_cost}] if gold_cost > 0 else []),
    }


def apply_pet_caress(pet, exp_add=20):
    """增加奇波好感度（对齐 pet_favorability 表），返回 (exp_add, lv_add)。"""
    fav_rows = {int(r.get('level') or 0): int(r.get('exp') or 0)
                for r in table('pet_favorability') if isinstance(r, dict) and r.get('level')}
    max_lv = max(fav_rows.keys()) if fav_rows else 10
    cur_lv = max(1, int(pet.get('favor_lv') or 1))
    cur_val = int(pet.get('favor_val') or 0)
    exp_add = max(0, int(exp_add))
    lv_add = 0
    if exp_add > 0 and cur_lv < max_lv:
        cur_val += exp_add
        while cur_lv < max_lv:
            need = fav_rows.get(cur_lv, 50)
            if need <= 0 or cur_val < need:
                break
            cur_val -= need
            cur_lv += 1
            lv_add += 1
        if cur_lv >= max_lv:
            cur_val = 0
        pet['favor_lv'] = cur_lv
        pet['favor_val'] = cur_val
    return exp_add, lv_add


# ===== [R19] 角色养成（突破/符文/合成/突破奖励/技能/星赐）与奇波养成（源脉注能/资质果/进化）=====
_TALENT_RANK_BY_HERO = None
_TALENT_RUNE_BY_ID = None
_TALENT_RUNE_COMPOSE_BY_ID = None
_HERO_GRADE_BY_HERO = None
_SKILL_LEVEL_IDX = None
_PET_STARSOUL_BY_TPL = None
_PET_RANK_BY_ID = None
_PET_FEED_BY_ID = None


_HERO_GRADE_EFFECT_BY_ID = None


def _parse_reward_tuples(text, allow_types=(3, 10)):
    out = []
    for tok in str(text or '').split('|'):
        tok = tok.strip()
        if not tok or tok == '0':
            continue
        parts = [int(x) for x in tok.split('#') if x.strip().lstrip('-').isdigit()]
        if len(parts) == 3 and parts[0] in allow_types and parts[1] > 0 and parts[2] > 0:
            out.append({'itemtype': parts[0], 'itemid': parts[1], 'itemnum': parts[2]})
        elif len(parts) == 2 and parts[0] > 0 and parts[1] > 0:
            out.append({'itemtype': 3, 'itemid': parts[0], 'itemnum': parts[1]})
    return out


def _parse_int_pairs(text):
    out = []
    for tok in str(text or '').split('|'):
        tok = tok.strip()
        if '#' not in tok:
            continue
        a, b = tok.split('#', 1)
        try:
            out.append((int(a.strip()), int(b.strip())))
        except Exception:
            pass
    return out


def _ensure_hero_prog_tables():
    global _TALENT_RANK_BY_HERO, _TALENT_RUNE_BY_ID, _TALENT_RUNE_COMPOSE_BY_ID, _HERO_GRADE_BY_HERO, _HERO_GRADE_EFFECT_BY_ID, _SKILL_LEVEL_IDX
    if _TALENT_RANK_BY_HERO is None:
        _TALENT_RANK_BY_HERO = {}
        for r in table('talent_rank'):
            if isinstance(r, dict) and r.get('heroId') is not None:
                _TALENT_RANK_BY_HERO.setdefault(int(r['heroId']), []).append(r)
        for rows in _TALENT_RANK_BY_HERO.values():
            rows.sort(key=lambda x: int(x.get('rank') or 0))
    if _TALENT_RUNE_BY_ID is None:
        _TALENT_RUNE_BY_ID = {int(r['id']): r for r in table('talent_rune') if isinstance(r, dict) and r.get('id') is not None}
    if _TALENT_RUNE_COMPOSE_BY_ID is None:
        _TALENT_RUNE_COMPOSE_BY_ID = {int(r['id']): r for r in table('talent_rune_compose') if isinstance(r, dict) and r.get('id') is not None}
    if _HERO_GRADE_BY_HERO is None:
        _HERO_GRADE_BY_HERO = {}
        for r in table('hero_grade'):
            if isinstance(r, dict) and r.get('heroId') is not None:
                _HERO_GRADE_BY_HERO.setdefault(int(r['heroId']), []).append(r)
        for rows in _HERO_GRADE_BY_HERO.values():
            rows.sort(key=lambda x: int(x.get('grade') or 0))
    if _HERO_GRADE_EFFECT_BY_ID is None:
        _HERO_GRADE_EFFECT_BY_ID = {
            int(r['id']): r for r in table('hero_grade_effect')
            if isinstance(r, dict) and r.get('id') is not None
        }
    if _SKILL_LEVEL_IDX is None:
        _SKILL_LEVEL_IDX = {}
        for r in table('skill_level'):
            if isinstance(r, dict) and r.get('skillId') is not None and r.get('level') is not None:
                key = (int(r['skillId']), int(r['level']))
                if key not in _SKILL_LEVEL_IDX:
                    _SKILL_LEVEL_IDX[key] = r


def hero_rank_runes(conf_id, rank):
    _ensure_hero_prog_tables()
    rows = _TALENT_RANK_BY_HERO.get(int(conf_id)) or []
    cur = next((r for r in rows if int(r.get('rank') or 0) == int(rank or 1)), None)
    if not cur:
        return []
    ids = [int(x) for x in str(cur.get('rankBreakthroughItem') or '').split('|') if x.strip().isdigit()]
    return [_TALENT_RUNE_BY_ID[i] for i in ids if i in _TALENT_RUNE_BY_ID]


def hero_rank_slot_count(conf_id, rank=1):
    runes = hero_rank_runes(conf_id, rank)
    return len(runes) if runes else 5


def hero_rune_bonuses(hero):
    """计算角色累计突破属性 + 符文属性与技能等级加成（对齐 LurukaPS hero-equipment.js）。"""
    _ensure_hero_prog_tables()
    attrs, skills = {}, {}
    cid = int(hero.get('conf_id') or 0)
    hrank = max(1, int(hero.get('hero_rank') or 1))
    equipped = list(hero.get('rune_ids') or [])
    for row in (_TALENT_RANK_BY_HERO.get(cid) or []):
        rk = int(row.get('rank') or 0)
        if rk > hrank:
            break
        if rk < hrank:
            for aid, val in _parse_int_pairs(row.get('attribute')):
                attrs[aid] = attrs.get(aid, 0) + val
        ids = [int(x) for x in str(row.get('rankBreakthroughItem') or '').split('|') if x.strip().isdigit()]
        for slot, rid in enumerate(ids):
            if rk == hrank and (slot >= len(equipped) or not int(equipped[slot] or 0)):
                continue
            rune = _TALENT_RUNE_BY_ID.get(rid)
            if not rune:
                continue
            for aid, val in _parse_int_pairs(rune.get('runeAttribute')):
                attrs[aid] = attrs.get(aid, 0) + val
            for sl, lv_add in _parse_int_pairs(rune.get('runeSkill')):
                skills[sl] = skills.get(sl, 0) + lv_add
    return attrs, skills


def hero_grade_details(hero):
    """计算角色定弦/星赐(hero_grade)累计属性、技能替换(switchSkill)与战斗元素（对齐 LurukaPS hero-grade.js）。"""
    _ensure_hero_prog_tables()
    cid = int(hero.get('conf_id') or 0)
    grade = max(0, int(hero.get('hero_grade') or 0))
    attrs = {}
    switches = {}
    elements = []
    cur_row = None
    for row in (_HERO_GRADE_BY_HERO.get(cid) or []):
        g = int(row.get('grade') or 0)
        if g > grade:
            break
        cur_row = row
        for aid, val in _parse_int_pairs(row.get('mainAttr')):
            attrs[aid] = attrs.get(aid, 0) + val
    if cur_row is not None:
        for tok in str(cur_row.get('mainSkill') or '').split('|'):
            tok = tok.strip()
            if not tok.isdigit():
                continue
            eff = (_HERO_GRADE_EFFECT_BY_ID or {}).get(int(tok))
            if not eff or int(eff.get('heroId') or 0) != cid:
                continue
            for eid in str(eff.get('gradeSkill') or '').split('|'):
                eid = eid.strip()
                if eid.isdigit() and int(eid) > 0 and int(eid) not in elements:
                    elements.append(int(eid))
            for src_id, dst_id in _parse_int_pairs(eff.get('switchSkill')):
                if src_id > 0 and dst_id > 0:
                    switches[src_id] = dst_id
    return {'attrs': attrs, 'switches': switches, 'elements': elements}


def hero_grade_effects(hero):
    """计算角色星赐(hero_grade)累计属性加成（对齐 LurukaPS hero-grade.js）。"""
    return hero_grade_details(hero)['attrs']


def _expand_rune_compose_costs(item_ids, bag_items, root_craft=True):
    """递归展开 talent_rune_compose 合成消耗（对齐 LurukaPS composedRuneCosts）。"""
    _ensure_hero_prog_tables()
    bag_cnt = {}
    for it in (bag_items or []):
        iid = int(it.get('itemid') or 0)
        bag_cnt[iid] = bag_cnt.get(iid, 0) + max(0, int(it.get('itemnum') or 0))
    used = {}
    costs = []

    def _expand(iid, amount, is_root=False, depth=0):
        if depth > 20:
            return False
        owned = bag_cnt.get(iid, 0) - used.get(iid, 0)
        take = 0 if is_root else min(max(0, owned), amount)
        if take > 0:
            used[iid] = used.get(iid, 0) + take
            costs.append({'itemtype': 3, 'itemid': iid, 'itemnum': take})
        need = amount - take
        if need <= 0:
            return True
        rec = _TALENT_RUNE_COMPOSE_BY_ID.get(iid)
        if not rec:
            # 不可合成时仍作为消耗返回，让外层决定是否扣减
            costs.append({'itemtype': 3, 'itemid': iid, 'itemnum': need})
            return False
        for part in _parse_reward_tuples(rec.get('items')):
            pnum = part['itemnum'] * need
            if part['itemtype'] == 3 and part['itemid'] in _TALENT_RUNE_COMPOSE_BY_ID:
                _expand(part['itemid'], pnum, is_root=False, depth=depth + 1)
            else:
                costs.append({'itemtype': part['itemtype'], 'itemid': part['itemid'], 'itemnum': pnum})
        return True

    for iid in item_ids:
        _expand(int(iid), 1, is_root=root_craft)
    return costs


def _merge_costs(cost_list):
    agg = {}
    for c in (cost_list or []):
        t, i, n = int(c.get('itemtype') or 3), int(c.get('itemid') or 0), int(c.get('itemnum') or 0)
        if i > 0 and n > 0:
            agg[(t, i)] = agg.get((t, i), 0) + n
    return [{'itemtype': t, 'itemid': i, 'itemnum': n} for (t, i), n in sorted(agg.items())]


def plan_hero_rune_equip(hero, slot_ids, bag_items=None, use_gift_item=False):
    """6016 CSProtoHeroRuneEquip：装配角色当前突破阶段的符文槽。"""
    _ensure_hero_prog_tables()
    cid = int(hero.get('conf_id') or 0)
    hrank = max(1, int(hero.get('hero_rank') or 1))
    runes = hero_rank_runes(cid, hrank)
    if not runes:
        return None
    cur_rids = list(hero.get('rune_ids') or [])
    while len(cur_rids) < len(runes):
        cur_rids.append(0)
    fresh = []
    seen = set()
    for s in (slot_ids or []):
        si = int(s)
        if 0 <= si < len(runes) and si not in seen and not int(cur_rids[si] or 0):
            seen.add(si)
            fresh.append(si)
    if not fresh:
        return {'new_rune_ids': cur_rids, 'costs': [], 'atrrs': [], 'skills': []}

    bag_cnt = {}
    for it in (bag_items or []):
        iid = int(it.get('itemid') or 0)
        bag_cnt[iid] = bag_cnt.get(iid, 0) + max(0, int(it.get('itemnum') or 0))

    costs = []
    attrs = {}
    skills = {}
    missing_items = []
    for si in fresh:
        rune = runes[si]
        ri = int(rune.get('runeItem') or 0)
        if ri > 0:
            if use_gift_item and bag_cnt.get(ri, 0) <= 0 and ri in _TALENT_RUNE_COMPOSE_BY_ID:
                missing_items.append(ri)
            else:
                costs.append({'itemtype': 3, 'itemid': ri, 'itemnum': 1})
                bag_cnt[ri] = max(0, bag_cnt.get(ri, 0) - 1)
        for coin_id, num in _parse_int_pairs(rune.get('equipRuneCoin')):
            if coin_id > 0 and num > 0:
                costs.append({'itemtype': 10, 'itemid': coin_id, 'itemnum': num})
        tc = int(rune.get('equipRuneThroughCoin') or 0)
        if tc > 0:
            costs.append({'itemtype': 10, 'itemid': 2, 'itemnum': tc})
        costs.extend(_parse_reward_tuples(rune.get('equipRuneCost')))
        for aid, val in _parse_int_pairs(rune.get('runeAttribute')):
            attrs[aid] = attrs.get(aid, 0) + val
        for sl, add_lv in _parse_int_pairs(rune.get('runeSkill')):
            skills[sl] = skills.get(sl, 0) + add_lv
        cur_rids[si] = int(rune['id'])

    if missing_items:
        costs.extend(_expand_rune_compose_costs(missing_items, bag_items, root_craft=True))

    hrow = next((r for r in table('hero') if int(r.get('id') or 0) == cid), None) or {}
    sys_skills = [int(x) for x in str(hrow.get('skillSystem') or '').split('|') if x.strip().isdigit()]
    skill_rsp = []
    for sl, add_lv in sorted(skills.items()):
        sid = sys_skills[sl] if 0 <= sl < len(sys_skills) else 0
        if sid:
            skill_rsp.append({'skill_id': sid, 'add_level': int(add_lv)})
    return {
        'new_rune_ids': cur_rids,
        'costs': _merge_costs(costs),
        'atrrs': [{'attr_id': int(k), 'attr_val': int(v)} for k, v in sorted(attrs.items())],
        'skills': skill_rsp,
    }


def plan_hero_rune_level_up(hero):
    """6017 CSProtoHeroRuneLevelUp：角色突破升阶（对齐 LurukaPS hero-rank.js）。"""
    _ensure_hero_prog_tables()
    cid = int(hero.get('conf_id') or 0)
    hrank = max(1, int(hero.get('hero_rank') or 1))
    hlv = max(1, int(hero.get('hero_lv') or 1))
    rows = _TALENT_RANK_BY_HERO.get(cid) or []
    cur = next((r for r in rows if int(r.get('rank') or 0) == hrank), None)
    nxt = next((r for r in rows if int(r.get('rank') or 0) == hrank + 1), None)
    if not cur or not nxt:
        return None
    lv_req = int(nxt.get('rankLevelLimit') or 1)
    if hlv < lv_req:
        return None
    req_ids = [int(x) for x in str(cur.get('rankBreakthroughItem') or '').split('|') if x.strip().isdigit()]
    eq = list(hero.get('rune_ids') or [])
    if len(eq) < len(req_ids) or any(int(eq[i] or 0) != req_ids[i] for i in range(len(req_ids))):
        return None
    next_ids = [int(x) for x in str(nxt.get('rankBreakthroughItem') or '').split('|') if x.strip().isdigit()]
    attrs = [{'attr_id': int(k), 'attr_val': int(v)} for k, v in _parse_int_pairs(cur.get('attribute'))]
    costs = _parse_reward_tuples(cur.get('rankBreakthroughCoin'))
    return {
        'next_rank': hrank + 1,
        'next_rune_ids': [0] * (len(next_ids) if next_ids else 5),
        'costs': _merge_costs(costs),
        'atrrs': attrs,
    }


def plan_compose_rune(item_id, num, bag_items=None):
    """6018 CSProtoComposeRune：突破符文合成。"""
    _ensure_hero_prog_tables()
    iid = int(item_id or 0)
    cnt = max(1, min(int(num or 1), 999))
    if iid not in _TALENT_RUNE_COMPOSE_BY_ID:
        return None
    costs = _merge_costs(_expand_rune_compose_costs([iid] * cnt, bag_items, root_craft=True))
    return {
        'costs': costs,
        'rewards': [{'itemtype': 3, 'itemid': iid, 'itemnum': cnt}],
    }


def plan_hero_rank_reward(hero, rank_id=0):
    """6019 CSProtoHeroRankReward：领取角色突破阶段奖励。"""
    hrank = max(1, int(hero.get('hero_rank') or 1))
    mask = int(hero.get('hero_rank_reward') or 0)
    rows = sorted(
        [r for r in table('talent_rank_reward') if isinstance(r, dict) and int(r.get('level') or 0) > 0],
        key=lambda r: int(r['level']),
    )
    req_lv = int(rank_id or 0)
    rewards = []
    for r in rows:
        lv = int(r['level'])
        if req_lv and lv != req_lv:
            continue
        if hrank >= lv and not (mask & (1 << lv)):
            rewards.extend(_parse_reward_tuples(r.get('item')))
            mask |= (1 << lv)
    return {'new_mask': mask, 'rewards': rewards}


def plan_hero_skill_up(hero, slot_idx):
    """6007 CSProtoLvUpSkill：角色技能升级（skill_id 字段为 0-based skillSystem 槽位索引）。"""
    _ensure_hero_prog_tables()
    cid = int(hero.get('conf_id') or 0)
    hrow = next((r for r in table('hero') if int(r.get('id') or 0) == cid), None)
    if not hrow:
        return None
    sys_skills = [int(x) for x in str(hrow.get('skillSystem') or '').split('|') if x.strip().isdigit()]
    sl = int(slot_idx or 0)
    if sl < 0 or sl >= len(sys_skills) or sys_skills[sl] <= 0:
        return None
    levels = [int(x or 1) for x in (hero.get('system_skill_levels') or [])]
    while len(levels) < len(sys_skills):
        levels.append(1)
    cur_lv = levels[sl]
    cur = _SKILL_LEVEL_IDX.get((sys_skills[sl], cur_lv))
    nxt = _SKILL_LEVEL_IDX.get((sys_skills[sl], cur_lv + 1))
    if not cur or not nxt or int(cur.get('canUp') or 0) != 1:
        return None
    hlv = max(1, int(hero.get('hero_lv') or 1))
    hrank = max(1, int(hero.get('hero_rank') or 1))
    if hlv < max(int(cur.get('heroLevel') or 0), int(nxt.get('heroLevel') or 0)):
        return None
    if hrank < max(int(cur.get('heroRank') or 0), int(nxt.get('heroRank') or 0)):
        return None
    costs = _parse_reward_tuples(cur.get('item'))
    gold = int(cur.get('gold') or 0)
    if gold > 0:
        costs.append({'itemtype': 10, 'itemid': 2, 'itemnum': gold})
    levels[sl] = cur_lv + 1
    return {'slot': sl, 'next_lv': cur_lv + 1, 'new_levels': levels, 'costs': _merge_costs(costs)}


def plan_hero_grade_up(hero):
    """6055 CSProtoGradeUpHero：角色星赐/潜能升级（对齐 LurukaPS hero-grade.js）。"""
    _ensure_hero_prog_tables()
    cid = int(hero.get('conf_id') or 0)
    hrow = next((r for r in table('hero') if int(r.get('id') or 0) == cid), None)
    if not hrow:
        return None
    grade = max(0, int(hero.get('hero_grade') or 0))
    max_g = _game_int('HERO_MAX_GRADE', 6)
    if grade >= max_g:
        return None
    tokens = [t.strip() for t in str(hrow.get('gradeUpItem') or '').split('|') if t.strip()]
    if grade >= len(tokens):
        return None
    parts = [int(x) for x in tokens[grade].split('#') if x.strip().isdigit()]
    if len(parts) < 2:
        return None
    nxt_row = next((r for r in (_HERO_GRADE_BY_HERO.get(cid) or []) if int(r.get('grade') or 0) == grade + 1), None)
    if not nxt_row:
        return None
    return {
        'next_grade': grade + 1,
        'costs': [{'itemtype': 3, 'itemid': parts[0], 'itemnum': parts[1]}],
        'rewards': _parse_reward_tuples(nxt_row.get('reward'), allow_types=(3, 10, 26)),
    }


def _ensure_pet_prog_tables():
    global _PET_BY_ID, _PET_STARSOUL_BY_TPL, _PET_RANK_BY_ID, _PET_FEED_BY_ID
    if _PET_BY_ID is None:
        _PET_BY_ID = {int(r['id']): r for r in table('pet') if isinstance(r, dict) and r.get('id') is not None}
    if _PET_STARSOUL_BY_TPL is None:
        _PET_STARSOUL_BY_TPL = {}
        for r in table('pet_starsoul'):
            if isinstance(r, dict) and r.get('templateId') is not None:
                _PET_STARSOUL_BY_TPL.setdefault(int(r['templateId']), []).append(r)
        for rows in _PET_STARSOUL_BY_TPL.values():
            rows.sort(key=lambda x: (int(x.get('group') or 0), int(x.get('node') or 0)))
    if _PET_RANK_BY_ID is None:
        _PET_RANK_BY_ID = {int(r['petId']): r for r in table('pet_rank') if isinstance(r, dict) and r.get('petId') is not None}
    if _PET_FEED_BY_ID is None:
        _PET_FEED_BY_ID = {int(r['id']): r for r in table('pet_feed_item') if isinstance(r, dict) and r.get('id') is not None}


def pet_soul_row(pet):
    _ensure_pet_prog_tables()
    cid = int(pet.get('config_id') or 0)
    cfg = _PET_BY_ID.get(cid)
    if not cfg:
        return None
    tpl_id = int(cfg.get('starsoulId') or 0)
    rows = _PET_STARSOUL_BY_TPL.get(tpl_id)
    if not rows:
        return None
    raw = int(pet.get('soul_link_level') or 0)
    stage, node = (1, 1) if raw == 0 else (raw >> 32, raw & 0xFFFFFFFF)
    idx = next((i for i, r in enumerate(rows) if int(r.get('group') or 0) == stage and int(r.get('node') or 0) == node), -1)
    if idx < 0:
        return None
    return cfg, rows, idx, rows[idx]


def pet_soul_attributes(pet):
    """返回奇波当前源脉节点的累计属性加成字典（对齐 LurukaPS pet-star-soul.js）。"""
    if not int(pet.get('soul_link_level') or 0):
        return {}
    res = pet_soul_row(pet)
    if not res:
        return {}
    _, _, _, row = res
    out = {}
    for aid, val in _parse_int_pairs(row.get('attrSumParam')):
        if aid > 0:
            out[aid] = val
    return out


def plan_pet_star_soul_update(pet):
    """11912 CSProtoKiboStarLinkSoulUpdate：奇波源脉注能（对齐 LurukaPS pet-star-soul.js）。"""
    _ensure_hero_prog_tables()
    res = pet_soul_row(pet)
    if not res:
        return None
    cfg, rows, idx, row = res
    if int(row.get('type') or 0) == 3 or idx + 1 >= len(rows):
        return None
    nxt = rows[idx + 1]
    if int(pet.get('lv') or 1) < int(row.get('unlocklevel') or 0):
        return None
    costs = _parse_reward_tuples(row.get('item'))
    knum = int(row.get('kiboItemNum') or 0)
    kitem = int(cfg.get('starsoulItem') or 0)
    if knum > 0 and kitem > 0:
        costs.append({'itemtype': 3, 'itemid': kitem, 'itemnum': knum})

    # 同步升级固有主动/大招技能等级（对齐 pet-star-soul.js:upgradedSkills）
    sig_slot = int(str(game_const('PET_SIGNATURESKILLLIST') or '206').split('|')[0] or 206)
    brk_slot = int(str(game_const('PET_BREAKSKILLLIST') or '601').split('|')[0] or 601)
    rng_parts = [int(x) for x in str(game_const('PET_SKILLLIST') or '1|5').split('|') if x.strip().isdigit()]
    rng_lo, rng_hi = (rng_parts[0], rng_parts[1]) if len(rng_parts) >= 2 else (1, 5)
    fixed_slots = {int(tok.split('#')[0]) for tok in str(cfg.get('fixedSkillList') or '').split('|')
                   if '#' in tok and tok.split('#')[0].strip().isdigit()}
    target_lv = max(1, int(nxt.get('skillSumParam') or 1))
    new_skills = []
    for sk in (pet.get('inherent_skills') or []):
        s2 = dict(sk)
        sl = int(s2.get('skill_slot') or 0)
        sid = int(s2.get('skill_id') or 0)
        chosen = (sl == sig_slot or sl == brk_slot or (rng_lo <= sl <= rng_hi and sl not in fixed_slots))
        if chosen and (sid, target_lv) in _SKILL_LEVEL_IDX:
            s2['skill_lv'] = target_lv
        new_skills.append(s2)

    new_val = (int(nxt['group']) << 32) | int(nxt['node'])
    return {
        'new_soul_link_level': new_val,
        'costs': _merge_costs(costs),
        'new_skills': new_skills,
    }


def plan_pet_comprehension(pet, req_items):
    """6533 CSProtoLvUpComprehension：奇波资质果培养（对齐 LurukaPS pet-comprehension-training.js）。"""
    _ensure_pet_prog_tables()
    global _CI_BY_ID
    if _CI_BY_ID is None:
        _CI_BY_ID = {int(r['id']): r for r in table('common_item') if isinstance(r, dict) and r.get('id') is not None}
    agg = {}
    for it in (req_items or []):
        iid = int(it.get('item_id') or 0)
        num = int(it.get('item_num') or 0)
        if iid > 0 and num > 0:
            agg[iid] = agg.get(iid, 0) + num
    if not agg:
        return None
    enums = {int(r['attributeEnum']) for r in table('pet_learningenum') if isinstance(r, dict) and r.get('attributeEnum')}
    curves = {}
    for aid in enums:
        rows = sorted([r for r in table('pet_talent_upgrade') if int(r.get('attrId') or 0) == aid],
                      key=lambda r: int(r.get('level') or 0))
        starts, tot = [], 0
        for r in rows:
            starts.append(tot)
            tot += int(r.get('nextExpVal') or 0)
        if rows:
            curves[aid] = (rows, starts, tot)
    comp = [dict(c) for c in (pet.get('comprehension') or _pet_initial_comprehension(level=5))]
    cur_tot = {}
    for row in comp:
        aid = int(row.get('attr_id') or 0)
        if aid not in curves:
            continue
        rows, starts, max_exp = curves[aid]
        lv = max(1, min(int(row.get('level') or 1), len(rows)))
        cur_tot[aid] = min(max_exp, starts[lv - 1] + max(0, int(row.get('cur_exp') or 0)))
    orig_tot = dict(cur_tot)
    fav_curve = [int(x) for x in str(game_const('FRUIT_PET_FAVORABILITY_ONCE') or '0|10|20|40|80|120').split('|') if x.strip().isdigit()]
    favor_add = 0
    for iid, cnt in agg.items():
        fruit = _PET_FEED_BY_ID.get(iid)
        if not fruit or int(fruit.get('type') or 0) != 1:
            return None
        for aid, gain in _parse_int_pairs(fruit.get('param')):
            if aid in curves and gain > 0:
                cur_tot[aid] = min(curves[aid][2], cur_tot.get(aid, 0) + gain * cnt)
        rarity = int((_CI_BY_ID.get(iid) or {}).get('rarity') or 0)
        if 0 <= rarity < len(fav_curve):
            favor_add += fav_curve[rarity] * cnt
    new_comp = []
    for row in comp:
        aid = int(row.get('attr_id') or 0)
        if aid not in curves or cur_tot.get(aid) == orig_tot.get(aid):
            new_comp.append(row)
            continue
        rows, starts, _ = curves[aid]
        tot = cur_tot[aid]
        lv = 1
        while lv < len(rows) and starts[lv] <= tot:
            lv += 1
        r2 = dict(row)
        r2['level'] = lv
        if lv != int(row.get('level') or 1):
            r2['value'] = int(rows[lv - 1].get('InterA') or r2.get('value') or 100)
        r2['cur_exp'] = 0 if lv == len(rows) else (tot - starts[lv - 1])
        new_comp.append(r2)
    return {
        'costs': [{'itemtype': 3, 'itemid': k, 'itemnum': v} for k, v in sorted(agg.items())],
        'comprehension': new_comp,
        'favor_add': favor_add,
    }


def plan_pet_evolution(pet):
    """6510 CSProtoRankUpPet：奇波进化（对齐 LurukaPS pet-evolution.js）。"""
    _ensure_pet_prog_tables()
    _ensure_mount_tables()
    cid = int(pet.get('config_id') or 0)
    pr = _PET_RANK_BY_ID.get(cid)
    if not pr:
        return None
    next_id = int(pr.get('nextPetId') or 0)
    if next_id <= 0 or next_id not in _PET_BY_ID:
        return None
    if int(pet.get('lv') or 1) < int(pr.get('levelNeed') or 0):
        return None
    costs = _parse_reward_tuples(pr.get('rankBreakthroughItem'))
    coin = int(pr.get('rankBreakthroughCoin') or 0)
    if coin > 0:
        costs.append({'itemtype': 10, 'itemid': 2, 'itemnum': coin})
    nxt_cfg = _PET_BY_ID[next_id]
    old_lv_by_slot = {int(s.get('skill_slot') or 0): int(s.get('skill_lv') or 1) for s in (pet.get('inherent_skills') or [])}
    nxt_skills = _pet_initial_skills(nxt_cfg)
    for s in nxt_skills:
        sl = int(s.get('skill_slot') or 0)
        if sl in old_lv_by_slot:
            s['skill_lv'] = max(1, old_lv_by_slot[sl])
    upd = {
        'config_id': next_id,
        'rank': max(1, int(pet.get('rank') or 1)) + 1,
        'inherent_skills': nxt_skills,
    }
    if next_id in _MOUNT_BY_ID and not int(pet.get('speed') or 0):
        upd['speed'] = 100
    return {
        'from_conf_id': cid,
        'to_conf_id': next_id,
        'costs': _merge_costs(costs),
        'update': upd,
    }


def mount_saddles_for_pets(pets):
    """按 mount.json 的 unlock 字段收集已拥有坐骑奇波对应的真实鞍具 ID（对齐 LurukaPS mounts.js）。"""
    _ensure_mount_tables()
    saddles = []
    for p in (pets or []):
        cid = int(p.get('config_id') or 0)
        row = _MOUNT_BY_ID.get(cid)
        if not row:
            continue
        sid = int(row.get('unlock') or 0)
        if sid and sid in _SADDLE_IDS and sid not in saddles:
            saddles.append(sid)
    return sorted(saddles)


def mount_info_payload(pets, mount_state=None):
    """构造 6565 CSProtoRideMountInfo (PlayerMountInfo)，含鞍具列表与默认/飞行坐骑选择。"""
    _ensure_mount_tables()
    ms = mount_state if isinstance(mount_state, dict) else {}
    saddles = list(ms.get('saddles') or mount_saddles_for_pets(pets))
    saddle_set = set(saddles)
    wheel = sorted(
        [p for p in (pets or [])
         if int(p.get('roulette_pos') or 0) > 0
         and int(p.get('config_id') or 0) in _MOUNT_BY_ID
         and int(_MOUNT_BY_ID[int(p['config_id'])].get('unlock') or 0) in saddle_set],
        key=lambda p: (int(p.get('roulette_pos') or 0), int(p.get('config_id') or 0)),
    )
    wheel_guids = {int(p['guid']) for p in wheel}
    ride_id = int(ms.get('ride_id') or 0)
    if ride_id not in wheel_guids:
        # 优先非滑翔坐骑（defaultMoveType != 5），对齐 mounts.js:144
        pref = next((p for p in wheel if int(_MOUNT_BY_ID[int(p['config_id'])].get('defaultMoveType') or 0) != 5), None)
        ride_id = int((pref or wheel[0])['guid']) if wheel else 0
    fly_id = int(ms.get('last_fly_ride_id') or 0)
    if fly_id not in wheel_guids or not any(int(p['guid']) == fly_id and mount_can_fly(p['config_id']) for p in wheel):
        pref_fly = next((p for p in wheel if mount_can_fly(p['config_id'])), None)
        fly_id = int(pref_fly['guid']) if pref_fly else 0
    last_ride_id = int(ms.get('last_ride_id') or ride_id)
    if last_ride_id not in wheel_guids:
        last_ride_id = ride_id
    if isinstance(mount_state, dict):
        mount_state['saddles'] = saddles
        mount_state['ride_id'] = ride_id
        mount_state['last_fly_ride_id'] = fly_id
        mount_state['last_ride_id'] = last_ride_id
    return {
        'ride_id': ride_id,
        'mount_saddlerys': saddles,
        'last_fly_ride_id': fly_id,
        'last_ride_id': last_ride_id,
    }


def _ensure_teleporter_index(map_id=100):
    global _TELEPORTER_BY_OBJ, _TELEPORTER_BY_POINT
    if _TELEPORTER_BY_OBJ is not None and _TELEPORTER_BY_POINT is not None:
        return
    _TELEPORTER_BY_OBJ = {}
    _TELEPORTER_BY_POINT = {}
    try:
        wm = {int(r['id']): r for r in table('worldmap_%d' % int(map_id)) if isinstance(r, dict) and r.get('id') is not None}
        sp = {int(r['id']): r for r in table('world_spawner') if isinstance(r, dict) and r.get('id') is not None}
        for mk in table('world_filter_mark'):
            if int(mk.get('worldId') or 0) != int(map_id):
                continue
            mtype = int(mk.get('markType') or 0)
            if mtype not in (2, 44):
                continue
            wmid = int(mk.get('worldmapId') or 0)
            pos_id = int(mk.get('posId') or 0)
            wmo = wm.get(wmid)
            if not wmo or not pos_id:
                continue
            sr = sp.get(int(wmo.get('spawnerId') or 0))
            if not sr or int(sr.get('objectType') or 0) not in (21, 22):
                continue
            v = [float(x) for x in str(wmo.get('position') or '0|0|0').split('|')[:3]]
            pos = {'x': int(v[0] * 100), 'y': int(v[1] * 100), 'z': int(v[2] * 100)} if len(v) >= 3 else {'x': 0, 'y': 0, 'z': 0}
            rec = {
                'obj_id': wmid,
                'point_id': pos_id,
                'mark_id': int(mk['id']),
                'mark_type': mtype,
                'object_type': int(sr['objectType']),
                'pos': pos,
            }
            _TELEPORTER_BY_OBJ[wmid] = rec
            _TELEPORTER_BY_POINT[pos_id] = rec
    except Exception:
        pass


def teleporter_for_obj(obj_id, map_id=100):
    _ensure_teleporter_index(map_id)
    return _TELEPORTER_BY_OBJ.get(int(obj_id or 0))


def teleporter_world_objs(unlocked_points, map_id=100, zigzag_pos=False):
    """为已解锁传送点构造 9103 WorldObj（active=True, complete=True），让场景中对应星脉节点呈点亮态。"""
    _ensure_teleporter_index(map_id)
    out = []
    for pid2 in sorted({int(x) for x in (unlocked_points or [])}):
        rec = _TELEPORTER_BY_POINT.get(pid2)
        if not rec:
            continue
        p = dict(rec['pos'])
        if zigzag_pos:
            p = {k: pbcodec._zz(v) for k, v in p.items()}
        out.append({
            'obj_id': rec['obj_id'],
            'active': True,
            'complete': True,
            'pos': p,
        })
    return out

def world_monsters(map_id=102, limit=20):
    """取 worldmap 里 **spawner.basicType == 1** 的对象 —— 这一类才是可战斗的怪。

    背景：worldmap_102 的 372 个对象按 spawner 分三类
      basicType=2 (344 个) 交互物/采集物  objectType 12/3/4/71…
      basicType=1 ( 19 个) 战斗单位      objectType 2        ← 序章教学那几只
      basicType=0 (  9 个) 特殊/机关
    我们以前把 200 个交互物当 agent 发出去（agent_type=1=英雄），等于告诉客户端
    "这里有 200 个英雄"，实际一个怪都没有 -> 教学战斗永远打不到怪 -> 空气墙不开。
    """
    sp = {int(r.get('id') or 0): r for r in table('world_spawner')}
    out = []
    for row in table('worldmap_%d' % int(map_id)):
        s2 = sp.get(int(row.get('spawnerId') or 0))
        if not s2 or int(s2.get('basicType') or 0) != 1:
            continue
        v = [float(x) for x in str(row.get('position') or '').split('|')]
        if len(v) < 3:
            continue
        out.append({'obj_id': int(row.get('id') or 0),
                    'obj_type': int(s2.get('objectType') or 0),
                    'pos': {'x': int(v[0] * 100), 'y': int(v[1] * 100), 'z': int(v[2] * 100)}})
        if limit and len(out) >= int(limit):
            break
    return out


def world_objs(map_id=100, limit=200):
    """从 worldmap_<map>.json 取真实 spawner，生成 WorldObj 列表（坐标 ×100 取整）"""
    rows = table("worldmap_%d" % map_id)
    out = []
    for row in rows[:limit]:
        # [FIX-106] position 是 "x|y|z" 字符串（米），不是 dict —— 之前按 dict 取
        #   直接抛 'str' object has no attribute 'get'，整条 full world 推送就挂了。
        _raw = str(row.get("position") or "")
        try:
            _v = [float(x) for x in _raw.split("|")]
        except Exception:
            _v = []
        if len(_v) < 3:
            continue
        out.append({
            "obj_id": int(row.get("id") or 0),
            "active": True,
            "complete": False,
            "pos": {"x": int(_v[0] * 100), "y": int(_v[1] * 100), "z": int(_v[2] * 100)},
        })
    return out

def hero_skills(conf_id=107001):
    """从 hero 表取主角的技能 id 列表。

    hero.skillList 的格式是 slot#skill_id（如 2#10700110|3#10700112），
    backupSkillList 是纯 id 列表，aerialSkillList 也是 slot#id。
    技能轮盘上那 8 个格子就是靠这批 skill_id 渲染的。
    """
    try:
        row = next(r for r in table('hero') if int(r.get('id') or 0) == int(conf_id))
    except Exception:
        return []
    out = []
    atk = int(row.get('attackSkill') or 0)
    if atk:
        out.append(atk)
    for field in ('skillList', 'backupSkillList', 'aerialSkillList'):
        for item in str(row.get(field) or '').split('|'):
            item = item.strip()
            if not item:
                continue
            try:
                sid = int(item.split('#')[-1])
            except Exception:
                continue
            if sid and sid not in out:
                out.append(sid)
    return out


def skill_chg(guid, conf_id=107001, now=None, force_flush=True):
    """SCSkillChg（10800）：把主角全部技能一次性同步给客户端。

    原来只发一条 skill_id=19900101（那是「灵子」的 id，不是技能），
    其余帧是空壳 -> 客户端拿不到技能表 -> 攻击/格挡按钮不亮。
    官方那条是 366~879 字节，正好是一批 SkillCD。
    """
    infos = [{'skill_id': s, 'begin_time': 0, 'cd': 0, 'cd_time_p': 0,
              'segment': 0, 'self_cd': 0, 'public_cd': 0, 'gcd': 0}
             for s in hero_skills(conf_id)]
    return {'guid': int(guid), 'skill_info': infos, 'force_flush': bool(force_flush)}


def task_sync(limit=13, now=None):
    """SCTaskSync：从 task 表取自动接取的任务，生成任务同步。
    [R16] 显式标记任务 106010 节点 185 已完成，满足传送点激活与地图传送解锁条件 12045#106010#185。
    [R26] 全量补齐大世界刷怪点与世界 BOSS 出现条件（均经 worldmap_100 appearCond/disappearCond 审计无副作用）：
      - tasks.finish_nodes: 106010#[156,185]、106022#[11]（解锁 91 个 OT=50 刷怪点 + 11 个 OT=51 随机群落 + 6 个 Playable + 宝箱 3600072）、106023#[3]
      - task_records: 106010 / 106013 / 106015 / 107016 / 108016（解锁全部 4 只前置主线门控的世界 BOSS 200507/200508/200509/200965，
        使 map 100 的 15 只世界 BOSS 全部可见，同时解锁 5 个大世界挑战 Playable）
    """
    now = now or int(time.time())
    _REQ_FINISH_NODES = {
        106010: [78, 127, 148, 156, 185],
        106022: [11],
        106023: [3],
    }
    _UNLOCK_RECORD_IDS = (106010, 106013, 106015, 106023, 102025, 102035, 107016, 108016)
    rows = [r for r in table('task') if int(r.get('autoAccept') or 0) == 1]
    if not rows:
        rows = table('task')
    tasks = []
    seen = set()
    for row in rows[:limit]:
        tid = int(row.get('id') or 0)
        if not tid or tid in seen:
            continue
        seen.add(tid)
        fn = list(_REQ_FINISH_NODES.get(tid) or [])
        tasks.append({'task_id': tid, 'nodes': [], 'finish_nodes': fn,
                      'client_trace': False, 'reward_nodes': [],
                      'start_time': now})
    for tid, fn in _REQ_FINISH_NODES.items():
        if tid not in seen:
            seen.add(tid)
            tasks.append({'task_id': tid, 'nodes': [], 'finish_nodes': list(fn),
                          'client_trace': False, 'reward_nodes': [],
                          'start_time': now})
    task_records = [{'task_id': int(tid), 'count': 1, 'time': now} for tid in _UNLOCK_RECORD_IDS]
    trace = tasks[0]['task_id'] if tasks else 0
    return {'tasks': tasks, 'trace_id': trace, 'trace_list': [trace] if trace else [],
            'task_records': task_records, 'task_items': []}

def home_sync(build_count=9, placed_count=20):
    """SCHomeSync：家园建筑 + 已放置建筑（真服 318~783B）"""
    rows = table('home_building_num')
    builds = [{'build_id': int(r.get('id') or i + 1), 'total_num': 1,
               'used_num': 0, 'unlock': True}
              for i, r in enumerate(rows[:build_count])]
    placed = []
    for i in range(placed_count):
        bid = int(rows[i % len(rows)].get('id') or 1) if rows else 1
        placed.append({'guid': 5000 + i, 'build_id': bid, 'status': 1,
                       'start_time': 0, 'product': [], 'extra_product': []})
    return {'home_lv': 1, 'builds': builds, 'home_builds': placed,
            'shortcut_bars': [], 'buff_builds': [], 'del_builds': []}

def achievement_sync(group_count=7, ach_count=30):
    """SCAchievementSync：成就组 + 成就条目（真服 123~5197B；新号约 123B）"""
    groups = [{'id': int(r.get('id') or i + 1), 'is_reward': False}
              for i, r in enumerate(table('achievement_group')[:group_count])]
    achs = []
    for r in table('achievement')[:ach_count]:
        aid = int(r.get('id') or 0)
        # 注意：'count' 字段会让编码器报错（编码器把它当列表），故省略（默认 0）
        achs.append({'id': aid, 'achievement_id': aid,
                     'is_reward': False, 'finish_time': 0})
    return {'groups': groups, 'achievements': achs}

def world_objs_real(map_id=100, limit=40, near=None):
    """从真表 worldmap_<map>.json 生成 WorldObj 列表。

    WorldObj 字段：obj_id / active / complete / time / next_time /
                   expand_data / state_data / last_reward_step / pos / ...
    真表每行有 id 和 position 'x|y|z'（米），乘 100 转成协议里的厘米整数。
    官方进图那条 9103 是 642 字节（含 objs），我们之前 181 字节（objs 空）。
    """
    rows = []
    try:
        rows = table('worldmap_%d' % int(map_id))
    except Exception:
        rows = []
    if not rows:
        return []
    def parse_pos(s):
        try:
            v = [float(x) for x in str(s or '').split('|')]
            if len(v) >= 3:
                return {'x': int(v[0] * 100), 'y': int(v[1] * 100), 'z': int(v[2] * 100)}
        except Exception:
            pass
        return None
    cand = []
    for r in rows:
        oid = r.get('id')
        if not oid:
            continue
        p = parse_pos(r.get('position'))
        if p is None:
            continue
        d = 0
        if near:
            d = (p['x'] - near['x']) ** 2 + (p['z'] - near['z']) ** 2
        cand.append((d, int(oid), p))
    cand.sort(key=lambda x: x[0])
    out = []
    # [FIX-82] limit<=0 = 全部（换图 100 时 worldmap_100 有 8974 行，需要分批递增）
    _lim = int(limit)
    for d, oid, p in (cand if _lim <= 0 else cand[:_lim]):
        out.append({'obj_id': oid, 'active': True, 'complete': False, 'pos': p})
    return out


def area_id_for(map_id=100, point_id=10045):
    """map_info.area_id 必须是 world_area 的真实 id。

    实测：地图 100 出生点附近对象的 worldAreaIds 是 100004（附近 163 个对象都在这个区），
    LurukaPS 里也是 area_id = point.cityId == 100 ? 100004 : ... 。
    我们之前把客户端请求里的 0 回落成 1，那是个不存在的区域 id。
    """
    try:
        bp, _ = birth_pose(point_id, map_id)
        best, bestd = None, None
        for r in table('worldmap_%d' % int(map_id)):
            a = str(r.get('worldAreaIds') or '').split('|')[0].strip()
            if not a.isdigit():
                continue
            v = [float(x) for x in str(r.get('position') or '').split('|')]
            if len(v) < 3:
                continue
            d = (int(v[0] * 100) - bp['x']) ** 2 + (int(v[2] * 100) - bp['z']) ** 2
            if bestd is None or d < bestd:
                bestd, best = d, int(a)
        if best:
            return best
    except Exception:
        pass
    try:
        for r in table('world_area'):
            if int(r.get('sceneId') or 0) == int(map_id) and int(r.get('mainArea') or 0) == 1:
                return int(r['id'])
    except Exception:
        pass
    return 1


def birth_pose(point_id=10045, map_id=100):
    """出生点坐标，直接读 world_borthpos。

    之前 9103 里写死 pos=(-7267,11973,-47818) / angle=60170 是别人猜的值，
    正确的 10045 是 (-8928, 23838, -96604) / angle=1170 —— y 差了 118 米，
    客户端把角色放在地下，场景加载停在 11% 等不到落地。
    """
    try:
        row = None
        for r in table('world_borthpos'):
            if int(r.get('id') or 0) == int(point_id):
                row = r
                break
        if row is None:
            for r in table('world_borthpos'):
                if int(r.get('cityId') or 0) == int(map_id):
                    row = r
                    break
        if row:
            v = [float(x) for x in str(row.get('borthPoint') or '').split('|')]
            if len(v) >= 5:
                return ({'x': int(v[0] * 100), 'y': int(v[1] * 100), 'z': int(v[2] * 100)},
                        int(v[4]))
    except Exception:
        pass
    return ({'x': -8928, 'y': 23838, 'z': -96604}, 1170)


def default_clothes_parts():
    """对齐 LurukaPS appearance.js:21-32：从 game.CLOTHING_DEFAULT_CONF 读默认服装槽位。"""
    out = []
    raw = str(game_const('CLOTHING_DEFAULT_CONF') or '1#10001|5#50001')
    for tok in raw.split('|'):
        if '#' not in tok:
            continue
        a, b = tok.split('#', 1)
        if a.strip().isdigit() and b.strip().isdigit():
            out.append({'type': int(a.strip()), 'id': int(b.strip())})
    return out


def default_clothes_info(sex=2):
    """basic_info.clothes_info 默认装备槽，修 pageFormationMain 缺 avatarData 崩溃。"""
    return {'sex': int(sex), 'parts': default_clothes_parts()}


def default_wardrobe_parts(sex=2):
    """[R13b/R14] 从 wardrobe_avatar 读该性别的 initial=1 默认部件（排除 part=12 肤色，肤色走 complexion）。"""
    if str(os.environ.get('AZUR_WARDROBE_PARTS', '1')).strip() in ('0', '', 'false', 'False'):
        return []
    out = []
    try:
        for r in table('wardrobe_avatar'):
            part = int(r.get('part') or 0)
            if part == 12:
                continue
            if int(r.get('initial') or 0) == 1 and int(r.get('sex') or 0) in (0, int(sex)):
                item = {'type': part, 'id': int(r.get('id') or 0)}
                cf = int(r.get('colorFormula') or 0)
                if cf > 0:
                    item['color_formular_ids'] = [cf]
                if item['type'] and item['id']:
                    out.append(item)
    except Exception:
        pass
    return out


def default_complexion(sex=2):
    """从 wardrobe_avatar 读 part=12 (skin) 的 initial=1 默认肤色 id（女=61）。"""
    try:
        for r in table('wardrobe_avatar'):
            if int(r.get('part') or 0) == 12 and int(r.get('initial') or 0) == 1 and int(r.get('sex') or 0) in (0, int(sex)):
                return int(r.get('id') or 0)
    except Exception:
        pass
    return 0


def hero_skins_sync(hero_conf_ids):
    """[R14] 11901 SCProtoHeroSkinMessageSync：对齐 LurukaPS appearance.js:90-99（hero_id 用 conf_id）。"""
    valid = set()
    try:
        for r in table('hero_clothing'):
            cid = int(r.get('clothingid') or 0)
            hid = int(r.get('hero') or 0)
            if cid > 0 and hid > 0 and cid == hid:
                valid.add(hid)
    except Exception:
        pass
    infos = []
    for cid in hero_conf_ids:
        c = int(cid)
        if not valid or c in valid:
            infos.append({'hero_id': c, 'skin_id': [c]})
    return {'hero_skin_info': infos}


def preset_clothes_pb(sex=2):
    """[R14] 9815 SCProtoPresetClothesInfoSync：CommonMsg.proto PresetClothesInfo { repeated ClothesInfo info_list = 1 }。"""
    ci_pb = pbcodec.encode('protocal.cs.ClothesInfo', default_clothes_info(sex=int(sex)))
    return _pblen(1, ci_pb) if ci_pb else b''


def wardrobe(sex=2, height=90, complexion=0):
    """basic_info.wardrobe（WardrobeInfo）。

    官服实测 C2S 9805 CSProtoPinchFaceDataUp 的请求体就是 WardrobeInfo，
    帧长 751 = 25 头 + 24 GCM + **702 字节明文** —— 脸型和换装数据全在
    parts[](PartInfo: type/id/colors[ColorPair]/color_formular_ids/stocks)
    和 avatars[](AvatarPair: avatar_type/avatar_url) 里。

    默认填充 wardrobe_avatar 的 initial=1 初始部件与 complexion；如 work/server/data/wardrobe.json 存在则覆盖。
    """
    comp = int(complexion) or default_complexion(sex=int(sex))
    w = {'sex': sex, 'height': height, 'complexion': comp,
         'parts': default_wardrobe_parts(sex=int(sex)), 'avatars': [], 'present': 0}
    try:
        p = os.path.join(DATA_DIR, 'wardrobe.json')
        if os.path.exists(p):
            extra = load_json('wardrobe.json', {}) or {}
            for k in ('parts', 'avatars', 'present'):
                if k in extra:
                    w[k] = extra[k]
    except Exception:
        pass
    return w


def system_close_sync():
    """9871 SCProtoGMSystemCloseSync。

    官服实测（game_220805）总长 651 = 25 头 + 24 GCM + 602 payload；
    我们表里 193 条 system_unlock，只发 sysId（2~3 字节/条）≈ 512 字节，量级吻合
    （官服的表比我们这份 dump 更全）。status 缺省 0 = 没有系统被 GM 关闭。
    """
    ids = []
    try:
        for row in table('system_unlock'):
            try:
                ids.append(int(row.get('id')))
            except Exception:
                pass
    except Exception:
        pass
    return {'syslist': [{'sysId': i} for i in sorted(set(ids))]}


def ornament_sync(count=40):
    """SCGetAllEquipOrnament：饰品同步（真服 153~710B）"""
    rows = table('accessory')
    items = []
    for i, r in enumerate(rows[:count]):
        items.append({'guid': 7000 + i, 'id': int(r.get('id') or 0), 'lv': 1,
                      'lock': False, 'del': False})
    return {'ornaments': items, 'smelt_num': 0}

def story_sync(count=90):
    """SCStorySync：剧情进度（真服 359~391B；用 story 表的 id 列表）"""
    ids = [int(r.get('id') or 0) for r in table('story') if r.get('id')][:count]
    return {'infos': {'infos': ids}}

if __name__ == "__main__":
    import schema
    for mid, gen in ((10400, activity_sync), (6073, shop_list), (9700, gacha_info)):
        k = (schema.DISPATCH.get(mid) or {}).get("rsp_key")
        obj = gen()
        try:
            pb = pbcodec.encode(k, obj)
            print("id=%-6d %-32s %d B" % (mid, k, len(pb)))
        except Exception as e:
            print("id=%-6d 编码失败 %s" % (mid, str(e)[:70]))
