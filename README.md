# SonicIntent 复现（非官方）

依据论文 *SonicIntent: Editable VR Audio Authoring through Scene-Grounded Generation and Scene-Responsive Spatial Rendering* 第 3 节重写。论文没有公开代码，以下全部是按文字描述实现，凡论文未给出的细节都在“自定参数”里列出。

## 范围

| 论文模块 | 状态 | 说明 |
|---|---|---|
| 3.2.1 候选发声包 B_s=(O_s,R_s,L_s,V_s) | 已实现 | Unity 扫描、预览记录、静态图采集；视频片段由 Python 用预览帧切出 |
| 3.2.2 Audio Program + Intent Graph | 已实现 | 规则规划器（零成本）+ VLM 规划器（OpenAI 兼容 API，待 key） |
| 3.2.3 条件编码器生成 | **替代** | 用原版 MMAudio 逐单元生成，相当于论文的 MMAudio+AP 基线。论文自定义的 factorized conditioner / event canvas / emitter routing / 反事实训练未实现 |
| 3.2.4 资产编译 | 已实现 | 裁静音、响度归一、循环接缝交叉淡化、onset 偏移、校验、ZIP + 试听页 |
| 3.3.1 实例化 | 已实现 | 校验清单，保护性场景副本，按路径解析绑定 |
| 3.3.2 声源状态更新 | 已实现 | 碰撞/触发/动画相位适配器，规则引擎，稳定种子选变体 |
| 3.3.3 透射网络 | 已实现 | 12→16→4，276 参数，NumPy Adam；教师规则自定 |
| 3.3.4 空间渲染 | 已实现 | dspTime 提前调度 + 迟到策略；Steam Audio 用户定义三频带透射 + HRTF |
| 6.1 对照策略 RAD / VF | 已实现 | `AudioWorldRuntime.policy`；S4D 未实现 |
| 4.x 基准、5/6 用户研究 | 未实现 | AudioTime + STEAM 已就绪，见下 |

## 代码与论文对照

| 论文 | 文件 |
|---|---|
| 式 (1) 整体流程 | `python/sonicintent/pipeline.py` |
| 3.2.1 O_s、R_s、静态 V_s | `unity/.../Editor/SceneScanner.cs` |
| 3.2.1 L_s、预览帧 | `unity/.../Runtime/PreviewRecorder.cs` |
| 3.2.1 B_s 组装（含 contact 关系） | `SonicIntentWindow.AssembleBundle` |
| 3.2.1 事件视频片段 | `python/sonicintent/clips.py` |
| 3.2.2 P_s、式 (2) G_s | `python/sonicintent/plan.py`（`RulePlanner` / `VLMPlanner` / `build_graph` / `validate_units`） |
| 3.2.3 确定性序列化器 | `plan.serialize_unit` |
| 3.2.3 推理：25 步 Euler、CFG 4.5 | `python/sonicintent/generate.py` |
| 3.2.4 编译 | `python/sonicintent/compiler/`（v1；旧入口 `compile.py` 只做转发） |
| 3.2.4 编译检查与交付 | `python/sonicintent/tools/{crosscheck,deliver}.py` |
| 7.1 内容修复与执行修复分离 | `python/sonicintent/tools/{editdiff,propagation}.py` |
| 3.3.1 实例化 | `Editor/AudioWorldImporter.cs`、`Runtime/AudioWorldRuntime.Instantiate` |
| 3.3.2 适配器 | `Runtime/Events.cs` |
| 3.3.2 规则引擎 | `AudioWorldRuntime.OnEvent / SelectVariant` |
| 3.3.3 特征（5 射线、0.35 m、12 命中、120 m） | `Runtime/TransmissionFeatures.cs` |
| 3.3.3 网络与训练 | `python/sonicintent/transmission.py`、`Runtime/TransmissionModel.cs` |
| 3.3.4 调度与迟到策略 | `AudioWorldRuntime.Schedule` |
| 3.3.4 Steam Audio 接入 | `SteamAudioBridge/SteamAudioBackend.cs` |
| 6.1.3 回放日志 | `AudioWorldRuntime` 写 `persistentDataPath/SonicIntentLogs/*.jsonl` |

## 自定参数（论文未给出）

- JSON 字段名：见 `Runtime/Model.cs`。
- 规则规划器关键词表：`plan.LOOP_RULES / IMPACT_RULES`。
- 生成时长：背景 8 s、循环 6 s、一次性 2 s。
- 编译器 v1 参数（`compiler/config.py`）：48 kHz PCM16；BS.1770 响度目标背景 -32、循环 -26、一次性 -20 LUFS；真峰值 -1 dBTP，限幅最多 9 dB；一次性预留 10 ms、尾部 50 ms、淡出 30 ms；循环接缝 0.25 s 等功率交叉淡化，切点在 20 ms 内搜索。
- onset：5 ms 包络中第一个距峰值 20 dB 以内、并比前 30 ms 上升至少 9 dB 的帧，回溯到上升起点。
- 调度保护间隔 20 ms；冷却 80 ms；每锚点最多 4 个复音。
- 透射教师：射线透射先验在幅度域平均后转 dB，再按厚度加 3/6/9 dB/m 的低/中/高频斜率；可听度为距离、频带电平和强度的 logistic。材质先验取 Steam Audio 4.8.1 默认材质。
- Steam Audio 接入：occlusion 固定为 0，透射三频带承担全部增益（网络输出已含无遮挡射线）。
- 可见 Object-ID 用射线网格代替 ID 渲染通道（不依赖渲染管线）。

## B 任务（契约与编译）

交接说明见 [`docs/b/B任务交接指南.md`](docs/b/B任务交接指南.md)，命令速查见 [`docs/b/RUNBOOK.md`](docs/b/RUNBOOK.md)。新电脑上不需要 GPU、Unity 或模型：

```powershell
python -m venv .venv ; .\.venv\Scripts\python.exe -m pip install -e python
.\.venv\Scripts\python.exe tools\b_repro.py          # 成功时最后一行为 ALL PASS
```

## 运行

```powershell
. D:\sonicintent\repro\env.ps1     # 代理、HF 缓存、PATH
$py='D:\sonicintent\envs\mmaudio\python.exe'
```

1. Unity：`Packages/manifest.json` 加 `"com.sonicintent.toolkit": "file:D:/sonicintent/repro/unity/com.sonicintent.toolkit"`，导入 `SteamAudio.unitypackage`。
2. `Tools > SonicIntent`：Apply audio config → Scan + capture → Run preview（自动进入 Play，结束后自动生成 `bundle.json`）。
3. Python 第一阶段：`& $py -m sonicintent.pipeline <capture_dir> --planner rule --no-video`
4. Unity：Import and deploy 选生成的 ZIP，打开 `<场景>_SonicIntent.unity` 按 Play。

## 厨房场景的已知差距

- 场景没有 Rigidbody、动画事件或交互脚本，所以**没有一次性声音**。角色动作（切菜、洗菜、炒锅、吃、喝）按论文的分类做成跟随角色的持续循环；动画相位适配器每个循环只触发一次，不能对齐每一刀。要做一次性声音，需在 `.anim` 上加动画事件，或给 `SIAnimationPhaseAdapter.phases` 手动填相位。
- 两个计时器（`Chicken_Timer`、`SM_Timer`）被规则规划器识别为循环，审阅时删除，记录在 `audio_program.json` 的 `review` 字段。
- 场景相机没有 `MainCamera` 标签，听者改为取启用的 AudioListener。

## 已验证

- 模拟厨房 bundle（`tools/make_fake_bundle.py`）：规则规划 5 单元，椅子因无回调被排除并写入 `plan_report.json`；编译 0 错误，循环接缝跳变 ≤0.003。
- Unity 6000.3 批处理冒烟工程（已删除）：建场景 → 扫描 → 物理预览 1 次碰撞 → 生成编译 → 部署，后端 steam-audio。
- 透射网络合成数据：276 参数，测试集频带 MAE 1.28 dB（常数基线 13.67 dB），可听度准确率 96%。此结果只说明网络能拟合自定教师，不代表声学精度。

- 厨房场景（Unity 2022.3.62f3c1，工程副本 `D:\sonicintent\scenes\Kitchen`）：扫描 3181 物体；7 个 Animator（6 个角色 + 相机）；模拟预览 20 s 得到 39 个动画相位事件、198 帧；规则规划 12 单元（1 背景 + 11 循环），生成 + 编译 122 s；部署到 `URP_Stylized_House_Interior_SonicIntent.unity`，后端 steam-audio，12 个宿主全部解析。

未验证：Play Mode 里实际听感、HRTF、调度时延（批处理不能进入 Play）。

### 批处理入口

```powershell
$u='D:\UnityEditors\2022\2022.3.62f3c1\Editor\Unity.exe'; $p='D:\sonicintent\scenes\Kitchen'
& $u -batchmode -quit -projectPath $p -executeMethod SonicIntent.EditorTools.BatchCapture.Run `
     -siScene Assets/StylArts/StylizedHouseInterior/Scene/URP_Stylized_House_Interior.unity -siOut D:\sonicintent\runs\kitchen -siSeconds 20
& $u -batchmode -projectPath $p -executeMethod SonicIntent.EditorTools.BatchDeploy.Run `
     -siScene <同上> -siZip D:\sonicintent\runs\kitchen\AudioWorld_URP_Stylized_House_Interior.zip
```
批处理预览是编辑模式模拟：用 `Animator.Update` 推进动画、`Physics.Simulate` 推进物理，每个动画循环产生一个相位事件。

## 成本

规则规划器不调用任何 API。MMAudio 在 RTX 4060 Laptop 上首次加载约 60–80 s，之后 2 s 一次性约 3–6 s/个，6–8 s 循环约 4–45 s/个（首个包含编译开销）。一个 5 单元场景总计约 5 分钟。`--no-video` 跳过视频特征，最省。
