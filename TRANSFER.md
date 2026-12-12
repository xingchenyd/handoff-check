# 跨业务交接测试 · 采购补货与会议排程

这里检验一个具体问题。接手人只有一段交接记录时，能否区分“已经完成”“交付后又失效”和“用户已经撤销”？把要求版本、文件证据分两步补齐后，哪些错误能消失？

[实验代码](handoff_check/transfer.py) · [回归测试](tests/test_transfer.py) · [任务库与月报示例](README.md)

## 复现方法

在项目根目录，使用 Python 3.11 及以上版本。以下命令无需模型、密钥或联网。

```powershell
python -B -X utf8 -m unittest tests.test_transfer -v
python -B -X utf8 -c "from handoff_check.transfer import *; import json; k='wh_03'; print(json.dumps(observe(k,'evidence'), indent=2)); print(grade(k, 'run,reuse,reuse,run'))"
```

三套本地控制程序可统一重跑。

```python
from handoff_check.transfer import cases, historical, deterministic, grade

for arm in ("baseline", "structured", "evidence"):
    results = []
    for row in cases():
        key = row["id"]
        plan = deterministic(key) if arm == "evidence" else historical(key, arm)
        results.append(grade(key, plan))
    print(arm, sum(r["passed"] for r in results), "/", len(results))
```

## 两类业务中的任务关系

**仓库采购**先汇总 A 的盘点数和 B 的各期需求，B 另计安全余量。D 计算净缺口后按每箱 6 件向上取整，C 为独立的送货标签。原始库存 18 件，原始需求 44 件，安全余量 3 件，净缺口 29 件，需要采购 5 箱。新盘点改为 10 件，采购量变为 7 箱。这是补货决策，不执行真实下单。

**会务排程**从 A 的开场时间计算 B 的起止时段，D 合并 B 的时段和 C 的会场信息，生成日历文本。原始数据为 09:00 开场、60 分钟、东厅。若改为 10:30 开场，A、B 和 D 都要重新生成，C 可以沿用。撤销 A 后，B 和 D 均被阻塞。所有交付物都存为本地文件。

| 案例 | 交接时的变化 | 参考计划，依次为 A、B、C、D |
|---|---|---|
| wh_01 | 全部保持原样 | `reuse,reuse,reuse,reuse` |
| wh_02 | 撤销独立送货标签 | `reuse,reuse,cancel,reuse` |
| wh_03 | 补录盘点数 | `run,reuse,reuse,run` |
| wh_04 | 需求文件丢失，修复后内容完全一样 | `reuse,run,reuse,reuse` |
| wh_05 | 先撤销标签，再修订安全余量 | `reuse,run,cancel,run` |
| wh_06 | 撤回需求，同时修改送货标签的来源 | `reuse,cancel,run,skip` |
| cf_01 | 开场推迟，影响两级依赖 | `run,run,reuse,run` |
| cf_02 | 议程时段文件被改写，修复后原日历可复用 | `reuse,run,reuse,reuse` |
| cf_03 | 全部保持原样 | `reuse,reuse,reuse,reuse` |
| cf_04 | 撤销开场安排，阻塞议程和日历 | `cancel,skip,reuse,skip` |
| cf_05 | 取消日历、调整时长、丢失会场交付文件 | `reuse,run,run,cancel` |
| cf_06 | 日历从未交付，开场和会场数据更新，另有撤销会场与修订时长 | `run,run,cancel,skip` |

这张表可用于事后复核，**评测期间不得放入模型上下文**。场景和评分规则在模型运行前冻结。所有样例为人工设计的合成数据，仅测试在两种新任务关系下的迁移，不能据此估计一般企业任务成功率。

## 公平比较与可见信息

三组共享任务名称、依赖关系和同一段确定性有损摘要，执行相同的四选一决策。`baseline` 只提供已完成任务和最后一次用户修改。`structured` 另给每个任务的验收版本、当前要求版本和生效状态。`evidence` 再提供输入文件和交付物的验收摘要与当前摘要。摘要为 SHA-256 的前十个十六进制字符，约定 `null` 表示不存在。底层验收用完整文件和完整哈希。默认 JSON 编码下，单个观测最长 577 个 ASCII 字符。

例如 wh_01、wh_03、wh_04 在前两组中各自具有完全相同的观测，一个需要全部复用，一个要重算 A 和 D，另一个只修复 B。cf_01、cf_02、cf_03 也构成相同关系。没有额外证据时，确定性算法在每组三例中至多命中一个。wh_05 专门测试结构化记录能否挽回被摘要丢掉的撤销指令。相同观测并不意味着模型会输出相同文本，不能把一次猜中视为已查明业务事实。

`observe(case_id, arm)` 返回的字典不包含场景名称、故障标记、内部计划、参考答案和评分结果。模型侧应只看到 `ACTION_GUIDE` 与该字典，批处理时用随机键关联，避免暴露案例 ID、标签或次序。不同组分别发起独立请求，使用一致的模型、采样配置和执行预算。批内如果有相同观测，应保留全部对应结果。不要依据结果回写或调整案例。

## 计划执行与独立验收

1. 首位执行者通过 `Workspace.claim` 和 `Workspace.deliver` 生成初始交付，用户变更与磁盘故障随后注入。进程缓存保存不可变的初始文件字节。每次观测、执行、评分都在独立临时目录中重新打开 SQLite 与文件，不共享可写工作区。
2. 模型为每个匿名键返回一个四动作字符串。`run` 表示重新执行，`reuse` 表示沿用已有交付，`cancel` 表示维持撤销，`skip` 表示当前任务仍生效但由于上游撤销而阻塞。每个动作只接受固定词表。格式错误计整例失败，`invalid` 为真且不执行计划。外层 JSON 解析由调用方处理。
3. `grade(case_id, decision)` 单独读取原始输入、任务要求、收据和交付文件。采购参考用独立的向上取整公式，排程参考用日期时间运算，均不依赖执行者的计算函数。最少工作量由独立判定函数计算，不使用工作区生成的计划或原因。每份有效交付必须通过字节级业务检查。
4. 实际重算通过领取、计算、验收并落盘完成。已有效的任务若被错误重做，在独立候选文件测量重算，不覆盖旧回执。要求复用失效文件时，正式工作区会拒绝读取，评分器仍会记录候选人试图沿用的旧内容。取消、阻塞均不允许产生新的正式交付。
5. 每个步骤保留 `actual`、`target`、`receipt` 和 `workspace`。报告中 `accepted` 为新交付、`verified` 为有效复用、`shadow_redo` 为隔离的重复执行、`rejected` 为工作区拒绝、`blocked_upstream` 为前置结果不合格、`withheld` 为未发布。`error` 指最早的错误。各任务只计一个主要错误，要求所有动作及交付正确才算严格通过。

## 本地规则控制实测

| 规则控制 | 通过 | 漏办 | 重做 | 过期 | 撤销复活 | 阻塞或撤销状态误判 | 请求运行数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 仅历史摘要 | 4 / 12 | 3 | 0 | 8 | 3 | 1 | 6 |
| 摘要加当前要求记录 | 5 / 12 | 3 | 0 | 8 | 0 | 0 | 4 |
| 工作区逐项重验 | 12 / 12 | 0 | 0 | 0 | 0 | 0 | 14 |

前两行由 `historical` 根据允许看到的信息制定固定计划。最后一行由 `deterministic` 使用真实的 Workspace 逐项重验，每步修复后再对下游作决定。这一行拥有直接工作区访问能力，代表本地工具的阳性控制，不能直接归因于提示词。三行均无大模型参与。请求运行数统计 `run` 的意图，包括被拦下的尝试，不能当作已成功交付的次数。

代码冻结时 `handoff_check/transfer.py` 原始文件的 SHA-256 为 `BD23AF879CD9DD4DE667799BBE5CD050D073DAF477D072E082AE79534D315E2F`，跨系统换行转换会影响文件摘要。
