# B8b 我的归位：规程

《目标结构》第 8 节第八批的后一半，规则在 ADR 0014。2027-01-02 开工，当天完成。这是后端的最后一批：做完之后五个域都在自己的包里，`services/` 没有了，`tests/architecture.py` 里那张「还在老地方」的清单删掉。`ARCHITECTURE.md` 里讲代码结构的部分按最终的样子重写。落地时的差别记在《目标结构》B8b 的落地记录里。

## 目标和验收

「我的」域的代码住进 `app/me/`：对话、讲解、足迹、首页的「今天」，偏好设置的接口，连路由、提示词和响应模型。行为不变。

验收同前：真实库副本上 46 个读接口改前改后逐字节相同（时钟值除外）。`/api/openapi.json` 只允许差足迹「新建」那一个操作里跟着函数名走的三个字段，下面写明。后端测试全绿，`test_architecture.py` 逆向依赖为零。

## `me/` 里放什么

| 文件 | 从哪来 | 行数 |
|---|---|---|
| `conversations.py` | `services/conversations.py` 原样：资料库、卡片、课题、报告、成稿上的对话 | 343 |
| `tutor.py` | `services/tutor.py` 原样：一篇资料的讲解，和讲解下面的对话 | 245 |
| `trails.py` | `services/trails.py` 原样：足迹 | 83 |
| `dashboard.py` | `services/dashboard.py` 原样：首页的「今天」 | 167 |
| `prompts.py` | `app/prompts.py` 里 `TUTOR_EXPLAIN_SYSTEM`、`TUTOR_CHAT_SYSTEM`、`LIBRARY_CHAT_SYSTEM` 三组 | 约 60 |
| `schemas.py` | `app/schemas/me.py` 原样 | 242 |
| `router.py` | `api/dashboard.py`（1 个路由）、`api/tutor.py`（4 个）、`api/preferences.py`（3 个）、`api/conversations.py`（5 个）、`api/trails.py`（5 个） | 约 370 |

看过、星标、笔记是条目上的三列，跟着条目在收集域。《目标结构》把它们列在「我的」下，代码里不在这一批。

`app/prompts.py` 搬完只剩开头那段提示词规则的说明，和一个没人从它这里读的 `KINDS`（用的人都从 `app.base.search` 读）。`KINDS` 删掉，文件留着只放那段规则，四个域的 `prompts.py` 都指向它。

## 路由

五个路由文件在 `build_api_router()` 里分在四处：首页的路由第二个挂，讲解的在条目之后，偏好的在知识之后，对话和足迹在最后。合成一个文件之后，五个路由器各在各的位置挂，顺序不变。

合起来的文件里有三处重名：

- 首页的路由器原来叫 `router`，路由函数叫 `dashboard`。路由器改名 `home`，函数不动，操作名 `dashboard_api_dashboard_get` 不变。
- 足迹的路由器原来叫 `router`，改名 `trails`。服务模块 `trails` 用别名 `trail_service`，同 B7、B8a 的写法。
- 对话和足迹各有一个 `create`，一个文件里放不下两个。足迹的改名 `create_trail`。FastAPI 从函数名派生一个操作的三个字段，它们跟着变：`operationId` 从 `create_api_trails_post` 变成 `create_trail_api_trails_post`，`summary` 从 `Create` 变成 `Create Trail`，响应的 `title` 从 `Response Create Api Trails Post` 变成 `Response Create Trail Api Trails Post`。这是 `/api/openapi.json` 唯一的差别，路径的顺序不变。前端的地址、`tools/` 里的检查、测试都没用过这三个字段。

对话的路由原来从 `api/tutor.py` 读 `_message_dict`，两个文件合一之后是同一个文件里的函数。

## 偏好设置的接口，和路由里调别的域的四处

偏好设置的存储从 B1 起就在 `app/base/preferences.py`，收集、知识、成果都读它。设置页的三个接口原来在 `api/preferences.py`，进 `me/router.py`。

B7 的规程把「路由里调别的域的几处」留到这一批看。一共四处，都保持原样：

- 偏好保存之后，信号门要重判（`signal.rejudge`），过时的要落定（`stale.settle_signal`），页面的响应里要 `settled` 这个数。`AFTER_PREFERENCES_CHANGE` 的钩子没有返回值，接不了它。
- 条目页的「分析」和「待分析」两个路由在 `collect/router.py` 里，分析完接着调 `knowledge.extract`。
- 系统状态里的待分析数在 `api/system.py` 里用 `signal.allowed()` 算。

路由是 HTTP 层，哪一层都可以调。`tests/architecture.py` 从来不判路由的方向。这四处记下来，不改。

## `tests/architecture.py`

`OLD_DOMAINS` 空了，连字典一起删掉，`layer()` 里查它的那段删掉。`NOBODY` 少 `app.services`。注释里「还在老地方的文件」那几句改掉。

## `ARCHITECTURE.md`

讲代码结构的部分按最终的样子写，不再出现「B8 搬进各自的包」「等它的批次」这样的话：

- 进程结构图里 `services/` 那一行。
- 「代码怎么分层」的表：五个域各一行，`app/api/` 只剩底座的两个路由文件和装配。
- 「模型住在哪」的表：六个文件各在哪，对应哪些路由。
- 「扩展位置」：加一个信息源、加一条路由、加一个域之类的话里写的路径。

讲机制的段落只改路径，不重写。前端部分留给 F6。

## 步骤

1. 先改 `tests/architecture.py`，看它红。
2. `git mv` 四个服务文件和 `schemas/me.py`。建 `app/me/__init__.py`。
3. 五个路由文件合成 `router.py`。提示词分家。`api/__init__.py` 改挂法。
4. import 全改，脚本按 AST 改：`app.services.X` 改成 `app.me.X`，`app.schemas.me` 改成 `app.me.schemas`，三组提示词从 `app.me.prompts` 读。
5. 删 `app/services/` 目录。`app/prompts.py` 只留规则。
6. `ARCHITECTURE.md`。
7. 验收和文档。

## 验收做法

同前：正式库当天的两份副本，改前（提交 `7d05672`）改后各起一个实例，各录一次 46 个读接口和 `/api/openapi.json`。`npm run check` 通过，pyright 基线按新路径重录，条数不变。

## 这一步不做的

- `serializers.py` 按 ADR 0016 逐步由各域的响应模型取代，不在归位的批次里。
- `api/system.py`、`api/data.py` 留在 `app/api/`。它们是底座的 HTTP 层，底座没有自己的包。
- `ARCHITECTURE.md` 的前端部分，和 `frontend/` 的退役，留给 F6。
