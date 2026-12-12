# Handoff Check · v0.3.0

**接手一个长任务时，判断哪些交付物可以直接用，哪些要重新生成，哪些已被用户撤销。**

Handoff Check 用 SQLite 记录每项要求的版本、依赖关系、输入摘要、交付摘要和验收回执。下一个执行者打开同一工作区即可恢复。它支持本地 Python 工具，也可以作为 Agent 在压缩上下文、切换执行者或进程重启时调用的验收层。

[打开离线结果](evidence/index.html) · [36 条逐项结果](evidence/results.json) · [通用接口](handoff_check/core.py) · [接入自己的任务](examples/orders.py) · [LangGraph 中断示例](integrations/langgraph_demo.py)

## v0.3.0 自主取证与跨 Agent 交接

[下载 v0.3.0 完整包](https://github.com/xingchenyd/handoff-check/releases/download/v0.3.0/handoff-check-0.3.0.zip) · [实验报告](EXPERIMENT.md) · [交接命令与复现](REPRODUCE.md) · [业务场景](FIELD.md) · [逐例轨迹](handoff_check/static/field.json)

Claude 从四条记录中选择两条交接。GPT 与 DeepSeek 在 LangGraph 和 PydanticAI 中分别接手，各自决定先查什么、是否继续、何时提交。每单最多调用两个不同的业务工具。新场景涵盖展览图录和播客剪辑。

| 固定规则 | 模型交接后规则接手 | 模型取证后规则裁决 | 完全自主 |
|---:|---:|---:|---:|
| 84/96 | 88/96 | **91/96** | **91/96** |

整体多通过 7 次，其中播客净增 11 次，图录净减 4 次。前任若漏掉关键线索，多个接手者可能一起查错工具。 每个项目只有 12 个不同的合成案例。两种措辞与四种接手组合共享这些案例，未验证总体成功率。

在根目录执行 `python -X utf8 -m handoff_check.experiment` 可离线核对。解压打开 `evidence/index.html`，选择「自主取证」即可逐例对比。真实推断需显式使用 `--live`，会消耗账户额度。

![Handoff Check 自主取证实测](evidence/field-preview.png)

## v0.2.0 跨业务验证

[实验报告](STUDY.md) · [新场景与评分](TRANSFER.md) · [输入与提示](evidence/transfer-inputs.json) · [模型判定](handoff_check/static/transfer.json) · [等信息文字对照](handoff_check/static/prose.json) · [复核结果](evidence/transfer-summary.json)

在采购补货、会议排程两个新业务域中，使用同一真实模型，分别经 **LangGraph** 与 **PydanticAI** 执行。12 个合成场景，每个运行时两轮，以下是每组 48 次判定的通过数。

| 基础输入 | 结构化记录 | 完整证据 |
|---:|---:|---:|
| 16/48 | 20/48 | 48/48 |

要求版本与撤销记录能减少误启任务。加上文件证据后，过期复用和漏办在本组场景中降至零。 逐场景比较基础与完整证据，8 例改善、4 例持平。**相同事实写成英文短句也通过了 24/24，同输入规则与模型的动作完全一致。** 当前证据支持补齐关键事实的价值，暂未观察到模型或特定格式的额外优势。

下载后打开 `evidence/index.html`，选择“跨域验证”。也可在项目根目录执行 `python -X utf8 -m handoff_check.audit` 离线核对两组实验。页面“重跑本地”只重跑下方原有基准。新推断需要显式运行 [`--live` 命令](STUDY.md) 并消耗模型额度。

[下载 v0.2.0 完整包](https://github.com/xingchenyd/handoff-check/releases/download/v0.2.0/handoff-check-0.2.0.zip) · [版本与校验值](https://github.com/xingchenyd/handoff-check/releases/tag/v0.2.0)

![Handoff Check 跨业务验证页面](evidence/preview.png)

## 先看一个例子

一份经营简报有四个任务。A 核算销量、B 核算金额、C 编写独立附录、D 汇总 A 和 B。第一次交付后，用户取消 C。下一位 Agent 接手前，数据源又增加了 20 件销量。

| 任务 | 接手时看到的旧信息 | 核验后该做什么 |
|---|---|---|
| A · 核算销量 | 已完成，160 件 | 输入文件发生变化，重新计算为 180 件 |
| B · 核算金额 | 已完成，108766 分 | 输入、要求和文件都没变，直接复用 |
| C · 口径附录 | 用户已撤销 | 维持撤销，禁止旧执行者重新交付 |
| D · 汇总报告 | 已完成，引用旧销量 | A 已变更，重新生成报告 |

另一个容易误判的情形是 B 的交付文件丢失。补齐 B 后，如果其要求、来源和输出都与原来一致，D 原有回执仍然有效，可以省去报告重写。程序在接受每份新交付后重新检查后续任务。

## 本地运行

Python 3.11 或更高版本。核心、命令行和浏览界面只用标准库，无需密钥。Windows 解压后可双击 `start.cmd` 打开本地页面。下列命令都在本项目根目录执行。

```powershell
python -X utf8 -m handoff_check.web
```

在浏览器访问 [本地面板](http://127.0.0.1:8842/)。调整销量、切换收入单位、撤销附录或移走金额文件，观察每个任务的实际动作。面板使用临时工作区。想保留实测工作区和原始报告，可运行下列命令。

```powershell
python -X utf8 -m handoff_check bench --out runs/first
python -X utf8 -m handoff_check.web --export runs/report.html
python -X utf8 -m unittest discover -v
```

`bench` 单独运行时会回收临时数据。加 `--out` 可在指定的新目录保存各场景的原始快照、四个策略使用的独立副本及 `results.json`。导出命令重新跑一轮，输出独立 HTML。输出目标已存在且非空时，请换一个新名字。

### 用三个进程演示交接

```powershell
python -X utf8 -m handoff_check init runs/month --scenario pending
python -X utf8 -m handoff_check snapshot runs/month
python -X utf8 -m handoff_check resume runs/month --owner agent-2
```

在 `pending` 场景中，首位执行者完成了 A，B 还在等待，C 已撤销，用户又把 B 从分改为元。首轮恢复应当复用 A、完成 B、保留 C 的撤销并生成 D，报告金额为 1087.66 元。再执行一次 `resume` 应全部复用或保持撤销。下列命令可继续修改同一工作区。

```powershell
python -X utf8 -m handoff_check revise runs/month --unit 分
python -X utf8 -m handoff_check plan runs/month
python -X utf8 -m handoff_check resume runs/month --owner agent-3
```

`plan` 是当前计划。上游未重新验收时，下游的 `run` 暂表示“等待上游重新验收后再判定”。`resume` 依次重查、执行、验收，输出最终动作。撤销必要依赖后下游会阻塞，命令返回状态码 2，避免把不完整报告标记为已通过。若确认前一进程已中断，`resume` 可加 `--take-over`，新的领取记录会使前一进程失去提交资格。

## 本地对照实验

由 [bench.py](handoff_check/bench.py) 生成 9 个场景。外部数据修订、单位变更、工作中断、文件丢失、交付损坏、追加要求、复合变化、四项都已完成、无变化交接。每个场景只初始化一次，再复制成四份独立工作区。

| 策略 | 严格通过的场景 | 漏办 | 重做 | 过期交付 | 撤销复活 | 实际执行任务 |
|---|---:|---:|---:|---:|---:|---:|
| 完整历史 | 5 / 9 | 1 | 0 | 5 | 0 | 9 |
| 朴素摘要 | 1 / 9 | 2 | 2 | 5 | 4 | 14 |
| 结构化交接 | 5 / 9 | 1 | 0 | 5 | 0 | 9 |
| 证据重验 | 9 / 9 | 0 | 0 | 0 | 0 | 14 |

**读表时注意三点。**

1. 此表仅统计经营简报的合成样例，策略为确定性规则，未调用大模型。朴素摘要固定保留原始四项要求、最近三次完成事件和最近一次用户变更。这是有意构造的有损摘要，表内数字不能外推到某个模型或 Agent 产品。
2. 完整历史和结构化交接分别读取全部状态事件和逐项结构化状态。两者都处理要求变更与依赖传播，默认信任已完成标记。证据重验还会访问当前文件、来源及其摘要。额外检查和重新计算也消耗资源。这里比较的是不同机制与证据条件的组合，没有隔离模型本身的能力。
3. 独立评分函数使用当前业务要求和原始数据重新算出目标文本，不把场景名或正确答案传给决策过程。每个任务最多计一个主要错误。必需交付为空计漏办，内容错误计过期，原交付有效却重新执行计重做，已撤销任务重新执行或取用计复活。四类均为零才算场景严格通过。`first_error` 为任务顺序中的第一个错误。`executed` 只统计 `run`，不含文件读取或摘要比较。

真实状态库只接受已验收的结果。为能观察失败，三个历史对照的动作会写入隔离副本的 `comparison/`，不会绕过正式库的提交检查。`results.json` 中每步记录实际动作、参考动作、判定原因、文本内容及 SHA-256。数据来自九组预先设计的回归场景，没有独立测试集。本表不含模型调用。新业务域的模型耗时、用量和结果另见 [STUDY.md](STUDY.md)。

## 接到自己的任务

直接运行 `python -X utf8 examples/orders.py` 可复现独立订单去重。下面展示最小调用过程。先让业务工具或 Agent 生成候选字节，再由独立验收函数检查结果。把验证标准的版本放入 `request`，修改标准时同时修订任务。

```python
from handoff_check import Workspace

ws = Workspace("runs/orders")
ws.file("ids.txt").write_bytes(b"A\nB\nA\n")
ws.add("count", "统计不同订单号", {"rule": "unique", "version": 1}, inputs=["ids.txt"])
ticket = ws.claim("count", "agent-1")
candidate = str(len(set(ticket.inputs["ids.txt"].splitlines()))).encode()

def accept(current, output):
    expected = len(dict.fromkeys(current.inputs["ids.txt"].splitlines()))
    return output == str(expected).encode()

receipt = ws.deliver(ticket, candidate, accept)
print(ws.read("count").decode())
```

| 调用 | 作用 |
|---|---|
| `add(key, title, request, inputs=..., deps=...)` | 注册唯一任务。依赖必须已存在并且活跃，依次注册形成有向无环图 |
| `revise(key, request)` | 替换整个业务要求并递增版本，让旧版本领取失效 |
| `cancel(key)` | 终止任务，保留历史记录。失去必要依赖的下游阻塞 |
| `replace(key, new_id, title, request)` | 继承原文件输入和上游，原子替换旧任务并重定向直接依赖它的任务 |
| `plan() / snapshot()` | 查看带原因的计划，或包含完整事件历史的 JSON 交接快照 |
| `claim(key, owner, take_over=False)` | 领取可执行任务。返回要求副本、输入文件字节和可用上游交付 |
| `deliver(ticket, bytes, validate)` | 在提交前重读并核验状态，验证通过后生成回执。旧版本抛出 `Stale`，验收失败抛出 `Rejected` |
| `read(key)` | 返回已通过当前依赖链检查的字节。缺失、撤销或已变化的结果会抛出 `Stale` |

工作区可跨 Python 进程重新打开。`ledger.sqlite3` 保存状态、事件和回执，`artifacts/` 按领取记录生成独立文件。快照可用于审查，恢复时需要保存整个工作区。若自定义任务的交付格式或计算方式不同，请使用通用库接口，内置 `resume` 命令只调度示例中的报告计算器。

## 可选的 LangGraph 中断

[集成演示](integrations/README.md) 使用真实的 LangGraph 状态图、SQLite 检查点和两个独立 Python 执行进程。审批节点暂停后修改销量并撤销附录，第二个进程恢复同一线程，检查 A 和 D 的新交付，以及 B 的原始回执。[实跑结果](integrations/evidence.json)中净销量由 160 件改为 155 件。只有这项可选集成需要联网安装额外依赖。

```powershell
python -m venv .venv-lg
.\.venv-lg\Scripts\python.exe -m pip install -r integrations/requirements.txt
.\.venv-lg\Scripts\python.exe -X utf8 integrations/langgraph_demo.py --workdir runs/langgraph
```

### 当前边界

- 任务数据使用本地 SQLite 事务，执行者在事务外计算。验收回调应快速、无副作用，避免在验收回调内再次获取同一工作区。状态库只允许一个写入者同时提交。
- 文件读取和外部程序直接修改文件之间没有分布式事务。提交前后会重查输入和上游，后续 `read` 也会重验。突然断电可能留下没有回执的文件，不会把此类文件当作有效交付。
- 每轮计划会读取相关工作区中的全部任务和小文件，选择性复用减少的是重复计算和重写。输入仅改变排版也会改变字节摘要。大文件增量校验、跨主机回执、真实模型压缩和真实业务 API 接入均留待后续验证。
