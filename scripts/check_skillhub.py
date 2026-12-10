#!/usr/bin/env python3
"""
check_skillhub.py — skillhub 仓库级 SKILL 规范硬门

合并并取代 2026-06-23 遗留的 4 个孤儿脚本（各自硬编码 4~6 个 skill、两个不支持 --json）：
  check_reference_integrity.py / check_reference_integrity_v2.py
  check_skill_quality.py / check_dimension_consistency.py

本脚本**动态发现** `plugins/*/skills/*/SKILL.md`，不含任何硬编码 skill 名单，
新增/删除 skill 无需改脚本。九类检查：

  1. 引用完整性 —— 文档里写到的 `references/x.md` 必须真实存在；
                   `<SKILL_DIR>/scripts|references|assets/...`（跑本 skill 自带脚本的
                   标准写法，全仓 180+ 处）剥掉安装目录占位后同样校验存在性。
                   **裸 `scripts/`、`assets/` 反引号路径不校验**：文档类 SKILL 大量提到
                   「目标项目」的这类路径（脚本模板、测试数据、候选目录清单），
                   那些本就不该存在于 skill 内，一并校验会全是误报。
                   正文点名了别的 skill 的引用（协作说明）同样跳过。
  2. 孤儿文件   —— references/ assets/ scripts/ 里没被本 skill 任何 .md 提到的文件
                   （被 stack-index.md 这类索引文件间接指向的，算已引用；
                    裸文件名提及也算，因文档常只写 `check_xxx.py` 而不写全路径）
  3. 维度一致性 —— SKILL.md 内「N 维度」口径唯一；checklist 检查项编号连续无重复；
                   SKILL.md 引用的维度号不得超出 checklist 范围
                   （无 checklist 文件时，回落到 SKILL.md 自身的「### 维度 N」标题清单）
  4. 目录结构   —— 只允许 SKILL.md + scripts/ references/ assets/（+ 受控例外 lib/）
  5. SKILL 独立性 —— 严禁跨 SKILL 引用 `../<其它 skill>/...`（含 `../x/SKILL.md`）、严禁 shared/
  6. 依赖约束   —— Python 只用标准库、Node 侧 0 require 外部包
                   （panshi scripts/oauth/ 的 requests、feishu 的 lark SDK 为登记在案的受控例外）
  7. 未定义名   —— 逐函数建作用域，AST 扫 Load 上下文里**确定未定义**的 Name
                   （不做流敏感分析，「条件分支内才赋值」是登记在案的已知局限）
  8. 约束引用新鲜度 —— SKILL.md 的「约束 N」清单（`### 约束 N：<标题>` 标题式，
                   或 `## 约束` 下的有序列表）与本 skill 文档里对它的引用比对：
                   越界判 constraint_ref_out_of_range，**只写编号不带标题关键词**判
                   constraint_ref_stale。后者才是要害——增删条目会让编号整体位移，
                   位移后的错误引用两侧都仍「在范围内」，纯越界检查一条都抓不到。
  9. 自称计数对账 —— SKILL 自称的「N 条核心原则」与 SKILL.md「核心原则」章节实际枚举
                   的条数比对（有序列表 `N. **…**` 与表格行 `| **N** |` 两种承载形态都认，
                   planner 的编号从 0 起）。判 Important。缘起：架构 SKILL 自称 27 条而实际
                   列到 28——引用 25~28 的下游 caller 全部正确，是**自述过期**而非实现缺项。
                   与检查 3 同源：3 守「N 维度」，本项守「N 条核心原则」。
                   章节内一条都解析不到即整项跳过，不报「0 条」。

另有一项**仓库级**检查（不属于任何单个 skill，报告中单列「（仓库级·版本一致性）」一行）：
  · 插件版本一致性 —— `plugins/<X>/.claude-plugin/plugin.json` 的 version 是**单一信源**，
    比对 `.claude-plugin/marketplace.json`（不一致判 Critical，会让人装错版本）、
    根 README 与插件 README（滞后判 Important）；插件目录存在却未登记进 marketplace
    判 Critical（用户 /plugin install 装不到）。README 侧只匹配「声明形态」，见 version_decl_re()。

⚠️ 扫描范围恒为 `plugins/*/skills/*/` + 本文件所在的仓库根 `scripts/`。
   `examples/skills/` 是外部样例留存、**不在本脚本与 pack_skills.py 的覆盖范围内**，
   其中的违规结构（如 shared/）属预期，勿纳管。

退出码：0 = 无 Critical；1 = 有 Critical（--strict 时 Important 也算）；2 = 输入错误
"""

import argparse
import ast
import builtins
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# ── Windows 管道编码兜底（勿删） ────────────────────────────────────────────
# 报告里的 🔴🟡 会在 Windows 上把本脚本**整个打死**：控制台直出走 WriteConsoleW(UTF-8)
# 没事，但**一旦被管道/重定向接走**（pack_skills.py 的打包闸门正是这么调的），stdout
# 编码回落到 locale（简中 = cp936），print 到 🟡 那行直接 UnicodeEncodeError →
# 报告在「--- 插件/skill ---」那行**齐根截断** → 退出码 1 → 调用方读成「发现 Critical」，
# 于是 0 Critical 的干净仓库被一路假红堵死打包，而屏幕上没有任何一条违规可查。
# 实测复现（Linux 上等价复现，无需 Windows）：
#   PYTHONIOENCODING=gbk python3 scripts/check_skillhub.py | cat
#   → 输出止于插件标题行、exit 1、stderr 为 'gbk' codec can't encode '\U0001f7e1'
# ⚠️ 两条不可回退：① 只在编码扛不住时才改（控制台本就是 utf-8，不动它）；
#    ② **不许降级成保留 locale + errors='replace'** —— 🔴 与 🟡 会双双变成同一个 '?'，
#      人读报告再也分不出严重度，等于把「假红」换成「看不懂」。
def _force_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass  # 兜底本身失败，绝不能反过来把检查弄挂


_force_utf8_stdio()

# ── 规范常量 ────────────────────────────────────────────────────────────────
STANDARD_DIRS = {"scripts", "references", "assets"}
# CLAUDE.md 明列的受控例外：
#   · lib   —— skill 内被自家脚本 require/import 的共享库目录（运行期必需）
#   · tests —— skill 自带的单元测试（**开发期**必需、运行期不需要，故由 `pack_skills.py`
#              的 `EXCLUDE_PATTERNS` 排除出交付物；见 CLAUDE.md「Skill 目录结构规范」）
#     ⚠️ 判据不是「运行期用不用得上」而是「**能不能搬出 skill 目录**」：SKILL 独立性原则
#        要求每个 skill 可单独复制走，把测试挪到仓库根就等于测试跟着复制不走、
#        复制出去的那份从此没有回归网。真实代价已实测——`api-studio-share` 的
#        `tests/` 在一轮变异测试里抓住 15/15 个注回的缺陷，而它**唯一没覆盖到**的
#        那一处（`check-all` 的跨模块 import）当场就成了一个「对任意项目必崩」的 Critical。
#     ⚠️ 判 Important 的常驻假红同样有代价：本仓库反复记录过「假红常驻 = 硬门被绕过」，
#        为写测试付出一条永久告警，是在给「别写测试」发奖励。
ALLOWED_EXTRA_DIRS = {"lib", "tests"}
FORBIDDEN_DIRS = {"templates", "reference", "shared"}

# 依赖约束的受控例外：panshi OAuth 轨（requests + skill_auth SDK）是既有刻意设计
THIRD_PARTY_ALLOWLIST = {
    "iflytek-panshi-suite": ("scripts/oauth/",),
}

# Node 侧受控例外：{skill 名: 允许 require 的非相对模块名集合}
# 未登记的 skill 一律不得 require 任何外部包（相对路径 ./ ../ 与 node: 内置除外）。
NODE_THIRD_PARTY_ALLOWLIST = {
    "iflytek-feishu-api": {"@larksuiteoapi/node-sdk"},
}
# Node 内置模块（require 这些不算第三方依赖）
NODE_BUILTINS = {
    "assert", "buffer", "child_process", "cluster", "console", "constants", "crypto",
    "dgram", "dns", "domain", "events", "fs", "http", "http2", "https", "inspector",
    "module", "net", "os", "path", "perf_hooks", "process", "punycode", "querystring",
    "readline", "repl", "stream", "string_decoder", "timers", "tls", "tty", "url",
    "util", "v8", "vm", "worker_threads", "zlib",
}
NODE_REQUIRE_RE = re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)""")
# 动态 require（参数不是字面量字符串，如 `require(resolveSdk())` / `require(name)`）：
# 静态分析无法判定它引的是哪个包,NODE_REQUIRE_RE 直接扫不到 —— 这正是
# iflytek-feishu-api/lib/client.cjs 引 @larksuiteoapi/node-sdk 的写法,
# 意味着白名单条目从未被真正命中过,且新写一个动态 require 引外部包同样不会被拦。
# 无法自动判定 → 判 Important 提示人工确认,不判 Critical(避免误阻断合法的路径探测写法)。
NODE_DYNAMIC_REQUIRE_RE = re.compile(r"""require\(\s*(?!['"])[^)\s][^)]*\)""")
# ⚠️ ESM 静态 import —— 2026-09-10 审计补。此前本检查**只扫 `require(...)`**,
# 而 `iflytek-panshi-suite/scripts/cookie/` 整个 Cookie 轨是 `.mjs`、清一色 ESM
# `import x from "y"` 写法,**一条都没被检查过**:往 helper.mjs 加一行
# `import fetch from "node-fetch"` 可静默通过硬门。失效方向是**假绿**,
# 且命中的正是本仓库最强调的「Node 侧 0 依赖」铁律。
# 覆盖四种形态: `import x from 'm'` / `import 'm'`(副作用导入) /
# `export {a} from 'm'` / `import('m')`(动态 import 的字面量参数)。
# ⛔ 别把 `from` 前的部分写成 `[^'"]*` —— 多行 import 清单里含换行,
# 需要 re.DOTALL 语义,故用 `[\s\S]*?` 非贪婪。
NODE_ESM_IMPORT_RE = re.compile(
    r"""(?:^|[;\s])(?:import|export)\s+(?:[\s\S]*?\sfrom\s*)?['"]([^'"]+)['"]"""
    r"""|(?:^|[^.\w])import\(\s*['"]([^'"]+)['"]\s*\)""",
    re.MULTILINE,
)
# ESM 里绕开 import 的两条既有逃生路: `createRequire(...)` 造出的 require、
# 以及参数非字面量的 `import(expr)`。与 dynamic_require 同档(Important·需人工确认)。
NODE_DYNAMIC_ESM_RE = re.compile(
    r"""createRequire\s*\(|(?:^|[^.\w])import\(\s*(?!['"])[^)\s][^)]*\)""", re.MULTILINE)


def version_decl_re(plugin: str) -> "re.Pattern":
    """README 里「声明本插件版本」的形态，用于版本一致性比对。

    只认两种本仓库实际在用的声明写法，紧贴插件名、中间不许有别的字：
      · `### <插件>（v1.1.0）- 说明`   （根 README 的插件小节标题）
      · `- 插件 <插件>: v1.1.0`        （插件 README 的版本清单行）
    刻意**不**匹配「<插件> 1.0.0 之前」「<插件> 下的 skill xxx v2.3.0」「详见 v0.9.1」
    这类叙述性/他物版本号 —— 它们不是对本插件当前版本的声明，匹配了就是误报。
    代价是版本号写在插件名之前（「v1.1.0 的 <插件>」）这类罕见写法扫不到；
    权衡：本检查是 Important 级辅助，宁可漏报也不能常驻误报。
    """
    # 名字与括号之间允许夹 markdown 收尾标记(`**` / `` ` ``):根 README 的写法是
    # `**api-studio-share** (v2.8.0)`,不放行这两个字符就恰好扫不到根 README 那一处。
    return re.compile(re.escape(plugin)
                      + r"[*`]{0,2}\s*(?:插件)?\s*[（(:：]\s*v?(\d+\.\d+(?:\.\d+)?)")


# ⚠️ 硬编码白名单会腐化:实测缺了 `asyncio` / `statistics` / `zoneinfo` 三个真标准库,
# 而 check_deps 对白名单外的 import 一律判 third_party_import = **Critical**,
# 且 pack_skills.py 遇 Critical 直接中止打包 —— 任何人写一行 `import asyncio`
# 就会把打包链路打死,还误导成「引入了第三方依赖」。
# 故优先用解释器自带的 sys.stdlib_module_names(3.10+),下面的集合只作 3.8/3.9 回退。
STDLIB_HINT = set(getattr(sys, "stdlib_module_names", ())) | {
    "abc", "argparse", "ast", "base64", "binascii", "bisect", "calendar", "cgi", "cmd",
    "collections", "concurrent", "configparser", "contextlib", "copy", "csv", "ctypes",
    "dataclasses", "datetime", "decimal", "difflib", "dis", "email", "enum", "errno",
    "filecmp", "fileinput", "fnmatch", "functools", "getpass", "glob", "gzip", "hashlib",
    "heapq", "hmac", "html", "http", "imaplib", "importlib", "inspect", "io", "ipaddress",
    "itertools", "json", "logging", "math", "mimetypes", "multiprocessing", "operator",
    "os", "pathlib", "pickle", "platform", "pprint", "queue", "random", "re", "secrets",
    "select", "shlex", "shutil", "signal", "smtplib", "socket", "sqlite3", "ssl", "stat",
    "string", "struct", "subprocess", "sys", "tarfile", "tempfile", "textwrap", "threading",
    "time", "timeit", "token", "tokenize", "traceback", "types", "typing", "unicodedata",
    "unittest", "urllib", "uuid", "warnings", "wave", "weakref", "webbrowser", "xml",
    "zipfile", "zlib", "__future__",
}

# ⚠️ 上面这份手维护清单只有 93 条,而标准库顶层模块有 300 个——实测漏收 120 个
#   (statistics / zoneinfo / tomllib / graphlib / array / locale / selectors /
#    termios / fcntl / pty / asyncio / codecs / sysconfig / tracemalloc …)。
#   漏收的后果不是漏报而是**误报 Critical**:一句合法的 `import statistics` 就会被判
#   第三方依赖,而 pack_skills.py 见 Critical 即中止打包 → 整条打包同步链被一个假阳性卡死。
#   Py3.10+ 用官方 sys.stdlib_module_names 作权威来源,3.8/3.9 回退到手维护清单。
_HAS_STDLIB_NAMES = hasattr(sys, "stdlib_module_names")
STDLIB_HINT = set(getattr(sys, "stdlib_module_names", ())) | STDLIB_HINT
# ⚠️ Py3.8/3.9 无 sys.stdlib_module_names,只能退回那份手维护清单(93 条、漏收 120 个)。
#    此时**不能再判 Critical** —— 一句合法的 `import statistics` 会被当第三方依赖,
#    而 pack_skills 见 Critical 即中止打包,整条打包同步链被假阳性卡死。
#    故在回退分支上降为 Important:信号保留、不阻断。
_DEP_LEVEL = "Critical" if _HAS_STDLIB_NAMES else "Important"


# ── 正则 ────────────────────────────────────────────────────────────────────
# 反引号或行内出现的 skill 内相对路径引用
REF_PATTERN = re.compile(r"`(references|assets|scripts)/([^`\s]+?)`")
CODE_FENCE = re.compile(r"```[\s\S]*?```")
# ⚠️ 后缀表必须覆盖「N 维度」的**全部自述语境**,⛔ 别只留最初那四个:
#    2026-09-16 实测漏面——`该文件包含 39 个维度（业务逻辑…`(后跟全角括号)、
#    `与 Quality Review Agent 39 维度的关系`、`与 Quality Review 39 维度的对应`
#    三种写法全部逃过本正则,于是一次维度升版漏改 4 处、其中一处**同一行内 39 与 40 并存**
#    (行首「包含 39 个维度」、行尾「40 维度质量检查」)而硬门全绿。
#    ⚠️ 括号那一支**刻意不写成裸 `[（(]`**:实测「这 7 个维度(8 / 11 / 17 …)」是**子集计数**、
#    不是自述总数,裸括号后缀会把它判成假红;故第二支必须由「包含/共/总计/合计」领起。
#    ⚠️ 仍**刻意不去掉后缀要求**:裸「N 维度」在正文里可以是别的意思(如引用他人清单长度),
#    宽到不需要后缀就会假红——本仓库的一贯取舍是「窄到只覆盖明确形态」。
DIM_COUNT = re.compile(
    r"(?<![\w.])(\d{1,2})\s*个?\s*维度(?:检查|质量检查|独立\s*Agent|体系|的关系|的对应)"
    r"|(?:包含|共|总计|合计)\s*(?:有\s*)?(\d{1,2})\s*个?\s*维度")
# 编号后允许字母后缀：「维度 2A / 2B」是同一维度的拆分子项，不算独立编号
CHECK_ITEM_TITLE = re.compile(r"^#{2,5}\s+检查项\s+(\d+)([A-Za-z]?)\s*[:：]\s*(.+?)\s*$", re.MULTILINE)
DIM_TITLE = re.compile(r"^#{2,5}\s*(?:维度|检查项)\s*(\d+)([A-Za-z]?)\s*[:：]", re.MULTILINE)
# 数字后紧跟 % 的不是编号引用（「每个维度 100%」是覆盖率，不是维度 100）。
# 负向类里必须带 \d：只写 (?![%％]) 会被回溯绕过——「维度 100%」中 \d+ 退到 "10"，
# 其后是 "0" 不是 %，前瞻通过，凭空造出「维度 10」的越界告警。
DIM_REF = re.compile(r"维度\s*(\d+)(?![\d%％])|检查项\s*(\d+)(?![\d%％])")
# 文档里用 <SKILL_DIR> 指代本 skill 安装目录（`python <SKILL_DIR>/scripts/check_x.py`）。
# 这类引用剥掉前缀后就是 skill 内相对路径，可以且应当校验存在性。
# ★路径段里必须允许 `<端>` / `{scheme}` 这类占位段整体进入捕获组：若只写 [\w./-]+，
#   `<SKILL_DIR>/references/driver-<端>.md` 会在 `<` 处截断成 `references/driver-`，
#   占位符特征随之丢失 → is_placeholder() 判不出来 → 凭空报「引用了不存在的文件」。
SKILL_DIR_REF = re.compile(
    r"<SKILL_DIR>/((?:scripts|references|assets)/(?:[\w./-]|<[^<>\s]*>|\{[^{}\s]*\})+)")
# 纯占位的文件名（示例命令里的 `scripts/xxx.py`），不参与存在性校验
DUMMY_STEMS = {"xxx", "yyy", "zzz", "foo", "bar", "name", "NN"}
# 跨 SKILL 引用。**不限定后接 scripts|references|assets**——`../other-skill/SKILL.md`
# 同样是跨 SKILL 依赖。误报风险由「名字必须命中真实 skill 名单」这道闸门兜住
# （见 check_independence），故路径部分可以放宽。
#
# ⚠️ **不要写成 `\.\./(<name>)/`**（2026-08-23 变异测试抓出的假绿灯）：那要求 skill 名
# **紧跟**在 `../` 之后，只覆盖 4 种真实写法里的 1 种，另外 3 种全部隐形——
#   · `../../skills/<other>/scripts/x.py`          ← **同插件内最自然的写法**
#   · `../../../<plugin>/skills/<other>/...`       ← 跨插件
#   · `plugins/<plugin>/skills/<other>/...`        ← 仓库根相对
# 「SKILL 独立性」是 CLAUDE.md 标 ⚠️ 的铁律，而注释还自称「路径部分不限」。
#
# 现在改成：先抓出**路径形态的 token**，再逐段比对 skill 名。为排除叙述性提及
# （「dev-logic-architect 的 `references/tech-stack-options.md`」这类协作说明是允许的），
# 要求该路径本身含 `../` 或 `skills/`——纯 `references/x.md` 不会被误判。
PATH_TOKEN_RE = re.compile(r"(?:\.{1,2}/|[\w.-]+/)+[\w.-]+")
# 裸文件名提及（`check_xxx.py`）。★以扩展名为锚 + 反向线性回扫，**不用 `[\w.\-]+\.(?:md|py|…)`**：
#   后者在「长串连续 word/点/连字符 且末尾不是目标扩展名」时会灾难性回溯（实测纯 word 串
#   2K 字符 0.014s / 32K 字符 3.6s，标准的 O(n²)）。skill 文档里一旦出现 base64 数据块、
#   压缩过的代码片段或超长分隔线，本硬门（现已接进 pack_skills 打包闸门）就会挂死。
BARE_FILE_EXT = re.compile(r"\.(?:md|py|mjs|cjs|js|json|sh)\b")
_NAME_EXTRA = "_.-"

# 含占位符的引用不参与存在性校验（`references/driver-<端>.md` 这类是变量写法）
PLACEHOLDER_CHARS = ("<", ">", "{", "}", "|", "*", "…")


def is_placeholder(rel: str) -> bool:
    return any(c in rel for c in PLACEHOLDER_CHARS) or Path(rel).stem in DUMMY_STEMS


def iter_bare_filenames(text: str):
    """线性扫出正文里的裸文件名（`check_xxx.py` / `driver-web.md`）。

    以扩展名为锚正向找，再从锚点向左吃掉连续的「word / . / - 」字符，
    全程 O(n)，不存在正则回溯放大。"""
    for m in BARE_FILE_EXT.finditer(text):
        i = m.start()
        while i > 0 and (text[i - 1].isalnum() or text[i - 1] in _NAME_EXTRA):
            i -= 1
        if i < m.start():
            yield text[i:m.end()]


def expand_placeholder_ref(skill: Path, rel: str, mentioned: Set[str]) -> None:
    """含占位段的引用（`assets/script-templates/<scheme>.js`）无从校验存在性，
    但它确实"引用"了那一批文件——把占位段当通配展开，避免整批被误报成孤儿。"""
    pat = re.sub(r"<[^>/]*>|\{[^}/]*\}", "*", rel)
    if pat == rel or "*" not in pat:
        return
    try:
        for hit in skill.glob(pat):
            if hit.is_file():
                mentioned.add(str(hit.relative_to(skill)).replace("\\", "/"))
                mentioned.add(hit.name)
    except (ValueError, OSError):
        pass


def safe_read(path: Path) -> Optional[str]:
    """读文件；断链符号链接 / 无读权限 / 目录占位 一律返回 None 而非炸栈。

    rglob 会把断链的 `*.md` 符号链接也列出来（模式匹配只看名字），
    直接 read_text 会抛 FileNotFoundError 让整轮检查带着 traceback 退出，
    与「有 Critical」同为退出码 1、无法区分。"""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, PermissionError, IsADirectoryError, OSError):
        return None


def strip_code_fences(text: str) -> str:
    return CODE_FENCE.sub("", text)


# 只剥「整行就是注释」的两种形态，⛔ 刻意不做通用词法注释剥离。
# Why 这么窄：本仓库自己的规范正文反复写过同一个坑 ——「`://` 正好命中 `:` + `//`」，
# 通用的行内 `//` 过滤会把含 URL 的行整行吞掉，方向是**假绿**（唯一会掩盖缺陷的一侧）。
# 而**真实的 import / require 语句永远不可能出现在一个以 `//` 或 `*` 开头的行上**，
# 故本函数不可能藏起任何真违规；它只消除「注释里写着别引 axios」这类假红 ——
# 这在本仓库尤其现实：这些文件的注释本来就在讲「不许引第三方包」这条规则。
# 块注释同样只认**行首**的 `/*` … `*/`，行尾追加的块注释不处理（属已知边界，方向是假红不是假绿）。
_LINE_COMMENT = re.compile(r"^[ \t]*//.*$", re.MULTILINE)
_BLOCK_COMMENT = re.compile(r"^[ \t]*/\*[\s\S]*?\*/[ \t]*$", re.MULTILINE)


def _blank_preserve(m: "re.Match") -> str:
    """把匹配段换成等长空白、换行原样保留。"""
    return re.sub(r"[^\n]", " ", m.group(0))


def strip_js_noise(text: str) -> str:
    """剥掉代码围栏与整行注释，供 Node 依赖扫描用（见上方 Why）。

    ⚠️ 必须**等长替换**而不是 sub("")：调用处的 `file:行号` 是拿 `m.start()`
    在**原文** text 上数换行得出的，缩短偏移会让行号偏小、失去可定位性
    （本仓库在检查 9 上踩过同一个坑，见 CLAUDE.md 检查 9 第 ② 条）。"""
    out = CODE_FENCE.sub(_blank_preserve, text)
    out = _BLOCK_COMMENT.sub(_blank_preserve, out)
    return _LINE_COMMENT.sub(_blank_preserve, out)


def find_repo_root(start: Path) -> Path:
    cur = start.resolve()
    for _ in range(10):
        if (cur / ".git").exists():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return start.resolve()


def discover_skills(root: Path) -> List[Path]:
    return sorted(p.parent for p in root.glob("plugins/*/skills/*/SKILL.md"))


def find_skill_md_gaps(root: Path) -> List[Dict]:
    """`plugins/*/skills/` 下有目录却没 SKILL.md —— 半成品 skill。

    这类目录对**所有**工具都是隐形的：本脚本以 SKILL.md 为发现条件会直接漏掉它，
    pack_skills.py 的 iter_skill_dirs 同样按 SKILL.md 过滤、打包时静默跳过。
    结果是「以为加进去了、其实从没被打包过」，只能靠这条仓库级扫描兜住。"""
    gaps = []
    for d in sorted(root.glob("plugins/*/skills/*")):
        if not d.is_dir() or d.name.startswith("."):
            continue
        if (d / "SKILL.md").exists():
            continue
        gaps.append({
            "skill": d.name, "plugin": d.parent.parent.name, "path": str(d), "docs": 0,
            "issues": [{"level": "Critical", "type": "missing_skill_md", "file": ".",
                        "msg": "该目录位于 skills/ 下却没有 SKILL.md —— "
                               "本脚本与 pack_skills.py 都会静默跳过它（永远不会被打包/同步）"}],
        })
    return gaps


# ── 插件 README 的「👥 目标人群」块字数机检 ──────────────────────
# ⚠️ CLAUDE.md 花整节定义了这条规约(每个 SKILL 一块、每块非空白字符 200~400)并附了统计脚本,
#    却**没做成机检** —— 与本文件其余「纯文字规约挡不住漏改 → 做成机检」的一贯论证不一致。
# ⚠️ 截断规则必须与 CLAUDE.md 的口径逐字一致:从 `**👥 目标人群` 那行起,到**下一个标题**或
#    **下一个加粗小节**(核心/功能/使用/快速/特性/典型/适用)之前为止。不截断会一路数到下一个
#    👥 块、把整节正文都算进去(实测同一份 README 不截断会得出 405~2388,与 200~400 完全不是
#    一回事)。字数 = 非空白字符数(中英文标点与 markdown 标记一并计入,只剔除空格与换行)。
AUDIENCE_START_RE = re.compile(r"\*\*👥 目标人群")
AUDIENCE_END_RE = re.compile(
    r"\n(#{1,6}\s|\*\*(?!👥)[^\n]{0,20}(核心|功能|使用|快速|特性|典型|适用))")
AUDIENCE_MIN, AUDIENCE_MAX = 200, 400


def check_audience_blocks(repo_root):
    """每个插件 README 的「👥 目标人群」块字数是否落在 200~400(Important,不影响 Critical)。"""
    issues = []
    for pj in sorted(repo_root.glob("plugins/*/.claude-plugin/plugin.json")):
        plugin = pj.parent.parent.name
        readme = pj.parent.parent / "README.md"
        text = safe_read(readme)
        if not text:
            continue
        blocks = re.split(r"\n(?=\*\*👥 目标人群)", text)[1:]
        for i, b in enumerate(blocks, 1):
            m = AUDIENCE_END_RE.search(b)
            seg = b[: m.start()] if m else b
            n = len(re.sub(r"\s", "", seg))
            if not (AUDIENCE_MIN <= n <= AUDIENCE_MAX):
                line = text[: text.find(b[:40])].count("\n") + 1
                issues.append({"level": "Important", "type": "audience_block_length",
                               "file": f"plugins/{plugin}/README.md:{line}",
                               "msg": f"第 {i} 个「👥 目标人群」块非空白字符数 {n}，"
                                      f"超出约定区间 {AUDIENCE_MIN}~{AUDIENCE_MAX}"
                                      f"(口径见 CLAUDE.md「插件 README 必标目标人群」)"})
    return issues


# 仓库级文档里的「N 维度」声明（根 README / .claude/CLAUDE.md）与各 SKILL.md 的权威值比对。
# ⚠️ **判据刻意窄到只认两种声明形态**，缘由是实测：宽判据（同一行里 skill 名 + 任意「N 维度」）
#    全仓报 6 条**全部是假红** —— ① CLAUDE.md 的历史叙述「…当时 30 维度不变、作核心原则 16 子项」
#    是在讲改动史，不是声明当前值；② auto-test-runner 那一行提到了上游 `dev-manual-testcase` 的
#    名字，于是本行自己正确的「8 维度」被拿去和 dev-manual-testcase 的 20 比。
#    按 CLAUDE.md「新判据宁可窄到只覆盖一种明确形态」的既有告诫，收窄为：
#      形态 A（CLAUDE.md 表格行）：行首恰为 `| **<skill>** |`，取该行 `| N 维度<br>` / `| N 维度 |` 单元格；
#      形态 B（README 声明句）：`**<skill>** … （**N 维度**）`（全角括号 + 加粗，同一行内 120 字内）。
#    收窄后全仓 0 假红；变异测试（把根 README 的 9 维度改回 8）可抓。
#    **漏报方向是安全的**：写成别的形态只是查不到，不会误拦合规文档。
DIM_ROW = re.compile(r"^\|\s*\*\*([a-z0-9-]+)\*\*\s*\|")
DIM_CELL = re.compile(r"\|\s*(\d{1,2})\s*维度\s*(?:<br>|\|)")
DIM_README = re.compile(r"\*\*([a-z0-9-]+)\*\*[^|\n]{0,120}?（\*\*(\d{1,2})\s*维度\*\*）")
DIM_DOCS = ("README.md", ".claude/CLAUDE.md")
# 插件 README 里的形态是「**N 维度检查：**」,归属靠上方最近的 `### <序号>. <skill-name>` 标题判定
PLUGIN_README_SKILL_HEADING = re.compile(r"^#{2,4}\s*(?:\d+[.、]\s*)?([a-z0-9-]+)\s*$")


def check_dimension_declarations(root: Path) -> List[Dict]:
    """检查：仓库级文档里的维度数声明与各 SKILL.md 的权威值是否一致。

    缘起：维度数改动要同步 SKILL.md / checklist / flow-qr-dispatch / 两份 README / CLAUDE.md
    六七处，而检查 3 只在 **skill 目录内**比对，**看不见根 README 与 CLAUDE.md**。
    实测该缝里连续两轮各漏掉一处陈旧维度数（且 CHANGELOG 都声称「已同步」）。
    """
    issues: List[Dict] = []
    auth: Dict[str, int] = {}
    for md in sorted(root.glob("plugins/*/skills/*/SKILL.md")):
        text = safe_read(md)
        if text is None:
            continue
        counts = [int(m.group(1) or m.group(2)) for m in DIM_COUNT.finditer(text)]
        if counts:
            auth[md.parent.name] = max(set(counts), key=counts.count)
    if not auth:
        return issues
    for doc in DIM_DOCS:
        p = root / doc
        if not p.is_file():
            continue
        text = safe_read(p)
        if text is None:
            issues.append({"level": "Important", "type": "version_source_unreadable",
                           "file": doc, "msg": f"{doc} 不可读，维度数声明未参与比对"})
            continue
        for i, line in enumerate(text.split("\n"), 1):
            m = DIM_ROW.match(line)
            if m and m.group(1) in auth:
                want = auth[m.group(1)]
                for c in DIM_CELL.finditer(line):
                    if int(c.group(1)) != want:
                        issues.append({
                            "level": "Important", "type": "dim_count_inconsistent",
                            "file": f"{doc}:{i}",
                            "msg": f"{m.group(1)} 声称 {c.group(1)} 维度，"
                                   f"但其 SKILL.md 主推 {want} 维度",
                        })
            for r in DIM_README.finditer(line):
                if r.group(1) in auth and int(r.group(2)) != auth[r.group(1)]:
                    issues.append({
                        "level": "Important", "type": "dim_count_inconsistent",
                        "file": f"{doc}:{i}",
                        "msg": f"{r.group(1)} 声称 {r.group(2)} 维度，"
                               f"但其 SKILL.md 主推 {auth[r.group(1)]} 维度",
                    })

    # ── 缺口 ①：插件 README（`**N 维度检查：**`，归属看上方最近的 skill 名标题）──
    # 缘起：维度数改动的漏改连续三轮都落在「机检看不见的区域」。分片范式把大量内容搬出
    # SKILL.md 之后，检查边界没跟着扩，于是插件 README 与 references/flow-*.md 两片区域无人看守。
    for pr in sorted(root.glob("plugins/*/README.md")):
        text = safe_read(pr)
        if text is None:
            continue
        rel = str(pr.relative_to(root))
        cur = None
        for i, line in enumerate(text.split("\n"), 1):
            h = PLUGIN_README_SKILL_HEADING.match(line.strip())
            if h and h.group(1) in auth:
                cur = h.group(1)
            elif line.startswith("#"):
                m2 = re.match(r"^#{2,4}\s*(?:\d+[.、]\s*)?([a-z0-9-]+)", line.strip())
                if m2 and m2.group(1) in auth:
                    cur = m2.group(1)
            if cur is None:
                continue
            for c in DIM_COUNT.finditer(line):
                _cv = c.group(1) or c.group(2)
                if int(_cv) != auth[cur]:
                    issues.append({
                        "level": "Important", "type": "dim_count_inconsistent",
                        "file": f"{rel}:{i}",
                        "msg": f"{cur} 声称 {_cv} 维度，但其 SKILL.md 主推 {auth[cur]} 维度",
                    })

    # ── 缺口 ②：skill 自己的 references/ 分片（flow-*.md 等）──
    for md in sorted(root.glob("plugins/*/skills/*/references/*.md")):
        skill = md.parent.parent.name
        if skill not in auth:
            continue
        text = safe_read(md)
        if text is None:
            continue
        rel = str(md.relative_to(root))
        for i, line in enumerate(text.split("\n"), 1):
            for c in DIM_COUNT.finditer(line):
                _cv = c.group(1) or c.group(2)
                if int(_cv) != auth[skill]:
                    issues.append({
                        "level": "Important", "type": "dim_count_inconsistent",
                        "file": f"{rel}:{i}",
                        "msg": f"{skill} 分片声称 {_cv} 维度，"
                               f"但其 SKILL.md 主推 {auth[skill]} 维度",
                    })
    return issues


def check_version_consistency(root: Path) -> List[Dict]:
    """插件版本号在四处双写，任一处漏改就漂移 —— 本轮审计即抓到两处。

    单一信源是 `plugins/<插件>/.claude-plugin/plugin.json` 的 version；
    `.claude-plugin/marketplace.json`、根 README、插件 README 都是副本。
    纯文字规约（README 里写着「以 plugin.json 为准」）挡不住漏改，故做成机检。
    """
    issues: List[Dict] = []
    mp = root / ".claude-plugin" / "marketplace.json"
    market: Dict = {}
    market_src: Dict = {}
    if mp.exists():
        try:
            entries = json.loads(mp.read_text(encoding="utf-8")).get("plugins", [])
            market = {p.get("name"): p.get("version") for p in entries}
            market_src = {p.get("name"): p.get("source") for p in entries}
        except (ValueError, OSError):
            issues.append({"level": "Important", "type": "version_source_unreadable",
                           "file": "marketplace.json", "msg": "无法解析，跳过版本一致性比对"})
    root_readme = safe_read(root / "README.md") or ""

    # ⚠️ **反向**校验:marketplace 登记了、但插件目录不存在(或 source 路径指错)。
    #    与 plugin_not_in_marketplace 正好对称——那条查「有目录没登记」,本条查「有登记没目录」。
    #    早期只做正向遍历 plugins/*/plugin.json,幽灵条目**零输出**:
    #    用户 /plugin install <幽灵>@znhu-skillhub 会失败,而仓库没有任何告警。
    # ⚠️ key 必须过 str():条目缺 name 时 key 为 None,裸 sorted 抛
    #    TypeError('<' not supported between str and NoneType) —— 整个硬门崩栈、
    #    --json 的 stdout 变空(违反稳定契约)、exit=1 被 pack_skills 当成「有 Critical」
    #    中止打包,而它只回显 stdout、丢掉 stderr → 使用者看到的是**零诊断的中止**。
    for name, src in sorted(market_src.items(), key=lambda kv: str(kv[0])):
        if not name:
            issues.append({"level": "Critical", "type": "marketplace_entry_invalid",
                           "file": ".claude-plugin/marketplace.json",
                           "msg": "存在缺 name 字段的 plugins[] 条目 —— 该条目对市场不可用"})
            continue
        if not isinstance(src, str) or not src.strip():
            # source 缺失,或 {"source":"github",...} 这类**远程 source** 对象形态:
            # 本地目录校验不适用,不判死,但要让人知道这条没被校验到。
            issues.append({"level": "Important", "type": "marketplace_source_unchecked",
                           "file": ".claude-plugin/marketplace.json",
                           "msg": f"{name}: source 缺失或非本地路径形态"
                                  f"({src if src else '(缺)'}) —— 跳过本地目录校验,请人工确认"})
            continue
        if src.startswith("/") or src.startswith("~"):
            # ⚠️ 勿用 lstrip("./") 处理绝对路径:它会把前导 `/` 一并剥掉,
            #    绝对路径被当相对路径拼到 root 下 → 必然找不到 → 假 Critical。
            issues.append({"level": "Important", "type": "marketplace_source_unchecked",
                           "file": ".claude-plugin/marketplace.json",
                           "msg": f"{name}: source 是绝对路径「{src}」—— 跳过校验"
                                  f"(marketplace 的 source 应为相对仓库根的 ./plugins/xxx)"})
            continue
        target = root / src[2:] if src.startswith("./") else root / src
        pj_path = target / ".claude-plugin" / "plugin.json"
        if not pj_path.is_file():
            issues.append({"level": "Critical", "type": "marketplace_ghost_plugin",
                           "file": ".claude-plugin/marketplace.json",
                           "msg": f"{name}: marketplace 登记了它,但 source「{src}」下"
                                  f"找不到 .claude-plugin/plugin.json —— "
                                  f"用户 /plugin install {name} 会失败"})
            continue
        # source 指向的插件必须**就是**该条目本身,否则用户会装错插件
        try:
            real = str(json.loads(pj_path.read_text(encoding="utf-8")).get("name") or "")
        except (ValueError, OSError):
            real = ""
        if real and real != name:
            issues.append({"level": "Critical", "type": "marketplace_source_mismatch",
                           "file": ".claude-plugin/marketplace.json",
                           "msg": f"{name}: source「{src}」指向的插件实际叫「{real}」 —— "
                                  f"用户 /plugin install {name} 会装成 {real}"})

    for pj in sorted(root.glob("plugins/*/.claude-plugin/plugin.json")):
        plugin = pj.parent.parent.name
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            issues.append({"level": "Critical", "type": "plugin_json_unreadable",
                           "file": f"plugins/{plugin}/.claude-plugin/plugin.json",
                           "msg": "无法解析"})
            continue
        ver = str(data.get("version") or "").strip()
        if not ver:
            issues.append({"level": "Important", "type": "plugin_version_missing",
                           "file": f"plugins/{plugin}/.claude-plugin/plugin.json",
                           "msg": "缺 version 字段，无法做一致性比对"})
            continue
        if plugin not in market:
            issues.append({"level": "Critical", "type": "plugin_not_in_marketplace",
                           "file": ".claude-plugin/marketplace.json",
                           "msg": f"{plugin}: 插件目录存在但 marketplace.json 未登记 —— "
                                  f"用户 /plugin install 装不到它，整个插件对市场不可见"})
        elif str(market[plugin]).strip() != ver:
            issues.append({"level": "Critical", "type": "version_mismatch",
                           "file": ".claude-plugin/marketplace.json",
                           "msg": f"{plugin}: marketplace 写 {market[plugin]}，"
                                  f"plugin.json（单一信源）是 {ver}"})
        # ── skill 级版本一致性 ────────────────────────────────────
        # ⚠️ 只查插件版本是不够的:`plugin.json` 的 `skills[].version` 同样被两份 README
        #    抄录,而它**零机检** —— 实测 api-studio-share 从 2.7.0 连跳 2.8.1 后,
        #    两份 README 仍停在 2.8.0,与上一轮刚修过的插件级漂移是同一种复发。
        for sk in (data.get("skills") or []):
            sname = str(sk.get("name") or "").strip()
            sver = str(sk.get("version") or "").strip()
            if sname and not sver:
                # 缺 version 时下方所有比对都会被跳过 —— frontmatter 写什么都不报(审计实测假绿)
                issues.append({"level": "Important", "type": "skill_version_missing",
                               "file": f"plugins/{plugin}/.claude-plugin/plugin.json",
                               "msg": f"{sname}: skills[] 缺 version(skill 版本单一信源),无法做一致性比对"})
            if not sname or not sver:
                continue
            # SKILL.md frontmatter 若也写了 version,它就是第三处副本,必须与 skills[] 一致
            # (2026-10-25 审计:panshi frontmatter 停在 1.0.0、无任何机检,等于无效信息)
            fm = safe_read(pj.parent.parent / "skills" / sname / "SKILL.md") or ""
            fm_m = re.match(r"^---\s*\n(.*?)\n---", fm, re.S)
            # 顶层与嵌套(如 metadata:\n  version:)两种写法都认 —— 只认顶层时嵌套写法零命中(审计实测)
            fv = re.search(r"^\s*version:\s*['\"]?([^'\"\s]+)", fm_m.group(1), re.M) if fm_m else None
            if fv and fv.group(1) != sver:
                issues.append({"level": "Important", "type": "skill_frontmatter_version_mismatch",
                               "file": f"plugins/{plugin}/skills/{sname}/SKILL.md:1",
                               "msg": f"{sname}: frontmatter version 写 {fv.group(1)},"
                                      f"plugin.json 的 skills[](单一信源)是 {sver}"})
            for label, text in (("README.md", root_readme),
                                (f"plugins/{plugin}/README.md",
                                 safe_read(pj.parent.parent / "README.md") or "")):
                for m in version_decl_re(sname).finditer(text):
                    if m.group(1) != sver:
                        line = text[: m.start()].count("\n") + 1
                        issues.append({"level": "Important", "type": "skill_version_mismatch",
                                       "file": f"{label}:{line}",
                                       "msg": f"{sname}: 此处写 {m.group(1)}，"
                                              f"plugin.json 的 skills[] 是 {sver}"})

        # ── skills[] ⟷ 磁盘 skill 目录 双向校验 ──────────────────
        # ⚠️ 此前 `skills[]` 只被用来比对两份 README 的版本声明,**从不反查它与磁盘是否一致**:
        #    目录有而数组无(漏登记)、数组有而目录无(幽灵登记),两向都全程静默。
        #    而 CLAUDE.md 恰恰用文字规定了这条(「新增 skill 时若不同步这个数组…要么补齐,
        #    要么整段不写,不要写一半」)——`version_mismatch` 那条机检的立论就是
        #    「纯文字规约挡不住漏改」,同一论证在这里同样成立。
        #    ⚠️ 整段不写 `skills[]` 是**允许**的(CLAUDE.md 明说「要么整段不写」),
        #    故只在数组非空时才做双向比对,避免把合法的「不写」判成漏登记。
        declared_skills = {str(sk.get("name") or "").strip()
                           for sk in (data.get("skills") or []) if sk.get("name")}
        if declared_skills:
            on_disk = {d.name for d in (pj.parent.parent / "skills").iterdir()
                       if d.is_dir() and (d / "SKILL.md").is_file()} \
                if (pj.parent.parent / "skills").is_dir() else set()
            for miss in sorted(on_disk - declared_skills):
                issues.append({"level": "Important", "type": "skill_not_in_plugin_json",
                               "file": f"plugins/{plugin}/.claude-plugin/plugin.json",
                               "msg": f"skill `{miss}` 在磁盘上存在,但未登记进 plugin.json 的 skills[]"
                                      f"(版本与描述漏登记;要么补齐,要么整段不写 skills[])"})
            for ghost in sorted(declared_skills - on_disk):
                issues.append({"level": "Important", "type": "plugin_json_ghost_skill",
                               "file": f"plugins/{plugin}/.claude-plugin/plugin.json",
                               "msg": f"skills[] 登记了 `{ghost}`,但磁盘上没有对应的 "
                                      f"plugins/{plugin}/skills/{ghost}/SKILL.md(幽灵登记)"})

        # README 副本：只比对**声明形态**的版本号，没写不算问题。
        # 刻意不做宽泛匹配 —— README 里天然会出现历史版本（「1.0.0 之前不含 X」）、
        # 他物版本（「skill ux-logic-extractor v2.3.0」）、参见式引用（「详见 v0.9.1」），
        # 宽松正则会把这些全判成漂移；Important 级噪声一旦常驻，硬门就会被整体无视。
        for label, text in (("README.md", root_readme),
                            (f"plugins/{plugin}/README.md",
                             safe_read(pj.parent.parent / "README.md") or "")):
            for m in version_decl_re(plugin).finditer(text):
                if m.group(1) != ver:
                    line = text[: m.start()].count("\n") + 1
                    issues.append({"level": "Important", "type": "version_mismatch",
                                   "file": f"{label}:{line}",
                                   "msg": f"{plugin}: 此处写 {m.group(1)}，"
                                          f"plugin.json（单一信源）是 {ver}"})
    return issues


# ── 各类检查 ────────────────────────────────────────────────────────────────
def check_references(skill: Path, docs: List[Path], other_names: Set[str]) -> Tuple[List[Dict], Set[str], str]:
    """检查 1：引用完整性。返回 (问题列表, 被提及过的相对路径与文件名集合, 全部文档正文)。

    孤儿判定用「提及即算」的宽口径：文档里经常只写 `check_xxx.py` 而不写全路径，
    严格按 `scripts/check_xxx.py` 匹配会把一大批正常文件误判成孤儿。
    另返回全部文档正文拼串，供孤儿判定做「正则表达不出的文件名」逐字兜底
    （全角括号 / 空格 / 破折号的中文文件名，`[\\w.\\-]+\\.md` 结构上匹配不到）。
    """
    issues: List[Dict] = []
    mentioned: Set[str] = set()
    blob: List[str] = []
    for doc in docs:
        text = safe_read(doc)
        if text is None:
            issues.append({
                "level": "Important", "type": "unreadable_file",
                "file": str(doc.relative_to(skill)),
                "msg": "文件无法读取（断链符号链接 / 无读权限），已跳过其内容检查",
            })
            continue
        blob.append(text)
        # 宽口径：任何形如 xxx.md / xxx.py / xxx.mjs 的裸文件名提及都计入
        mentioned.update(iter_bare_filenames(text))
        # `<SKILL_DIR>/scripts/check_x.py` —— 剥掉安装目录占位后就是 skill 内真实相对路径。
        # 这是文档里「跑本 skill 自带脚本」的主要写法（全仓 180+ 处），
        # 若只按 REF_PATTERN 走会因含 `<>` 被当占位符整体跳过，脚本改名后无人发现。
        for m in SKILL_DIR_REF.finditer(text):
            rel = m.group(1).rstrip(".,;:）)")
            mentioned.add(rel)
            mentioned.add(Path(rel).name)
            if is_placeholder(rel):
                expand_placeholder_ref(skill, rel, mentioned)
                continue
            if (skill / rel).exists():
                continue
            line = text[: m.start()].count("\n") + 1
            issues.append({
                "level": "Critical", "type": "missing_reference",
                "file": f"{doc.relative_to(skill)}:{line}",
                "msg": f"引用了不存在的文件：<SKILL_DIR>/{rel}",
            })
        for m in REF_PATTERN.finditer(text):
            rel = f"{m.group(1)}/{m.group(2)}".rstrip(".,;:）)")
            mentioned.add(rel)
            if is_placeholder(rel):
                expand_placeholder_ref(skill, rel, mentioned)
                continue
            # 存在性校验只对 references/*.md 生效。
            # 文档类 SKILL 大量提到「目标项目」的 scripts/、assets/ 路径（脚本模板、测试数据、
            # 候选目录清单），那些**本就不该存在于 skill 内**，一并校验会全是误报。
            if m.group(1) != "references" or not rel.endswith(".md"):
                continue
            # 正文点名了别的 skill（如「dev-logic-architect 的 references/tech-stack-options.md」）
            # 属正常协作说明，指的是对方的文件，跳过。
            ctx = text[max(0, m.start() - 80): m.start()]
            if any(o in ctx for o in other_names):
                continue
            if not (skill / rel).exists():
                line = text[: m.start()].count("\n") + 1
                issues.append({
                    "level": "Critical", "type": "missing_reference",
                    "file": f"{doc.relative_to(skill)}:{line}",
                    "msg": f"引用了不存在的文件：{rel}",
                })
        issues.extend(_check_relative_links(skill, doc, text))
    return issues, mentioned, "\n".join(blob)


# markdown 链接 `[文本](路径)`；只取路径部分，锚点与 title 另行剥除。
MD_LINK_RE = re.compile(r"\[[^\]\n]*\]\(\s*([^)\s]+)")


def _check_relative_links(skill: Path, doc: Path, text: str) -> List[Dict]:
    """检查 1 的补充：markdown 相对链接必须按**文档自身所在目录**解析。

    ⚠️ 这是上面两个循环结构上看不见的盲区（2026-08-23 补）：它们把引用剥成
    「相对 skill 根的路径」或「裸文件名」再验存在性，于是 `references/a.md` 里写
    `](./references/b.md)`——正确写法是 `](./b.md)`——会被剥成 `references/b.md`，
    对着 skill 根一验：存在，放行。而读者点开得到的是 `references/references/b.md`，
    404。实测 dev-manual-testcase 有 10 处这种断链，且命中的恰是两份「单一信源」
    文档（test-design-methodology.md / chrome-devtools-mcp-setup.md），
    六类检查一条都没报出来。

    ⚠️ 判据刻意**只认「目录段重复」这一个形态**，不做通用的「链接解析不到就报」——
    后者实测在本仓库是一场灾难：文档类 SKILL 的正文里全是**示例链接**，演示生成物该长
    什么样，指向的是目标项目路径（`../docs/design/detail/V1.0/01_接口设计.md`、
    `../prd/工单管理.md`、占位的 `xxx.md`）。它们从 `references/` 用 `../` 出去正好落在
    skill 根，**没有逃出 skill 目录**，任何「逃出即跳过」的护栏都挡不住，一跑几十条假红。

    故收窄为三个条件同时成立才报，此时结论无歧义、且直接给出改法：
      ① 路径首段 == 本文档所在目录名（references / scripts / assets）；
      ② 按本文档所在目录解析后**不存在**；
      ③ **去掉首段后存在** —— 证明作者想引的就是同目录下那个文件，只是多写了一层。
    """
    issues: List[Dict] = []
    parent_name = doc.parent.name
    if parent_name not in STANDARD_DIRS:
        return issues
    for m in MD_LINK_RE.finditer(text):
        raw = m.group(1).strip()
        if raw.startswith(("http://", "https://", "mailto:", "#")) or "<" in raw:
            continue
        rel = raw.split("#", 1)[0].strip().lstrip("./")
        parts = rel.split("/")
        if len(parts) < 2 or parts[0] != parent_name:
            continue
        if (doc.parent / rel).exists():
            continue
        fixed = "/".join(parts[1:])
        if not (doc.parent / fixed).exists():
            continue
        line = text[: m.start()].count("\n") + 1
        issues.append({
            "level": "Critical", "type": "broken_relative_link",
            "file": f"{doc.relative_to(skill)}:{line}",
            "msg": f"相对链接多写了一层目录：`{raw}` 在 {parent_name}/ 内会解析成 "
                   f"{parent_name}/{rel}（不存在）；应为 `./{fixed}`",
        })
    return issues


def check_orphans(skill: Path, mentioned: Set[str], blob: str = "") -> List[Dict]:
    """检查 2：孤儿文件。任何 .md 提到（全路径或裸文件名）即算被引用。

    裸文件名走的是 `[\\w.\\-]+\\.(md|py|…)` 正则，**结构上表达不出**含全角括号 /
    空格 / 破折号的中文文件名，也认不出「引用时省略了 .md 后缀」的写法
    （`style-dna.md` 里的「政务云管理系统功能规格说明书V1.5.7 — 完整功能规格说明书」）。
    故对这两类再做一次逐字兜底：文件名或文件名主干在正文里逐字出现即算被引用。
    主干兜底限长度 ≥ 8，防 `run` / `checks` 这类短名满篇乱撞。"""
    issues: List[Dict] = []
    for sub in ("references", "assets", "scripts"):
        d = skill / sub
        if not d.exists():
            continue
        for f in sorted(d.rglob("*")):
            if not f.is_file():
                continue
            if f.name.startswith(".") or "__pycache__" in f.parts:
                continue
            # 凭据/本地态文件不参与孤儿判定
            if f.name in ("config.json", ".watch-snapshot.json") or f.name.startswith("auth."):
                continue
            rel = str(f.relative_to(skill)).replace("\\", "/")
            if rel in mentioned or f.name in mentioned:
                continue
            if blob and (f.name in blob or (len(f.stem) >= 8 and f.stem in blob)):
                continue
            # 包内模块（被同目录脚本 import）不算孤儿
            if f.suffix == ".py" and f.parent != skill / "scripts":
                continue
            issues.append({
                "level": "Info", "type": "orphan_file", "file": rel,
                "msg": "未被本 skill 任何 .md 提及（可能是孤儿，也可能是被脚本内部调用的资源）",
            })
    return issues


def check_dimensions(skill: Path, all_names: Set[str]) -> List[Dict]:
    """检查 3：维度编号一致性。"""
    issues: List[Dict] = []
    skill_md = skill / "SKILL.md"
    checklist = skill / "references" / "quality-review-checklist.md"
    skill_text = safe_read(skill_md)
    if skill_text is None:
        return [{"level": "Critical", "type": "unreadable_file", "file": "SKILL.md",
                 "msg": "SKILL.md 无法读取，维度检查整体跳过"}]

    counts = [int(m.group(1) or m.group(2)) for m in DIM_COUNT.finditer(skill_text)]
    if len(set(counts)) > 1:
        issues.append({
            "level": "Critical", "type": "dim_count_inconsistent", "file": "SKILL.md",
            "msg": f"SKILL.md 内出现多种维度计数：{sorted(set(counts))}（须全篇同一口径）",
        })

    ctext = safe_read(checklist) if checklist.exists() else None
    if ctext is not None:
        # 两种承载写法都认：`#### 检查项 N:`（ux/architect/planner）与
        # `### 维度 N:`（dev-manual-testcase）。只认前者会把后者误判成「一个维度都没有」。
        # 按匹配起始位置去重——同一行「#### 检查项 1:」两个正则都会命中，不去重会把每个编号数两遍。
        by_pos = {}
        for pat in (CHECK_ITEM_TITLE, DIM_TITLE):
            for m in pat.finditer(ctext):
                by_pos.setdefault(m.start(), m.group(1) + m.group(2))
        labels = list(by_pos.values())
        nums = sorted({int(x[:-1]) if x[-1].isalpha() else int(x) for x in labels})
        ccounts = [int(m.group(1) or m.group(2)) for m in DIM_COUNT.finditer(ctext)]
        source = "references/quality-review-checklist.md"
        if len(set(ccounts)) > 1:
            issues.append({
                "level": "Critical", "type": "dim_count_inconsistent", "file": source,
                "msg": f"checklist 内出现多种维度计数：{sorted(set(ccounts))}",
            })
        if counts and ccounts:
            a = max(set(counts), key=counts.count)
            b = max(set(ccounts), key=ccounts.count)
            if a != b:
                issues.append({
                    "level": "Critical", "type": "skill_vs_checklist_mismatch", "file": source,
                    "msg": f"SKILL.md 主推 {a} 维度，checklist 主推 {b} 维度",
                })
    else:
        # 检查清单自含于 SKILL.md（如 code-verification-loop）：回落到自身标题
        labels = [m.group(1) + m.group(2) for m in DIM_TITLE.finditer(skill_text)]
        nums = sorted({int(m.group(1)) for m in DIM_TITLE.finditer(skill_text)})
        source = "SKILL.md（检查清单自含）"

    if nums:
        expected = set(range(1, max(nums) + 1))
        missing = sorted(expected - set(nums))
        dup = sorted({x for x in labels if labels.count(x) > 1})
        # ⚠️ 2026-09-10 审计补:自述维度数 ⟷ 实际枚举条数。
        # 此前本检查只比「两个**自述**数字」(SKILL.md 的 N vs checklist 的 N),
        # 从不拿自述数字对实际标题条数,于是**在末尾增删一个维度**时:
        # 编号仍连续(不触发 gap)、不重复(不触发 dup)、两处自述仍互相一致
        # (不触发 skill_vs_checklist_mismatch) —— 零信号。这正是检查 9
        # (count_claim_mismatch,守「N 条核心原则」)要消灭的同一种腐化,
        # 维度侧一直缺这一半。失效方向是**假绿**。
        # 判据取 max(nums) 而非 len(nums):
        #   · 「维度 0」这类显式声明「不计入」的前置项不在 1..max 区间内,自动不计;
        #   · 「2A/2B」拆分子项在 nums 里已按同一个 2 去重。
        #   两条都是本仓库真实存在的形态,用 len() 会当场假红(cvl 实测 len=15/max=14)。
        # 编号不连续时不报本项 —— 那时 max 不代表条数,先修 dim_numbers_gap。
        # 严重度对齐检查 9 的 count_claim_mismatch(Important):它是**自述过期**,
        # 不是产物缺项,判 Critical 会连带堵死 pack_skills.py 的打包闸门。
        if counts and not missing:
            declared = max(set(counts), key=counts.count)
            if declared != max(nums):
                issues.append({
                    "level": "Important", "type": "dim_count_vs_inventory_mismatch",
                    "file": "SKILL.md",
                    "msg": f"自称「{declared} 维度」，但 {source} 实际枚举到维度 "
                           f"{max(nums)}（编号 1~{max(nums)}）——自述与清单已漂移，"
                           f"改维度数须同步「SKILL.md 自述 / checklist 自述 / 逐维度标题」三处",
                })
        if missing:
            issues.append({
                "level": "Critical", "type": "dim_numbers_gap", "file": source,
                "msg": f"检查项编号不连续，缺失：{missing}",
            })
        if dup:
            issues.append({
                "level": "Critical", "type": "dim_numbers_duplicate", "file": source,
                "msg": f"检查项编号重复：{dup}",
            })
        # SKILL.md 引用的维度号越界（典型：从别的 skill 串过来的陈旧交叉引用）。
        # 但正文里显式点名了别的 skill（如「对应 dev-logic-architect 维度 30」）属正常协作说明，跳过。
        clean = strip_code_fences(skill_text)
        others = all_names - {skill.name}
        refs = []
        for m in DIM_REF.finditer(clean):
            n = m.group(1) or m.group(2)
            if not n:
                continue
            ctx = clean[max(0, m.start() - 60): m.start()]
            if any(o in ctx for o in others):
                continue
            refs.append(int(n))
        stale = sorted({n for n in refs if n > max(nums)})
        if stale:
            issues.append({
                "level": "Important", "type": "dim_ref_out_of_range", "file": "SKILL.md",
                "msg": f"引用的维度/检查项编号超出范围（最大 {max(nums)}）：{stale}",
            })
    elif counts:
        issues.append({
            "level": "Important", "type": "dim_inventory_missing", "file": "SKILL.md",
            "msg": f"声称 {max(set(counts), key=counts.count)} 维度，但既无 checklist 检查项标题、"
                   f"SKILL.md 内也没有「### 维度 N:」标题，无法机检逐维度是否齐全",
        })
    return issues


CONSTRAINT_HEADING = re.compile(r"^#{2,6}\s*约束\s*(\d+)\s*[:：]\s*(.+?)\s*$")
CONSTRAINT_ITEM = re.compile(r"^(\d+)\.\s+\*\*(.+?)\*\*")
CONSTRAINT_SECTION = re.compile(r"^#{1,6}\s*约束\s*$")
CONSTRAINT_REF = re.compile(r"约束\s*(\d+)(?![\d%％])")
# 标题里用来切关键词的分隔符:「事实字段可溯源、禁模板默认」→ 两个词任一出现即算带了标题。
_TITLE_SPLIT = re.compile(r"[、，,/·\s]+")


def _constraint_inventory(skill_text: str) -> dict:
    """从 SKILL.md 解析「约束 N → 标题」清单，两种承载写法都认。

    形态 A(推荐，可数标题)：`### 约束 N：<标题>`
    形态 B(历史，有序列表)：`## 约束` 章节下的 `N. **<标题>** — …`
    两种都不存在 → 返回空字典，本检查整体跳过(该 skill 没有约束章节)。
    """
    inv, in_section = {}, False
    for line in skill_text.splitlines():
        m = CONSTRAINT_HEADING.match(line)
        if m:
            inv[int(m.group(1))] = m.group(2)
            continue
        if CONSTRAINT_SECTION.match(line):
            in_section = True
            continue
        if in_section and re.match(r"^#{1,6}\s", line):
            in_section = False
        if in_section:
            m = CONSTRAINT_ITEM.match(line)
            if m:
                inv.setdefault(int(m.group(1)), m.group(2))
    return inv


# ── 检查 9：自称计数对账（「N 条核心原则」⟷ 实际枚举条数）──────────────────
# 缘起（2026-09-05 上游反馈）：dev-logic-architect 的 SKILL.md 两处自称「27 条核心原则」，
# 而结论速查实际列到 28——引用 25/26/27/28 的下游 caller 全部正确，说明不是实现缺项，
# **是自述过期**。这类「文档自称计数」在被大量 caller 引用时必然腐化：加一条原则要改
# 枚举、改骨架自述、改分片索引表三处，漏一处没有任何信号。
# 检查 3 已经守住了「N 维度」，本项把同一条纪律推到「N 条核心原则」。
#
# ⚠️ 判据刻意窄，只认两种**承载形态**，别放宽成「正文里任意 N 条」：
#   形态 A（架构 SKILL）：`## 核心原则…` 章节下的有序列表 `N. **<标题>** — …`
#   形态 B（planner）    ：同章节下的表格行 `| **N** | **<标题>** | …`（编号从 0 起）
# 章节内一条都没解析到 → 整项跳过（该 skill 没有可数的核心原则清单），不报“0 条”。
PRINCIPLE_SECTION = re.compile(r"^#{2,4}\s*核心原则")
PRINCIPLE_ITEM = re.compile(r"^(\d{1,2})\.\s+\*\*")
PRINCIPLE_ROW = re.compile(r"^\|\s*\*\*(\d{1,2})\*\*")
# 两种声明写法：「28 条核心原则」与「核心原则(28 条 · …)」。
# ⚠️ 第一分支刻意把可选的「第」一并吃进 group(1) 交给调用方剔除，**不要**改成 `(?<!第)` 负向后顾：
#    中文里「第 22 条核心原则」的「第」与数字之间可有 0~n 个空白，定宽后顾覆盖不全，
#    而这类**序数引用**（引的是别人的第 N 条，不是在声明自己共有几条）实测就是本项最容易踩的假红。
# ⚠️ 第二分支的 `[^\s(（]{0,4}` 不是可有可无的宽松位——分片文件的标题惯例是
#    「核心原则**详规**(28 条 · Why / 判据全文 / 正反例)」，中间夹一个词。首版没有它，
#    结果同一次改动里 SKILL.md 的 27→28 改了、`core-principles.md` 的标题还停在 27，
#    **本项一条都没报**（实测）。这正是本项要守的那种失效，别把它收窄回去。
PRINCIPLE_CLAIM = re.compile(
    r"(第\s*)?(\d{1,2})\s*条核心原则"
    r"|核心原则[^\s(（]{0,4}\s*[(（]\s*(\d{1,2})\s*条")

# ── 「N 条约束」同族核查(2026-09-10 补) ──────────────────────────────
# ⚠️ **为什么要补**:`auto-test-runner` 新增第 11 条约束后,SKILL.md 仍自称「本节 10 条约束」,
#    而本检查此前**只覆盖「N 条核心原则」**,于是全绿放过。它与核心原则计数是**同一种失效**
#    (加一条要同步改「枚举 / 自述」两处,漏一处零信号),没有理由只守其中一种。
# ⚠️ 清单解析**复用检查 8 的 `_constraint_inventory`**(两种承载写法都认),
#    ⛔ **不要再写第二份** —— 实测我曾在此新增一份返回 set 的同名函数,当场把检查 8 打崩
#    (`TypeError: 'set' object is not subscriptable`);同一判据两份实现是本仓库最高频漂移源。
CONSTRAINT_CLAIM = re.compile(
    r"(第\s*)?(\d{1,2})\s*条约束"
    r"|约束[^\s(（]{0,4}\s*[(（]\s*(\d{1,2})\s*条")


def _principle_inventory(skill_text: str) -> Set[int]:
    """从 SKILL.md 的「核心原则」章节解析实际枚举出的编号集合。

    ⚠️ 必须跳代码围栏，两个方向都实测踩过：
      · 围栏内的**示例**有序列表（```md 里写 `4. **示例条目**`）会被计进来 → 多算，假红；
      · 围栏内 bash/ini 的 `# 注释` 行会命中「遇标题即结束本节」而**提前截断**章节 → 少算，假红。
    后者更隐蔽——它让真实的自述计数被判成不一致，而文档本身完全合规。
    """
    nums: Set[int] = set()
    in_section = in_fence = False
    for line in skill_text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if PRINCIPLE_SECTION.match(line):
            in_section = True
            continue
        if in_section and re.match(r"^#{1,4}\s", line):
            break       # 本节结束（同级/上级标题）；PRINCIPLE_SECTION 行已在上面 continue 掉
        if not in_section:
            continue
        m = PRINCIPLE_ITEM.match(line) or PRINCIPLE_ROW.match(line)
        if m:
            nums.add(int(m.group(1)))
    return nums


def check_count_claims(skill: Path, docs: List[Path], all_names: Set[str]) -> List[Dict]:
    """检查 9：SKILL 自称的「N 条核心原则」与实际枚举条数是否一致。

    ⚠️ 逐行扫 + 自维护围栏状态机（与检查 8 同款），**不要**改回
    `CODE_FENCE.sub("", text)` 再 `finditer`：那样 match 的偏移量落在**剥掉围栏后**的串上，
    却被拿去数**原始**文本的换行数，行号必然偏小（实测 planner 报 200 实为 204、
    cvl 报 834 实为 1126），`file:行号` 直接失去可定位性。

    两条护栏，各挡一类假红（都实测复现过）：
      ① **序数引用**「第 N 条核心原则」= 引用别人的第 N 条，不是自述总数；
      ② **他 skill 计数**：本 skill 文档点名了另一个 skill 再说「N 条核心原则」时，
         那个 N 是**对方的**清单长度，拿本 skill 的 inventory 去比必错
         （cvl 正文大量提到 `dev-logic-architect 核心原则 22/16/17`，改成带「条」的写法即触发）。
         与检查 5/8「只管本 skill 自己的东西」是同一条纪律。
    """
    issues: List[Dict] = []
    skill_text = safe_read(skill / "SKILL.md")
    if skill_text is None:
        return issues
    # 两档同构:核心原则 / 约束。任一档解析不到清单即整档跳过(不报「0 条」)。
    kinds = []
    inv_p = _principle_inventory(skill_text)
    if inv_p:
        kinds.append(("核心原则", PRINCIPLE_CLAIM, inv_p))
    inv_c = _constraint_inventory(skill_text)   # 复用检查 8 的解析(返回 {编号: 标题})
    if inv_c:
        kinds.append(("约束", CONSTRAINT_CLAIM, inv_c))
    if not kinds:
        return issues
    others = sorted(n for n in all_names if n != skill.name)
    for doc in docs:
        text = safe_read(doc)
        if text is None:
            continue
        rel = doc.relative_to(skill).as_posix()
        in_fence = False
        for lineno, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if any(o in line for o in others):
                continue                   # 护栏②：这行在转述别的 skill 的计数
            for label, claim_re, inv in kinds:
                actual = len(inv)
                for m in claim_re.finditer(line):
                    if m.group(1):
                        continue           # 护栏①：「第 N 条…」是序数引用
                    claimed = int(m.group(2) or m.group(3))
                    if claimed != actual:
                        issues.append({
                            "level": "Important", "type": "count_claim_mismatch",
                            "file": f"{rel}:{lineno}",
                            "msg": f"自称「{claimed} 条{label}」，但 SKILL.md 实际枚举 {actual} 条"
                                   f"（编号 {min(inv)}~{max(inv)}）",
                        })
    return issues


def check_constraint_refs(skill: Path, docs: List[Path]) -> List[Dict]:
    """检查 8：「约束 N」引用的新鲜度。

    缘起(下游 2026-09-01 反馈)：SKILL.md 的约束是无编号锚点的有序列表，下游按「约束 N」引用它时，
    **增删条目会让编号整体位移**，而位移后的错误引用两侧都仍「在范围内」——纯越界检查一条都抓不到。
    实测下游出现过引用第 9 条实指第 10 条的错位、长期无人告警。

    故判据分两层：
      ① 越界      —— N 大于清单最大编号 → constraint_ref_out_of_range（抓「条目被删」）
      ② 缺标题     —— 引用行未带该约束标题的任一关键词 → constraint_ref_stale（抓「条目位移」）
    ②才是真正管用的那层：带上标题后，编号与标题对不上立刻暴露。

    ⚠️ 判据刻意窄：只在**本 skill 自己的文档**内校验(跨 skill 引用属协作说明、另有独立性检查管)；
    代码围栏内跳过(文档必然要写出引用形态本身才能规定它)；清单行与标题行自身不算引用。
    全仓实测命中 1 处(dev-execution-planner 的「约束 7」)且合规，**零假红**。
    """
    issues: List[Dict] = []
    skill_text = safe_read(skill / "SKILL.md")
    if skill_text is None:
        return issues
    inv = _constraint_inventory(skill_text)
    if not inv:
        return issues
    top = max(inv)

    for doc in docs:
        text = safe_read(doc)
        if text is None:
            continue
        rel = doc.relative_to(skill).as_posix()
        in_fence = False
        for lineno, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            # 标题行与清单行是「定义」不是「引用」
            if CONSTRAINT_HEADING.match(line) or CONSTRAINT_ITEM.match(line):
                continue
            for m in CONSTRAINT_REF.finditer(line):
                n = int(m.group(1))
                if n > top:
                    issues.append({
                        "level": "Important", "type": "constraint_ref_out_of_range",
                        "file": f"{rel}:{lineno}",
                        "msg": f"引用「约束 {n}」超出范围（本 skill 共 {top} 条）",
                    })
                    continue
                words = [w for w in _TITLE_SPLIT.split(inv[n]) if len(w) >= 3]
                if words and not any(w in line for w in words):
                    issues.append({
                        "level": "Important", "type": "constraint_ref_stale",
                        "file": f"{rel}:{lineno}",
                        "msg": f"引用「约束 {n}」未带标题关键词，编号位移后无法校验新鲜度"
                               f"（约束 {n} =「{inv[n]}」，请在引用处一并写出）",
                    })
    return issues


FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)


def check_frontmatter(skill: Path) -> List[Dict]:
    """检查 4 的姊妹项：SKILL.md 的 YAML frontmatter 必须齐备且 name 与目录名一致。

    frontmatter 缺失 / 缺 name 或 description / name 与目录名不一致，都会让 Claude Code
    发现不到或加载成另一个名字——但**本脚本原来的六类检查一条都不管**（只要文件存在就当它是
    合法 skill），空 SKILL.md 照样全绿。属于「装上去才发现根本没生效」的结构性盲区。"""
    text = safe_read(skill / "SKILL.md")
    if text is None:
        return []       # unreadable 已在别处记过
    m = FRONTMATTER.match(text)
    if not m:
        return [{"level": "Critical", "type": "frontmatter_invalid", "file": "SKILL.md",
                 "msg": "SKILL.md 缺少 YAML frontmatter（开头的 `---` 元数据块）——"
                        "Claude Code 据此发现并加载 skill，缺了整个 skill 不生效"}]
    fm = m.group(1)
    issues: List[Dict] = []
    missing = [k for k in ("name", "description")
               if not re.search(rf"^{k}\s*:", fm, re.M)]
    if missing:
        issues.append({"level": "Critical", "type": "frontmatter_invalid", "file": "SKILL.md",
                       "msg": f"frontmatter 缺必填字段：{missing}"})
    nm = re.search(r"^name\s*:\s*[\"']?([\w-]+)", fm, re.M)
    if nm and nm.group(1) != skill.name:
        issues.append({"level": "Critical", "type": "frontmatter_invalid", "file": "SKILL.md",
                       "msg": f"frontmatter 的 name `{nm.group(1)}` 与目录名 `{skill.name}` 不一致"})
    return issues


def check_node_deps(skill: Path) -> List[Dict]:
    """检查 6（Node 侧）：.cjs/.mjs/.js 的 require 是否引入未登记的第三方包。

    此前依赖约束只 AST 扫 .py，Node 侧 251 个 .cjs 全靠人工把关——
    新脚本 require 一个新外部包不会有任何提示。
    """
    issues: List[Dict] = []
    allow = NODE_THIRD_PARTY_ALLOWLIST.get(skill.name, set())
    for f in sorted(skill.rglob("*")):
        if f.suffix not in (".cjs", ".mjs", ".js") or "node_modules" in f.parts:
            continue
        text = safe_read(f)
        if text is None:
            continue
        # ⚠️ 行号是拿 text（原文）数的，故这里只能做**等长替换**的剥离：
        # strip_js_comments 用 sub("") 会缩短偏移、让 file:行号 偏小失去可定位性。
        # 用同长空白替换，保证 m.start() 在原文里仍然对得上。
        code = strip_js_noise(text)
        for m in NODE_DYNAMIC_REQUIRE_RE.finditer(code):
            line = text[: m.start()].count("\n") + 1
            issues.append({
                "level": "Important", "type": "dynamic_require",
                "file": f"{f.relative_to(skill)}:{line}",
                "msg": f"动态 require `{m.group(0)[:60]}` —— 静态扫不出实际模块名，"
                       f"第三方依赖可能绕过本检查，需人工确认其解析目标已登记进 "
                       f"NODE_THIRD_PARTY_ALLOWLIST",
            })
        for m in NODE_DYNAMIC_ESM_RE.finditer(code):
            line = text[: m.start()].count("\n") + 1
            issues.append({
                "level": "Important", "type": "dynamic_require",
                "file": f"{f.relative_to(skill)}:{line}",
                "msg": f"动态模块解析 `{m.group(0).strip()[:60]}` —— 静态扫不出实际模块名，"
                       f"第三方依赖可能绕过本检查，需人工确认其解析目标已登记进 "
                       f"NODE_THIRD_PARTY_ALLOWLIST",
            })
        # require(...) 与 ESM import 合并判定：两种写法引第三方包是同一件事，
        # 只是 .cjs(feishu 251 个脚本) 与 .mjs(panshi Cookie 轨) 各用一种。
        seen_pos = set()
        for rx in (NODE_REQUIRE_RE, NODE_ESM_IMPORT_RE):
            for m in rx.finditer(code):
                mod = next((g for g in m.groups() if g), None)
                if not mod or m.start() in seen_pos:
                    continue
                seen_pos.add(m.start())
                if mod.startswith((".", "/")) or mod.startswith("node:"):
                    continue
                base = mod if mod.startswith("@") else mod.split("/")[0]
                if base in NODE_BUILTINS or base in allow or mod in allow:
                    continue
                line = text[: m.start()].count("\n") + 1
                issues.append({
                    "level": _DEP_LEVEL, "type": "third_party_require",
                    "file": f"{f.relative_to(skill)}:{line}",
                    "msg": f"引入未登记的第三方模块 `{mod}` —— 约定 Node 侧 0 依赖"
                           f"（受控例外须登记进 NODE_THIRD_PARTY_ALLOWLIST）",
                })
    return issues


def check_layout(skill: Path) -> List[Dict]:
    """检查 4：目录结构规范。"""
    issues: List[Dict] = check_frontmatter(skill)
    # 注：discover_skills 以 SKILL.md 的存在为发现条件，故「缺 SKILL.md」在本流程内
    # 不可达（缺了根本不会被当成 skill）。真正的「有目录但没 SKILL.md」得靠人看目录树，
    # 这里不留假检查项充数，避免给人「已被机检覆盖」的错觉。
    # ⚠️ 顶层 + **嵌套**都要查:早期只 iterdir() 顶层,`references/templates/` 这类
    #    嵌套的禁止目录整个漏检(CLAUDE.md 里那个 examples/.../shared/ 能被发现,
    #    纯粹因为它恰好在顶层)。禁止目录名在任何层级都不该出现。
    # ⚠️ 递归时必须排除**本地态目录**:`node_modules/`(feishu 的 SKILL.md 明写「可在技能
    #    根目录 npm install」,且它既不在 .gitignore 也不在 pack_skills 的 EXCLUDE_PATTERNS)
    #    与 `.` 开头目录(.venv/.tox/.idea)。依赖树里一旦出现 templates//shared//reference/
    #    就会被判 Critical → 打包被自己的硬门中止,而那些目录根本不是本仓库的产物。
    #    口径与 check_node_deps 的 node_modules 排除保持一致。
    #    ⚠️ 只排除这些目录的**内部**,目录本身仍参与判定 —— 顶层 node_modules 照旧
    #    报 Important(它不在 .gitignore 里,有被误提交的风险,这个提示有价值)。
    _LOCAL_STATE = {"node_modules", "__pycache__", ".git"}

    def _inside_local_state(rel_parts) -> bool:
        anc = rel_parts[:-1]
        return bool(_LOCAL_STATE & set(anc)) or any(s.startswith(".") for s in anc)

    for d in sorted(p for p in skill.rglob("*")
                    if p.is_dir() and not _inside_local_state(p.relative_to(skill).parts)):
        rel = d.relative_to(skill).as_posix()
        if d.name in FORBIDDEN_DIRS:
            issues.append({"level": "Critical", "type": "forbidden_dir", "file": rel,
                           "msg": f"禁止的目录名 {rel}/（标准目录只有 scripts/ references/ assets/）"})
        elif d.parent == skill and d.name not in STANDARD_DIRS | ALLOWED_EXTRA_DIRS \
                and not d.name.startswith("."):
            # 非标准目录只判**顶层**:标准目录内部的业务分组子目录(如 scripts/oauth/)是合法的
            issues.append({"level": "Important", "type": "nonstandard_dir", "file": rel,
                           "msg": f"非标准目录 {rel}/（标准：scripts/ references/ assets/；受控例外：lib/）"})
    return issues


def check_independence(skill: Path, docs: List[Path], all_skill_names: Set[str]) -> List[Dict]:
    """检查 5：SKILL 独立性——严禁跨 SKILL 引用。"""
    issues: List[Dict] = []
    # ⚠️ 必须含 Node 源码:iflytek-feishu-api 有 252 个 .cjs、全 skill 无一行 Python,
    #    只扫 .md + .py 等于让它对「SKILL 独立性铁律」100% 隐形。
    #    CLAUDE.md 检查 5 声称「路径部分不限」,但载体一度被限死在 .md/.py。
    targets = list(docs) + [p for p in skill.rglob("*")
                            if p.is_file() and p.suffix in {".py", ".cjs", ".mjs", ".js"}
                            and "__pycache__" not in p.parts]
    for f in targets:
        text = safe_read(f)
        if text is None:
            continue    # 已在 check_references 记过 unreadable_file，此处不重复报
        reported = set()
        for m in PATH_TOKEN_RE.finditer(text):
            token = m.group(0)
            # 只看确实在做目录穿越 / 指向 skills 树的路径，排除叙述性提及
            if "../" not in token and "skills/" not in token:
                continue
            segs = token.split("/")
            for other in segs[:-1]:      # 末段是文件名，不当目录段比
                if other in all_skill_names and other != skill.name:
                    line = text[: m.start()].count("\n") + 1
                    key = (f, line, other)
                    if key in reported:
                        break
                    reported.add(key)
                    issues.append({
                        "level": "Critical", "type": "cross_skill_reference",
                        "file": f"{f.relative_to(skill)}:{line}",
                        "msg": f"跨 SKILL 引用 {token} —— 违反 SKILL 独立性铁律",
                    })
                    break
    return issues


def check_deps(skill: Path) -> List[Dict]:
    """检查 6：Python 脚本第三方依赖。"""
    issues: List[Dict] = []
    allow = THIRD_PARTY_ALLOWLIST.get(skill.name, ())
    local = {p.stem for p in skill.rglob("*.py")} | {
        p.name for p in skill.rglob("*") if p.is_dir()
    }
    for py in sorted(skill.rglob("*.py")):
        if "__pycache__" in py.parts:
            continue
        rel = str(py.relative_to(skill)).replace("\\", "/")
        if any(rel.startswith(a) for a in allow):
            continue
        src = safe_read(py)
        if src is None:
            issues.append({"level": "Important", "type": "unreadable_file", "file": rel,
                           "msg": "Python 文件无法读取（断链符号链接 / 无读权限），已跳过依赖扫描"})
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            issues.append({"level": "Critical", "type": "syntax_error", "file": rel,
                           "msg": f"Python 语法错误：{e}"})
            continue
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:      # 相对导入，必是包内
                    continue
                if node.module:
                    mods = [node.module.split(".")[0]]
            for mod in mods:
                if mod in STDLIB_HINT or mod in local:
                    continue
                issues.append({
                    "level": _DEP_LEVEL, "type": "third_party_import",
                    "file": f"{rel}:{node.lineno}",
                    "msg": f"引入第三方依赖 `{mod}` —— 约定只用 Python 标准库",
                })
    return issues


# ── 编排 ────────────────────────────────────────────────────────────────────
def check_undefined_names(skill: Path) -> List[Dict]:
    """检查 7：Python 脚本里的未定义名（AST，纯标准库）。

    ⚠️ 为什么必须有这一条：**「新增分支引用了未定义的变量」在本仓库已连续发生 4 次**
    （`refs` → `issue_parse_error` → `idx` → `all_docs`），全部由「改一个脚本时从姊妹副本
    搬判据、没核对变量名」造成，而 `check_skillhub` 与 `check_exit_code_convention`
    两道硬门**一次都没抓到**——前者只看引用与目录、后者只探签名与退出码，都不喂真实内容。
    后果一致且严重：脚本在**合规产物**上抛 NameError，退出码 1 与「检出违规」撞码，
    QR 读成「维度不通过」，而产物方怎么改都修不好。

    判据刻意保守，只报**函数内确定未定义**的名字：
      · 逐个函数建作用域 = 形参 ∪ 函数内所有被赋值/import/for/with/except/comprehension 目标
        ∪ 模块级全局 ∪ 内置名 ∪ 类名 ∪ 嵌套函数名；
      · 只看 `Load` 上下文的 `Name`；
      · **不做流敏感分析**——「条件分支内才赋值」（`issue_parse_error` 那种）抓不到，
        这是已知局限，不是可以放宽判据的理由。
    """
    issues: List[Dict] = []
    builtins_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__spec__"}
    for py in sorted(skill.rglob("*.py")):
        if "__pycache__" in py.parts:
            continue
        src = safe_read(py)
        if src is None:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue        # 语法错由检查 6 单独报，这里不重复
        module_names = set(builtins_names)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                module_names.add(node.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                module_names.add(node.id)
            elif isinstance(node, ast.arg):
                module_names.add(node.arg)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    module_names.add((a.asname or a.name).split(".")[0])
            elif isinstance(node, ast.Global) or isinstance(node, ast.Nonlocal):
                module_names.update(node.names)
        for fn in [n for n in ast.walk(tree)
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            bound = set(module_names)
            for node in ast.walk(fn):
                if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                    bound.add(node.id)
                elif isinstance(node, ast.arg):
                    bound.add(node.arg)
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    for a in node.names:
                        bound.add((a.asname or a.name).split(".")[0])
                elif isinstance(node, ast.ExceptHandler) and node.name:
                    bound.add(node.name)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    bound.add(node.name)
            seen = set()
            for node in ast.walk(fn):
                if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                        and node.id not in bound and node.id not in seen):
                    seen.add(node.id)
                    issues.append({
                        "level": "Critical", "type": "undefined_name",
                        "file": f"{py.relative_to(skill)}:{node.lineno}",
                        "msg": f"引用了未定义的名字 `{node.id}`（函数 {fn.name}）"
                               f" —— 合规输入下会抛 NameError，且 exit 1 与「检出违规」撞码",
                    })
    return issues


def audit_skill(skill: Path, all_names: Set[str]) -> Dict:
    docs = sorted(p for p in skill.rglob("*.md") if "__pycache__" not in p.parts)
    others = all_names - {skill.name}
    ref_issues, referenced, blob = check_references(skill, docs, others)
    issues = (ref_issues
              + check_orphans(skill, referenced, blob)
              + check_dimensions(skill, all_names)
              + check_layout(skill)
              + check_independence(skill, docs, all_names)
              + check_deps(skill)
              + check_node_deps(skill)
              + check_undefined_names(skill)
              + check_constraint_refs(skill, docs)
              + check_count_claims(skill, docs, all_names))
    return {
        "skill": skill.name,
        "plugin": skill.parent.parent.name,
        "path": str(skill),
        "docs": len(docs),
        "issues": issues,
    }


def print_report(results: List[Dict]) -> None:
    print("=" * 78)
    print("skillhub 仓库级 SKILL 规范检查")
    print("=" * 78)
    tally = {"Critical": 0, "Important": 0, "Info": 0}
    for r in results:
        for i in r["issues"]:
            tally[i["level"]] = tally.get(i["level"], 0) + 1
    # 半成品目录（无 SKILL.md）不算「扫描到的 SKILL」，单独报数，免得把 Critical 数
    # 与 skill 总数一起虚增，让人误以为多出来一个正常 skill。
    gaps = [r for r in results
            if any(i["type"] == "missing_skill_md" for i in r["issues"])]
    # ⚠️ 仓库级伪行（版本一致性 / 目标人群块）同理不能计进 skill 与插件总数——它们不是 skill，
    #    `plugin` 还是个占位的 "-"。上面那条豁免只挡了 `missing_skill_md`，后加的这两种伪行
    #    没跟上，于是 11 skill / 3 插件的仓库被报成「12 个（插件 4 个）」，
    #    而这个数正是拿来核对「是不是所有 skill 都扫到了」的（2026-08-25 复审）。
    real = [r for r in results if not r.get("repo_level")]
    print(f"\n扫描 SKILL：{len(real) - len(gaps)} 个"
          f"（插件 {len({r['plugin'] for r in real})} 个）"
          + (f"；另发现 {len(gaps)} 个无 SKILL.md 的半成品目录" if gaps else ""))
    print(f"Critical {tally['Critical']} · Important {tally['Important']} · Info {tally['Info']}\n")

    for r in results:
        if not r["issues"]:
            continue
        crit = [i for i in r["issues"] if i["level"] == "Critical"]
        imp = [i for i in r["issues"] if i["level"] == "Important"]
        info = [i for i in r["issues"] if i["level"] == "Info"]
        print(f"--- {r['plugin']}/{r['skill']} "
              f"(C{len(crit)} I{len(imp)} i{len(info)}) ---")
        for i in crit + imp + info:
            mark = {"Critical": "🔴", "Important": "🟡", "Info": "🔵"}[i["level"]]
            print(f"  {mark} [{i['type']}] {i['file']}")
            print(f"       {i['msg']}")
        print()

    if tally["Critical"] == 0:
        print("✅ 无 Critical 问题")
    else:
        print(f"❌ {tally['Critical']} 个 Critical 问题需修复")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="skillhub 仓库级 SKILL 规范检查")
    ap.add_argument("--repo-root", default=None, help="仓库根目录（默认自动探测 .git）")
    ap.add_argument("--skill", action="append", default=None,
                    help="只检查指定 skill（可重复；默认全仓）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出供 Agent 解析")
    ap.add_argument("--strict", action="store_true",
                    help="Important 也计入失败（默认只有 Critical 才 exit 1）")
    args = ap.parse_args(argv)

    root = Path(args.repo_root) if args.repo_root else find_repo_root(Path(__file__).parent)
    if not root.exists():
        print(f"错误：仓库根目录不存在：{root}", file=sys.stderr)
        return 2

    skills = discover_skills(root)
    if not skills:
        print(f"错误：{root} 下未发现 plugins/*/skills/*/SKILL.md", file=sys.stderr)
        return 2
    all_names = {s.name for s in skills}
    gaps = find_skill_md_gaps(root)
    if args.skill:
        want = set(args.skill)
        skills = [s for s in skills if s.name in want]
        gaps = [g for g in gaps if g["skill"] in want]
        if not skills and not gaps:
            print(f"错误：未找到指定 skill：{sorted(want)}", file=sys.stderr)
            return 2

    results = [audit_skill(s, all_names) for s in skills] + gaps
    # 仓库级：插件版本号四处双写的一致性（不属于任何单个 skill，单列一行）
    ver_issues = check_version_consistency(root)
    if ver_issues:
        results.append({"skill": "（仓库级·版本一致性）", "plugin": "-", "repo_level": True,
                        "path": str(root), "docs": 0, "issues": ver_issues})
    # 仓库级：根 README / CLAUDE.md 里的维度数声明 ⟷ 各 SKILL.md 权威值
    dim_issues = check_dimension_declarations(root)
    if dim_issues:
        results.append({"skill": "（仓库级·维度数声明）", "plugin": "-", "repo_level": True,
                        "path": str(root), "docs": 0, "issues": dim_issues})
    # 仓库级：插件 README 的「👥 目标人群」块字数(200~400,口径见 CLAUDE.md)
    aud_issues = check_audience_blocks(root)
    if aud_issues:
        results.append({"skill": "（仓库级·目标人群块）", "plugin": "-", "repo_level": True,
                        "path": str(root), "docs": 0, "issues": aud_issues})

    if args.json:
        print(json.dumps({"repo_root": str(root), "results": results},
                         ensure_ascii=False, indent=2))
    else:
        print_report(results)

    levels = [i["level"] for r in results for i in r["issues"]]
    fail = levels.count("Critical") > 0 or (args.strict and levels.count("Important") > 0)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
