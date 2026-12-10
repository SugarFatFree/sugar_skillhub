# Changelog

本文件是仓库级变更的单一信源，逐版本记录变更明细。

## [0.1.0] - 2026-12-10

首个版本：搭建 skills 仓库骨架，落地 `social-media` 插件（小黑盒 / 小红书两个 SKILL）。

### social-media v0.1.0

- **xiaoheihe v0.1.0**
  - 新增 `scripts/heybox_client.py`：纯 Python 标准库小黑盒客户端，自行实现 hkey 签名（与 JS 参考实现字节级一致）。
  - 子命令：`post`（帖子解析）、`search`（游戏搜索）、`price-regions`（全球区价）、`price-history`（历史价格）、
    `login-qrcode` / `login-state`（扫码登录）、`permission`（登录态检查）。
  - `references/api-contract.md`（端点/签名/响应结构）、`references/browser-fallback.md`（Chrome DevTools MCP 兜底）。
  - `tests/test_heybox_client.py`：hkey 固定向量 + 解析逻辑回归。
- **xiaohongshu v0.1.0**
  - 新增 `scripts/xhs_client.py` 与 `lib/`：纯标准库实现 x-s / x-s-common / x-rap-param / x-b3 / x-xray 全套签名，
    指纹序列化 + 固定分组密码 + fflate gzip 与浏览器参考实现逐字节对齐。
  - 子命令：`search`、`note`、`comments`、`user-notes`、`me`。
  - 错误分类：`need_verify` / `risk_control` / `login_expired`，便于上层按策略重试。
  - `references/xhs-web-api.md`、`references/browser-fallback.md`、`references/credits.md`。
  - `tests/test_crypto.py`：x-s 固定向量、xxh32、RC4、x-rap-param 形状回归。

### 功能补全（同版）

- **xiaoheihe** 新增子命令：`feed`（推荐流/分区流）、`topics`（真实分区目录）、`game`（游戏详情）、
  `user`（用户主页）、`comments`（帖子评论）、`comment`（发表评论/回复）、`publish`（发帖）。
  新增写请求 `_rnd` v16 签名与纯标准库 AES-256-GCM（`scripts/_aesgcm.py`，NIST 向量回归）；
  `--proxy` 与「默认直连（忽略环境代理）」。
  2026-12 直连实测：区价/历史价/游戏详情/分区/推荐流/用户主页**匿名可用**；游戏搜索、帖子读取需登录。
- **xiaohongshu** 新增子命令：`homefeed`（首页推荐流）、`sub-comments`（子评论）、`like`（点赞笔记）、
  `follow`（关注用户）、`comment`（发表评论/回复）、`comment-delete`（删评论）、`comment-like`（评论点赞/取消）；
  新增错误分类与登录守卫。全部签名纯标准库实现，x-s 与 xxh32 均以固定向量回归。

### 登录能力（同版）

- 新增零依赖二维码编码器 `lib/qrcode_svg.py`（byte 模式、版本 1–10、L/M/Q/H，纯标准库，
  与参考实现 python-qrcode 逐掩码逐位一致；PNG 用 zlib 写出，另支持 SVG 与终端字符画）。
- **xiaoheihe**：`login-qrcode`（输出可扫图）+ `login-wait`（输出二维码→轮询→成功自动保存 Cookie）；
  写请求补 `_rnd` v16 与纯标准库 AES-256-GCM（`scripts/_aesgcm.py`，NIST 向量回归）。
  实测扫码接口匿名可用。
- **xiaohongshu**：`login-qr --wait`（扫码闭环）+ `login-send-code` / `login-code`（手机号验证码登录）。
  两者均基于已实现的签名会话，不依赖 MCP/浏览器；二维码可终端显示（TUI/SSH 友好）。

### 功能对照补齐（对齐参考项目）

- **xiaoheihe** 新增（`scripts/tasks.py`/`scripts/notify.py`，均需登录态）：
  `sign` 每日签到、`tasks` 任务/H币、`claim-coupon` 领券（`--dry-run`）、`follow` 关注、
  `delete-post` 删帖、`game-review` 发游戏评价、`notify` **单次**拉取 @/评论回复（`--cursor` 增量）。
- **xiaohongshu** 新增：`expand`（xhslink 短链展开）、`note-nowm`（去水印原图）、
  `metrics`（enter/exit 阅读上报）、`login-phone-app`（App 协议短信登录）。
- **xiaoheihe** 新增 `rush`（定时抢券·单次有界窗口）与 `roll`（0 元抽奖·单次：发现活动→自动做可做任务→参与）。
- **不内建定时器**：签到/抢券/通知等一律不做 skill 内部 sleep 或常驻循环；SKILL.md 明确给出「给 Agent 的定时
  调度约定」表（何时调、调哪个命令、如何回传游标），由 Agent 定时器执行（`tests/test_*` 有 `no watch()` /
  `no bounded long sleep` 断言守护）。发文章/发视频因参考实现仅能走浏览器（MCP），在
  `references/browser-fallback.md` 说明流程，不做伪造的纯 HTTP 上传。

### 仓库基础设施

- 新增 `.claude-plugin/marketplace.json`（marketplace 名 `sugar-skillhub`）。
- 新增 `scripts/check_skillhub.py`（仓库级 SKILL 规范硬门）与 `scripts/pack_skills.py`（打包/同步脚本）。
- 新增 `.claude/CLAUDE.md` 项目约定与 `.gitignore`（忽略 `output/`、真实 `config.json`、凭据等）。
