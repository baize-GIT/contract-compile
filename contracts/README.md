# 契约（B · 第一阶段交付）

本目录定义 bundle / program / graph / manifest 四份数据契约，并配有校验工具和样例。A（Unity 采集与运行时）和 C（规划与生成）按这里的约定读写文件；B 的编译器只接受校验通过的输入。

契约版本：**1.0.0**（`python/sonicintent/contracts/definitions.py` 中的 `CONTRACT_VERSION`）。

## 文件

| 路径 | 作用 |
|---|---|
| `schemas/{bundle,program,graph,manifest}.schema.json` | 四份 JSON Schema（draft 2020-12）。由 `definitions.py` 生成，不要手改 |
| `python/sonicintent/contracts/definitions.py` | 契约的唯一来源 |
| `python/sonicintent/contracts/schema.py` | 零依赖校验器，只实现上面用到的关键字，报错带 JSON 路径 |
| `python/sonicintent/contracts/models.py` | 四份文档的 dataclass 模型（只读视图，方便 IDE 补全） |
| `python/sonicintent/contracts/check.py` | 校验脚本：结构 + 字段 + 跨文档引用 + 音频文件 |
| `python/sonicintent/contracts/review.py` | 人工校核表：导出 CSV → 逐条采纳/驳回/修改 → 回写 |
| `python/sonicintent/contracts/migrate.py` | 把 1.0.0 之前的 bundle 升级到契约 |
| `fixtures/valid/` | 最小合法样例：冰箱循环、马克杯一次性声音、背景声，含 3 个合成 WAV |
| `fixtures/inject.py` | 从合法样例派生 24 个注入错误的用例，验证每一类都能被抓到 |
| `tests/test_review.py` `tests/run_all.py` | 自测 |

全部只依赖 Python 3.11 标准库。jsonschema 只用来交叉验证，运行时不需要。

## 四份契约

| 契约 | `schema` 字段 | 文件名 | 写入方 | 读取方 |
|---|---|---|---|---|
| bundle | `sonicintent.bundle/1` | `bundle.json` | A（Unity 扫描 + 预览） | C 规划器、B 校验/编译 |
| program | `sonicintent.audio_program/1` | `audio_program.json` | C 规划器，校核表回写 | C 生成器、B 编译器 |
| graph | `sonicintent.scene_graph/1` | `scene_graph.json` | C 规划器 | B 校验，后续分析 |
| manifest | `sonicintent.audioworld/1` | `audioworld/manifest.json` | B 编译器 | A 导入器与运行时 |

关键约定：

- **ID**：物体 ID 为 `<场景GUID前8位>:<名字#兄弟序号>/...`，允许空格。单元 ID 只能用 `[A-Za-z0-9_-.]`。资产 ID 为 `<单元ID>__v<序号>`。
- **parent** 指最近的、被记录下来的祖先，不能悬空。
- **三种角色**：`bed` 用虚拟源 + always；`loop` 用物体源 + always；`one_shot` 用物体源 + event，且 `loopable=false`。
- **一次性声音**只能绑定预览中实际观察到的 `(事件类型, 物体)` 组合（论文 3.3.2）。
- **graph 的边**：`basis` 为 `recorded` 或 `inferred`，inferred 的边必须带 `evidence`。
- **manifest**：一次性资产必须有 `onset_offset_s`，bed/loop 资产必须有 `loop`。所有时间相对处理后的音频。`sha256` 取前 16 位。

## 校验

```powershell
cd D:\sonicintent\repro\python
python -m sonicintent.contracts.check <目录>                  # 自动查找四份文件，也找 audioworld/ 子目录
python -m sonicintent.contracts.check --program p.json --bundle b.json
python -m sonicintent.contracts.check <目录> --json report.json
```

每行输出一条问题，格式为 `类别 文档 [级别] 路径: 代码: 说明`。退出码：0 表示无错误，1 表示有错误，2 表示输入读不了。

| 类别 | 含义 | 例子 |
|---|---|---|
| E1 schema | 缺字段、类型错、未知字段、越界、枚举外的值、文档放错 | `/units/1/role required` |
| E2 dangling | 引用的 ID 不存在 | 声源物体不在 bundle 里；资产指向不存在的模板；单元没有对应资产 |
| E3 duplicate | 同一文档内 ID 重复 | 两个单元同名 |
| E4 role | 违反角色规则 | 一次性资产绑在 always 规则上；bed 用了物体源；资产角色与单元不一致 |
| E5 hook | 一次性声音绑定了预览中没出现过的事件 | 只观察到 collision，却绑定 trigger |
| E6 asset | 音频文件缺失、损坏，或与声明不符 | 采样率不符、编译后被改过、onset 超出片段 |

## 人工校核表

```powershell
python -m sonicintent.contracts.review export <目录>                 # 生成 <目录>\review.csv
#  用 Excel/WPS 打开，在 decision 列填 accept / reject / edit；note 写理由
#  decision=edit 时，标有 [editable] 的列（semantics、max_distance_m、intensity、prompt）可以改
python -m sonicintent.contracts.review status <目录> <目录>\review.csv
python -m sonicintent.contracts.review apply  <目录> <目录>\review.csv --reviewer 张三
```

`apply` 的行为：
- 还有空行时拒绝执行，除非加 `--allow-pending`。
- 先备份 `audio_program.json.bak`，被驳回的单元会删除，理由写进 `review` 字段；编辑过的单元标记为 `manual`。
- 重新生成 `scene_graph.json`，并再跑一次校验。修改后违反契约的话（比如强度填了 1.5），什么都不会写入。

## 自测

```powershell
cd D:\sonicintent\repro
python contracts\tests\run_all.py --kitchen D:\sonicintent\runs\kitchen
```

当前结果：schema 与源一致；合法样例 0 错误；注入用例 24/24 全部抓到（E1 6、E2 5、E3 3、E4 3、E5 2、E6 5）；校核表 11 项通过；厨房实跑 0 错误。另外用 jsonschema 4.26 交叉验证过：四份 schema 是合法的 2020-12 规范，合法样例和厨房实跑 0 错误，6 个 E1 用例都能检出。

## 对接时要改的地方

- **A**：`SceneScanner.cs` 已改为写入最近的被记录祖先作为 parent。旧采集数据用 `python -m sonicintent.contracts.migrate <目录>` 升级。
- **C**：`plan.py` 的输出已经符合契约。手工改 program 后先跑一次 check。
- **契约变更**：改 `definitions.py`，然后跑 `python -m sonicintent.contracts.export`，再跑 `run_all.py`。新增字段升次版本号，破坏性改动升主版本号，并同步修改 `schema` 常量和 `Runtime/Model.cs`。
