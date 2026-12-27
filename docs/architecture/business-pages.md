# 业务页面与前端

`CLAUDE.md` 的细节部分：回测、交易记录、资产配置、缠论图、想法页与前端路由/侧栏结构。

## 业务页面与前端

- 业务页面（回测、交易记录、资产配置、缠论图）不绑定 Agent，逻辑与旧版一致：`backtests` 表、`trade-journal.jsonl`、`allocation.json` + `allocation-ledger.jsonl`、`market.db`。
- **想法页**（`/ideas`，侧栏「管理」工作区顶部「想法」入口）：用户记录想法草稿的唯一入口，数据在 `app.db` 的 `idea_items`（事项：标题 + `status` `open` / `done`）与 `idea_drafts`（想法草稿：`content` + `images_json` 文件名列表 + `edited` + `created_at` 首次保存时间），图片文件在 `data/idea_uploads/<draft_id>/`。页面默认是事项列表（进行中在前、已完成在后，各自按最近有新想法草稿的时间倒序；没有想法草稿的事项排在有想法草稿的之后、按创建时间倒序，全部加载不分页）；进入事项后顶部固定快速输入框（文字 + 图片，回车保存，支持粘贴截图/拖拽/选文件，`imageUpload.ts` 压缩），下方想法草稿流最新在上、每条显示保存时间与图片缩略图；想法草稿可编辑（保持首次保存时间、标「已编辑」）与删除，事项可切换状态、删除时连带删除想法草稿与图片。接口在 `apps/api/app/routers/ideas.py`（`/api/ideas/items`、`/items/{id}/drafts`、`/drafts/{id}`、`/images/{draft_id}/{name}`，登录态访问）；服务在 `services/ideas.py`；前端 `components/IdeasPage.tsx`，事项列表用 `pageCache` 的 `ideas:items` 键。Agent 读取走 `platform_tools` 的只读 `ideas_list` / `ideas_read`（见 `capabilities.md`）；没有复盘按钮或专用复盘流程。边界决定见 ADR-0013。
- UI 沿用珍珠冷光 + 极光 + 玻璃风格；路由为自建 History API（`apps/web/src/routes.ts`，选中的 Agent 是路径前缀 `/a/<agent_id>`，无前缀旧链接回落 `localStorage`），页面 `/chat`、`/config`、`/memory`、`/knowledge`、`/ideas`、`/skills`、`/tools`、`/plugins`、`/channels`、`/cron`、`/backtest`、`/journal`、`/allocation`、`/chan`；≤860px 顶部栏 + 抽屉。侧栏分「Agent / 管理」两个工作区，Agent 选择器只在 Agent 工作区显示；Agent 工作区按「Agent 工作台 / Agent 能力」两个可折叠菜单分组（「Agent 能力」含技能、工具、插件、渠道、定时、记忆），管理工作区是「交易 / Agent全局配置」两个可折叠菜单与顶部的「想法」「随机笔记」两个独立入口，后者展开为 Provider、Agent、知识库、地图、语音识别、运行环境六个配置分区和退出登录，点分区直达配置页对应分区（页面内无分区 tab 栏，分区选择只在内存，刷新回 Provider）；各菜单默认展开（「Agent 能力」默认折叠），点击标题独立收起或展开，进入某页自动展开所在菜单。点「管理」回本次打开页面期间最后停留的管理页（初始按当前路由，否则回测），已在管理页时不跳转。
- 登录页不是独立路由：`auth === false` 时 App 就地渲染 `Login`，URL 不变；OAuth 同意页未登录会重定向到 `/?next=<原路径>`，登录后按 `next` 回跳（仅接受同源相对路径）。应用内任何 API 401 经 `api.ts` 全局钩子切到登录页并带普通提示「登录已过期，请重新登录」，保留当前会话、页面与输入框草稿，重新登录后由 `restoreSessionRef` 回到原会话；登录接口自身 401 不触发钩子。
