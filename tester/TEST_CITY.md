# SonicIntent 城市场景测试说明

本包是一套 VR 场景音频自动生成工具的测试版。它扫描 Unity 场景，找出会发声的物体，用 MMAudio 为每个物体生成声音，再挂回场景，用 Steam Audio 做空间化。你要做的是：在城市场景上把流程跑一遍，听一听效果，填一张反馈表，然后把结果发回来。

全程大约需要：
- 安装：1 到 2 小时，其中大部分时间在下载约 8 GB 的文件。
- 每个场景：20 到 40 分钟。

## 1. 需要准备

| 项目 | 要求 |
|---|---|
| 系统 | Windows 10 或 11，64 位 |
| 显卡 | NVIDIA 显卡，显存 8 GB 以上，驱动 560 或更新（用 `nvidia-smi` 查看版本） |
| 磁盘 | 安装盘剩余 25 GB 以上（默认装到 `D:\si_test`） |
| Unity | 和城市场景同一版本，建议 2022.3 LTS。没有安装时用 Unity Hub 装一个 |
| 网络 | 能访问 GitHub、PyPI、download.pytorch.org、hf-mirror.com。需要代理的话，安装时加 `-Proxy` |
| 城市场景工程 | **请先复制一份再测。** 工具只会改副本里的 `Packages/manifest.json`、往 `Assets/Plugins/SteamAudio` 导入插件、新建一个 `<场景>_SonicIntent.unity`，原场景文件不会改。即便如此，也不要直接拿原工程测 |

## 2. 安装（只需一次）

把压缩包解压到任意位置，比如 `D:\SonicIntent_tester`。在 PowerShell 里执行：

```powershell
cd D:\SonicIntent_tester
powershell -ExecutionPolicy Bypass -File tester\setup.ps1
#  需要代理：           ... -File tester\setup.ps1 -Proxy http://127.0.0.1:7890
#  想装到别的盘：       ... -File tester\setup.ps1 -Root E:\si_test
```

脚本会依次完成下面几步，每一步都会显示进度：
1. 检查显卡、驱动、磁盘和网络。
2. 安装 Miniforge 和 Python 3.11。
3. 安装 PyTorch（CUDA 12.6）及依赖。
4. 安装 MMAudio。
5. 下载约 6 GB 的模型权重，带 MD5 校验。
6. 自测。
7. 写出环境配置文件。

最后显示绿色的 **SETUP OK** 就说明装好了。所有内容都装在 `D:\si_test` 里，不改系统 PATH，也不需要管理员权限。装到一半断了，直接重新运行同一条命令即可，已经完成的步骤会跳过。

## 3. 跑城市场景

先**关掉 Unity 编辑器**。批处理模式下，同一个工程不能同时被打开两次。

```powershell
cd D:\SonicIntent_tester
$U = "C:\Program Files\Unity\Hub\Editor\2022.3.62f3c1\Editor\Unity.exe"   # 改成你的 Unity 路径
$P = "D:\work\City_copy"                                                   # 城市工程副本
$S = "Assets/Scenes/City.unity"                                            # 场景路径，相对于工程根目录

powershell -ExecutionPolicy Bypass -File tester\run_scene.ps1 -Unity $U -Project $P -Scene $S -Name city
```

脚本会先列出要对工程做的改动，等你输入 `y` 确认后再继续。接下来依次执行：

| 步骤 | 做什么 | 大约用时 |
|---|---|---|
| prepare | 往工程里添加工具包和 Steam Audio，并检查能否编译 | 首次 3 到 10 分钟 |
| capture | 扫描场景，模拟 20 秒预览，截图 | 1 到 3 分钟 |
| plan | 规则规划出声音清单，导出 `review.csv` | 几秒 |

到这里脚本会暂停。用 Excel 或 WPS 打开 `D:\si_test\runs\city\review.csv`，在 **decision** 列逐行填写：

- `accept`：保留这个声音。
- `reject`：删掉这个声音，在 note 列写原因，比如"这个物体不会发声"。
- `edit`：要修改。标了 `[editable]` 的列可以直接改：声音描述、可听距离（米）、强度（0 到 1）、生成提示词。

觉得少了某个声音，也请写在反馈表里。这一版还不能在校核表里新增条目。

保存后继续：

```powershell
powershell -ExecutionPolicy Bypass -File tester\run_scene.ps1 -Unity $U -Project $P -Scene $S -Name city -Step generate
```

| 步骤 | 做什么 | 大约用时 |
|---|---|---|
| generate | 读取校核表，用 MMAudio 为每个声音生成音频 | 每个声音 4 到 6 秒，首次加载模型约 1 分钟 |
| compile | 后处理、打包、校验 | 十几秒 |
| deploy | 部署到场景副本 `<场景>_SonicIntent.unity` | 1 到 2 分钟 |

## 4. 试听

1. **不开 Unity 也能听**：用浏览器打开 `D:\si_test\runs\city\audioworld\index.html`，可以逐个试听生成的声音。
2. **在场景里听**：用 Unity 打开工程，打开 `<场景>_SonicIntent.unity`。先到 `Project Settings > Audio`，将 **Spatializer Plugin** 设为 **Steam Audio Spatializer**（若菜单名称略有不同，选择包含 Steam Audio 的项）。工具包菜单 `Tools > SonicIntent > Apply default spatial-audio configuration` 也可在编辑器会话中设置它。确认场景有且只有一个启用的 AudioListener，再按 Play，戴上耳机听。没有设置空间化插件时，不能据此判断 HRTF 效果。

## 5. 反馈

1. 填写 `tester\feedback.md`。
2. 运行收集脚本，把生成的 zip 发回来：

```powershell
powershell -ExecutionPolicy Bypass -File tester\collect.ps1 -Name city
#  想把生成的音频也发回来，加 -WithAudio（几十 MB）
```

收集的内容包括：日志、声音清单、校核表、编译报告、场景截图和机器配置。**不包含** Unity 工程和模型权重，也不收集账号、令牌或个人文件。

## 6. 已知限制（不用反馈）

- **批处理预览只推进动画和物理。** 车、门、电梯这类靠脚本 `Update()` 移动的物体，在预览里不会动，所以识别不出来。如果城市场景的车是脚本驱动的，可以在 Unity 里打开 `Tools > SonicIntent`，用 Play Mode 录一次预览，再从 `-Step plan` 继续跑。
- 用 Play Mode 重新采集时，先把窗口里的 **Capture folder** 设为 `D:\si_test\runs\city`（或自定义 Root 下的同名目录），依次执行 Scan、Run preview，再关闭编辑器，从 `-Step plan` 继续。否则会读到旧的批处理采集数据。
- **规则规划器靠物体名称识别声源。** 名字是通用的（Cube、SM_001）或中文时，很可能识别不到，这时请在反馈表里列出漏掉的声音。
- **声音和动作不同步。** 角色动作配的是独立循环的音频，不跟动画节拍对齐。这是已知问题，正在做。
- **室内遮挡衰减偏重。** 户外场景影响较小。

## 7. 出错时

脚本出错会显示红色的 **FAILED** 和日志位置。先对照下表；解决不了的话，直接运行 `collect.ps1` 把结果发回来。

| 现象 | 处理 |
|---|---|
| `cannot reach https://...` | 网络不通：加 `-Proxy`；已经加了的话试试去掉 |
| `driver ... too old` | 更新 NVIDIA 驱动 |
| `Unity has this project open` | 关掉 Unity 编辑器再跑 |
| `could not be added` / Package Manager 报错 | 工程里有包下载失败。用 Unity 正常打开一次工程，等包装完，再关掉重跑 |
| `error CS...` 编译错误 | 工程本身的脚本有错，或 Unity 版本太旧。请把 `logs\prepare.log` 发回来 |
| `WARNING: project was made with ...` | 工程版本和 Unity 版本不一致。继续的话工程会被升级，**请确认测的是副本** |
| 生成时报显存不足 | 关掉其他占显卡的程序再跑 |
| `edits break the contract` | 校核表里填了不合法的值（比如强度大于 1），按提示改好再跑 |


## 本包验证边界

包不含模型权重、不含城市场景工程。安装脚本会在对方电脑下载模型；本机不再重复下载。模型及 CLIP/BigVGAN 缓存合计约 10 GB，建议预留 30 GB；下载耗时取决于网络，不保证在一小时内完成。已验证独立环境的 CUDA 与依赖安装、契约测试、编译器测试；未完成新环境完整模型下载，也未在对方城市场景实跑。

Steam Audio 插件已随包附带，无需再次从 GitHub 下载。使用条件及许可见 third_party/NOTICE.md；MMAudio 权重为 CC-BY-NC。

规则推断的鸣笛/路口提示音不代表现场一定发生该事件，人工校核时应驳回不适用的声音。重复同类声源最多保留六个，其余记录在 plan_report.json 的 capped_repeats。
