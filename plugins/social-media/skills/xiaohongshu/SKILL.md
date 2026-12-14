---
name: xiaohongshu
description: >
  小红书（Xiaohongshu / RedNote / XHS）Web 端数据采集技能：搜索笔记、解析笔记详情（标题/正文/图片/视频/互动数）、
  拉取评论、查询用户发布的笔记、以登录态取当前用户信息。纯 Python 标准库实现 x-s / x-s-common /
  x-rap-param 等全套请求签名，零 pip 依赖。当用户提到小红书、xiaohongshu、XHS、RedNote、小红书笔记、
  小红书搜索、小红书评论、小红书分享链接、小红书 xsec_token、x-s 签名、小红书采集时触发。
---

# xiaohongshu — 小红书 Web 端数据采集

通过小红书 Web 接口采集搜索、笔记详情、评论与用户笔记。核心是一个**纯标准库、零依赖**的
命令行客户端 `scripts/xhs_client.py`，全套请求签名（`x-s` / `x-s-common` / `x-rap-param` /
`x-b3-traceid` / `x-xray-traceid`）在 `lib/crypto.py` 中纯 Python 实现，与浏览器参考实现逐字节对齐。

> ⚠️ 合规：小红书风控严格（461/471），机房 IP / 高频请求极易触发人机验证。请遵守平台条款、控制频率；
> 稳定采集需绑定登录 Cookie 并配合住宅代理。签名算法为对公开前端脚本的独立实现（见 `references/credits.md`）。

## 能力一览

| 类别 | 子命令 | 说明 | 是否需登录 |
| :- | :- | :- | :- |
| 首页推荐 | `homefeed` | 按分类（推荐/美食/游戏…）刷首页推荐流 | 建议 |
| 搜索笔记 | `search` | 关键词搜索，返回标题/作者/点赞/封面/`note_id`+`xsec_token` | ✅ 必须 |
| 笔记详情 | `note` | 传 `note_id`+`xsec_token` 或完整分享链接，返回正文/图片/视频/互动 | 建议 |
| 笔记评论 | `comments` | 顶层评论 + 内嵌子评论，支持 cursor 翻页 | 建议 |
| 子评论 | `sub-comments` | 拉某条顶层评论下的全部子评论 | 建议 |
| 用户笔记 | `user-notes` | 某用户发布的笔记列表 | 建议 |
| 当前用户 | `me` | 返回当前账号信息 | ✅ 必须 |
| 登录自检 | `permission` | 校验当前 Cookie 是否登录有效，回显昵称/uid | — |
| 点赞笔记 | `like` | 给笔记点赞 | ✅ 必须 |
| 关注用户 | `follow` | 关注某用户 | ✅ 必须 |
| 发评论 / 回复 | `comment` | 发表评论；带 `--reply-comment-id` 则回复某条评论 | ✅ 必须 |
| 删评论 | `comment-delete` | 删除自己的评论 | ✅ 必须 |
| 评论点赞 | `comment-like` | 点赞 / 取消点赞（`--undo`）评论 | ✅ 必须 |
| 浏览器登录 | `browser-login` | 有桌面时打开真实 Chrome，人工登录后自动读 Cookie 保存（最稳） | — |
| 扫码登录 | `login-qr` | 输出二维码（png/svg/终端字符画），`--wait` 轮询并自动保存 Cookie | — |
| 手机号登录 | `login-send-code` / `login-code` | Web 端发码 → 提交验证码并保存 Cookie | — |
| 手机号登录(App) | `login-phone-app` | App 协议：`--send-code-only` 发码 → 校验换 token 登录 | — |
| 短链展开 | `expand` | 把 `xhslink.cn` 短链跟随 302 展开为 note_id / xsec_token | — |
| 无水印图 | `note-nowm` | 笔记详情 + 图片去水印原图（fileId 直连） | 建议 |
| 阅读上报 | `metrics` | enter/exit 阅读上报（营销向） | ✅ 必须 |

## 登录

小红书登录需拿到 `a1` + `web_session`。提供两条路（均基于本 skill 的签名会话，不依赖 MCP/浏览器）：

```bash
# ① 扫码：输出二维码并轮询，扫码成功后自动保存 Cookie 到 assets/config.json
python3 scripts/xhs_client.py login-qr --fmt text --wait     # 终端直接出示二维码
python3 scripts/xhs_client.py login-qr --fmt png --wait      # 写 xhs_login_qr.png 再打开

# ② 手机号验证码
python3 scripts/xhs_client.py login-send-code --phone 138xxxxxxxx
python3 scripts/xhs_client.py login-code      --phone 138xxxxxxxx --code 123456
```

- `--fmt text`：终端字符画，**TUI / 纯 SSH 也能显示**；`--fmt png`：纯标准库 zlib 生成 PNG，无需 Pillow。
- 用**小红书 App**扫码确认；成功后 `a1` / `web_session` 等写入 `assets/config.json`，后续命令自动带登录态。
- ⚠️ 小红书风控严格：登录接口在机房 IP 上**可能需要代理**（`--proxy`）或完成滑块/短信人机验证；持续失败请换 IP。
- ⚠️ 手机号验证码登录的**换取接口**（`/api/sns/web/v1/login/code`）已实测存在，但完整链路可能要求先过
  人机验证（`vc/send` → `vc/check` 产出 `mobile_token`）。若仅靠 `login-send-code` + `login-code` 拿不到登录态，
  可试 App 协议 `login-phone-app`（`--send-code-only` → 传 `--code`）；机房 IP 常被判风控（406），需住宅代理；
  仍不行请用更稳的**扫码登录**，或在浏览器完成登录后复制 Cookie。
- **本 skill 内部不做定时器**：所有命令都是「执行一次即返回」。需要「定期刷推荐 / 增量采集 / 定时阅读上报」时，
  **请由 Agent 的定时器（cron / scheduler）周期性调用下面的单次命令**（见下表）。

### 给 Agent 的定时调度约定（skill 不自带定时器，请你来调）

| 功能 | 推荐调度 | 命令 |
| :- | :- | :- |
| 首页推荐增量刷 | 每 N 分钟 | `homefeed --category 推荐 --cursor-score <上次cursor_score>` |
| 关键词监控 | 每 N 分钟 / 每小时 | `search "<关键词>" --page 1` |
| 笔记评论监控 | 每 N 分钟 | `comments --note-id <id> --xsec-token <token>` |
| 阅读上报 | 需要时一次性 | `metrics --note-id <id> --xsec-token <token>` |

> 每次需要「接着上次」时，把上一次返回的游标（如 `cursor_score`）回传即可做增量；skill 不保存状态、不自己起循环。

### 推荐：浏览器登录（有桌面时最稳，尤其小红书）

小红书网页登录常被强制人机验证（461/471/300012），**纯 HTTP 无法代替真人在浏览器完成验证**。
在有图形界面的桌面环境，用 `browser-login` 打开真实浏览器，你手动登录/验证，脚本自动读出 Cookie：

```bash
python3 scripts/xhs_client.py browser-login          # 弹出 Chrome 打开小红书，登录后自动保存
python3 scripts/xhs_client.py browser-login --profile ~/.xhs-login   # 复用已登录 profile
```

- 工作方式：启动系统 Chrome（带调试端口）→ 打开 `xiaohongshu.com` → 你**在浏览器里完成登录/扫码/验证** →
  脚本每 2 秒读一次 Cookie，检测到 `web_session` 后写入 `assets/config.json` 并退出（会关闭它开的浏览器）。
- 零依赖：只用 `subprocess` 调系统 Chrome + 标准库 `socket` 走 CDP，无需 Playwright/Puppeteer 包。
- 无桌面（纯服务器）时该命令会明确报错；改用上面的「扫码」或手动 `web_session`（见下）。

### 手动提供 web_session（无桌面/浏览器不可用时）

```bash
# 在任意能登录小红书的浏览器里 F12 → Cookies 取 web_session（连同 a1），交给脚本现场验证并保存：
python3 scripts/set_cookie.py --web-session "<web_session 的值>"
python3 scripts/set_cookie.py --cookie "a1=...; web_session=..."
```
返回 `ok:true`（带昵称/uid）即成功；`ok:false` 说明 Cookie 无效/过期，不落盘。

### 登录后自检（确认 Cookie 真的有效）

```bash
python3 scripts/xhs_client.py permission      # 调 /v2/user/me：logged_in=true 且回显昵称/uid 才算有效
```
- `logged_in: true` + `nickname`/`user_id` → 登录态可用，后续命令自动带 Cookie。
- `logged_in: false` + `code: -101` → 未登录/Cookie 失效，重新扫码或 `browser-login`。
- 返回 `kind: risk_control`（461/471/300012）→ 是本机 IP 被风控，与登录态无关，换住宅代理再试。

### 登录不上？先跑自检

```bash
python3 scripts/xhs_client.py doctor
```
- 输出 `network`（edith/www 域名 443 连通性）+ `qrcode_api`（扫码创建是否返回 `url`）+ `advice`。
- **全部 ok 且 `has_qr: true`** → 接口正常、二维码内容正确；若仍扫不出，问题在运行环境网络/设备。
- **报连接重置 / 300012「当前网络存在风险」/ 461 / 471** → 是本机 IP 被小红书风控（机房 IP 尤其明显），
  **不是技能或二维码用错**。解决：`--proxy system` 或 `--proxy http://host:port`（**住宅代理最稳**）；
  机房 IP 即使拿到二维码，扫码确认后也常被 461/471 二次验证挡住——这属平台策略。
- 小红书对**游客高频/机房 IP** 风控很严，扫码流程在干净住宅网络 + 已登录 App 下才稳定。

> **扫码不需要浏览器**：二维码内容即 `https://www.xiaohongshu.com/mobile/login?qrId=...&xhs_code=...`，
> 官方 App 扫即可。浏览器只在「运行环境连不上小红书、但本机能开浏览器」时用于**手动登录后取 Cookie**（见下）。
> 取 Cookie：本机浏览器登录 `https://www.xiaohongshu.com/`，F12→Network 取请求头 `Cookie`（至少含 `a1`、`web_session`），
> 写入 `assets/config.json` 的 `cookie` 字段或 `--cookie`。

### 短链 / 无水印图 / 阅读上报

```bash
python3 scripts/xhs_client.py expand "http://xhslink.com/a/AbCd12"          # 展开短链
python3 scripts/xhs_client.py note-nowm --url "https://www.xiaohongshu.com/explore/66xx?xsec_token=AB..."
python3 scripts/xhs_client.py metrics --note-id 66xx --xsec-token "AB..." --exit-after 5   # 阅读上报
```

### 匿名可用性（2026-12 实测）

小红书 Web 接口对**登录态要求很严**：签名正确时请求可被接受（`success:true`），但游客（无 `web_session`）
的搜索/详情/评论通常返回空或触发风控（461/471）。要拿到真实数据，**几乎必须绑定登录 Cookie**
（至少含 `a1`、`web_session`）并配合代理。这是平台策略，不是签名代码的问题。

## 准备配置（可选，强风控建议配）

游客模式下脚本会本地生成 `a1`/`webId` 兜底，但搜索等接口在机房 IP 上常触发风控。建议准备登录 Cookie：

```bash
cp assets/config.example.json assets/config.json
# 编辑 config.json，填入浏览器登录后的 cookie（至少含 a1、web_session）
```

优先级：`--cookie` > `--cookie-file` > `assets/config.json`。
另可传 `--proxy http://127.0.0.1:7890` 使用代理。真实 `config.json` 不应入库。

## 用法

统一入口：`python3 scripts/xhs_client.py [全局选项] <子命令> [参数]`
默认输出 JSON；加 `--plain` 输出人读文本。完整帮助：`--help`。

```bash
# 搜索笔记
python3 scripts/xhs_client.py search "咖啡探店" --page 1 --plain

# 笔记详情：直接给完整分享链接最省事（自动解析 note_id 与 xsec_token）
python3 scripts/xhs_client.py note --url "https://www.xiaohongshu.com/explore/66xxxx?xsec_token=AB..."
# 或分开传
python3 scripts/xhs_client.py note --note-id 66xxxx --xsec-token "AB..."

# 评论（详情里有 note_id 与 xsec_token）
python3 scripts/xhs_client.py comments --note-id 66xxxx --xsec-token "AB..." --plain

# 首页推荐流（分类：推荐/美食/游戏/影视…）
python3 scripts/xhs_client.py homefeed --category 美食 --plain

# 子评论（父评论 id 来自 comments 输出）
python3 scripts/xhs_client.py sub-comments --note-id 66xxxx --comment-id 6677xxxx

# 用户发布的笔记
python3 scripts/xhs_client.py user-notes --user-id 5fxxxx --num 30

# 登录态
python3 scripts/xhs_client.py me

# 写操作（均需登录 Cookie）
python3 scripts/xhs_client.py like   --note-id 66xxxx
python3 scripts/xhs_client.py follow --user-id 5fxxxx
python3 scripts/xhs_client.py comment --note-id 66xxxx --text "写得真好"
python3 scripts/xhs_client.py comment --note-id 66xxxx --text "同问" --reply-comment-id 6677xxxx
python3 scripts/xhs_client.py comment-delete --note-id 66xxxx --comment-id 6677xxxx
python3 scripts/xhs_client.py comment-like   --note-id 66xxxx --comment-id 6677xxxx          # 取消加 --undo
```

### 输出示例（note）

```json
{
  "ok": true,
  "command": "note",
  "data": {
    "note_id": "66xxxx",
    "title": "笔记标题",
    "description": "正文……",
    "type": "normal",
    "author": "昵称",
    "user_id": "5fxxxx",
    "url": "https://www.xiaohongshu.com/explore/66xxxx",
    "stats": {"liked": 1200, "collected": 300, "comment": 45, "shared": 10},
    "images": ["https://sns-webpic.../1.jpg"],
    "video": "",
    "tags": ["咖啡", "探店"]
  }
}
```

## 错误分类（退出码 1，stderr 带 `kind`）

| kind | 含义 | 处理 |
| :- | :- | :- |
| `need_verify` | 461/471 需扫码/滑块验证 | 更换 IP/代理、绑定登录、降低频率 |
| `risk_control` | 其它风控拦截（406、禁言、封号等） | 换 IP、控制频率、检查账号状态 |
| `login_expired` | 登录态失效 | 重新登录更新 `web_session` |
| —（普通 error） | 网络/参数/结构异常 | 看 `error` 文本 |

## 浏览器兜底（可选）

若纯 HTTP 持续被风控，可改用**已登录的真实浏览器**：当前环境可调用 Chrome DevTools MCP
（`chrome-devtools-mcp`）时，用 `navigate_page` 打开笔记页、`take_snapshot` / `evaluate_script`
读取渲染后的正文与图片。脚本本身不做浏览器自动化，以保持「纯标准库零依赖」定位。

## 参考

- `references/xhs-web-api.md` — 端点、请求头、签名算法与响应结构
- `references/browser-fallback.md` — 风控兜底：用 Chrome DevTools MCP 代替 Playwright
- `references/credits.md` — 签名算法的开源参考来源与许可
