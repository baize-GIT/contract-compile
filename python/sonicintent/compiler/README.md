# AudioWorld 编译器 v1

输入是合规的 bundle / program / graph 加上生成好的音频，输出一个可以交给运行时使用的 AudioWorld 包。对应论文 3.2.4 节。

```powershell
cd D:\sonicintent\repro\python
python -m sonicintent.compiler.compile <采集目录> [--out <包目录>] [--zip] [--strict]
python -m sonicintent.compiler.process in.wav out.wav --role one_shot    # 只处理单个文件，用于试听
```

## 输入与输出

| 输入 | 说明 |
|---|---|
| `bundle.json` `audio_program.json` `scene_graph.json` | 必须先通过契约校验，否则直接退出，不处理任何音频 |
| `generated/<单元ID>__v<k>.wav` | 生成器输出，每个变体一个文件。目录不存在时退回 `audioworld/original/` |

| 输出（`<包目录>/`） | 说明 |
|---|---|
| `manifest.json` | 资产表、锚点、模板、规则，符合 manifest 契约 |
| `audio/*.wav` | 处理后的音频，48 kHz PCM16；局部声源为单声道 |
| `original/*` | 生成器原始输出，留作修订用，manifest 里记了它的哈希 |
| `audio_program.json` `scene_graph.json` | 构建本包时用的输入 |
| `compile_report.json` | 配置参数、每个资产的测量值、警告、校验结果 |
| `index.html` | 试听页，循环资产会自动重复播放 |
| `../AudioWorld_<场景>.zip` | 加 `--zip` 时生成 |

整个包先写到临时目录，校验 0 错误后才替换旧包。编译失败时旧包原样保留，不会留下写了一半的目录。

## 处理链（`process.py`）

| 步骤 | 实现 | 适用角色 |
|---|---|---|
| 重采样到 48 kHz | librosa + soxr_hq | 全部 |
| 去直流 | 减均值 | 全部 |
| 裁边界静音 | `librosa.effects.trim`，阈值为相对峰值 60 dB（一次性声音 50 dB）；一次性声音前留 10 ms、后留 50 ms | 全部 |
| 循环接缝 | 尾部 0.25 s 与头部做等功率交叉淡化；切点在 20 ms 内搜索头尾相关性最高的位置 | bed、loop |
| 下混单声道 | 声道取均值 | loop、one_shot |
| 响度归一 | pyloudnorm BS.1770 积分响度：bed -32、loop -26、one_shot -20 LUFS。片段短于 0.4 s 时缩短测量块 | 全部 |
| 真峰值上限 | 4 倍过采样后不超过 -1 dBTP。先用前瞻限幅器压瞬态，最多压 9 dB，剩余部分再整体降增益 | 全部 |
| 淡入淡出 | 1 ms 淡入、30 ms 淡出 | one_shot |
| onset 偏移 | 5 ms 包络中第一个满足"距峰值 20 dB 以内、且比前 30 ms 上升 ≥9 dB"的帧，再回溯到上升起点。librosa 的检测结果一并记录，仅作对照 | one_shot |

所有参数都在 `config.py`，每次编译都会写进 `compile_report.json`。论文只列了这些步骤，没有给具体数值，以上数值是我们自己定的。

为什么要用限幅器：切菜、钟表滴答这类冲击声的峰值比平均电平高 20 dB 以上。如果只靠整体降增益压峰值，响度会比目标低 3 到 10 dB。加了限幅器后，厨房的 11 个循环里有 10 个落在目标 ±1 dB 内，剩下一个低 4.7 dB，也就是 `u08` 勺子刮碗那条，会给出警告。

## 警告（不阻止输出，`--strict` 时当作错误）

- 一次性声音的 onset 晚于 0.25 s：运行时需要至少这么多提前量才能对齐。
- 循环接缝跳变大于 0.05。
- 响度偏离目标超过 1 dB，通常是真峰值上限导致的。

## 自测

```powershell
cd D:\sonicintent\repro\python
python -m unittest discover -s tests -v
```

共 17 项，用已知答案的合成信号测试：
- 处理链：响度目标、真峰值上限、限幅器保住冲击声响度、静音裁剪、接缝连续、三个位置的 onset、底噪里的 onset、声道处理、过短片段拒绝、写入后测量一致。
- 端到端编译：编译结果通过契约、多变体、缺少音频时失败且不留包、输入非法时拒绝、重编译失败时保留旧包、结果可复现。

厨房实跑：12 个资产，编译 8 s，0 错误，1 条警告（u08 响度偏低）。
