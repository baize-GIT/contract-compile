# B 运行手册（命令速查）

所有命令都在 `repro\python` 下运行。`$py` 是装好 B 依赖的 Python（`pip install -e python`）。

```powershell
$py = 'D:\sonicintent\envs\mmaudio\python.exe'     # 或新环境里的 .venv\Scripts\python.exe
$cap = 'D:\sonicintent\runs\kitchen'              # 采集目录

# 一键复现（仓库根目录）
& $py ..\tools\b_repro.py --kitchen $cap

# 1 校验
& $py -m sonicintent.contracts.check $cap

# 2 人工校核
& $py -m sonicintent.contracts.review export $cap
& $py -m sonicintent.contracts.review status $cap "$cap\review.csv"
& $py -m sonicintent.contracts.review apply  $cap "$cap\review.csv" --reviewer 你的名字

# 3 编译 + 六项交叉检查 + 交付
& $py -m sonicintent.compiler.compile $cap --zip
& $py -m sonicintent.tools.crosscheck $cap --md "$cap\crosscheck.md"
& $py -m sonicintent.tools.deliver $cap --out D:\sonicintent\deliveries\runtime

# 4 修改审计
& $py -m sonicintent.tools.editdiff <旧采集或包目录> <新采集或包目录> --md diff.md
& $py -m sonicintent.tools.propagation $cap --unit u12_knife_chopping_vegetable --out D:\sonicintent\runs\kitchen_propagation

# 5 契约维护
& $py -m sonicintent.contracts.export            # 改 definitions.py 后重写 schema 文件
& $py -m sonicintent.contracts.export --check    # 只检查 schema 文件是否过期
& $py ..\contracts\tests\run_all.py --kitchen $cap
& $py -m unittest discover -s tests -v
```

退出码约定：0 成功；1 有错误（检查失败、修改不局部）；2 输入读不了或环境缺包。
