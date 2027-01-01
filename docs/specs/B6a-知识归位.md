# B6a 知识归位：规程

《目标结构》第 8 节第六批的前一半，规则在 ADR 0014。2027-01-02 开工，当天完成。用户选定 B6 分两步，各停一次：这一步只搬家，按职责切开 `kb.py` 是 B6b。落地时的差别记在《目标结构》B6a 的落地记录里。

## 目标和验收

知识域的代码住进 `app/knowledge/`，接口一个字节不变。

验收：真实库副本上 46 个读接口改前改后逐字节相同（时钟值除外）。后端测试全绿。`test_architecture.py` 现在没有例外清单。这一步搬的四个文件（`kb.py`、`signal.py`、`taxonomy.py`、路由）在 `tests/architecture.py` 里本来就算知识域，逆向依赖已经是零，所以清单还是空的。`/api/openapi.json` 也比，只允许差搬家带来的组件名。

## `knowledge/` 里放什么

| 文件 | 从哪来 | 行数 |
|---|---|---|
| `kb.py` | `services/kb.py` 原样，B6b 再按职责切 | 2,927 |
| `signal.py` | `services/signal.py` 原样 | 420 |
| `taxonomy.py` | 顶层 `app/taxonomy.py` 原样 | 638 |
| `router.py` | `api/kb.py` 原样：知识树的 21 个路由 | 282 |
| `prompts.py` | `app/prompts.py` 里知识树的 9 组提示词：抽取、成稿读进树、归类、案例归类、过时、导语、拆分、清理、案例判断 | 171 |
| `schemas.py` | `app/schemas/knowledge.py` 原样 | 284 |

提示词里 `DOC_SYSTEM` 是成稿读进树用的，现在只有 `services/docs.py` 和契约测试读它。`docs.py` 这一步不动，等 B6b 把它的导入部分搬进来，所以它先从 `knowledge/prompts.py` 读。

路由在 `build_api_router()` 里按原来的位置挂载，`/api/openapi.json` 里接口的顺序不变。

## 留在原处的

- `services/docs.py` 整份还在 `services/`。它在 `tests/architecture.py` 里算知识域。导入部分（`read`、`apply` 和它们用的几个函数，第 327 到 650 行）B6b 搬进 `knowledge/`；读与列的部分 B8 去成果域。
- `api/preferences.py` 改完偏好后调 `signal.rejudge` 和 `kb.settle_signal`，`api/system.py` 的状态里数 `signal.allowed()`，`collect/router.py` 里条目页的「分析」调 `kb.extract_items`。路由是 HTTP 层，可以调域，三处都等各自的批次（B8）再看。
- `kbcli.py` 是入口，留在顶层。

## 守方向的测试

`tests/architecture.py` 的 `OLD_DOMAINS` 少三行：`app.taxonomy`、`app.services.kb`、`app.services.signal`。`app.knowledge` 包和它的子模块按包名认作知识域，`knowledge/router.py` 是它的 HTTP 层，不判方向，但受「路由不提交」的约束。

## 步骤

1. 改 `tests/architecture.py`，`git mv` 三个文件，import 全改（含 `from app.services import docs, kb, signal` 这类混在一行的写法）。
2. 提示词、响应模型归位。
3. 路由归位，`build_api_router()` 按原顺序挂载。
4. 验收和文档。

## 验收做法

- 和 B5a 一样：正式库当天的两份副本，改前（提交 `a48e182`）改后各起一个实例，各录一次 46 个读接口，逐字节比。另外各取一次 `/api/openapi.json` 比，只允许差组件名。
- `npm run check` 通过，pyright 基线按新路径重录，条数不变。

## 这一步不做的

- `kb.py` 按职责切成 `extract`、`cases`、`stale`、`tidy`、`tree`、`reader`（B6b）。
- `docs.py` 的导入部分搬进 `knowledge/`（B6b）；读与列的部分去成果域（B8）。
- 路由里调别的域的几处（B8）。
- `app/prompts.py` 里其余域的提示词，跟着各自的域走。
