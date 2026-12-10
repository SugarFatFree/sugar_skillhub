# 浏览器兜底：用 Chrome DevTools MCP 代替 Playwright

参考实现（astrbot 插件、heybox-video 等）依赖 **Playwright** 起无头浏览器截图/抓取。
本 skill 优先走**纯标准库 HTTP**，保持零依赖；当 HTTP 持续被人机验证拦截、或需要
**登录态 + 真实渲染**（如详情页截图、图片懒加载）时，改用浏览器兜底。

## 为什么用 chrome-devtools-mcp 而不是 Playwright

- 无需在目标机 `pip install playwright` + 下载 Chromium（体积大、CI 不友好）。
- 直接驱动**已登录的真实 Chrome**，天然带登录 Cookie、指纹更可信，绕过「无 Cookie 机房 IP 必被风控」。
- 作为 Claude 的工具调用（MCP），无需写脚本、无需维护浏览器生命周期。

## 典型流程

前提：当前环境已接入 `chrome-devtools-mcp`（Claude Code 侧可用 `chrome-devtools` 技能）。
浏览器里**先手动登录小黑盒**（脚本不代填账号密码）。

1. **打开目标页**
   - 帖子：`https://www.xiaoheihe.cn/app/bbs/link/<link_id>`
   - 搜索：`https://www.xiaoheihe.cn/app/search/list?q=<关键词>`
   - 用工具 `navigate_page`（或 `new_page`）打开。
2. **等渲染**：页面为纯前端渲染，等待游戏卡片 / 正文容器出现（`wait_for` 文案如「游戏」）。
3. **取数据**
   - `take_snapshot` 拿可访问性树，读标题、正文、作者。
   - 需要结构化字段时用 `evaluate_script` 在页面上下文读取 DOM / 拦截到的接口响应，
     例如图片地址取 `document.querySelectorAll('.note-item img')` 的 `src`。
4. **截图（可选）**：`take_screenshot`（支持整页）替代 Playwright 的 `element.screenshot`，
   详情容器选不到时整页截图回退。

## 与脚本的分工

| 场景 | 首选 | 兜底 |
| :- | :- | :- |
| 只读帖子正文/图片/视频 URL | `scripts/heybox_client.py post` | 浏览器 `evaluate_script` 读 DOM |
| 搜索 / 区价 / 历史价 | `scripts/heybox_client.py search/price-*` | 浏览器搜索页 + `take_snapshot` |
| 详情页截图 | —（脚本不做） | 浏览器 `take_screenshot` |
| 扫码登录后取 Cookie | `login-wait`（输出二维码 + 轮询 + 存 Cookie） | 浏览器手动登录后复制 Cookie |

> 原则：能用脚本（可复现、可批处理）就别开浏览器；浏览器只为「登录态 / 真实渲染 / 截图」兜底。
>
> **扫码登录不需要浏览器**：`login-wait` 输出的二维码内容即小黑盒 App 扫码用的 `qr_login?qr=...`，
> 官方 App 扫即可。仅当**运行环境网络无法直连小黑盒**（`doctor` 报连接重置/超时）但你能在本机开浏览器时，
> 才用浏览器「手动登录 → 复制 Cookie」这条路：
> 1. 用本机 Chrome/Edge 打开 `https://www.xiaoheihe.cn/` 登录（人机验证在页面上完成）；
> 2. `F12` → Network 任一请求头取 `Cookie`（含 `pkey`、`heybox_id`）；
> 3. 写入 `assets/config.json` 的 `cookie` 字段，或 `--cookie "pkey=...; heybox_id=..."` 传给命令。
> 这条「浏览器登录取 Cookie」是**网络受限时的正式兜底**，与 chrome-devtools-mcp 自动化无关，也不要求把二维码塞进浏览器。

## 发文章 / 发视频（仅浏览器可行）

参考实现（wsmxd/XiaoheiheMcpServer）的发文章、发视频都是**驱动小黑盒创作者页**完成的——没有公开的纯 HTTP 上传接口，
故本 skill 不为它们伪造脚本上传（`publish` 只做纯 HTTP 的图文帖）。需要发文章/视频时，用 MCP 流程：

1. 浏览器登录小黑盒（或用本 skill `login-wait` 扫码后，把 Cookie 注入浏览器）。
2. 打开创作者页：
   - 图文：`https://www.xiaoheihe.cn/creator/editor/draft/image_text`
   - 文章：`https://www.xiaoheihe.cn/creator/editor/draft/article`
   - 视频：`https://www.xiaoheihe.cn/creator/editor/draft/video`
3. 用 `evaluate_script` / `upload_file` 上传本地图片/视频，`fill` 标题与正文，选社区与话题，点击发布。
4. 发布后用 `take_snapshot` 确认成功提示。

> 这些选择器随上游改版变化，具体参照 MCP 仓库的 `PublishService.cs` / `ArticlePublishService.cs`。

## 内置：`scripts/browser_login.py`（零依赖真实浏览器登录）

小黑盒扫码登录通常够用；当运行环境无法直连小黑盒、但你有桌面浏览器时，用 `scripts/browser_login.py`
（CLI 子命令 `browser-login`）：`subprocess` 启动系统 Chrome，人工登录小黑盒后自动读出 Cookie（含 `pkey`）
写入 `assets/config.json`。零三方依赖；无桌面时命令会明确报错，请改用扫码登录。
