# B8a 成果归位：规程

《目标结构》第 8 节第八批的前一半，规则在 ADR 0014。2027-01-02 开工，当天完成。用户在开工前选了「分两步，各停一次」：这一步搬成果域，下一步（B8b）搬「我的」，重写 `ARCHITECTURE.md` 的后端部分。落地时的差别记在《目标结构》B8a 的落地记录里。

## 目标和验收

成果域的代码住进 `app/studio/`：演示、回顾、导入成稿、成稿在页面上的读与列，连它们的路由、提示词和响应模型。行为不变。

验收同前：真实库副本上 46 个读接口改前改后逐字节相同（时钟值除外）。`/api/openapi.json` 只允许差成稿四个路由的位置，下面写明。后端测试全绿，`test_architecture.py` 逆向依赖为零。

## `studio/` 里放什么

| 文件 | 从哪来 | 行数 |
|---|---|---|
| `slides/capture.py`、`render.py`、`spec.py`、`template.py`、`plan.py`、`pipeline.py` | `services/slides/` 原样，整个目录 `git mv` | 450、680、314、191、109、727 |
| `reviews.py` | `services/reviews.py` 原样：学习回顾 | 634 |
| `imports.py` | `services/imports.py` 原样：导入成稿的任务 | 89 |
| `docs.py` | `services/docs.py` 原样：成稿在页面上列和读（`listing`、`detail`、`text`） | 198 |
| `prompts.py` | `app/prompts.py` 里 `SLIDE_PLAN_SYSTEM`、`SLIDE_SYSTEM`、`REVIEW_SYSTEM` 三组 | 约 80 |
| `schemas.py` | `app/schemas/studio.py` 原样 | 197 |
| `router.py` | `api/slides.py`（14 个路由）、`api/reviews.py`（3 个）、`knowledge/router.py` 里的成稿四个路由 | 约 410 |

报告的代码 B7 已经放进 `research/report.py`，这一步不动它。

## 路由

`api/slides.py` 的两个路由器（`/slides/decks`、`/slides`）和 `api/reviews.py` 的一个（`/reviews`）在 `build_api_router()` 里本来就挨着挂。三个合成一个 `routers` 元组（回顾在前，演示的两套在后），挂在原来回顾的位置，顺序不变。

成稿的四个路由（`GET /kb/docs`、`GET /kb/docs/{id}`、`POST /kb/docs`、`GET /kb/docs/{id}/text`）现在在 `knowledge/router.py` 的中间，调的都是成果域的服务（`docs.listing`、`docs.detail`、`docs.text`、`imports.enqueue`）。它们搬进 `studio/router.py`，单独一个路由器 `docs`，地址不变，挂在 `build_api_router()` 里知识路由器的后面。这是 `/api/openapi.json` 唯一的差别：这四条路径从 `/api/kb/cases/{id}` 之后挪到 `/api/kb/proposals/{id}/dismiss` 之后。96 条路径、每条操作、组件名都相同。

合起来的文件里有两处重名。回顾的路由器原来叫 `router`，改名 `reviews`，服务模块 `reviews` 用别名 `review_service`，同 B7 的 `topic_service`。`api/slides.py` 里那份 `_guard_capacity` 和 B7 留在 `app.research.router` 的那份内容相同，删掉，改成从那里读。

## 守方向的测试

`tests/architecture.py` 的 `OLD_DOMAINS` 少三行（`app.services.reviews`、`imports`、`docs`），`app.services.slides` 那条规则删掉。`app.studio` 按包名认作成果域。`tests/test_architecture.py` 里路由里 commit 的那条从 `app.api.slides` 改成 `app.studio.router`，`delete_deck` 的那一次照旧保留。

## 步骤

1. 先改两个测试文件，看它们红。
2. `git mv`：`services/slides/` 整个目录、三个服务文件、`schemas/studio.py`。建 `app/studio/__init__.py`。
3. 三个路由文件合成 `router.py`，`knowledge/router.py` 去掉成稿那一段。提示词分家。`api/__init__.py` 改挂法。
4. import 全改，脚本按 AST 改，同 B7：`app.services.slides.X` 改成 `app.studio.slides.X`，`from app.services import docs` 改成 `from app.studio import docs`，`app.schemas.studio` 改成 `app.studio.schemas`。
5. 验收和文档。

## 验收做法

同前：正式库当天的两份副本，改前（提交 `e5c61ce`）改后各起一个实例，各录一次 46 个读接口和 `/api/openapi.json`。`npm run check` 通过，pyright 基线按新路径重录，条数不变。

## 这一步不做的

- 「我的」：`conversations.py`、`tutor.py`、`trails.py`、`dashboard.py`，它们的路由，`schemas/me.py`，三组提示词。B8b 搬。
- `api/data.py`（用量、备份）和 `api/system.py` 留在 `app/api/`。它们是底座的 HTTP 层，底座没有自己的包。
- `api/preferences.py`、`api/system.py`、`collect/router.py` 里调别的域的几处，B8b 和偏好设置的路由一起看。
- `serializers.py` 按 ADR 0016 逐步由各域的响应模型取代，不在归位的批次里。
