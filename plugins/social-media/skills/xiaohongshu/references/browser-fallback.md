# 浏览器兜底：用 Chrome DevTools MCP 代替 Playwright

小红书风控是全站性的（461/471、滑块、扫码），纯 HTTP 在机房 IP 上极易被拦。
本 skill 优先走**纯标准库 HTTP + 签名**；当持续风控、或需要**登录态 / 真实渲染 / 截图**时，
改用浏览器兜底——用 `chrome-devtools-mcp` 驱动**已登录的真实 Chrome**，而不是 Playwright。

## 为什么用 chrome-devtools-mcp 而不是 Playwright

- 免在目标机安装 Playwright + Chromium（体积大、CI 不友好）。
- 直接操作**已手动登录**的真实浏览器：天然带 `a1` / `web_session`，指纹可信，最不容易触发风控。
- 作为 Claude 的工具调用，无需维护浏览器生命周期或写异步脚本。

## 典型流程

前提：环境已接入 `chrome-devtools-mcp`；浏览器里**先手动登录小红书**。

1. **打开页面**
   - 搜索：`https://www.xiaohongshu.com/search_result?keyword=<关键词>&source=web_search_result_notes`
   - 笔记：`https://www.xiaohongshu.com/explore/<note_id>?xsec_token=<token>&xsec_source=pc_feed`
   - 用 `navigate_page` / `new_page` 打开。
2. **等渲染**：等待笔记卡片 / 正文容器出现（`wait_for` 文案）。
3. **取数据**
   - `take_snapshot` 读标题、正文、作者、点赞等。
   - 需要结构化字段（图片列表、视频地址）时，用 `evaluate_script` 读取
     `window.__INITIAL_STATE__`（小红书首屏会把笔记数据挂在全局），或拦截到的接口响应。
4. **截图（可选）**：`take_screenshot`（整页）替代 Playwright 截图。

## 用浏览器抓 `xsec_token`

小红书搜索/详情接口的 `xsec_token` 绑定会话。从浏览器拿到后，可回填给脚本：

```bash
python3 scripts/xhs_client.py note --note-id <id> --xsec-token <token> --cookie "<浏览器Cookie>"
```

这样「浏览器负责登录与取 token，脚本负责批处理解析」，兼顾稳定与可复现。

## 与脚本的分工

| 场景 | 首选 | 兜底 |
| :- | :- | :- |
| 搜索 / 详情 / 评论（低频、有登录 Cookie） | `scripts/xhs_client.py` | 浏览器取页 |
| 高频被风控 | — | 浏览器 + 住宅代理 |
| 笔记页截图 | —（脚本不做） | 浏览器 `take_screenshot` |
| 取 `xsec_token` / 登录 Cookie | 分享链接自带 | 浏览器 `evaluate_script` |

> 原则：能走脚本就别开浏览器；浏览器只为「登录态 / 反风控 / 真实渲染 / 截图」兜底。
>
> **扫码不需要浏览器**：`login-qr` 输出的二维码内容即官方 App 扫码用的 `mobile/login?qrId=...`。
> 浏览器兜底适用于「运行环境被风控/连不上，但你本机能开浏览器」：在本机浏览器登录小红书 → F12 取 `Cookie`（含 `a1`、`web_session`）
> → 写入 `assets/config.json` 或 `--cookie`。这是网络受限/风控时的正式兜底，不必把二维码塞进浏览器。

## 内置：`scripts/browser_login.py`（零依赖真实浏览器登录）

比起依赖 chrome-devtools-mcp，本 skill 自带 `scripts/browser_login.py`（CLI 子命令 `browser-login`）：
用 `subprocess` 启动**系统自带 Chrome**（带 `--remote-debugging-port`），用标准库 `socket` 走 CDP，
打开小红书官网供你**人工完成登录/验证**，检测到 `web_session` 后自动写入 `assets/config.json`。

- 零三方依赖（无需 Playwright / Puppeteer 包 / MCP）。
- 需要图形界面；纯服务器无桌面时命令会明确报错（此时用扫码或手动 `scripts/set_cookie.py`）。
- 诊断与手动兜底：`doctor`（网络自检）、`set_cookie.py`（手动喂 `web_session` 并验活）。
