# 运行时接收说明

场景：URP_Stylized_House_Interior（`Assets/StylArts/StylizedHouseInterior/Scene/URP_Stylized_House_Interior.unity`）

- 资产：12 个，bed 1 / loop 11 / one_shot 0
- 音频：PCM16 WAV，采样率 [48000] Hz；局部声源为单声道
- 导入：Unity 中 `Tools > SonicIntent > Import and deploy`，或批处理 `SonicIntent.EditorTools.BatchDeploy.Run`
- 绑定按层级路径解析（anchor.path），场景层级改名或移动后需要重新采集或修改 program 再编译
- loop / bed 的 loop_end_sample 等于文件样本数，可直接整段循环播放
- one_shot 的 onset_offset_s 是处理后文件内首次发声的位置；调度时应提前这么多开始播放

## 需要在场景中存在的对象（11）

- `Cutting Vegetables (loop)`
- `Eat (hand bowl) loop`
- `Eat (hand bowl) loop (1)`
- `Meshes/Fridge_SM_2`
- `Meshes/Kitchen_Props_A_Clock2_152`
- `Meshes/Kitchen_Props_A_Clock_2`
- `Meshes/SM_Microwave_104`
- `Meshes/SM_Radio_166`
- `Washing vegetables (loop)`
- `cook using pan`
- `drinking`

## 一次性声音需要的事件（0）

- 无。本包没有一次性声音，动作同步不由本包验证。

## 编译警告

- u08_spoon_scraping_a_bowl_wh__v0: -30.7 LUFS vs target -26.0 (limited by the -1.0 dBTP ceiling)
