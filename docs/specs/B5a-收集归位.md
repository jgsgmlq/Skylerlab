# B5a 收集归位：规程

《目标结构》第 8 节第五批的前一半，规则在 ADR 0014。2027-01-01 开工，当天完成。用户选定 B5 分两步，各停一次：这一步只搬家，后半段进编排层是 B5b。落地时的差别记在《目标结构》B5a 的落地记录里。

## 目标和验收

收集域的代码住进 `app/collect/`，接口一个字节不变。

验收：真实库副本上 46 个读接口改前改后逐字节相同（时钟值除外）。后端测试全绿。`test_architecture.py` 的例外清单还是 8 条，只是换了名字。`/api/openapi.json` 也比，只允许差搬家带来的组件名。

## `collect/` 里放什么

| 文件 | 从哪来 | 行数 |
|---|---|---|
| `router.py` | `api/items.py` 的条目和分类两个路由、`api/radar.py` 的三个、`api/briefs.py`、`api/preferences.py` 里的订阅源路由 | 1,031 |
| `schemas.py` | `app/schemas/collect.py` 原样 | 不变 |
| `prompts.py` | `app/prompts.py` 里分析、入库判断、扫描、简报的 8 组提示词 | 212 |
| `judge.py` | `app/services/kb.py` 的入库判断一段（`JudgeOutcome` 到 `unjudged_official`），带着判断用的词表和常量 | 235 |
| `ingest.py`、`analysis.py`、`ranking.py`、`radar.py`、`poll.py`、`backlog.py`、`brief.py` | `app/services/` 下同名文件，原样 | 2,097 |
| `publishers.py`、`weixin.py` | 顶层，原样 | 246 |

留在 HTTP 层的两样：讲解的路由（原在 `api/items.py` 里，归「我的」，B8 搬）单独成 `api/tutor.py`；`api/preferences.py` 只剩偏好设置的路由。地址都不变。

路由在 `build_api_router()` 里按原来的先后挂载，所以 OpenAPI 文档里接口的顺序也不变。

## 两处不是纯搬家的地方

入库判断拿出来之后，有两样它用到的东西不能留在知识域，否则收集域就多出两条逆向依赖。清单只许变短，所以这两样跟着往下走：

- **`HALF_YEAR` 从 `signal.py` 搬进 `collect/judge.py`。** 它是「知识树保留的半年」，三个地方用：入库判断挑没判断过的官方文章、`backlog.py` 挑还值得分析的、`signal.py` 的 `fresh()`。收集域不能用知识域的常量，知识域可以用收集域的，所以它住进收集。`signal.py` 从那里读。
- **`_thinking` 从 `kb.py` 搬进 `app/base/llm/`，改名 `thinking_option(provider_key, on)`。** 它按供应商给 GLM 加「先想再说」的开关，`kb.py`、`brief.py`、`docs.py` 三个域都用，底座是谁都能用的地方。12 处调用跟着改参数。

## 例外清单

8 条逆向依赖原样带走，只换名字（`app.services.analysis` 变成 `app.collect.analysis`，其余不变）。它们全在每日扫描这条线上，B5b 解：

| 收集里的文件 | 依赖 |
|---|---|
| `analysis` | `kb`、`knowledge`、`signal` |
| `backlog` | `signal`（`allowed`） |
| `brief` | `docs`、`kb` |
| `radar` | `knowledge`、`synthesis` |

## 守方向的测试

`tests/architecture.py` 认五个域的包：`app.collect` 及其子模块是收集域，其余四个域等它们出现。每个域的 `router.py` 属于 HTTP 层，不判方向，但和 `app/api/` 一样受「路由不提交」的约束。

## 步骤

1. 改 `tests/architecture.py` 和例外清单，测试变红。
2. `git mv` 七个服务文件和两个顶层文件，import 全改（含 `from app.services import brief, synthesis` 这类混在一行的写法）。
3. 入库判断从 `kb.py` 里拿出来成 `judge.py`；`HALF_YEAR`、`_thinking` 各就各位。
4. 提示词、响应模型归位。
5. 路由归位，`api/items.py` 拆出讲解路由，`build_api_router()` 按原顺序挂载；`tools/lib/backend-routes.mjs` 也读各域的 `router.py`。
6. 验收和文档。

## 验收做法

- 和 B4 一样：正式库当天的两份副本，改前（提交 `7079b2f`）改后各起一个实例，各录一次 46 个读接口，逐字节比。另外各取一次 `/api/openapi.json` 比。请求体的模型跟着路由文件走，FastAPI 给重名的模型起带模块路径的名字，所以 `/api/topics/{topic_id}` 的请求体会从 `app__api__items__TopicPatch` 变成 `app__collect__router__TopicPatch`（分类的 `TopicPatch` 和课题的 `TopicPatch` 重名）。除了这一个名字，应当一字不差。
- `npm run check` 通过，pyright 基线按新路径重录，条数不变。

## 这一步不做的

- 扫描的后半段进编排层、简报分两半（B5b）。
- `kb.py` 其余部分切成 `knowledge/`（B6）。
- 路由里调用别的域的服务（例如条目详情读知识层的 `kb.item_knowledge`）：路由是汇总响应的地方，允许读几个域，等各域的响应模型齐了再收。
- `prompts.py` 里其余域的提示词，跟着各自的域走。
