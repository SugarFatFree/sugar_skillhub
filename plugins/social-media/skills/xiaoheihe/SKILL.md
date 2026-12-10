---
name: xiaoheihe
description: >
  小黑盒（XiaoheiHe / heybox）内容与游戏数据采集技能：解析帖子（标题/正文/图片/视频/话题/互动数）、
  搜索游戏、查询全球区价与历史价格（史低）、扫码登录态检查。纯 Python 标准库实现 hkey 签名，零 pip 依赖。
  当用户提到小黑盒、xiaoheihe、heybox、小黑盒帖子、小黑盒链接、小黑盒游戏、小黑盒区价/史低、
  解析小黑盒分享链接、小黑盒 API、hkey 签名时触发。
---

# xiaoheihe — 小黑盒内容与游戏数据采集

通过小黑盒 Web/App 接口采集帖子、游戏与价格数据。核心是一个**纯标准库、零依赖**的命令行客户端
`scripts/heybox_client.py`，自行实现 hkey 签名，无需 `pip install` 任何三方包。

> ⚠️ 合规：小黑盒接口属非公开、可能变化的客户端契约，不是平台承诺的稳定 API。请遵守平台条款、
> 控制请求频率。无 Cookie 的机房 IP 大概率被人机验证拦截（`show_captcha`），这是**平台风控，不是代码问题**。

## 能力一览

| 类别 | 子命令 | 说明 | 是否需登录 |
| :- | :- | :- | :- |
| 帖子解析 | `post` | 传分享链接或 `link_id`，返回标题/正文/图片/视频/话题/互动数 | 建议 |
| 帖子评论 | `comments` | 拉帖子楼层评论 | 建议 |
| 推荐流 | `feed` | 首页推荐流，或 `--topic <id>` 拉某分区帖子流 | 建议（实测匿名可用） |
| 分区目录 | `topics` | 列出真实分区（topic_id + 名称） | 建议（实测匿名可用） |
| 游戏搜索 | `search` | 关键词搜索游戏，返回 appid、平台、当前价、评分 | ✅ 必须 |
| 游戏详情 | `game` | 按 steam_appid / 主机 game-id 查游戏资料 | 建议（实测匿名可用） |
| 全球区价 | `price-regions` | 按 steam_appid 查各区当前价（已折算人民币） | 否（匿名可用） |
| 历史价格 | `price-history` | 查历史价/史低 | 否（匿名可用） |
| 用户主页 | `user` | 用户昵称、关注/粉丝、签名 | 建议 |
| 发评论/回复 | `comment` | 发表评论；带 `--reply-id` 则回复楼层 | ✅ 必须 |
| 发帖 | `publish` | 发布图文帖（标题 + 正文） | ✅ 必须 |
| 发游戏评价 | `game-review` | 发游戏评价帖（appid + 评分 + 正文） | ✅ 必须 |
| 删帖 | `delete-post` | 删除自己的帖子 | ✅ 必须 |
| 关注用户 | `follow` | 关注某用户（或 `--self`） | ✅ 必须 |
| 每日签到 | `sign` | 单次签到（+H币/经验/连签） | ✅ 必须 |
| 任务列表 | `tasks` | 当前任务与 H 币 | ✅ 必须 |
| 领券 | `claim-coupon` | 扫描可领券并领取（`--dry-run` 只看） | ✅ 必须 |
| 定时抢券 | `rush` | 限时券**单次有界窗口**抢（开抢时刻由 Agent 定时器触发） | ✅ 必须 |
| 0 元抽奖 | `roll` | 发现进行中活动→自动做可做任务→参与（单次） | ✅ 必须 |
| 通知拉取 | `notify` | **单次**拉取 @/评论回复（不循环，见下） | ✅ 必须 |
| 浏览器登录 | `browser-login` | 有桌面时打开真实 Chrome，人工登录后自动读 Cookie 保存 | — |
| 扫码登录 | `login-qrcode` / `login-wait` | 输出二维码（png/svg/终端字符画），轮询并在成功后自动保存 Cookie | — |
| 登录态 | `permission` | 用 Cookie 检查当前登录状态 | — |

## 登录（扫码）

小黑盒扫码登录**匿名可用**，三步闭环：

```bash
# 输出二维码并持续轮询，扫码确认成功后自动把 Cookie 写入 assets/config.json
python3 scripts/heybox_client.py login-wait --fmt text      # 终端直接出示二维码
python3 scripts/heybox_client.py login-wait --fmt png       # 写 heybox_login_qr.png 再用图片查看器打开

# 只想拿二维码、自己控制轮询时机
python3 scripts/heybox_client.py login-qrcode --fmt text    # 返回 qr_content / poll_params
```

- `--fmt text`：终端字符画，**TUI / 纯 SSH 环境也能直接显示**（半块字符 █▀▄，含白色静区）。
- `--fmt png`：用纯标准库（zlib）生成 PNG，无需 Pillow；写当前目录 `heybox_login_qr.png`。
- 用**小黑盒 App**扫码并确认后，`login-wait` 会保存 `pkey` / `heybox_id` 等 Cookie，后续命令即带登录态。
> 手机号登录：小黑盒未验证到公开的短信登录接口，本 skill 仅提供扫码登录。
> 二维码编码器为纯标准库实现，已与参考实现逐位比对一致，并可用解码器实测扫出（见 `tests/`）。

### 浏览器登录（有桌面时最稳）

小黑盒扫码登录通常够用；若运行环境网络受限、或想直接复用已登录浏览器，可用 `browser-login`
打开真实 Chrome，你手动登录后脚本自动读 Cookie：

```bash
python3 scripts/heybox_client.py browser-login            # 弹出 Chrome 打开小黑盒，登录后自动保存
python3 scripts/heybox_client.py browser-login --profile ~/.heybox-login  # 复用已登录 profile
```

- 零依赖：`subprocess` 调系统 Chrome + 标准库 `socket` 走 CDP 读 Cookie（含 httpOnly 的 `pkey`）。
- 检测到 `pkey` 即写入 `assets/config.json` 并退出。无桌面时该命令会明确报错，请改用扫码登录。

### 登录不上？先跑自检（**不需要浏览器**）

```bash
python3 scripts/heybox_client.py doctor
```
- 输出 `network`（api/www 域名 443 连通性）+ `qrcode_api`（扫码接口是否返回 `qr_url`）+ `advice`。
- **全部 ok 且 `has_qr_url: true`** → 接口正常，二维码内容正确；若仍扫不出，问题在运行环境的网络或设备。
- **报「连接被重置 / WinError 10054 / 超时」** → 是本机网络/代理问题，不是技能接口用错（接口本身能返回二维码）。
  解决：`--proxy system`（沿用环境变量代理）或 `--proxy http://host:port` 显式指定可用代理；
  或先 `curl -I https://api.xiaoheihe.cn/account/get_qrcode_url/` 验证连通性。

> 说明：扫码登录**不需要浏览器**——二维码内容就是 `https://api.xiaoheihe.cn/account/qr_login/?qr=...`，
> 官方 App 扫码即可。浏览器仅在「运行环境无法连上小黑盒、但本机能开浏览器」时，用来**手动登录后取 Cookie**（见下）。

### 匿名可用性（2026-12 实测，供预期管理）

| 能力 | 无 Cookie（直连实测） | 说明 |
| :- | :- | :- |
| 全球区价 `price-regions` | ✅ 可用 | 免签名，需 Referer；实测正常返回各区价格 |
| 历史价格 `price-history` | ✅ 可用 | hkey 签名；未登录也有数据，结构见响应 `raw` |
| 游戏详情 `game` | ✅ 可用 | 实测返回名称/平台/评分/价格/简介 |
| 分区目录 `topics` | ✅ 可用 | 实测返回真实分区（如 Steam/CS2/英雄联盟…） |
| 推荐流 `feed` | ✅ 可用 | 实测返回真实帖子流；`--topic` 拉分区流 |
| 用户主页 `user` | ✅ 可用 | 实测返回用户昵称/关注/粉丝 |
| 游戏搜索 `search` | ⚠️ 返回空 | `status=ok` 但 `items` 为空——上游要求登录态 |
| 帖子解析 `post` / 评论 `comments` | ⚠️ `show_captcha` | 机房 IP 无 Cookie 触发人机验证 |

> 结论：**价格 / 游戏详情 / 分区 / 推荐流 / 用户主页可开箱即用**；游戏搜索与帖子读取在无登录态下被拦，
> 属**平台策略**，请绑定 Cookie 或走浏览器兜底。写操作（评论/发帖）必须登录。

## 准备配置（可选）

价格类只读接口带 hkey 签名即可访问，**无需配置**。搜索 / 帖子等需登录态或易被风控的接口，请准备 Cookie：

```bash
cp assets/config.example.json assets/config.json
# 编辑 config.json，填入 cookie（浏览器登录小黑盒后在请求头 Cookie 中复制）
```

优先级：`--cookie` 参数 > `--cookie-file` > `assets/config.json`。Cookie 属敏感信息，
**真实 `config.json` 不应入库**（本仓库根 `.gitignore` 已忽略 `config.json`，只提交模板）。

## 用法

统一入口：`python3 scripts/heybox_client.py [全局选项] <子命令> [参数]`
默认输出 JSON；加 `--plain` 输出人读文本。全局选项（`--plain` / `--cookie` / `--cookie-file` / `--proxy`）
放在子命令前后均可；默认**直连**（忽略系统环境代理），需要时用 `--proxy http://host:port` 显式指定。
完整帮助：`--help`。

```bash
# 解析帖子（分享链接或 link_id 二选一）
python3 scripts/heybox_client.py post --url "https://www.xiaoheihe.cn/app/bbs/link/123456"
python3 scripts/heybox_client.py post --link-id 123456 --plain

# 搜索游戏（需登录才有结果）
python3 scripts/heybox_client.py search "艾尔登法环" --plain

# 游戏详情 / 全球区价 / 历史价格（steam_appid）
python3 scripts/heybox_client.py game --steam-appid 1245620 --plain   # 主机条目用 --game-id
python3 scripts/heybox_client.py price-regions 1245620 --plain
python3 scripts/heybox_client.py price-history 1245620 --days 720

# 推荐流 / 分区 / 用户主页
python3 scripts/heybox_client.py feed --plain
python3 scripts/heybox_client.py feed --topic 425422 --limit 10 --plain   # 某分区（topic_id 来自 topics）
python3 scripts/heybox_client.py topics --plain
python3 scripts/heybox_client.py user 99973063 --plain

# 帖子评论
python3 scripts/heybox_client.py comments --link-id 123456 --plain

# 写操作（需登录 Cookie）
python3 scripts/heybox_client.py comment --link-id 123456 --text "好文"
python3 scripts/heybox_client.py comment --link-id 123456 --text "同问" --reply-id 6677
python3 scripts/heybox_client.py publish --title "标题" --text "正文" --topic-ids 425422

# 登录态检查
python3 scripts/heybox_client.py permission
```

### 输出示例（post）

```json
{
  "ok": true,
  "command": "post",
  "data": {
    "link_id": "123456",
    "title": "帖子标题",
    "author": "作者昵称",
    "description": "正文……",
    "url": "https://www.xiaoheihe.cn/app/bbs/link/123456",
    "images": ["https://cdn.../1.jpg"],
    "video": "",
    "topics": ["游戏"],
    "stats": {"like": 12, "comment": 3, "favorite": 1}
  }
}
```

## 任务 / 营销 / 通知（需登录，且由调用方显式启用）

> ⚠️ 这些是营销/任务自动化，风控较严；且 **本 skill 内部不做任何定时器/常驻循环**——
> 需要「每天签到」「持续监控通知」时，请由**Agent 的定时器（cron / scheduler）**周期性调用下面的**单次**命令，
> 而不是让 skill 自己 sleep 或起后台进程。实现见 `scripts/tasks.py`、`scripts/notify.py`。

```bash
# 每日签到（一次性执行，不需要循环）
python3 scripts/heybox_client.py sign
python3 scripts/heybox_client.py tasks              # 看任务与 H 币

# 领券（营销自动化）：先 --dry-run 看，再真领
python3 scripts/heybox_client.py claim-coupon --dry-run
python3 scripts/heybox_client.py claim-coupon

# 定时抢券（单次有界窗口）：在「开抢时刻」由 Agent 定时器触发本命令；命令本身不等待开抢时刻
python3 scripts/heybox_client.py rush --dry-run                                   # 先看有哪些限时券
python3 scripts/heybox_client.py rush --window-seconds 5 --interval 0.25 --parallel 6
python3 scripts/heybox_client.py rush --targets "actid:poolid,actid2:poolid2" --window-seconds 8

# 0 元抽奖（单次）：发现进行中活动→自动做可做任务→参与
python3 scripts/heybox_client.py roll --dry-run
python3 scripts/heybox_client.py roll

# 关注 / 删帖 / 发游戏评价
python3 scripts/heybox_client.py follow <user_id>
python3 scripts/heybox_client.py delete-post --link-id 123456
python3 scripts/heybox_client.py game-review --appid 1245620 --score 9 --text "神作"

# 通知：单次拉取（@/评论回复）。增量用 --cursor（上次返回的 next_cursor）
python3 scripts/heybox_client.py notify --kind reply --cursor ""
python3 scripts/heybox_client.py notify --kind mention
```

### 给 Agent 的定时调度约定（skill 不自带定时器，请你来调）

> 本 skill **不内置任何 sleep/常驻/后台循环**。下面这些命令都是「**执行一次即返回**」的单次操作；
> 需要「每天 / 每隔 N 分钟 / 在某个时刻」执行时，**请由 Agent 的定时器（cron / scheduler / ScheduleWakeup）
> 周期性调用对应命令**。各功能的推荐调度如下：

| 功能 | 何时调用 | 命令 | 备注 |
| :- | :- | :- | :- |
| 每日签到 | 每天 1 次（如 09:00） | `sign` | 已签到会返回 `already:true`，可安全重复调 |
| 领券 | 每天 1~2 次 | `claim-coupon` | 先 `--dry-run` 确认，再真领 |
| **定时抢券** | **限时券开抢时刻**（如 20:00:00） | `rush --window-seconds 5` | 在开抢时刻触发；命令只跑几秒窗口就返回；**不要提前分钟级阻塞等待** |
| **0 元抽奖** | 每天 1 次，或新活动上线时 | `roll` | 单次发现+做任务+参与；Steam 心愿单等需客户端行为的任务会跳过 |
| 通知监控 | 每 N 分钟（如 5 分钟） | `notify --kind reply --cursor <上次next_cursor>` | 每次把返回的 `next_cursor` 存下来，下次带上做增量 |

示例（Agent 侧伪代码，非本 skill 提供）：
```text
# 每天 09:00
cron "0 9 * * *"      -> heybox_client.py sign
# 每 5 分钟拉一次新回复
cron "*/5 * * * *"    -> heybox_client.py notify --kind reply --cursor "$(cat .hb_cursor)"
# 某限时券 20:00 开抢：定时器到 20:00:00 触发一次即可，无需预热分钟
one_shot "20:00:00"   -> heybox_client.py rush --window-seconds 5
```

## 浏览器兜底（可选）

帖子正文接口在强风控下可能持续返回 `show_captcha`。此时可改用**已登录的真实浏览器**提取：
若当前环境可调用 Chrome DevTools MCP（`chrome-devtools-mcp`），用其 `navigate_page` 打开帖子页、
`take_snapshot` / `evaluate_script` 读取渲染后的正文与图片地址即可；本 skill 的脚本不做浏览器自动化，
以保持「纯标准库零依赖」的定位。

## 常见问题

- **`show_captcha` / 「需要登录」/ 搜索返回空**：绑定登录 Cookie（见上），或降低频率、更换 IP；
  持续被拦时用浏览器兜底（见 `references/browser-fallback.md`）。
- **`hkey` 签名报「验证参数错误」**：上游签名规则可能已变更，需更新 `scripts/heybox_client.py` 的 `hkey()`。
- **历史价格为空**：上游未登录时常返回空 `result`，属正常「暂无数据」，不是失败。

## 参考

- `references/api-contract.md` — 接口端点、签名算法、响应结构说明
- `references/browser-fallback.md` — 风控兜底：用 Chrome DevTools MCP 代替 Playwright
