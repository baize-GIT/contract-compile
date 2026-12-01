# B 任务一键复现报告

- 时间：2026-12-01 08:59:28
- Python：3.14.10（Windows-11-10.0.26200-SP0）
- 包版本：numpy 2.5.5, scipy 1.18.1, soundfile 0.14.0, librosa 1.0.1, soxr 1.2.0, pyloudnorm 0.2.0

| 步骤 | 结果 | 摘要 |
|---|---|---|
| schemas match definitions.py | 通过 |  |
| contract self-tests (24 injected errors) | 通过 | ALL PASS |
| unit tests: compiler + B tools | 通过 | OK |
| compile fixture | 通过 | [compile] zip -> C:\Users\27905\AppData\Local\Temp\opencode\b_clean_src\out\b_repro\fixture_capture\AudioWorld_FixtureKi |
| six cross checks (fixture) | 通过 | ALL 6 PASSED: 3 units, 3 assets, 0 compiler warnings |
| three-edit propagation (fixture) | 通过 | record -> C:\Users\27905\AppData\Local\Temp\opencode\b_clean_src\out\b_repro\propagation_fixture\propagation_record.md |

结论：**全部通过**
