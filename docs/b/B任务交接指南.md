# B 任务（契约与编译）交接指南

更新日期：2026-12-01　　分支：`contract-compile`　　契约版本：1.0.0　　编译器：v1

本文写给接手 B 的同学：读完能在新电脑上把 B 的全部结果重新跑出来，知道每个文件做什么、改哪里、坏了怎么查，以及哪些事还没做。只看结论可以先读第 1、2 节。

---

## 1. 一句话现状

B 负责的 12 项任务都有对应代码、命令和留档证据（见第 2 节）。在两套环境上一键复现全部通过：
- 参考环境：Python 3.11，含厨房真实数据。
- 干净环境：Python 3.14，新建虚拟环境，只装 B 的依赖。

厨房交付包已在 Unity 2022.3.62f3c1 批处理中导入成功，12 个声源全部绑定，后端为 Steam Audio。

**还没验证的有三件**，接手后不要在汇报里写成已完成：
1. **一次性声音（one_shot）没在真实场景跑过。** 厨房只有背景声和循环声，one_shot 只在合成 fixture 上测过。
2. **Unity Play Mode 里的实际听感没有测量。** 传播半径实验测的是数据层面的影响范围，不是听到的范围。
3. **城市场景、新机器 GPU 全流程还没有回传结果。**

---

## 2. 12 项任务完成情况

| # | 任务要求 | 交付物（路径相对 `repro/`） | 怎么验证 | 证据 |
|---|---|---|---|---|
| 1 | Python 3.11 与零依赖 schema 模块定稿四份契约与样例，搭校验器骨架 | `contracts/schemas/*.schema.json`、`python/sonicintent/contracts/{definitions,schema,models}.py`、`contracts/fixtures/valid/`、`contracts/fixtures/inject.py` | `python contracts/tests/run_all.py` | 24 个注入错误 24/24 检出，覆盖 E1–E6 六类 |
| 2 | 补齐结构与字段检查，逐条校验 schema | `contracts/check.py`（每条错误带 JSON 路径、类别、代码） | `python -m sonicintent.contracts.check <目录>` | 合法样例 0 错误；jsonschema 4.26 交叉验证四份 schema 合法 |
| 3 | 人工校核表模板，逐条采纳/驳回 | `contracts/review.py`、`contracts/tests/test_review.py` | `review export / status / apply` | 11 项校核测试通过：非法值被拒、备份、审阅留痕、重建关系图 |
| 4 | librosa/pyloudnorm/soundfile 后处理链与编译器第一版 | `compiler/{config,process,compile}.py` | `python -m sonicintent.compiler.compile <目录> --zip` | 17 项编译器测试通过 |
| 5 | 六条交叉检查，自检资产表，零错误 manifest 实例 | `tools/crosscheck.py` | `python -m sonicintent.tools.crosscheck <目录> --md x.md` | 厨房 12 资产、fixture 3 资产均 6/6 通过：`docs/b/evidence/crosscheck_*.md` |
| 6 | 把清单编译为运行时可用资产，交付运行时 | `tools/deliver.py` | `python -m sonicintent.tools.deliver <目录> --out <交付目录>` | 交付目录含 ZIP、DELIVERY.json（逐文件哈希）、交叉检查、运行时说明；Unity 导入 12/12 宿主绑定：`evidence/unity_deploy_kitchen.log` |
| 7 | 可编辑性差异工具，区分改音色与改绑定 | `tools/editdiff.py` | `python -m sonicintent.tools.editdiff <旧> <新> --md d.md` | 7 项测试：改提示词/换波形→音色；换对象→绑定；改半径→范围；改冷却→触发；删单元→结构；未编辑单元变化会被标出 |
| 8 | 收尾差异工具 | 同上，加 `--json/--md` 报告、局部性判定、退出码 | 退出码 0 表示局部修改 | 被三类修改实验直接调用 |
| 9 | 修改传播半径并记录三类改动的传播范围 | `tools/propagation.py` | `python -m sonicintent.tools.propagation <目录> --unit <单元>` | 厨房切菜单元：三类修改都只影响 1 个单元，其余 11 个单元音频逐字节不变：`evidence/propagation_kitchen.md` |
| 10 | 一键打包工具与文档，新机器可复现编译 | `tools/b_repro.py`、`python/requirements-b.txt` | `python tools/b_repro.py [--kitchen 目录] [--pack]` | 两套环境报告：`evidence/b_repro_report_py311.md`、`b_repro_report_py314_clean.md` |
| 11 | Git 整理代码与依赖说明，结构清晰的分支 | 分支 `contract-compile`，见第 8 节 | `git log --oneline main..contract-compile` | 每项任务独立提交 |
| 12 | Git LFS 归档并写运行说明 | `.gitattributes`（WAV/FLAC 走 LFS）、本文、`docs/b/RUNBOOK.md` | `git lfs ls-files` | 3 个 fixture WAV 已由 LFS 管理 |

**关于"六条交叉检查"：** 团队任务书没有写明是哪六条，这里采用 X1–X6。它和校验器的 E1–E6 不是一回事：
- **E1–E6**：错误分类。
- **X1–X6**：验收检查，其中 X1 调用 E1–E6，X2–X6 是新增的一致性检查。

如果团队另有指定的六条，在 `tools/crosscheck.py` 里改 `NAMES` 和对应检查即可。

---

## 3. 新电脑复现（约 10 分钟，不需要 GPU、Unity、模型）

```powershell
# 1. 取代码：克隆仓库并切换分支，或者解压 SonicIntent_B_*.zip
git clone <仓库地址> repro ; cd repro ; git checkout contract-compile
git lfs install ; git lfs pull                     # 取回 fixture WAV；没有它，音频相关测试会失败

# 2. 建环境（Python 3.10 及以上；3.11、3.14 已验证）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e python     # 国内网络可加 -i https://pypi.tuna.tsinghua.edu.cn/simple

# 3. 一键复现
.\.venv\Scripts\python.exe tools\b_repro.py
#   有真实采集目录时：  ... tools\b_repro.py --kitchen D:\sonicintent\runs\kitchen
#   同时打包代码：      ... tools\b_repro.py --pack
```

成功时最后一行是 `ALL PASS`，报告写在 `out\b_repro\REPORT.md`。依次跑的步骤：
1. schema 与源码一致
2. 契约自测
3. 32 项单元测试
4. 编译 fixture
5. 六项交叉检查
6. 三类修改传播实验

加 `--kitchen` 时，后四步还会在真实数据上再跑一遍，并生成交付包。

> 注意：在同一个终端里，如果之前设过代理（`HTTP_PROXY`）而代理连不上 PyPI，pip 会报 `No matching distribution`。先执行 `Remove-Item Env:HTTP_PROXY,Env:HTTPS_PROXY` 再装。

---

## 4. 数据流与 B 的位置

```
A (Unity 采集)            C (规划 + 生成)                 B (契约与编译)                       A (Unity 运行时)
bundle.json  ──────────►  audio_program.json  ──────►  check 入口校验                   ┌──► AudioWorldImporter
                          scene_graph.json             review.csv 人工校核                 │    BatchDeploy
                          generated/<unit>__vK.wav ──► compiler 后处理 + 清单               │
                                                       crosscheck 六项验收                 │
                                                       deliver 打包 + 哈希 ────────────────┘
                                                       editdiff / propagation 修改审计
```

四份契约的分工：

| 契约 | 文件 | 谁写 | 回答的问题 |
|---|---|---|---|
| bundle | `bundle.json` | A | 场景里有什么，预览时发生了什么 |
| program | `audio_program.json` | C，审阅后回写 | 要做哪些声音、绑谁、何时响、多远可闻 |
| graph | `scene_graph.json` | C | 物体、事件、声音之间的关联，哪些是记录的、哪些是推断的 |
| manifest | `audioworld/manifest.json` | B | 运行时拿到的实际文件、锚点、规则、onset 和循环点 |

字段的唯一来源是 `python/sonicintent/contracts/definitions.py`。Unity 侧 `unity/com.sonicintent.toolkit/Runtime/Model.cs` 和它保持同名。

---

## 5. 日常操作

以下命令都在 `repro\python` 下运行，`$py` 指你的 Python。

| 要做的事 | 命令 |
|---|---|
| 校验一个目录 | `$py -m sonicintent.contracts.check <目录> [--json r.json]` |
| 人工校核 | `$py -m sonicintent.contracts.review export <目录>`，在 Excel 填 decision，再执行 `... apply <目录> <目录>\review.csv --reviewer 名字` |
| 编译 | `$py -m sonicintent.compiler.compile <目录> --zip [--strict]` |
| 六项交叉检查 | `$py -m sonicintent.tools.crosscheck <目录> --md cc.md` |
| 交付给运行时 | `$py -m sonicintent.tools.deliver <目录> --out D:\sonicintent\deliveries\runtime` |
| 比较两次构建 | `$py -m sonicintent.tools.editdiff <旧目录> <新目录> --md diff.md` |
| 三类修改实验 | `$py -m sonicintent.tools.propagation <目录> --unit <单元ID> [--radius 9.5] [--rebind <对象ID>] [--timbre-wav x.wav]` |
| 升级旧采集数据 | `$py -m sonicintent.contracts.migrate <目录>`（会先备份 `bundle.json.bak`） |
| 改了契约之后 | `$py -m sonicintent.contracts.export`，再跑 `python ..\contracts\tests\run_all.py` |

**目录约定**：采集目录里放 `bundle.json`、`audio_program.json`、`scene_graph.json` 和 `generated\<单元ID>__v<序号>.wav`。编译输出到同一目录下的 `audioworld\`。如果没有 `generated\`，编译器会退回到使用 `audioworld\original\`。

**Unity 导入**：在 Unity 工程中，`Tools > SonicIntent > Import and deploy` 选交付 ZIP；也可以批处理：

```powershell
& 'D:\UnityEditors\2022\2022.3.62f3c1\Editor\Unity.exe' -batchmode -projectPath D:\sonicintent\scenes\Kitchen `
  -executeMethod SonicIntent.EditorTools.BatchDeploy.Run -siScene <场景.unity> -siZip <交付ZIP> -logFile deploy.log
```

运行批处理前必须先关掉打开同一工程的 Unity 编辑器。

---

## 6. 代码地图（B 负责的部分）

| 文件 | 作用 | 常改的地方 |
|---|---|---|
| `contracts/definitions.py` | 四份契约的唯一来源；`CONTRACT_VERSION` | 加字段、改范围、改角色规则 |
| `contracts/schema.py` | 零依赖 JSON Schema 子集校验器 | 用到新关键字时在这里实现，并补测试 |
| `contracts/check.py` | E1–E6 语义与跨文档检查 | 新增错误类型 |
| `contracts/review.py` | CSV 校核导出、状态、回写 | `COLUMNS` 决定哪些列可编辑 |
| `contracts/migrate.py` | 旧数据升级 | 契约主版本升级时写迁移 |
| `contracts/models.py` | dataclass 只读视图 | 跟随 definitions 更新 |
| `compiler/config.py` | 全部处理参数 | 采样率、角色 LUFS、峰值上限、淡化时长 |
| `compiler/process.py` | 单文件处理链 | 新增处理步骤；每步必须写入 `steps` |
| `compiler/compile.py` | 清单构建、原子发布、试听页 | anchor、template、rule 的生成规则 |
| `tools/crosscheck.py` | X1–X6 验收 | 团队定的验收条目 |
| `tools/editdiff.py` | 修改分类与局部性 | 字段归哪一类：`TIMBRE_GEN`、`TRIGGER`、`DERIVED` |
| `tools/propagation.py` | 三类修改实验 | 新增修改类型 |
| `tools/deliver.py` | 交付打包与运行时说明 | 交付目录结构 |
| `tools/b_repro.py`（仓库根 `tools/`） | 一键复现与打包 | 新增检查步骤 |
| `python/tests/test_compiler.py`、`test_tools.py` | 32 项单元测试 | 每加一个功能就补一项 |
| `contracts/fixtures/build_fixtures.py`、`inject.py` | 合法样例与 24 个注入错误 | 新错误类型对应加一个注入用例 |

不归 B 但要知道的：`plan.py`、`generate.py`、`clips.py` 属于 C；`unity/` 属于 A。B 改契约时，要同步通知 A 修改 `Model.cs`、通知 C 修改 `plan.py`。

---

## 7. 关键设计决定和原因

1. **四份文件分开。** 来源不同（采集、规划、关联、交付），出错时能直接定位到是谁的问题。物理上合并也可以，但不要把"分成四份"说成算法贡献。
2. **校验器零依赖。** 只用标准库，干净环境也能跑。它只实现项目用到的 Schema 关键字，不是通用实现，所以导出的 `.schema.json` 另用 jsonschema 交叉验证过。
3. **原子发布。** 编译先写到临时目录，校验 0 错误后才替换 `audioworld\`。编译失败时旧包原样保留。
4. **所有时间元数据指向处理后的文件。** `onset_offset_s`、`loop_end_sample` 都按最终 WAV 计算，运行时直接使用，不需要再换算。
5. **响度用 LUFS，峰值用真峰值，冲击声先限幅。** 切菜、滴答这类素材峰均比很高，只降增益会比目标低 3–10 dB。限幅最多 9 dB，剩下的偏差写成警告，不掩盖。
6. **确定性。** 同样输入编译两次，音频哈希相同。这是 editdiff 判断"未编辑单元没变"的前提。
7. **修改分类以字段为准。** 一处变化只归一类，"派生"变化（处理后哈希、时长）不算人为修改。
8. **参数是自定的。** 论文 3.2.4 只列了步骤，48 kHz、-32/-26/-20 LUFS、-1 dBTP 等数值都是本项目的选择，写在 `config.py` 里，每次编译都记录到 `compile_report.json`。

---

## 8. Git 与 LFS

```text
main             6fb328f  基线复现（第一、二阶段，厨房）
contract-compile d70407d  B：契约 1.0.0、校验器 E1–E6、fixture、注入、校核表
                 5208255  B：编译器 v1（后处理链、限幅、原子打包、17 项测试）
                 715b8cd  测试包脚本；城市关键词；重复声源上限
                 06d0793  测试包：镜像回退、参数引号、校核关卡
                 204f654  文档：空间化插件与 Play Mode 重采集
                 （本次）  B：六项交叉检查、可编辑性差异、传播实验、交付、一键复现、交接文档
```

- 目前**没有远程仓库**。推送前先建一个，再执行 `git remote add origin <地址>`、`git push -u origin contract-compile`。远程平台需要支持 LFS（GitHub、Gitee、GitLab 都支持）。
- LFS 规则在 `.gitattributes` 里：`*.wav`、`*.flac` 走 LFS。克隆后必须执行 `git lfs pull`，否则 WAV 只是几百字节的指针文件，音频测试会失败。
- 不入库的内容（见 `.gitignore`）：`out\`、`contracts/fixtures/invalid/`（运行 inject.py 时自动生成）、`__pycache__`、日志。
- 采集数据、生成音频、交付 ZIP 不进仓库，统一放在 `D:\sonicintent\runs\`、`D:\sonicintent\deliveries\`。
- 提交身份：本机没有全局 git 用户，之前用 `-c user.name=... -c user.email=...` 临时指定。接手后请设置自己的身份。

---

## 9. 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `input documents violate the contract` | 输入不合规，编译器没有处理任何音频。先跑 `contracts.check` 看具体路径 |
| `no generated audio for units: [...]` | `generated\` 里缺这些单元的 `<单元ID>__v0.wav`，或文件名不符合 `__v<数字>` |
| 编译报响度警告 | 冲击声被峰值上限限制，属正常提示。要严格处理就加 `--strict`，或在校核表里降低强度 |
| `crosscheck` X3 失败 | anchor 路径与 bundle 不一致，多半是 Unity 层级改名后没有重新采集 |
| `crosscheck` X5 失败 | 编译后有人手改了 WAV 或 manifest。重新编译，不要手改包 |
| `editdiff` 退出码 1 | 有未编辑的单元也变了，说明处理不确定或被人为改动。看 `unedited_but_changed` |
| 测试里音频读不出来 | 没有执行 `git lfs pull` |
| pip 找不到包 | 代理不可用，见第 3 节提示 |
| Unity 批处理退出码 1、日志末尾 `could not be added` | Package Manager 拉包失败，先用 Unity 正常打开工程一次 |
| Unity 报 `Unity has this project open` | 关掉编辑器后再跑批处理 |

---

## 10. 未完成与建议的下一步（按优先级）

1. **one_shot 真实验证**（和 A、C 一起做）。A 给切菜动作提供可靠事件，C 生成 0.3 s 左右的刀声变体，B 编译后检查 onset 落在预期范围内，再在 Play Mode 用运行日志 `sched` 记录统计起音误差。
2. **增量编译。** 现在每次都重新处理全部资产，厨房 12 个约 3–5 s，规模变大后会变慢。可以按"原始文件哈希 + 单元生成参数 + 配置哈希"做缓存，只处理变化的单元。传播实验已经证明结果是确定的，缓存不会改变输出。
3. **在 Unity 里测可听范围。** 当前传播半径实验只证明数据层面只影响一个单元。需要在 Play Mode 沿固定路线记录各声源的实际增益，才能说明"可听范围"真的变了。
4. **扩展异常测试。** 补 NaN/Infinity、超大文件、路径穿越（`../`）、循环引用、编码异常。24 个注入用例只覆盖已知情况。
5. **与团队确认"六条交叉检查"的口径。** 如果团队另有定义，按第 2 节说明替换。
6. **契约演进。** 新增字段升 1.x，破坏性改动升 2.0；同时提供 `migrate.py` 迁移，并通知 A 改 `Model.cs`。

---

## 11. 交接物位置

| 内容 | 位置 |
|---|---|
| 代码仓库 | `D:\sonicintent\repro`（分支 `contract-compile`） |
| B 证据 | `D:\sonicintent\repro\docs\b\evidence\` |
| 厨房采集与编译 | `D:\sonicintent\runs\kitchen\` |
| 厨房三类修改实验 | `D:\sonicintent\runs\kitchen_propagation\` |
| 运行时交付包 | `D:\sonicintent\deliveries\runtime\URP_Stylized_House_Interior_20261201_085136\` |
| Unity 工程副本（已导入交付包） | `D:\sonicintent\scenes\Kitchen\` |
| 参考 Python 环境 | `D:\sonicintent\envs\mmaudio\python.exe` |
| 中期答辩 PPT 与讲稿 | `D:\sonicintent\deliveries\SonicIntent_B类任务_中期答辩.pptx`、`B类任务_中期答辩准备与模拟答辩稿.md` |
| 城市测试包 | `D:\sonicintent\deliveries\SonicIntent_CityTester_20261124_223632.zip` |
