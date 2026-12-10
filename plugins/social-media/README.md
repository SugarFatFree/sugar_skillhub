# Social Media Skills Plugin

社交媒体内容与数据采集插件，收录主流社媒平台的采集型 SKILL。每个 SKILL 自包含、可单独复制使用，
**均为纯 Python 标准库、零 pip 依赖**，请求签名在脚本内自行实现。

> **📌 每个 SKILL 标注「👥 目标人群」与「⚠️ 合规提示」**——新增或改写 SKILL 须同步补齐。

## 包含的 Skills

### 1. xiaoheihe（v0.2.0）
小黑盒（XiaoheiHe / heybox）内容与游戏数据采集：解析帖子（标题/正文/图片/视频/话题/互动数）、
搜索游戏、查询全球区价与历史价格（史低）、扫码登录态检查。

**👥 目标人群：**
- **谁在用**：需要批量解析小黑盒帖子（正文/图片/视频）、跟踪游戏价格（史低/区价）的运营、玩家与开发者，以及把小黑盒内容接入自有 Bot/看板的人。
- **和谁配合**：上游依赖小黑盒 Web/App 接口，必要时配合小黑盒账号 Cookie 以降低风控；下游把结构化结果交给内容聚合、价格监控、选题分析或聊天机器人使用；风控严重时与浏览器（chrome-devtools-mcp）协作兜底。
- **解决什么**：用纯标准库自行实现 hkey 签名，零 pip 依赖即可解析小黑盒分享链接、搜索游戏、查询全球区价与历史价格；把接口的多变响应规整为稳定字段，让上层无需关心签名与字段漂移，专注业务逻辑。

**核心特性：**
- **零外部依赖**：纯 Python 标准库自行实现 hkey 签名 + 写请求 AES-256-GCM，无需 `pip install`。
- **全功能覆盖**：帖子/评论、推荐流/分区、游戏搜索/详情、全球区价/历史价格、用户主页、
  发评论/发帖/发游戏评价/删帖/关注、签到/任务列表/领券、通知单次拉取。
- **扫码登录闭环**：`login-wait` 直接输出二维码（终端字符画 / PNG / SVG）并轮询，成功后自动保存 Cookie。
- **浏览器登录（有桌面最稳）**：`browser-login` 用系统 Chrome 打开官网，人工登录后零依赖读出 Cookie 保存。
- **不内建定时器**：签到、通知等由 Agent 定时器调用单次命令，skill 自身不 sleep/常驻。
- **风控可兜底**：`show_captcha` 时改用已登录的 Chrome（chrome-devtools-mcp），见 `references/browser-fallback.md`。

**使用方式：**
```bash
python3 skills/xiaoheihe/scripts/heybox_client.py post --url "https://www.xiaoheihe.cn/app/bbs/link/123456"
python3 skills/xiaoheihe/scripts/heybox_client.py search "艾尔登法环" --plain
python3 skills/xiaoheihe/scripts/heybox_client.py price-regions 1245620 --plain
```

**⚠️ 合规提示**：小黑盒接口属非公开、可能变化的客户端契约；请遵守平台条款、控制频率。

### 2. xiaohongshu（v0.2.0）
小红书（Xiaohongshu / RedNote / XHS）Web 端数据采集：搜索笔记、笔记详情、评论、用户笔记、登录态。

**👥 目标人群：**
- **谁在用**：需要采集小红书笔记、评论与用户内容做竞品分析、选题或舆情跟踪的运营、内容分析与开发者，以及把小红书数据接入自有 Bot/看板的团队。
- **和谁配合**：上游依赖小红书 Web 接口（强风控），稳定采集需配合登录 Cookie 与住宅代理；下游把结构化数据交给内容分析、选题推荐、监控告警或聊天机器人；持续被风控时与已登录浏览器（chrome-devtools-mcp）协作取页与取 token。
- **解决什么**：纯标准库实现 x-s / x-s-common / x-rap-param 全套请求签名且与浏览器参考实现逐字节对齐，零 pip 依赖采集搜索/详情/评论；用稳定 schema 与错误分类（need_verify/risk_control/login_expired）让上层可按策略重试或换 IP，而不必读源码猜风控原因。

**核心特性：**
- **零外部依赖**：纯 Python 标准库实现全套请求签名，算法与浏览器参考实现逐字节对齐（有固定向量回归）。
- **全功能覆盖**：首页推荐、搜索、笔记详情、评论/子评论、用户笔记、点赞、关注、发/删/赞评论；
  短链展开、无水印原图、阅读上报。
- **浏览器登录（有桌面最稳）**：`browser-login` 用系统 Chrome 打开小红书，人工登录后自动存 Cookie。
- **扫码登录 + 手机号验证码**：`login-qr` 输出二维码（终端/PNG/SVG）并轮询自动存 Cookie；
  `login-send-code`/`login-code`（Web）与 `login-phone-app`（App 协议）走短信验证码。
- **稳定 schema + 错误分类**：`lib/parse.py` 规整稳定字段；`need_verify`/`risk_control`/`login_expired` 便于按策略重试或换 IP。
- **二维码零依赖**：内置纯标准库 QR 编码器（与参考实现逐位一致）+ PNG 写出，无需 Pillow。
- **浏览器兜底**：持续风控时用已登录 Chrome（chrome-devtools-mcp）取页/取 token，见 `references/browser-fallback.md`。

**使用方式：**
```bash
python3 skills/xiaohongshu/scripts/xhs_client.py search "咖啡探店" --plain
python3 skills/xiaohongshu/scripts/xhs_client.py note --url "https://www.xiaohongshu.com/explore/66xxxx?xsec_token=AB..."
python3 skills/xiaohongshu/scripts/xhs_client.py comments --note-id 66xxxx --xsec-token "AB..." --plain
```

**⚠️ 合规提示**：小红书风控严格（461/471），请遵守平台条款、控制频率；稳定采集需绑定登录 Cookie 与代理。
签名算法为对公开前端脚本的独立实现，来源与许可见 `skills/xiaohongshu/references/credits.md`。

## 安装

### Claude Code（按插件安装）
```text
/plugin marketplace add <本仓库 git 地址>
/plugin install social-media@sugar-skillhub
/reload-plugins
```

### 手动装单个 skill（Claude Code / Codex 通用）
```bash
cp -r plugins/social-media/skills/xiaoheihe   ~/.claude/skills/
cp -r plugins/social-media/skills/xiaohongshu ~/.claude/skills/
# Codex：拷到 ~/.codex/skills/ 或 <项目>/.codex/skills/
```

> 需要登录态时，按各 skill 的 `assets/config.example.json` → `config.json` 填 Cookie；真实 `config.json` 不入库。
