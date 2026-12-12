# 跨进程交接演示 · LangGraph 与 SQLite

[演示代码](langgraph_demo.py) 让第一个 Python 工作进程在提交月报草稿后暂停，完全退出。等待期间，用户撤销附录并改动销量数据。第二个工作进程从同一个 LangGraph 检查点接手，重新核对任务状态，只更新受影响的文件。

## Windows 本地运行

在项目根目录 `handoff-check` 打开 PowerShell。下面的命令为可选集成单独创建环境。依赖安装需要联网，演示使用本地合成数据，无需模型或密钥。测试环境为 Windows、Python 3.13.9、LangGraph 1.2.12、langgraph-checkpoint-sqlite 3.2.0。41 项依赖已写入 [requirements.txt](requirements.txt)。

```powershell
python -m venv .venv-lg
.\.venv-lg\Scripts\python.exe -m pip install -r .\integrations\requirements.txt
.\.venv-lg\Scripts\python.exe -B -X utf8 .\integrations\langgraph_demo.py
.\.venv-lg\Scripts\python.exe -B -X utf8 -m unittest discover -s integrations -p test_langgraph_demo.py -v
```

默认运行会回收临时数据库和交付物。若想逐个检查文件，可指定一个**尚不存在**的目录。脚本会拒绝重复使用已有目录。

```powershell
.\.venv-lg\Scripts\python.exe -B -X utf8 .\integrations\langgraph_demo.py --workdir .\monthly-review-01
Get-ChildItem -Path .\monthly-review-01\workspace\artifacts\*.txt | Get-Content -Encoding utf8
```

输出目录里的 `checkpoints.sqlite3` 保存 LangGraph 检查点。`workspace/ledger.sqlite3` 保存任务版本、交付回执和验收事件。`workspace/artifacts/` 包含历史文件，用户撤销后仍可审计历史。读取当前有效版本应通过 `Workspace.read()`，直接遍历文件夹可能看到过期报告。

## 预期结果与证据

[本次实跑 JSON](evidence.json) 省略了临时路径、随机检查点编号和进程号。脚本会在导出前核对不同进程号、相同的恢复检查点编号、待执行节点、业务回执和实际交付内容。

| 任务 | 暂停前 | 重新接手后的处理 |
|---|---|---|
| A 核算销量 | 120 + 45 − 5 = 160 件 | 退货改为 10 件，重新计算为 155 件 |
| B 核算金额 | 80,000 + 30,000 − 1,234 = 108,766 分 | 输入未变化，复用原进程的回执和文件 |
| C 口径附录 | 已交付 | 用户撤销后禁止作为当前交付读取 |
| D 月度简报 | 依赖 A、B | 只因 A 发生变更而重新生成 |

1. 第一个工作进程在 `prepare` 节点调用项目原有的 `seed`。随后 `review` 节点调用 `interrupt`，状态由 `SqliteSaver` 持久化。该节点在恢复时会从头运行，写入动作放在相邻节点，避免重放副作用。
2. 驱动程序等待第一个进程退出。它调用 `Workspace.cancel("C")` 并修改 `sales.json`，核实 A、C、D 已不可作为有效交付读取。
3. 第二个工作进程重建同一张图，读取同一 `thread_id` 的待处理检查点，用 `Command(resume="replan")` 恢复。项目的 `resume` 重新读取工作区证据，执行 A、D，保留 B 的验收记录。
4. [四项集成测试](test_langgraph_demo.py) 检查可重复输出、验收事件和最终交付文件、拒绝已结束的重复恢复、拒绝覆盖已有目录。没有可选依赖时该测试组会跳过。

本实验实跑了 LangGraph 图中断、SQLite 持久化和跨进程接手。用户变更来自预设脚本，任务执行和验收由确定性 Python 函数负责。没有使用真实大模型或评估模型摘要质量。图在明确的暂停点交接，没有覆盖写入中途进程崩溃、分布式多机故障或两个数据库之间的事务一致性。
