# 07 · 消息 ID 速查

本项目中实际用到的消息 id（命名来自客户端自带的 protobuf descriptor）。
**这不是完整列表**——完整 descriptor 里有 1000+ 条，这里只收了与登录、进场、
大世界、家园、宠物相关、且我们验证过行为的那些。

| id | 名称 | 请求 | 响应 |
|---|---|---|---|
| 503 | `CSProtoPing` | `cs.CSPing` | `cs.SCPing` |
| 504 | `CSProtoRecycle` | `—` | `cs.ProtoNullRsp` |
| 1001 | `CSProtoLogin` | `cs.CSLogin` | `cs.SCLogin` |
| 5001 | `CSProtoEnterGame` | `cs.CSEnterGame` | `cs.SCEnterGame` |
| 5008 | `CSProtoSyncPlayerData` | `—` | `cs.PlayerData` |
| 5011 | `CSProtoEnterGameCallbackStart` | `—` | `cs.SCEnterGameCallbackStart` |
| 5014 | `CSProtoEnterGameToken` | `—` | `cs.SCEnterGameToken` |
| 5015 | `CSProtoEnterGameType` | `—` | `cs.SCEnterGameType` |
| 5023 | `CSProtoPlayerClothesInfoChange` | `cs.ClothesInfo` | `cs.ProtoNullRsp` |
| 5104 | `CSProtoStandPlatesBagInfo` | `—` | `cs.AllStandPlatesBagInfo` |
| 6014 | `CSProtoCharDataGetAll` | `—` | `cs.SCCharDataAll` |
| 6031 | `CSProtoAllEquipOrnamentSync` | `—` | `cs.SCGetAllEquipOrnament` |
| 6061 | `CSProtoStorySync` | `—` | `cs.SCStorySync` |
| 6102 | `CSProtoHomeSync` | `—` | `cs.SCHomeSync` |
| 6137 | `CSProtoChangeShowHero` | `cs.CSChangeShowHero` | `cs.ProtoNullRsp` |
| 6138 | `CSProtoChangeShowPet` | `cs.CSChangeShowPet` | `cs.ProtoNullRsp` |
| 6141 | `CSProtoChangeStandPlates` | `cs.StandPlatesInfo` | `cs.ProtoNullRsp` |
| 6143 | `CSProtoChangeSceneShowcase` | `cs.CSChangeSceneShowcase` | `cs.ProtoNullRsp` |
| 6144 | `CSProtoChangeShowcaseType` | `cs.CSUint32` | `cs.ProtoNullRsp` |
| 6145 | `CSProtoChangeShowcaseId` | `cs.CSUint32` | `cs.ProtoNullRsp` |
| 6215 | `SCProtoHomeHeroStoryInfoNtf` | `—` | `cs.SCHomeHeroStoryInfo` |
| 6229 | `CSProtoSCHomeexchanceObj` | `—` | `cs.SCExchangeObj` |
| 6517 | `CSProtoPetInfoSync` | `—` | `cs.SCPetInfoSync` |
| 6518 | `CSProtoPetEggInfoSync` | `—` | `cs.SCPetEggInfoSync` |
| 6519 | `CSProtoIncubationInfoSync` | `—` | `cs.SCIncubationInfoSync` |
| 6547 | `CSProtoPetBoxInfoSync` | `—` | `cs.CSPetBoxInfoSync` |
| 6565 | `CSProtoRideMountInfo` | `—` | `cs.PlayerMountInfo` |
| 6580 | `SCProtoSocialEmoticonsSyncInfo` | `—` | `cs.SCPlayerSocialEmoticonsSync` |
| 6592 | `SCProtoVehicleDataSync` | `—` | `cs.SCVehicleDataSync` |
| 6601 | `CSProtoDailyActiveInfoSync` | `—` | `cs.PlayerActiveInfo` |
| 9100 | `CSProtoEnterWorldMap` | `cs.CSEnterWorldMap` | `cs.ProtoNullRsp` |
| 9103 | `CSProtoWorldMapSync` | `—` | `cs.WorldMapNotify` |
| 9104 | `CSProtoWorldMapInfoSync` | `—` | `cs.WorldMap` |
| 9105 | `CSProtoWorldMapPointSync` | `—` | `cs.CSRepeatedUint32` |
| 9108 | `CSProtoWorldMapReturnLast` | `cs.ProtoNullRsp` | `cs.ProtoNullRsp` |
| 9115 | `CSProtoWorldMapLevelSync` | `—` | `cs.SCLevelSync` |
| 9121 | `CSProtoWorldBossChestInfoSync` | `—` | `cs.SCWorldBossChestInfoNtf` |
| 9125 | `CSProtoWorldExplorationSync` | `—` | `cs.SCExplorationSync` |
| 9126 | `CSProtoWorldMapMarkListSync` | `—` | `cs.CSWorldMapMark` |
| 9131 | `CSProtoWorldBuffSync` | `—` | `cs.CSWordBuffSync` |
| 9132 | `CSProtoWorldPoint` | `cs.CSWorldMapPointTransport` | `cs.ProtoNullRsp` |
| 9133 | `CSProtoWorldObjInteract` | `cs.CSWorldMapObjInteract` | `cs.SCWorldMapObjInteract` |
| 9142 | `SCProtoServerDamageModeSync` | `—` | `cs.SCServerDamageModeSync` |
| 9147 | `CSProtoWorldCheckpointSync` | `—` | `cs.SCWorldCheckpointSync` |
| 9180 | `SCProtoMassKiboSync` | `—` | `cs.MassKiboSync` |
| 9190 | `CSProtoWorldEcologySync` | `—` | `cs.SCWorldEcologySync` |
| 9198 | `SCProtoDynamicObjRefreshNtf` | `—` | `cs.SCDynamicObjInfosSync` |
| 9205 | `SCProtoPausableClockSync` | `—` | `cs.SCPausableClockSync` |
| 9400 | `CSProtoPlayableSync` | `—` | `cs.PlayableSync` |
| 9512 | `CSProtoMultiCampaignInfoSync` | `—` | `cs.SCMultiCampaignInfoSync` |
| 9600 | `CSProtoRedPointSync` | `—` | `cs.SCRedPointSync` |
| 9616 | `CSProtoSyncArchiveGrowupData` | `—` | `cs.SyncArchiveGrowupData` |
| 9700 | `CSProtoGachaData` | `—` | `cs.SCGetGachaInfo` |
| 9790 | `SCProtoClothesInfoSync` | `—` | `cs.SCClothesInfo` |
| 9805 | `CSProtoPinchFaceDataUp` | `cs.WardrobeInfo` | `cs.ProtoNullRsp` |
| 9810 | `CSProtoPhotoGraphTempletSync` | `—` | `cs.AllPhotoGraphTempletInfo` |
| 9813 | `SCProtoPresetWardrobeSync` | `—` | `cs.PresetWardrobeInfo` |
| 9815 | `SCProtoPresetClothesInfoSync` | `—` | `cs.PresetClothesInfo` |
| 9816 | `CSProtoPresetClothesInfoReq` | `cs.ClothesInfo` | `cs.ProtoNullRsp` |
| 9853 | `CSProtoTaskSync` | `—` | `cs.SCTaskSync` |
| 9865 | `CSProtoTaskRandomAreaSync` | `—` | `cs.SCTaskRandomAreaSync` |
| 9871 | `CSProtoGMSystemCloseSync` | `—` | `cs.SCProtoGMSystemCloseSync` |
| 9900 | `CSProtoAchievementSync` | `—` | `cs.SCAchievementSync` |
| 9907 | `CSProtoOpenPageSync` | `—` | `cs.CSRepeatedUint32` |
| 9909 | `SCProtoConditionRecord` | `—` | `cs.CSRepeatedUint32` |
| 9942 | `CSProtoChatEmojiSync` | `—` | `cs.AllChatEmojiInfo` |
| 9948 | `CSProtoChatGetShieldList` | `cs.CSChatGetShieldList` | `cs.SCChatGetShieldList` |
| 9949 | `SCProtoChatBubbleSync` | `—` | `cs.SCChatBubbleInfo` |
| 9951 | `SCProtoChatBackgroundSync` | `—` | `cs.SCChatBackgroundInfo` |
| 9953 | `CSProtoChatGetIsolateList` | `cs.CSChatGetIsolateList` | `cs.SCChatGetIsolateList` |
| 9962 | `CSProtoStaminaSync` | `—` | `cs.ProtoNullRsp` |
| 9970 | `CSProtoPamiMailSync` | `—` | `cs.SCPamiMailSync` |
| 10006 | `CSProtoHeroAttrInfoSync` | `—` | `cs.SCHeroAttrInfoSync` |
| 10009 | `CSProtoObjBattleInfoSync` | `—` | `cs.SCObjBattleInfoSync` |
| 10300 | `CSProtoTitleGetList` | `—` | `cs.TitleList` |
| 10301 | `CSProtoTitleChange` | `cs.CSChangeTitle` | `cs.ProtoNullRsp` |
| 10400 | `CSProtoActivitySync` | `—` | `cs.ActivitySync` |
| 10441 | `CSProtoShareFirstReward` | `cs.CSUint32` | `cs.Rewards` |
| 10442 | `CSProtoShareFirstRewardSync` | `—` | `cs.SCShareFirstRewardSync` |
| 10701 | `CSProtoAnnouncementNotify` | `—` | `cs.SCAnnounceSync` |
| 10718 | `CSProtoWorldAllEventInfo` | `—` | `cs.SCWorldAllEventInfoNtf` |
| 10740 | `CSProtoKiboDuelGroupInfoSync` | `—` | `cs.PlayerKiboDuelBase` |
| 10772 | `SCProtoNDayInfoSync` | `—` | `cs.SCNDayInfoSync` |
| 10784 | `CSProtoDayWeatherSync` | `cs.CSDayWeatherSync` | `cs.SCDayWeatherSync` |
| 10790 | `CSProtoTransformSync` | `—` | `cs.CSTransformSync` |
| 10800 | `CSProtoSkillChgNtf` | `—` | `cs.SkillChg` |
| 10808 | `SCProtoWorldHatredSync` | `—` | `cs.SCWorldHatredSync` |
| 10901 | `CSProtoAceDownLoad` | `—` | `cs.AceData` |
| 11001 | `CSProtoTeachInfoSync` | `—` | `cs.CSRepeatedUint32` |
| 11020 | `CSProtoPetHandbookInfoSync` | `—` | `cs.SCPetHandbookInfoSync` |
| 11025 | `CSProtoReadHandbookInfoSync` | `—` | `cs.SCReadHandbookInfoSync` |
| 11035 | `CSProtoSpawnerInteractSync` | `—` | `cs.CSSpawnerInteractSync` |
| 11055 | `CSProtoSceneModeChange` | `—` | `cs.SceneModeChange` |
| 11064 | `SCProtoBatchObjAppearNtf` | `—` | `cs.SCBatchObjAppear` |
| 11255 | `SCProtoMedicineInfo` | `—` | `cs.SCMedicineInfoSync` |
| 11260 | `SCProtoHomeGlobalBonus` | `—` | `cs.SCHomeGlobalBonusInfo` |
| 11400 | `SCProtoWorldDifficultyInfo` | `—` | `cs.SCWorldDifficultyInfoSync` |
| 11600 | `SCProtoDungeonMaterialInfoSync` | `—` | `cs.SCDungeonMaterialInfoSync` |
| 11830 | `CSProtoSetSetting` | `cs.GameClientSetting` | `—` |
| 11862 | `SCProtoMatchedRankSync` | `—` | `cs.SCMatchRankSync` |
| 11880 | `SCProtoJourneySync` | `—` | `cs.SCJourneySync` |
| 11901 | `SCProtoHeroSkinMessageSync` | `—` | `cs.SCHeroSkinMessageSync` |
| 18045 | `SCProtoMallReddotSync` | `—` | `cs.MallReddotInfo` |
| 18050 | `SCProtoMallDebtPackSync` | `—` | `cs.DebtPackInfo` |
| 19002 | `SCProtoEscBackgroundInfo` | `—` | `cs.EscBackgrounInfo` |

## 关键几条的补充说明

| id | 说明 |
|---|---|
| `1001` | 登录。请求带 `open_id` / 设备信息，响应 `SCLogin` 带 `pid` / `guid` / `server_token` |
| `5001` | **既是请求也是响应**（`CSEnterGame` / `SCEnterGame`）。请求带客户端 X25519 公钥（field 43） |
| `5014` | 服务端公钥。**必须是 `flag=0`**，此时还没装会话密钥 |
| `5011` | `SCEnterGameCallbackStart`，客户端 `L_PlayerStore:setPlayerId` 的唯一来源 |
| `5015` | `SCEnterGameType`，`enter_type` |
| `9100` | 进入地图。请求实测 **全字段为 0**，由服务端决定目标场景 |
| `9103` | `WorldMapNotify`，`cmd` 见 `03-login-sequence.md` §3 |
| `9132` | `WorldPoint` 传送请求。**官方在进场阶段不发**，见 `05-dead-ends.md` §3 |
| `9133` | 世界物体交互（采集/领取） |
| `503` / `504` | 心跳 / 回收，频率约 1 次/秒 |
| `10800` | `SkillChgNtf`，进场批次里体积最大的一条（366~879B） |
| `11064` | `BatchObjAppearNtf`，「批量物体出现」——见 `06-open-questions.md` |
