# Changelog

## [0.2.0] - 2026-12-10

### 浏览器登录与登录排障

- 新增 `browser-login` 子命令（两个 skill）：零依赖打开系统 Chrome（subprocess + 标准库 socket 走 CDP），
  打开官网供**人工登录/验证**，检测到登录态（小红书 `web_session` / 小黑盒 `pkey`）后自动写入 `assets/config.json`。
  解决小红书网页登录强制人机验证（461/471/300012）导致纯 HTTP 扫码拿不到登录态的问题。
- 新增 `doctor` 网络自检、`--proxy system` 支持（见下一条历史）、小红书 `set_cookie.py`（手动喂 web_session 并验活）。
- 文档明确：小红书「有桌面时优先 browser-login」；无桌面时退回扫码/手动 Cookie。

本文件是仓库级变更的单一信源，逐版本记录变更明细。

## [0.1.0] - 2026-12-10

首个版本：搭建 skills 仓库骨架，落地 `social-media` 插件（小黑盒 / 小红书两个 SKILL）。

### social-media v0.1.0

- **xiaoheihe v0.1.0**
  - 新增 `scripts/heybox_client.py`：纯 Python 标准库小黑盒客户端，自行实现 hkey 签名（与 JS 参考实现字节级一致）。
  - 子命令：`post`（帖子解析）、`search`（游戏搜索）、`price-regions`（全球区价）、`price-history`（历史价格）、
    `login-qrcode`（扫码登录二维码）、`permission`（登录态检查）。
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

### 登录排障与网络诊断（同版）

- 新增 `doctor` 子命令（两个 skill）：逐一探测关键域名 + 扫码接口，输出 `network`/`qrcode_api`/`advice`，
  用于区分「接口/二维码问题」与「运行环境网络问题（连接被重置/300012/461）」。
- `--proxy` 支持 `system`（沿用 `HTTP(S)_PROXY` 环境变量）；默认仍直连。修复部分运行环境因系统代理
  不可用导致「连接被重置(WinError 10054)、生成不了二维码」的问题（接口本身可正常返回二维码）。
- 文档补充「登录不上？先跑自检」与「浏览器登录取 Cookie」的正式兜底路径；澄清**扫码登录不需要浏览器**
  （二维码即官方 App 扫码用的 URL）。

### 仓库基础设施

- 新增 `.claude-plugin/marketplace.json`（marketplace 名 `sugar-skillhub`）。
- 新增 `scripts/check_skillhub.py`（仓库级 SKILL 规范硬门）与 `scripts/pack_skills.py`（打包/同步脚本）。
- 新增 `.claude/CLAUDE.md` 项目约定与 `.gitignore`（忽略 `output/`、真实 `config.json`、凭据等）。

### 审计修复（同版）

- **文档同步**：修正文档中已不存在的子命令 `login-state`（小黑盒扫码登录实为 `login-wait`），涉及
  `xiaoheihe/references/api-contract.md`、`xiaoheihe/references/browser-fallback.md` 与本文件早期条目。
- **文档纠错**：`xiaoheihe/references/api-contract.md` 的「hkey 以完整调用路径计算」示例与实现不符
  （实现按 `API_BASE + PATH_*` 的完整路径签名），改为与 `heybox_client.py` 一致；并补全脚本分布说明
  （`login.py` / `tasks.py` / `notify.py` / `_aesgcm.py`）。
- **去除过时描述**：`xiaoheihe/scripts/notify.py` 模块 docstring 原写「`--once` / `--watch` 常驻长轮询」，
  与实际「单次拉取、无内建循环」不符，已改为单次拉取 + Agent 定时器约定。
- **修复 notify 增量游标**：`cmd_notify` 原把 `--cursor ""` 折叠成 `None`，导致首次拉取不回传
  `next_cursor`，增量链路断开；改为始终回传字符串游标，`filter_new` 空页也保留旧游标（含新增单测）。
- **修复失效引用**：`_aesgcm.py` 注释指向不存在的 `tests/test_aesgcm.py`（实为 `test_parsers.py` 的
  `AesGcmTest`）；为 `xiaoheihe` 补齐 `tests/test_qrcode.py`（与 `xiaohongshu` 同名测试对齐，回归刻意重复的二维码编码器）。
- **补全接口表**：`xiaohongshu/references/xhs-web-api.md` 端点表补齐子评论/首页推荐/点赞/关注/删评论/
  评论点赞/阅读上报，并注明 `expand` 走短链 302 而非业务接口。
- **稳定输出**：`permission` 的 `logged_in` 原可能返回用户 id（int），改为稳定的 `bool`，并单列 `userid`。
- **根 README 用词（待主控处理）**：根 `README.md` 中「2 个 SECURE skill」的 `SECURE` 为无来源修饰，
  建议改为「2 个 skill」；本次审计未改根 README。
