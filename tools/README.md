# tools/：开发用的脚本

这些脚本只在开发和验收时跑。浏览器拿到的是 `web/` 里不打包的源文件，这里没有构建步骤。根目录的 `package.json` 只放它们要用的开发工具。

第一次用：在项目根目录运行 `npm install`（需要 Node 22 或更高）。

| 命令 | 做什么 | 什么时候跑 |
|---|---|---|
| `npm run check` | 下面几样合在一起：ESLint、`tsc`、生成的类型是不是最新、pyright、`node --test`，再加 Prettier 的格式检查 | 每一批上线之前 |
| `npm run lint` | ESLint 查 `web/` 和 `tools/`。错误必须是 0，警告不许超过现在这 19 条 | 改完代码 |
| `npm run typecheck` | `tools/` 用严格档；`web/` 现在是宽松档，老错误记在 `tools/baselines/tsc-web.json` 里，只许变少。`web/core/` 和 `web/endpoints/` 按生成的类型检查 | 改完代码 |
| `npm run typecheck:py` | pyright 查 `backend/app`（基础档），老错误记在 `tools/baselines/pyright.json` 里，只许变少 | 改完后端 |
| `npm run types` | 从后端的 `/api/openapi.json` 生成前端的两个文件：`web/endpoints/types.d.ts`（读接口的类型）和 `web/endpoints/shape.js`（每份回答必有的键）。不起服务，`tools/openapi-dump.py` 直接用后端的代码拼出应用 | 后端动了任何一个接口之后，提交之前 |
| `npm run types:check` | 重新生成一遍，和仓库里的两个文件逐字节比，不同就失败。`npm run check` 里有这一步 | 不用单独跑 |
| `npm run test` | `node --test`：几条很快的一致性测试，见下 | 改完代码 |
| `npm run dev-instance` | 起隔离实例：库的副本、`web/` 读工作区、关掉日程、一把连不上任何地方的模型钥匙。端口 8031 | 要在浏览器里看、要跑下面两个脚本 |
| `npm run dev-instance:stop` | 停它。只停自己起的那个进程 | 用完 |
| `npm run sweep -- http://127.0.0.1:8031 /tmp/sweep.jsonl` | 点击巡检：每页上用真实的鼠标点所有看着能点的东西，每一条的反应写进 jsonl。看两处：`ERRORS>` 之后有没有页面报错，`silent: true` 又没有被 `corrected` 覆盖的控件 | 每一批前端改动之后 |
| `npm run shoot -- http://127.0.0.1:8031 /tmp/shots` | 截图，一页一张，页面清单在 `tools/shoot-pages.json`。改前改后各拍一次，两张并排看 | 每一批前端改动前后 |
| `node tools/contract-check.mjs record http://127.0.0.1:8031 /tmp/before.json` | 录下页面读的 48 个接口在一套数据上的返回（48 行清单在脚本里）。`diff <改前.json> <改后.json>` 逐字节比，正文不同时再分出「只是键的顺序不同」；`time <地址>` 量大接口的中位耗时。两边要从同一份库副本启动 | 每一批动接口层的改动前后 |

后端的检查照旧：`cd backend && .venv/bin/python -m pytest && .venv/bin/ruff check .`。

## 一致性测试在查什么

- `tools/test/api-paths.test.mjs`：前端写死的每一个接口路径，后端都要有对应的路由。路径从三处读：`get`、`send`、`fetch` 里的字面量，`boot.js` 启动表里的地址（`['docs', '/kb/docs']` 这样的行），都在 `web/` 连子目录里找。后端改了路径、前端还在调老路径时，这里失败。
- `tools/test/backend-routes.test.mjs`：后端的路由都在 `/api` 下，同一个方法和路径只有一个处理函数。
- `tools/test/static-assets.test.mjs`：`index.html` 读的脚本和样式、`boot.js` 按顺序注入的脚本，都在磁盘上。`boot.js` 用 `import()` 读的模块（`web/core/`、`web/endpoints/`）和它们之间 `import` 的文件，也对一遍。
- `tools/test/gen-web-types.test.mjs`：一份小的 OpenAPI 样例进去，出来的 TypeScript 和 `shape.js` 是写死的期望。
- `tools/test/shape-check.test.mjs`：`web/endpoints/shape-check.js` 的纯函数，回答缺了哪个键就报哪个。

## 前端的类型从哪来

后端每个读接口的 `response_model` 进 `/api/openapi.json`。`npm run types` 读这份文档，写两个文件，都提交进仓库：

- `web/endpoints/types.d.ts`。`Schemas` 是每个模型一条；`Get` 是每个读接口一条调用签名，写明地址、查询参数和回答的类型。地址里的 `{id}` 变成模板字面量类型（`` `/runs/${string}` ``），所以 `` get(`/runs/${id}`) `` 对得上类型，`'/runs/' + id` 对不上，回答按 `any` 算。写接口大多还没有响应模型，`send` 的回答暂时没有类型。
- `web/endpoints/shape.js`。每个没有路径参数的读接口，回答最外层必有的键。类型在浏览器里不存在，`boot.js` 启动时拿这张表对每一份回答，缺了键就在页面底部写一行。

接口改了，`npm run types:check` 就失败，重新跑 `npm run types` 再提交。

## 基线怎么用

`tools/check-baseline.mjs` 把一条检查的老错误记成一个基线，之后每次运行只允许「没有新的」；老的错修掉了，就带上 `--save` 把基线写短。新代码不能再往基线里加东西。

```bash
node tools/check-baseline.mjs tsc-web --save -- npx tsc -p tsconfig.web.json
node tools/check-baseline.mjs pyright --save -- npx pyright backend/app
```

ESLint 的警告数写在 `package.json` 的 `lint` 里（`--max-warnings 19`），少了就改小。

## 隔离实例在哪

库的副本在 `/tmp/hub-live/data/hub.db`，重启后 `/tmp` 可能被清掉，`npm run dev-instance` 会重新复制一份。端口和目录可以用 `HUB_DEV_PORT`、`HUB_DEV_DIR` 改。它拒绝打开正式库：`tools/dev-instance.py` 发现要打开的是 `data/hub.db` 就退出。

副本只有数据库这一个文件，`data/decks/` 这些生成物没有拷过来，所以副本上「下载 PPT」会报 500，这不代表正式库有问题。2027-01-01（B3）之前拷下的副本没有版本记号，起不来；先对副本跑一次 `cd backend && .venv/bin/python -m app.migrate upgrade --data-dir <副本目录> --apply`，提示里也写着这条命令。

点击巡检和截图都要先起隔离实例，并且不对着 8000 跑：巡检会点「开始」这类按钮。两个脚本都起一个无头的 Chrome，用自己的临时 profile，任何一种退出都把它杀掉。
