# B 任务一键复现报告

- 时间：2026-12-01 08:56:45
- Python：3.11.18（Windows-10-10.0.26200-SP0）
- 包版本：numpy 2.0.2, scipy 1.17.1, soundfile 0.14.0, librosa 0.11.0, soxr 1.1.0, pyloudnorm 0.2.0

| 步骤 | 结果 | 摘要 |
|---|---|---|
| schemas match definitions.py | 通过 |  |
| contract self-tests (24 injected errors) | 通过 | ALL PASS |
| unit tests: compiler + B tools | 通过 | OK |
| compile fixture | 通过 | [compile] zip -> D:\sonicintent\repro\out\b_repro\fixture_capture\AudioWorld_FixtureKitchen.zip |
| six cross checks (fixture) | 通过 | ALL 6 PASSED: 3 units, 3 assets, 0 compiler warnings |
| three-edit propagation (fixture) | 通过 | record -> D:\sonicintent\repro\out\b_repro\propagation_fixture\propagation_record.md |
| compile kitchen | 通过 | [compile] zip -> D:\sonicintent\runs\kitchen\AudioWorld_URP_Stylized_House_Interior.zip |
| six cross checks (kitchen) | 通过 | ALL 6 PASSED: 12 units, 12 assets, 1 compiler warnings |
| three-edit propagation (kitchen) | 通过 | record -> D:\sonicintent\repro\out\b_repro\propagation_kitchen\propagation_record.md |
| deliver kitchen | 通过 | [deliver] 12 assets {'bed': 1, 'loop': 11, 'one_shot': 0}, 6/6 cross checks, zip verified -> D:\sonicintent\repro\out\b_ |

结论：**全部通过**
