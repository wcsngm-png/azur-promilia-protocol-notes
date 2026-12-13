# -*- coding: utf-8 -*-
"""5001 SCEnterGame.data 完整构造。

字段集对齐 refs/dmlgzs__LurukaPS/src/player.js:seedPlayer（已跑通的 CBT/OB 私服实现）：
  basic_info 20+ 字段（含 sex / wardrobe，缺这两项客户端建不出玩家模型）
  heros_info 全量可用英雄，主角 type=1，guid=(1<<56)|(conf<<32)|account
  group_mgrs 10 队 x 3 槽，第 1 队 control 指向主角
  sbag_infos / soulessence_infos / guide_infos 根字段补齐
"""
import base64
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# [P0-GM] 玩家态覆盖层：GM 面板写 work/server/data/player.json，这里按 mtime 热重载。
#   服务端每次同步 PlayerData 都会走 player_data()，所以改完不用重启。
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
_OVR = {'mtime': -1.0, 'data': {}}


def _override():
    import json as _json
    p = os.path.join(DATA_DIR, 'player.json')
    try:
        m = os.path.getmtime(p)
    except OSError:
        return {}
    if _OVR['mtime'] != m:
        try:
            _OVR['data'] = _json.load(open(p, encoding='utf-8')) or {}
            _OVR['mtime'] = m
        except Exception:
            return _OVR['data'] or {}
    return _OVR['data'] or {}
import content
import pbguard

def _main_conf_from_tables():
    """主角 conf_id 来自 game 表的 AVATAR_HERO_ID_FEMALE / AVATAR_HERO_ID_MALE。

    完整表实测：FEMALE=199001、MALE=199002。
    之前写死 107001 是猜的 —— 107001 只是一个普通英雄，不是主角，
    HeroStore 按 HeroItemInfo.type==HT_MAIN(1) 注册的默认 GUID 就挂在了错的英雄上。
    """
    try:
        v = content.game_const('AVATAR_HERO_ID_FEMALE')
        if v is not None and int(v) > 0:
            return int(v)
    except Exception:
        pass
    return 107001


MAIN_HERO_CONF = int(os.environ.get('AZUR_MAIN_HERO', '0') or 0) or _main_conf_from_tables()
# refs/dmlgzs__LurukaPS/src/hero-accessory-slots.js
HERO_ACCESSORY_SLOT_COUNT = 5
# rich  = 上游 heroData 的完整形状（含 oguid[0]*5 / 大 guid / type）
# legacy= 2026-12-03 之前那套（guid 1000+i / oguid 空 / 4 个技能等级）——
#         客户端 HeroManager.SyncMyPlayerHeroData 实测能接受
HERO_SHAPE = os.environ.get('AZUR_HERO_SHAPE', 'legacy')
ZONE_ID = int(os.environ.get('AZUR_ZONE_ID', '22'))


def b64(text):
    return base64.b64encode(text.encode('utf-8'))


def hero_guid(conf_id, account_id):
    """LurukaPS: (1n<<56n)|(BigInt(configId)<<32n)|BigInt(accountId)"""
    return (1 << 56) | ((int(conf_id) & 0xFFFFFF) << 32) | (int(account_id) & 0xFFFFFFFF)


def usable_hero_ids():
    ids = []
    _filter_opp = str(os.environ.get('AZUR_FILTER_OPP_AVATAR', '1')).strip() not in ('0', '', 'false', 'False')
    _opp_avatar = 199002 if int(MAIN_HERO_CONF) == 199001 else (199001 if int(MAIN_HERO_CONF) == 199002 else 0)
    try:
        for row in content.table('hero'):
            if int(row.get('isUsable') or 0) == 1:
                cid = int(row['id'])
                # [R13] 过滤异性主角（如女主账号里下发 199002 男主会导致客户端报缺头像资源错误）
                if _filter_opp and _opp_avatar and cid == _opp_avatar:
                    continue
                ids.append(cid)
    except Exception:
        pass
    if MAIN_HERO_CONF not in ids:
        ids.insert(0, MAIN_HERO_CONF)
    return ids


def skill_slot_count(conf_id):
    """system_skill_levels 的长度必须等于该英雄 skillSystem 的条目数。
    真实表里主角 199001 的 skillSystem = '19900101|19900112|19900113|19900122|19900161|19900162'（6 条）。
    以前一律写 4，客户端按 6 个槽位取就会拿到 nil。"""
    try:
        for r in content.table('hero'):
            if int(r.get('id') or 0) == int(conf_id):
                ss = str(r.get('skillSystem') or '')
                n = len([x for x in ss.split('|') if x.strip()])
                if n > 0:
                    return n
                break
    except Exception:
        pass
    return 6


def hero_item(conf_id, account_id, hero_type=0, slot=0):
    if HERO_SHAPE == 'legacy':
        return {
            'guid': GUID_BASE[0] + slot,
            'conf_id': int(conf_id),
            'hero_lv': 1,
            'hero_star': 1,
            'wguid': GUID_BASE[0] + slot,
            'system_skill_levels': [1] * skill_slot_count(conf_id),
            # HeroStore 的默认 GUID 缓存来自 HeroItemInfo.type == HT_MAIN(1)，
            # 这一位不能丢（上游 main-hero.js 注释）
            'type': int(hero_type),
            # 必须正好 5 个：AccessoryManager.CheckAccessorySlotReddot 直接按
            # slot-1 索引 HeroData 的 oguid 列表，空数组会 IndexOutOfRange，
            # 导致整个 RedDot 批次中止（实测 "RedDot batch aborted"）。
            'oguid': [0] * HERO_ACCESSORY_SLOT_COUNT,
            'favorability_lv': 1,
            'favorability_exp': 0,
        }
    # [FIX-49] 用真实 guid 公式：(1<<56)|(conf<<32)|account。
    #   之前默认走 legacy 分支，guid 被写死成 GUID_BASE=1000。
    #   对比官方 Player.log 发现关键差异：
    #     官方：LoadFormation -> CreateFormationEntity -> EntityManager:CreateAvatarHero
    #            -> OnHeroEntityCreated -> CheckFormationReady -> SetMainControl
    #     我们：LoadFormation -> CheckFormationReady -> SetMainControl（**没有创建**）
    #   说明客户端认为编队里没有"可创建的英雄"——guid=1000 不是合法 guid
    #   （公式算出来 199001 对应 72912298561985620），查不到模型就跳过创建，
    #   随后 SetMainControl 拿到 0 号实体 → AttributeService 查表失败 → NRE。
    _g = hero_guid(conf_id, account_id)
    _rk = _hrank()
    _eq_on = os.environ.get('AZUR_EQUIPMENT', '1').strip() not in ('0', '', 'false', 'False')
    return {
        'guid': _g,
        # [R20] AZUR_EQUIPMENT=1 时默认未装备武器（wguid=0），避免指向不存在的占位 guid=1000
        'wguid': 0 if _eq_on else 1000,
        'conf_id': int(conf_id),
        # [R10/R19] 等级/突破/星级/技能等级走 GM 覆盖层（data/player.json）
        'hero_lv': _hlv(),
        'hero_exp': 0,
        'hero_rank': _rk,
        'hero_star': _hstar(),
        'hero_grade': 0,
        'hero_rank_reward': 0,
        'rune_ids': [0] * content.hero_rank_slot_count(conf_id, _rk),
        'system_skill_levels': [_hsklv()] * skill_slot_count(conf_id),
        'type': int(hero_type),
        'hero_skin': int(conf_id),
        'favorability_lv': 1,
        'oguid': [0] * HERO_ACCESSORY_SLOT_COUNT,
    }


GUID_BASE = [int(os.environ.get('AZUR_GUID_BASE', '1000'))]


def _hlv():
    try:
        return max(1, int(_override().get('hero_lv') or os.environ.get('AZUR_HERO_LV') or 1))
    except Exception:
        return 1


def _hrank():
    try:
        v = _override().get('hero_rank')
        if v is None:
            v = os.environ.get('AZUR_HERO_RANK')
        return max(1, int(v if v not in (None, '') else 1))
    except Exception:
        return 1


def _hstar():
    try:
        v = _override().get('hero_star')
        if v is None:
            v = os.environ.get('AZUR_HERO_STAR')
        return max(0, int(v if v not in (None, '') else 0))
    except Exception:
        return 0


def _hsklv():
    try:
        return max(1, int(_override().get('skill_lv') or os.environ.get('AZUR_SKILL_LV') or 1))
    except Exception:
        return 1


def _map_from_env(default=100):
    """basic_info.map_id 必须和 9103 里宣告的 map_id 一致。

    拆 PlayerDataCenter.CreateMyPlayer 发现：它先调一个检查函数，
    该函数读 this+0x10 对象的 +0x10 这个 int，**为 0 就打错误码 0x67(103) 并跳过创建**。
    我们一直把 basic_info.map_id 写死成 100，而实际进的是 102（序章），
    两边不一致，很可能就是那个检查失败的原因。
    """
    try:
        v = int(os.environ.get("AZUR_MAP_ID", "0") or 0)
        return v if v > 0 else default
    except Exception:
        return default


def _guide_all():
    """把 guide_group 里每一组都标成已完成（sub_id=0）。"""
    if os.environ.get('AZUR_GUIDE_ALL', '1') != '1':
        return []
    try:
        out = []
        for row in content.table('guide_group')[:300]:
            gid = int(row.get('id') or 0)
            if gid > 0:
                out.append({'id': gid, 'sub_id': 0, 'complete': True})
        return out
    except Exception:
        return []


def basic_info(pid, name=b"Tester", sex=2, now=None, zone_id=ZONE_ID, map_id=None):
    now = int(now or time.time())
    return {
        'id': int(pid),
        'zone_id': int(zone_id),
        'name': name,
        'sex': int(sex),
        'birth': 0,
        'lv': 1,
        'offlinetm': 0,
        'onlinetm': now,
        'is_busy': False,
        # 钩子：work/server/data/wardrobe.json 存在就按它填 parts/avatars
        'wardrobe': content.wardrobe(sex=int(sex)),
        'sign': b'',
        'account': b64(str(pid)),
        'regtm': now,
        'gold': 0,
        'diamond': 0,
        'exp': 0,
        'home_lv': 1,
        'info': {},
        'detail_info': {},
        'lend_info': {'can_lend_num': 0, 'last_lend_time': 0},
        'language': 1,
        'birthday': {'month': 1, 'day': 1} if HERO_MODE == 'sandbox' else {},
        'world_time': now,
        'is_created': True,
        # [FIX-94] skip_guide 是「新手引导是否已跳过」的开关（CommonMsg.proto:468 field 33）。
        #   参考实现 guide-progress.js 明确用它：state.player.basic_info.skip_guide。
        #   我们原来 normal 档写 0 —— 等于告诉客户端「引导没跳过」→ 客户端进新手引导态：
        #   右上角出现「跳过引导」按钮（未到可跳过的步，点不动），输入被锁（只能呼鼠标），
        #   中间挂网络加载指示，10 秒后端口自检判死 -> 弹「当前连接失效」。
        #   现在默认 1（= 引导已完成/已跳过）；AZUR_SKIP_GUIDE=0 可回退做 A/B。
        'skip_guide': int(os.environ.get('AZUR_SKIP_GUIDE', '1')),
        'nest_guide_finish': 1,
        'apparel_info': {},
        'clothes_info': content.default_clothes_info(sex=int(sex)),
        'last_sex_wardrobe': content.wardrobe(sex=int(sex)),
        'map_id': int(map_id if map_id is not None else _map_from_env()),
        'team_id': 1,
    }


def group_mgrs(main_guid, count=10, slots=3):
    groups = []
    for i in range(count):
        hero_slots = [{'hero_id': 0, 'pet_id': 0} for _ in range(slots)]
        groups.append({
            'id': i + 1,
            # [R15] Group.group_name 在 proto 中是 bytes，pbcodec 直接写原始字节；
            #   之前误用 b64(...) 把 UTF-8 再做了一次 base64（显示为 "6Zif5LyNMg=="），现改回原始 UTF-8。
            'group_name': (u'\u961f\u4f0d%d' % (i + 1)).encode('utf-8'),
            'heros': hero_slots,
            'control': 0,
        })
    groups[0]['heros'][0]['hero_id'] = main_guid
    groups[0]['control'] = main_guid
    # [R14] 可选环境变量 AZUR_TEAM_HEROES=101008,107001,107002 预置 1 队成员（用于二分/直接体验多角色切换）
    _th_env = (os.environ.get('AZUR_TEAM_HEROES') or '').strip()
    if _th_env:
        _pid_env = int(os.environ.get('AZUR_PID', '1737186388') or 1737186388)
        _cids = [int(x.strip()) for x in _th_env.split(',') if x.strip().isdigit()][:slots]
        if _cids:
            for _si, _cid in enumerate(_cids):
                groups[0]['heros'][_si]['hero_id'] = hero_guid(_cid, _pid_env)
            groups[0]['control'] = groups[0]['heros'][0]['hero_id']
    # LurukaPS 上游 2026-12-03 的 group_mgrs 有两条：type=1（队伍编队，10 队）
    # 与 type=6（空 groups）。私服此前只发 type=1，客户端按 type 取管理器时
    # type=6 取不到 → FormationComponent 里相关查询得 nil。
    # 注意：GroupManager.src 是 enum(Protocal.Cs.GroupManagerChangeSrc)，
    # proto_index 里查不到它的定义 —— 早期把它当 message 编成 0x32 0x00，
    # 客户端直接 "5001 解析失败: Invalid wire-type"。这里不发 src（默认 0）。
    return [
        {'groups': groups, 'cur_group': 1, 'type': 1, 'last_group': 1},
        {'groups': [], 'cur_group': 1, 'type': 6, 'last_group': 1},
    ]


HERO_MODE = os.environ.get('AZUR_HERO_MODE', 'normal')   # normal | sandbox | none


def hero_list(pid):
    """normal = 只有主角一个（上游 seedNormalAssets）；
    sandbox = 全 isUsable 英雄；none = 空"""
    if HERO_MODE == 'none':
        return []
    if HERO_MODE == 'sandbox':
        return [hero_item(c, pid, 1 if c == MAIN_HERO_CONF else 0, i)
                for i, c in enumerate(usable_hero_ids())]
    if HERO_MODE == 'count':
        # [FIX-76] 按数量发英雄，用来对齐 5001 的体量。
        #   实测：1 个英雄 → PlayerData 486 字节；23 个 → 1550 字节；
        #   官方 5001 整包明文 1112 字节 ≈ 13 个英雄。
        #   主角永远排第一，保证 heroes[0] 就是主控。
        try:
            n = int(os.environ.get('AZUR_HERO_COUNT', '13') or 13)
        except Exception:
            n = 13
        ids = [MAIN_HERO_CONF] + [c for c in usable_hero_ids() if c != MAIN_HERO_CONF]
        return [hero_item(c, pid, 1 if c == MAIN_HERO_CONF else 0, i)
                for i, c in enumerate(ids[:max(1, n)])]
    return [hero_item(MAIN_HERO_CONF, pid, 1, 0)]


def main_guid(pid):
    """当前形状下主角英雄的真实 guid（9103 WorldMapGroup 必须用同一个）"""
    return hero_item(MAIN_HERO_CONF, pid, 1, 0)['guid']


def player_data(pid, name=b'Tester', sex=2, now=None):
    """返回可直接喂给 pbcodec.encode('protocal.cs.PlayerData', ...) 的 dict"""
    now = int(now or time.time())
    heroes = hero_list(pid)
    main_guid = heroes[0]['guid'] if heroes else 0
    for h in heroes:
        if h['conf_id'] == MAIN_HERO_CONF:
            main_guid = h['guid']
            break
    # [R12] AliveStateType (OB 1.0.0.30 / CommonMsg.proto:229): AST_Alive=0, AST_Dead=1, AST_OverHurt=2
    _alive = int(os.environ.get('AZUR_ALIVE_STATE', '0') or 0)
    _env_hp = int(os.environ.get('AZUR_BATTLE_HP', '0') or 0)
    _battle_infos = []
    for _h in heroes:
        _mhp, _msp = content.hero_battle_limits(_h['conf_id'], _h.get('hero_lv', 1), hero=_h)
        _hp = min(_env_hp, _mhp) if _env_hp > 0 else _mhp
        _battle_infos.append({
            'hero_id': _h['guid'],
            'hp': max(1, _hp),
            'sp': _msp,
            'alive_state': _alive,
            'time': 0,
            'rescue_val': 0,
        })
    if not _battle_infos and main_guid:
        _battle_infos.append({'hero_id': main_guid, 'hp': max(1, _env_hp or 15000), 'sp': 100,
                              'alive_state': _alive, 'time': 0, 'rescue_val': 0})
    _bc_on = os.environ.get('AZUR_BAG_CURRENCY', '1') not in ('0', '', 'false', 'False')
    _currs = content.starter_currencies() if _bc_on else {1: 100, 2: 100, 3: 1000, 4: 1000}
    _bi = basic_info(pid, name=name, sex=sex, now=now)
    if _bc_on:
        _bi['diamond'] = int(_currs.get(1, 0))
        _bi['gold'] = int(_currs.get(2, 0))
    data = {
        'basic_info': _bi,
        'heros_info': {
            'heros': heroes,
            'battle_infos': _battle_infos,
        },
        'attr_infos': content.attr_infos_payload(_currs),
        'sbag_infos': {'items': content.starter_bag_items() if _bc_on else []},
        'soulessence_infos': {'soulessences': []},
        'group_mgrs': group_mgrs(main_guid),
        # [FIX-94] 引导进度：参考实现说「每个 (id, sub_id) 记一条，sub_id==0 才算整组完成」。
        #   把 guide_group 的 270 组全部标成已完成，客户端就不该再进引导态。
        #   AZUR_GUIDE_ALL=0 可回到空列表做 A/B。
        'guide_infos': {'infos': _guide_all()},
    }
    # [P0-GM] 应用 data/player.json 覆盖（GM 面板写入，热生效）
    _ovr = _override()
    if _ovr:
        _bi = data['basic_info']
        for _k in ('gold', 'diamond', 'exp', 'lv', 'home_lv'):
            if _k in _ovr:
                try:
                    _bi[_k] = int(_ovr[_k])
                except Exception:
                    pass
        # 镜像同步 diamond(1)/gold(2) 到 attr_infos（MyPlayerData.GetCurrencyNum 读 attr_infos）
        _currs[1] = int(_bi.get('diamond') or 0)
        _currs[2] = int(_bi.get('gold') or 0)
        # 道具：严格校验 common_item 与 currency 分流，避免把货币 ID(1/2) 误塞进 sbag_infos.items
        if isinstance(_ovr.get('items'), list):
            _ci_ids = {int(r['id']) for r in content.table('common_item') if isinstance(r, dict) and r.get('id') is not None}
            _cu_ids = {int(r['id']) for r in content.table('currency') if isinstance(r, dict) and r.get('id') is not None}
            _by_iid = {int(it['itemid']): dict(it) for it in data['sbag_infos']['items']}
            _next_guid = max([int(it.get('guid') or 0) for it in _by_iid.values()] + [0]) + 1
            for _i, _it in enumerate(_ovr['items']):
                if not isinstance(_it, dict):
                    continue
                _iid = int(_it.get('itemid', _it.get('item_id', 0)) or 0)
                _num = int(_it.get('itemnum', _it.get('item_num', 0)) or 0)
                if not _iid or _num <= 0:
                    continue
                if _iid in _ci_ids:
                    _g = int(_it.get('guid') or (_by_iid[_iid]['guid'] if _iid in _by_iid else _next_guid))
                    if _iid not in _by_iid and _g >= _next_guid:
                        _next_guid = _g + 1
                    _by_iid[_iid] = {'itemid': _iid, 'itemnum': _num, 'itemtype': 3, 'guid': _g}
                elif _iid in _cu_ids:
                    _currs[_iid] = max(int(_currs.get(_iid) or 0), _num)
                    if _iid == 1:
                        _bi['diamond'] = _currs[1]
                    elif _iid == 2:
                        _bi['gold'] = _currs[2]
            data['sbag_infos']['items'] = list(_by_iid.values())
        data['attr_infos'] = content.attr_infos_payload(_currs)

    # settings/home_settings/custom_options 的 entries 类型在 dump 里是
    # UNRESOLVED_40720/40513，线类型不可判定 —— 不发（上游 JS 编码器知道真类型，
    # 我们不知道，乱发就是 Invalid wire-type）。
    return pbguard.prune(data, 'protocal.cs.PlayerData')
