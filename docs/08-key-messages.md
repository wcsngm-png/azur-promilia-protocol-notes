# 08 · 关键消息的字段布局

只列**必须自己构造**的那些消息。字段名/编号/tag 来自客户端自带的 protobuf descriptor。

> 发送端务必遵守两件事：
> 1. **线类型要对**（enum 是 varint，message 是 length-delimited）。
>    把 enum 当 message 编成 `tag<<3|2, len=0`，客户端会抛
>    `ProtoException: Invalid wire-type`，整条消息解析失败。
> 2. **不认识的类型宁可不发**，也不要猜。见 `05-dead-ends.md` §5。

## `protocal.cs.WorldMapNotify`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `cmd` | `uint32` |  |
| 2 | `creator_id` | `uint32` |  |
| 3 | `map_id` | `uint32` |  |
| 4 | `notify_id` | `uint32` |  |
| 5 | `player_id` | `uint32` |  |
| 6 | `map_info` | `Protocal.Cs.WorldMap` |  |
| 9 | `chats` | `WorldMapChat` | 是 |
| 10 | `zone_id` | `uint32` |  |
| 11 | `client_trans_data` | `uint32` |  |
| 13 | `area_id` | `uint32` |  |
| 14 | `area_line` | `uint32` |  |
| 15 | `extra_data` | `Protocal.Cs.WorldMapExtra` |  |
| 16 | `boss_refresh_infos` | `UNRESOLVED_36393` |  |

## `protocal.cs.WorldMap`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `creator_id` | `uint32` |  |
| 2 | `map_id` | `uint32` |  |
| 3 | `exist` | `bool` |  |
| 4 | `players` | `WorldMapPlayer` | 是 |
| 9 | `objs` | `WorldObj` | 是 |
| 10 | `default_objs` | `uint32` | 是 |
| 11 | `del_objs` | `uint32` | 是 |
| 12 | `area_id` | `uint32` |  |
| 13 | `area_line` | `uint32` |  |
| 14 | `campaign_start` | `Protocal.Cs.CSCampaignStart` |  |
| 15 | `map_ele` | `Protocal.Cs.WolrdMapElement` |  |

## `protocal.cs.WorldMapPlayer`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `player_id` | `uint32` |  |
| 2 | `move` | `MoveInfo` | 是 |
| 3 | `status` | `uint32` |  |
| 4 | `host` | `bool` |  |
| 5 | `zone` | `uint32` |  |
| 6 | `face` | `Protocal.Cs.WardrobeInfo` |  |
| 7 | `name` | `bytes` |  |
| 8 | `group` | `Protocal.Cs.WorldMapGroup` |  |
| 9 | `mount` | `uint64` |  |
| 10 | `mount_status` | `uint32` |  |
| 11 | `reason` | `uint32` |  |
| 12 | `mount_move` | `Protocal.Cs.MoveInfo` |  |
| 13 | `pet_move` | `Protocal.Cs.MoveInfo` |  |
| 14 | `apparel_info` | `Protocal.Cs.ApparelInfo` |  |
| 15 | `clothes_info` | `Protocal.Cs.ClothesInfo` |  |
| 16 | `skin_id` | `uint32` |  |
| 17 | `platform_type` | `uint32` |  |
| 18 | `platform_account_id` | `string` |  |
| 19 | `platform_online_id` | `string` |  |

## `protocal.cs.WorldMapGroup`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `heros` | `uint64` | 是 |
| 2 | `control` | `uint64` |  |
| 3 | `hero_mid` | `uint64` | 是 |
| 4 | `pets` | `uint64` | 是 |
| 6 | `pet_cfgid` | `uint32` | 是 |

## `protocal.cs.MoveInfo`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `pos` | `Protocal.Cs.Position` |  |
| 2 | `move_status` | `uint32` |  |
| 3 | `angle` | `uint32` |  |
| 4 | `area_id` | `uint32` |  |
| 5 | `dir_x` | `int32` |  |
| 6 | `dir_y` | `int32` |  |
| 7 | `is_ground` | `uint32` |  |
| 8 | `velocity` | `Protocal.Cs.Position` |  |
| 9 | `timestamp` | `uint64` |  |
| 10 | `dir_z` | `int32` |  |
| 11 | `pitch` | `uint32` |  |
| 12 | `axis_x` | `int32` |  |
| 13 | `axis_y` | `int32` |  |

## `protocal.cs.Position`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `x` | `int32` |  |
| 2 | `y` | `int32` |  |
| 3 | `z` | `int32` |  |

## `protocal.cs.WorldObj`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `obj_id` | `uint32` |  |
| 2 | `active` | `bool` |  |
| 3 | `complete` | `bool` |  |
| 4 | `time` | `uint32` |  |
| 5 | `next_time` | `uint32` |  |
| 6 | `expand_data` | `ExpandData` |  |
| 7 | `state_data` | `StateData` |  |
| 8 | `last_reward_step` | `uint32` |  |
| 9 | `pos` | `Protocal.Cs.Position` |  |
| 10 | `across_day` | `bool` |  |
| 11 | `gm_level` | `uint32` |  |
| 12 | `gm_dungeon_id` | `uint32` |  |
| 13 | `gm_dungeon_group_idx` | `uint32` |  |

## `protocal.cs.PlayerData`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `basic_info` | `Protocal.Cs.PlayerBasicInfo` |  |
| 3 | `heros_info` | `Protocal.Cs.PlayerHerosInfo` |  |
| 5 | `sbag_infos` | `Protocal.Cs.BagInfo` |  |
| 6 | `attr_infos` | `Protocal.Cs.PlayerAttrInfo` |  |
| 8 | `soulessence_infos` | `Protocal.Cs.SoulEssenceBagInfo` |  |
| 20 | `group_mgrs` | `GroupManager` | 是 |
| 27 | `guide_infos` | `Protocal.Cs.GuideInfo` |  |
| 29 | `settings` | `Protocal.Cs.GameClientSetting` |  |
| 30 | `home_settings` | `Protocal.Cs.GameClientSetting` |  |
| 31 | `catch_world_boss_info` | `Protocal.Cs.PlayerCatchWorldBossInfo` |  |
| 32 | `custom_options` | `Protocal.Cs.ClientCustomOptions` |  |

## `protocal.cs.PlayerBasicInfo`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `id` | `uint32` |  |
| 2 | `zone_id` | `uint32` |  |
| 3 | `name` | `bytes` |  |
| 4 | `sex` | `uint32` |  |
| 5 | `birth` | `uint32` |  |
| 6 | `lv` | `uint32` |  |
| 7 | `offlinetm` | `uint32` |  |
| 8 | `onlinetm` | `uint32` |  |
| 9 | `is_busy` | `bool` |  |
| 10 | `wardrobe` | `Protocal.Cs.WardrobeInfo` |  |
| 11 | `sign` | `bytes` |  |
| 12 | `account` | `bytes` |  |
| 13 | `regtm` | `int32` |  |
| 14 | `gold` | `int32` |  |
| 15 | `diamond` | `int32` |  |
| 16 | `exp` | `int32` |  |
| 17 | `home_lv` | `int32` |  |
| 18 | `info` | `Protocal.Cs.SimpleShowInfo` |  |
| 19 | `detail_info` | `Protocal.Cs.ComplexShowInfo` |  |
| 20 | `lend_info` | `Protocal.Cs.PetlendBasicInfo` |  |
| 21 | `language` | `int32` |  |
| 22 | `lock_system` | `uint32` | 是 |
| 23 | `preffix_title` | `uint32` |  |
| 24 | `suffix_title` | `uint32` |  |
| 25 | `little_avatar` | `bytes` |  |
| 26 | `last_change_name_time` | `uint32` |  |
| 27 | `birthday` | `Protocal.Cs.PlayerBirthdayInfo` |  |
| 28 | `world_time` | `uint32` |  |
| 29 | `stand_plates` | `Protocal.Cs.StandPlatesInfo` |  |
| 30 | `hero_gift_info` | `Protocal.Cs.HeroSendGiftInfo` |  |
| 31 | `is_created` | `bool` |  |
| 32 | `scene_showcase` | `SceneShowcase` | 是 |
| 33 | `skip_guide` | `uint32` |  |
| 34 | `apparel_info` | `Protocal.Cs.ApparelInfo` |  |
| 35 | `show_case` | `uint32` |  |
| 36 | `show_case_id` | `uint32` |  |
| 37 | `team_id` | `uint64` |  |
| 38 | `map_id` | `uint32` |  |
| 39 | `nest_star` | `uint32` |  |
| 40 | `nest_guide_finish` | `uint32` |  |
| 41 | `clothes_info` | `Protocal.Cs.ClothesInfo` |  |
| 42 | `last_sex_wardrobe` | `Protocal.Cs.WardrobeInfo` |  |
| 43 | `dungeon_unlock_list` | `UNRESOLVED_37093` |  |
| 44 | `skin_id` | `uint32` |  |
| 45 | `deleted` | `bool` |  |
| 46 | `is_internal_account` | `bool` |  |
| 47 | `active_door_scene` | `UNRESOLVED_36005` |  |
| 52 | `platform_account_id` | `string` |  |
| 53 | `platform_online_id` | `string` |  |
| 54 | `platform_type` | `uint32` |  |

## `protocal.cs.HeroItemInfo`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `guid` | `uint64` |  |
| 2 | `hero_lv` | `uint32` |  |
| 3 | `hero_exp` | `uint32` |  |
| 4 | `hero_rank` | `uint32` |  |
| 5 | `wguid` | `uint32` |  |
| 6 | `system_skill_levels` | `uint32` | 是 |
| 7 | `hero_star` | `uint32` |  |
| 9 | `oguid` | `uint32` | 是 |
| 10 | `waguid` | `uint32` |  |
| 12 | `pet_id` | `uint64` |  |
| 13 | `favorability_exp` | `uint32` |  |
| 14 | `favorability_lv` | `uint32` |  |
| 15 | `trail` | `bool` |  |
| 16 | `conf_id` | `uint32` |  |
| 17 | `store_favor_rewards` | `uint32` | 是 |
| 18 | `rune_ids` | `uint32` | 是 |
| 19 | `type` | `uint32` |  |
| 20 | `trial_pet` | `uint64` |  |
| 21 | `hero_rank_reward` | `uint64` |  |
| 22 | `furnitures` | `uint32` | 是 |
| 23 | `fight_favorability_exp` | `uint32` |  |
| 24 | `dorm_id` | `uint32` |  |
| 25 | `daily_gift_num` | `uint32` |  |
| 26 | `hero_grade` | `uint32` |  |
| 27 | `hero_skin` | `uint32` |  |
| 28 | `char_kibo_state` | `uint32` |  |
| 29 | `ornament_set_id` | `uint64` |  |
| 30 | `ornament_set_day` | `int64` |  |

## `protocal.cs.PlayerHerosInfo`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `heros` | `HeroItemInfo` | 是 |
| 2 | `battle_infos` | `GroupHero` | 是 |

## `protocal.cs.WardrobeInfo`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `parts` | `PartInfo` | 是 |
| 2 | `sex` | `uint32` |  |
| 3 | `height` | `uint32` |  |
| 4 | `avatars` | `AvatarPair` | 是 |
| 5 | `complexion` | `uint32` |  |
| 6 | `present` | `uint32` |  |

## `protocal.cs.PartInfo`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `type` | `uint32` |  |
| 2 | `id` | `uint32` |  |
| 3 | `colors` | `ColorPair` | 是 |
| 4 | `color_formular_ids` | `uint32` | 是 |
| 5 | `stocks` | `uint32` |  |

## `protocal.cs.ColorPair`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `index` | `uint32` |  |
| 2 | `color_id` | `uint32` |  |

## `protocal.cs.AvatarPair`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `avatar_type` | `string` |  |
| 2 | `avatar_url` | `string` |  |

## `protocal.cs.GroupManager`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `groups` | `Group` | 是 |
| 3 | `cur_group` | `uint32` |  |
| 4 | `type` | `uint32` |  |
| 5 | `last_group` | `uint32` |  |
| 6 | `src` | `Protocal.Cs.GroupManagerChangeSrc` |  |

## `protocal.cs.Group`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `id` | `uint32` |  |
| 2 | `heros` | `GroupHeroPos` | 是 |
| 3 | `group_name` | `bytes` |  |
| 4 | `control` | `uint64` |  |
| 5 | `pet_duel_group_info` | `bytes` |  |

## `protocal.cs.GroupHeroPos`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `hero_id` | `uint64` |  |
| 2 | `pet_id` | `uint64` |  |

## `protocal.cs.SCEnterGame`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `data` | `Protocal.Cs.PlayerData` |  |
| 2 | `reconnect` | `bool` |  |
| 3 | `time_zone` | `int32` |  |
| 4 | `time` | `uint32` |  |
| 5 | `time_msec` | `uint32` |  |
| 6 | `player_id` | `uint32` |  |
| 7 | `server_token` | `string` |  |
| 8 | `rc4_key` | `bytes` |  |
| 9 | `ntf_seq` | `uint32` |  |
| 10 | `req_seq` | `uint32` |  |
| 11 | `line_id` | `uint32` |  |
| 12 | `server_id` | `string` |  |
| 13 | `node_id` | `string` |  |
| 14 | `global_zone_id` | `uint32` |  |

## `protocal.cs.SCLogin`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `open_id` | `string` |  |
| 2 | `pid` | `uint32` |  |
| 3 | `server_token` | `string` |  |
| 4 | `guid` | `uint32` |  |
| 5 | `sign` | `uint64` |  |

## `protocal.cs.SCProtoGMSystemCloseSync`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `syslist` | `GameSystemInfo` | 是 |

## `protocal.cs.GameSystemInfo`

| tag | 字段 | 类型 | 重复 |
|---|---|---|---|
| 1 | `sysId` | `uint32` |  |
| 2 | `status` | `uint32` |  |
| 3 | `reason` | `string` |  |

## 几个容易踩的字段

| 消息 | 字段 | 坑 |
|---|---|---|
| `WorldMapNotify` | `creator_id` / `player_id` / `notify_id` | **都是玩家 id**，不是 1 |
| `WorldMapNotify` | `cmd` | 256 / 49 / 19，见 `03-login-sequence.md` §3 |
| `WorldMap` | `area_id` | 必须是 `world_area` 里的真实 id |
| `WorldMap` | `objs` | `WorldObj` 列表，`obj_id` 必须是真表 `worldmap_<map>` 里的 id |
| `MoveInfo` | `pos` / `angle` | 坐标 = 米 × 100 取整；`angle` 直接用表里的第 5 个值 |
| `MoveInfo` | `timestamp` | uint64 毫秒 |
| `HeroItemInfo` | `oguid` | **必须正好 5 个**，空数组会让客户端红点越界 |
| `HeroItemInfo` | `system_skill_levels` | 长度 = 该英雄 `skillSystem` 的条目数（主角 6） |
| `PlayerBasicInfo` | `name` | **原始 UTF-8**，不做 base64 |
| `PlayerBasicInfo` | `sex` / `wardrobe` | 缺这两个客户端建不出角色模型 |
| `GroupManager` | `src` | 是 **enum**，不是 message —— 编错就是 Invalid wire-type |
