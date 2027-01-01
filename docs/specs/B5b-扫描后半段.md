# B5b 扫描的后半段：规程

《目标结构》第 8 节第五批的后一半，规则在 ADR 0014 和《目标结构》第 3 节。2027-01-01 开工，2027-01-02 完成。用户选定两件事：那条分析链整条进编排层（不是注入回调）；一次做完，一个提交。落地时的差别记在《目标结构》B5b 的落地记录里。

## 目标和验收

收集域不再 import 知识、课题、成果的任何一个模块。`test_architecture.py` 的例外清单空了，按约定删掉。行为不变。

验收同前几批：真实库副本上 46 个读接口改前改后逐字节相同（时钟值除外），`/api/openapi.json` 这次应当一字不差（没有路由搬家）。后端测试全绿。

## 编排层新添三个文件

| 文件 | 放什么 | 从哪来 |
|---|---|---|
| `pipeline/scan.py` | 一次扫描的全程：起任务、标状态、接着上一期、落建议、调下面那条链、写简报、改写课题的研究现状 | `collect/radar.py` 的 `execute_scan`、`start_scan`、`_mark`、`_apply_proposals`、`_finish` |
| `pipeline/analysis.py` | `analyze_collected`（判断、过信号门、分析、读全文、抽取、整理，一步接一步） | `collect/analysis.py` 的 `analyze_collected` |
| `pipeline/brief.py` | 写简报：数知识树和成稿的变化、问模型、按规则补行 | `collect/brief.py` 整个文件 |

简报的三组提示词（`BRIEF_SYSTEM`、`ARTICLE_SYSTEM`、`TITLE_SYSTEM`）跟着进 `pipeline/prompts.py`。扫描前半段的两组（`RADAR_SYSTEM`、`COLLECT_SYSTEM`）留在 `collect/prompts.py`。

这条链不只扫描在用：课题的研究任务跑完调它，`kbcli` 的整理命令也调。所以它住在编排层，三个调用方都从那里拿。

## 收集域里留下的

- `collect/radar.py` 只留前半段：`create_scan`、`previous_issue`、`cited_items`、`last_completed_scan`，加新的 `collect(...)`（建工具、巡检订阅源、演示或 agent 的搜集）。`previous_issue_block` 还在，课题的研究现状那几行改成参数传进来。
- `collect/analysis.py` 只留分析条目本身。`AnalysisOutcome` 留在这里，编排层往里添知识那几项。
- `collect/backlog.py` 的 `worth_analysing(allowed)`：信号门的条件由调用方传进来。调用方是路由、`api/system.py`、`kbcli`，它们本来就是各域汇总的地方。
- `services/knowledge.py` 改名搬进 `collect/library.py`。它写的是资料库的筛选和检索、分类的匹配与合并（`query_items`、`quick_search`、`match_topic` 等），一直在读收集域的表。《目标结构》第 2 节把 `knowledge.py` 列在知识域，是按名字分的，记在落地记录里。

## 课题域

线索（`leads` 表）原来有两个地方直接写行：研究任务落自己的建议时（`services/research.py`），和扫描落 agent 的建议时（`collect/radar.py` 的 `_apply_proposals`）。后者在收集域里写课题域的表。改成编排层调课题域的服务函数 `research.add_lead(...)`，扫描的落建议搬进 `pipeline/scan.py` 后从那里调。研究任务自己那份写的代码和它规则略不同（认重名时分大小写），这一步不动，B7 归位时合成一个。

《目标结构》第 3 节说「现在是知识层整理完直接写线索」，核对下来不是这样：`kb.write_leads` 写的是知识树每个分支的导语（`kb_nodes.lead`），是知识域自己的事，不动；知识层没有碰过 `leads` 表。记在落地记录里。

## 步骤

1. 清空例外清单，测试变红。
2. `knowledge.py` 搬进收集域，`worth_analysing` 改参数。
3. `pipeline/analysis.py`；研究任务改从编排层拿；课题域给出 `add_lead`。
4. 简报进编排层；`radar` 拆成前半段和全程；路由、日程、登记表里的 `start_scan` 改指编排层。
5. 验收和文档。

## 验收做法

和 B5a 相同：正式库当天的两份副本，改前（提交 `54e0490`）改后各起一个实例，各录一次 46 个读接口和 `/api/openapi.json`。`npm run check` 通过，pyright 基线按新路径重录。

## 这一步不做的

- `kb.py` 其余部分切成 `knowledge/`（B6）。
- 研究任务落线索的那份代码并进 `add_lead`（B7）。
- 路由里直接调 `kb.extract_items` 的两处（条目页上的「分析」）：路由可以调别的域，留给成果与我的那批（B8）统一看。
- `services/signal.py` 归位（B6）。
