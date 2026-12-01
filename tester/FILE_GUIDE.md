# SonicIntent 城市场景测试包：文件说明

这份 README 按交付 ZIP 中的实际路径说明每个文件的作用。包里都是 SonicIntent 的代码、测试资料或其依赖；其中厨房样例是编译器自测数据，不是要给城市场景播放的素材。

**只想测试城市场景，先读 `tester/TEST_CITY.md`，运行 `setup.ps1`、`run_scene.ps1`，最后填 `feedback.md`。其余文件通常不需要手动修改。**

## 1. 根目录

| 文件 | 用途 |
|---|---|
| `README.md` | 本文件：逐项说明交付包内容。 |
| `START_HERE.md` | 简短入口，指向测试操作说明。 |
| `CONTENTS.sha256.json` | 包内文件的 SHA-256 清单，用于检查传输后文件是否损坏或被修改。 |

ZIP 外侧的同名 `.zip.sha256` 是整个压缩包的校验值，不是需要运行的脚本。

## 2. tester：对方测试时直接使用的文件

| 文件 | 用途与是否需要操作 |
|---|---|
| `tester/TEST_CITY.md` | **必读**。硬件要求、安装步骤、场景测试命令、人工校核、试听和常见错误。 |
| `tester/setup.ps1` | 首次配置环境：安装 Miniforge、Python 3.11、CUDA 版 PyTorch、MMAudio 和依赖，下载并校验模型，运行自测。只有主动运行它才会下载模型。 |
| `tester/run_scene.ps1` | 测试主入口：工程准备 → 采集 → 规划 → 人工校核 → 生成 → 编译 → 部署。`-Step X` 从 X 继续到末尾；`-Only` 只执行指定步骤。会要求先校核声音清单。 |
| `tester/feedback.md` | **需要填写**的反馈表：每步是否成功、漏掉和误判的声源、声音匹配、空间感、循环和同步问题。 |
| `tester/collect.ps1` | 收集本次运行的清单、截图、校核表、编译报告、机器信息与日志，生成反馈 ZIP。加 `-WithAudio` 才附处理后的音频。不会打包整个 Unity 工程或大模型权重；也不会自动搜集 Unity 的 LocalLow 运行时日志。 |
| `tester/requirements-lock.txt` | 参考环境的依赖版本锁定表，供安装脚本使用。不是源码，也不是模型。 |
| `tester/make_lock.ps1` | **维护者工具**：从一套已跑通的环境重新导出依赖版本。测试人无需运行。 |
| `tester/build_package.py` | **维护者工具**：用本地已有文件重新生成测试 ZIP 与校验清单，不下载模型。 |
| `tester/transmission_mlp.json` | 276 参数的小型三频带透射网络，约几 KB。供运行时根据距离和遮挡特征预测衰减；由合成教师数据训练。它不是 MMAudio 音频生成权重。 |
| `tester/VERSION.txt` | 打包时记录的源码提交与构建时间，用于定位测试版本。 |
| `tester/NOTICE.md` | 第三方组件来源、许可与模型使用条件。 |
| `tester/FILE_GUIDE.md` | 本说明的源文件。打包时还会复制到根目录成为 `README.md`。 |

## 3. python：离线流程与编译器源码

### 3.1 Python 包与第一阶段流程

| 文件 | 用途 |
|---|---|
| `python/pyproject.toml` | Python 包名、版本、依赖与构建配置。`pip install -e python` 据此安装本项目。 |
| `python/sonicintent/__init__.py` | 包入口，定义三种声音角色：背景 bed、局部循环 loop、一次性 one_shot。 |
| `python/sonicintent/io.py` | JSON 读写、向量转换、文件名整理和稳定哈希等共用函数。 |
| `python/sonicintent/plan.py` | 根据 bundle 规划 Audio Program 与场景声音图。包含规则规划器、云端 VLM 接口、提示词序列化、装饰物排除、重复声源限制与遗漏报告。城市脚本默认使用规则规划器。 |
| `python/sonicintent/generate.py` | 调用原版 MMAudio，逐声音单元/变体生成音频；可传文本和已有视频证据。模型只加载一次，已有输出默认跳过。 |
| `python/sonicintent/clips.py` | 将 Unity 预览帧按事件时间切成视频片段，供视频条件生成使用。城市默认 `--no-video`，因此通常不执行它。 |
| `python/sonicintent/pipeline.py` | 把视频片段、规划、生成、编译串成一条命令；测试脚本为了支持人工校核，按步骤分别调用这些模块。 |
| `python/sonicintent/compile.py` | 旧编译入口的兼容包装，实际转调下方 v1 编译器。保留它是为了旧命令不失效。 |
| `python/sonicintent/transmission.py` | 透射网络的教师规则、合成训练样本、NumPy Adam 训练和权重导出。常规城市场景测试不需要重新训练。 |

### 3.2 compiler：第一版资产编译器

| 文件 | 用途 |
|---|---|
| `python/sonicintent/compiler/__init__.py` | 编译器子包标记。文件为空属于正常情况。 |
| `python/sonicintent/compiler/README.md` | 编译器命令、输入输出、后处理链、参数和测试说明。 |
| `python/sonicintent/compiler/config.py` | 采样率、各角色 LUFS 目标、真峰值上限、接缝长度和淡入淡出等默认配置。 |
| `python/sonicintent/compiler/process.py` | 单条音频后处理：重采样、去直流、裁静音、循环接缝、下混、响度归一、限幅、onset 检测。 |
| `python/sonicintent/compiler/compile.py` | 从 bundle/program/graph 与生成音频构建 manifest、音频库、原始素材副本、报告、试听页和 AudioWorld ZIP；校验通过后才替换旧产物。 |
| `python/tests/test_compiler.py` | 17 项编译器测试：用合成信号检查响度、峰值、onset、循环接缝、变体、失败保护与可重复编译。不是城市场景素材。 |

### 3.3 contracts：零第三方依赖的契约模块

| 文件 | 用途 |
|---|---|
| `python/sonicintent/contracts/__init__.py` | 契约 API 入口，导出版本、schema 与校验函数。 |
| `python/sonicintent/contracts/definitions.py` | 四份契约的唯一维护源：bundle、program、graph、manifest 的字段、类型和角色要求。 |
| `python/sonicintent/contracts/schema.py` | 只用 Python 标准库实现本项目所需的 JSON Schema 子集，不是完整通用 JSON Schema 引擎。报错包含字段路径。 |
| `python/sonicintent/contracts/export.py` | 把 definitions 导出为四个 `.schema.json`；`--check` 检查导出文件是否与源码一致。 |
| `python/sonicintent/contracts/models.py` | dataclass 模型，方便代码阅读和 IDE 补全；验证仍由校验器完成。 |
| `python/sonicintent/contracts/check.py` | 结构、字段、跨文件引用与音频校验。E1 结构、E2 引用、E3 重复 ID、E4 角色、E5 未观察到的事件、E6 音频资产。 |
| `python/sonicintent/contracts/review.py` | 导出 CSV 校核表；逐条 accept/reject/edit；校验后回写 program 并重建 graph，保留备份与审阅记录。 |
| `python/sonicintent/contracts/migrate.py` | 为早期采集数据修复悬空 parent 等格式问题。新采集一般不需要用。 |

## 4. contracts：契约文档、样例与自测

| 文件 | 用途 |
|---|---|
| `contracts/README.md` | A/B/C 对接说明、四份文档的读写方、字段约定、错误类别和校核方法。 |
| `contracts/schemas/bundle.schema.json` | 约束采集包：物体、关系、预览日志与视觉证据。 |
| `contracts/schemas/program.schema.json` | 约束声音单元：内容、角色、对象绑定、触发、范围和生成设置。 |
| `contracts/schemas/graph.schema.json` | 约束场景/声源/事件/区域节点以及 recorded/inferred 边。 |
| `contracts/schemas/manifest.schema.json` | 约束交给运行时的资产清单：音频、锚点、模板、规则、onset 与循环信息。 |
| `contracts/fixtures/build_fixtures.py` | 生成一组很小的合法厨房样例及合成 WAV，供安装自测使用。 |
| `contracts/fixtures/inject.py` | 故意注入 24 个错误，验证 E1–E6 都能被发现。生成的 `invalid/` 是临时测试产物，不随 ZIP 交付。 |
| `contracts/tests/run_all.py` | 一键运行 schema 一致性、合法样例、错误注入和人工校核表自测。 |
| `contracts/tests/test_review.py` | 测试校核表的采纳、驳回、编辑、非法修改拒绝、备份和图重建。 |

`contracts/fixtures/valid/` 中的每个文件：

| 文件 | 用途 |
|---|---|
| `bundle.json` | 微型厨房的合法采集包：房间、冰箱、桌子、杯子，以及一次碰撞记录。 |
| `audio_program.json` | 对应的三个声音单元：背景、冰箱循环、杯子一次性碰撞声。 |
| `scene_graph.json` | 这三个声音与物体、事件的关系图。 |
| `audioworld/manifest.json` | 对应的合法运行时资产清单。 |
| `audioworld/audio/u00_room_tone__v0.wav` | 用公式合成的背景测试信号。 |
| `audioworld/audio/u01_fridge_hum__v0.wav` | 用公式合成的低频测试信号。 |
| `audioworld/audio/u02_mug_knock__v0.wav` | 带已知 onset 的短脉冲测试信号。 |

**这些厨房文件只用于验证安装和编译器，与城市无关但属于本项目自测；保留它们才能运行安装脚本里的自测。**

## 5. unity/com.sonicintent.toolkit：Unity 工具包

### 5.1 包描述与程序集

| 文件 | 用途 |
|---|---|
| `package.json` | Unity Package Manager 包名、版本及最低 Unity 版本声明。 |
| `Editor/SonicIntent.Editor.asmdef` | 编辑器程序集，负责采集、菜单与导入，不进入最终应用。 |
| `Runtime/SonicIntent.Runtime.asmdef` | 运行时程序集，负责播放规则、调度、状态和透射。 |
| `SteamAudioBridge/SonicIntent.SteamAudioBridge.asmdef` | Steam Audio 桥接程序集；依赖 SteamAudioUnity，并由 `STEAMAUDIO_ENABLED` 控制编译。 |

### 5.2 Editor 文件

| 文件 | 用途 |
|---|---|
| `Editor/SceneScanner.cs` | 扫描物体身份、层级、位置、边界、材质、组件、动画和可支持的事件；生成静态关系并采集图片。 |
| `Editor/SonicIntentWindow.cs` | `Tools > SonicIntent` 窗口：音频设置、扫描、Play Mode 预览、组装 bundle、导入部署。 |
| `Editor/BatchCapture.cs` | 命令行采集入口。编辑模式下推进 Animator/物理并采样，不能替代脚本驱动动作的 Play Mode 执行。 |
| `Editor/AudioWorldImporter.cs` | 解压、检查包与场景绑定，另存 `_SonicIntent.unity`，添加 AudioWorldRuntime。 |
| `Editor/BatchDeploy.cs` | 命令行部署入口及宿主绑定检查；测试脚本用它把包部署进场景副本。 |

### 5.3 Runtime 与桥接文件

| 文件 | 用途 |
|---|---|
| `Runtime/Model.cs` | Unity C# 数据结构，对应 bundle 与 manifest 的 JSON 字段；含稳定 ID/层级路径辅助函数。 |
| `Runtime/Events.cs` | 碰撞、触发、动画相位适配器和事件总线，将引擎行为变成事件 token。 |
| `Runtime/PreviewRecorder.cs` | Play Mode 预览记录：运动、事件、低分辨率图片帧及可见对象。 |
| `Runtime/AudioWorldRuntime.cs` | 运行时主入口：解析 manifest、建宿主、更新状态、匹配规则、选变体、DSP 调度、透射推理和日志。 |
| `Runtime/SourceHost.cs` | 单个锚点的音频宿主，含跟随、发声位置偏移、循环源和一次性复音。 |
| `Runtime/WavLoader.cs` | 读取编译器输出的 PCM16 WAV，创建 Unity AudioClip。 |
| `Runtime/TransmissionFeatures.cs` | 5 条走廊射线，计算 12 维距离、方向与遮挡特征，以及材质透射先验。 |
| `Runtime/TransmissionModel.cs` | 加载小型 JSON 网络，执行 12→16→4 推理，将 dB 转成线性增益。 |
| `Runtime/SpatialBackend.cs` | 空间音频后端接口，以及无 Steam Audio 时的 Unity 基础声像/低通替代。 |
| `SteamAudioBridge/SteamAudioBackend.cs` | 将源设置与三频带控制传给 Steam Audio，使用 HRTF 空间化。试听前仍需按 TEST_CITY.md 选择 spatializer 插件。 |

### 5.4 为什么有很多 `.meta`

每个 C# 文件、asmdef、package.json，以及 `Editor`、`Runtime`、`SteamAudioBridge` 文件夹旁的 `.meta`，都是 **Unity 自动生成的资源身份文件**，保存 GUID 和导入信息。它们不是无关垃圾，也不需要运行；复制/共享工具包时应与对应文件一起保留，避免引用身份变化。

## 6. third_party：第三方依赖

| 文件 | 用途 |
|---|---|
| `third_party/SteamAudio.unitypackage` | 官方 Steam Audio 4.8.1 Unity 插件安装包。约 117 MB，是 ZIP 体积大的主要原因，不是音频生成模型。 |
| `third_party/SteamAudio-THIRDPARTY.md` | 插件内所用第三方组件的许可说明。 |
| `third_party/NOTICE.md` | 第三方来源与使用条件；与 tester/NOTICE.md 内容相同，方便集中查看。 |

## 7. 运行后出现的文件，不是包里混入的其他项目

默认安装目录是 `D:\si_test`；这些目录只有主动安装或运行后才创建。

| 路径 | 内容 |
|---|---|
| `miniforge3/`、`env/` | Python/conda 与依赖环境。 |
| `MMAudio/` | 下载的上游生成模型源码及其 `weights/`、`ext_weights/`。 |
| `hf_cache/` | CLIP、BigVGAN 等模型缓存。 |
| `smoke/` | 安装时生成的短音频，用来检查 GPU 和模型是否能工作。 |
| `setup.log`、`si_env.ps1` | 安装日志与本机路径配置，不应拿别人的 si_env.ps1 直接复用。 |
| `runs/city/bundle.json` | 这次实际城市场景的采集数据。 |
| `runs/city/audio_program.json`、`scene_graph.json` | 规划结果和关系图。 |
| `runs/city/plan_report.json` | 漏判、排除、缺事件、重复同类数量限制等报告。 |
| `runs/city/review.csv` | 需要人工确认的城市声音清单。 |
| `runs/city/generated/` | 原版 MMAudio 逐单元生成的原始音频。 |
| `runs/city/audioworld/audio/`、`original/` | 编译后可播放音频、用于修订的原始素材副本。 |
| `runs/city/audioworld/manifest.json` | 运行时使用的资产、绑定和规则清单。 |
| `runs/city/audioworld/compile_report.json` | 编译配置、响度/峰值/接缝/onset 测量值和警告。 |
| `runs/city/audioworld/index.html` | 浏览器逐条试听页。 |
| `runs/city/AudioWorld_*.zip` | 给 Unity 导入的场景音频包。 |
| `runs/city/logs/` | 测试脚本每一步的日志。 |
| `SonicIntent_feedback_city_*.zip` | collect.ps1 收集的回传资料。 |

## 8. 推荐阅读顺序与当前边界

- **测试人员**：TEST_CITY.md → setup.ps1 → run_scene.ps1 → review.csv → index.html/Unity 试听 → feedback.md → collect.ps1。
- **读论文与代码**：Model.cs/definitions.py → SceneScanner/PreviewRecorder → plan.py → generate.py → compiler → AudioWorldRuntime → Events/SourceHost → TransmissionFeatures/TransmissionModel → SteamAudioBackend。
- **只研究 B 的任务**：contracts/README.md → definitions.py/schema.py/check.py → review.py → compiler/config.py/process.py/compile.py → 对应测试。

当前是非官方复现：生成器使用原版 MMAudio，尚未复现论文自定义条件编码器。动作与循环声同步、真实场景透射校准仍有缺口。城市测试的目的是记录这些表现，不能将跑通流程当成复现了论文指标。
