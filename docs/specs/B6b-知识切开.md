# B6b 知识切开：规程

《目标结构》第 8 节第六批的后一半，规则在 ADR 0014。2027-01-02 开工，当天完成。B6 分两步是 B6a 开工前定的；「切成几个文件」是这一步开工前问的，用户选了八个文件。落地时的差别记在《目标结构》B6b 的落地记录里。

## 目标和验收

`knowledge/kb.py` 不再存在，按职责分成八个文件。`services/docs.py` 的导入部分搬进 `knowledge/docs.py`，剩下的页面部分留在 `services/docs.py`，到 B8 去成果域。行为不变。

验收同前：真实库副本上 46 个读接口改前改后逐字节相同（时钟值除外）。`/api/openapi.json` 这次应当一字不差，没有路由和模型搬家。后端测试全绿。`test_architecture.py` 没有例外清单，逆向依赖仍是零。

## 八个文件

| 文件 | 职责 | `kb.py` 里现在的那一段 | 主要的函数 |
|---|---|---|---|
| `nodes.py` | 树的词汇和位置 | 开头的常量，「names and places」 | `CARD_KINDS`、`FACETS`、`CASE_FACETS`、`SOURCE_LABEL`；`is_card`、`active_nodes`、`root`、`find_card`、`find_parent`、`load_node`、`descendants`、`node_path`、`seed_tree`、`outline` |
| `extract.py` | 抽取 | 「extraction」 | `extract_items`、`apply_extraction`、`fetch_text`、`to_extract` 和它们用的函数 |
| `filing.py` | 归类和导语 | 「filing」 | `file_cards`、`file_cases`、`unfiled_cases`、`write_leads` |
| `cases.py` | 哪些案例算实践案例 | 「which cases are practice」 | `judge_cases` |
| `stale.py` | 过时和信号 | 「过时」，「what stays on the tree」 | `mark_stale`、`stale_candidates`、`settle_signal` |
| `tidy.py` | 整理 | 「the round of tidying」 | `tidy`、`propose`、`propose_splits`、`propose_cleanup`、`propose_removals`、`apply_proposal`、`dismiss_proposal`、`load_proposal` |
| `tree.py` | 读模型 | 「what the pages read」，「the tree seen from one item, or by a query」 | `tree`、`card_detail`、`cases`、`case_detail`、`item_knowledge`、`search_points`、`authors`、`point_places`、`proposal_dict` |
| `reader.py` | 读者的编辑 | 「what the reader changes」 | `add_node`、`rename_node`、`move_node`、`archive_node`、`merge_nodes`、`add_reader_point`、`patch_point`、`patch_case` |

依赖只朝一个方向。其余七个都可以用 `nodes`。`extract` 用 `stale`，抽取完接着查过时。`filing` 和 `tidy` 用 `extract` 里长分支的那几个函数。`cases`、`filing`、`tidy` 用 `tree` 的读模型。`tidy` 用 `reader` 的 `rename_node` 和 `archive_node`。`tree` 不用别的文件：`proposal_dict` 从整理那一段挪过来，不然 `tree` 和 `tidy` 互相 import。

规程在 B6a 之前写的是六个文件。多出的两个是 `nodes.py`（不然 `tree` 和 `tidy` 互相 import，或者词汇散在各处）和 `filing.py`（归类的 400 行在 `kb.py` 里自成一段，放进 `extract` 或 `tidy` 都名不副实）。

## 哪些私有名字变成公开的

一个函数被切开后另一个文件要用，就去掉开头的下划线；只在同一个文件里用的保持私有。`docs.py` 的导入部分用的是抽取那一套私有函数（`_write_points`、`_parent_for`、`_create_card`、`_rows`、`_link`、`_case_branch`、`_is_about_material`），测试和 `research_topics.py` 里也用了几个。具体哪些，落地时按实际引用算，记在落地记录里。

`kb.py` 顺手转出去的两个名字（`kb_node_items`、`PUBLISHERS`）不再经过它：用的人直接从 `app.models` 和 `app.collect.publishers` 读。

## `docs.py`

`knowledge/docs.py` 是导入部分：解析成稿的文本（`parse`），把它装进 `KbDoc` 的几张表（`load`、`clear`），分块给模型看（`groups`、`prompt`），一次回答写进树（`apply` 和它用的几个函数），入口 `read`、`import_text`、`report`、`describe`。

`services/docs.py` 留页面读的部分：`listing`、`text`、`detail` 和它们用的 `_head`、`_counts`、`_outline`。它在 `tests/architecture.py` 里改算成果域，B8 搬。`pipeline/brief.py` 读的 `docs._counts` 不动。

## 步骤

1. 写切分的脚本：按名字把 `kb.py` 的每个顶层定义分到八个文件，每个文件带上原来整个 import 块，再用 ruff 去掉没用到的；补上跨文件的 import。
2. 私有名字按引用改成公开的；全库把 `kb.X` 和 `from app.knowledge.kb import X` 改指新的文件。
3. `docs.py` 用同一个脚本切两半；`tests/architecture.py` 把留下的 `services/docs.py` 改算成果域。
4. 验收和文档。

## 验收做法

同 B6a：正式库当天的两份副本，改前（提交 `45bc73d`）改后各起一个实例，各录一次 46 个读接口，逐字节比。另外各取一次 `/api/openapi.json` 比。`npm run check` 通过，pyright 基线按新路径重录，条数不变。

## 这一步不做的

- `docs.py` 的页面部分去成果域（B8）。
- `api/preferences.py`、`api/system.py`、`collect/router.py` 里调知识域的几处（B8）。
- 路由本身不动，只是它读的 25 个名字改成从新的文件读。
