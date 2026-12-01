# 三类修改的传播范围实验

- 时间：2026-12-01T08:56:14
- 采集目录：`D:\sonicintent\repro\out\b_repro\fixture_capture`
- 被修改单元：`u01_fridge_hum`（loop），共 3 个单元
- 基线：编译 2.52 s，六项检查通过

| 修改 | 具体改动 | 影响类别 | 受影响单元 | 局部 | 变化音频 | 其他单元音频变化 | 六项检查 | 编译 s |
|---|---|---|---|---|---|---|---|---|
| 改传播半径 | audibility.max_distance: 18.0 → 9.0 | range | 1 | 是 | 0 | 0 | 通过 | 0.3 |
| 改绑定对象 | source.object_id: Kitchen/Fridge → Kitchen | binding | 1 | 是 | 0 | 0 | 通过 | 0.32 |
| 改音色（替换波形） | generated audio: u01_fridge_hum__v0.wav → content of u00_room_tone__v0.wav | timbre | 1 | 是 | 1 | 0 | 通过 | 0.31 |

## 变化文件

**改传播半径**：`audio_program.json`、`manifest.json`、`scene_graph.json`

**改绑定对象**：`audio_program.json`、`manifest.json`、`scene_graph.json`

**改音色（替换波形）**：`audio/u01_fridge_hum__v0.wav`、`manifest.json`、`original/u01_fridge_hum__v0.wav`、`scene_graph.json`

## 读法

- 受影响单元为 1 且其他单元音频变化为 0，表示修改只作用于目标单元。
- 改传播半径和改绑定只应改动清单与关系图，不应改变任何音频文件。
- 改音色只应改变该单元自己的音频与哈希，绑定与规则保持不变。
- 编译器 v1 每次都会重新处理所有资产，未修改单元靠确定性处理得到逐字节相同的结果；增量编译是后续优化。
- 本实验只说明数据与资产层面的传播范围，不代表 Unity 运行时听感或可听范围已被测量。
