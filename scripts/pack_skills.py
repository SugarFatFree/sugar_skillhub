#!/usr/bin/env python3
"""
Skill 打包与同步脚本

用法:
  python scripts/pack_skills.py [--output OUTPUT_DIR] [--sync] [--sync-to PATH ...] [--global]

自动发现 plugins/ 下所有含 skills/ 子目录的插件(如 dev-workflow、infra-tools),
产出两类打包物,分置于 output/ 下两个子目录:
  - output/skills/{skill}.zip      —— 每个 skill 独立包(解压即得 {skill}/ 目录)
  - output/plugins/{plugin}.zip    —— 每个插件的标准插件包(含 plugin.json + README.md
                                       + skills/ 全部 skill,解压即得 {plugin}/ 目录,可直接安装)

参数:
  --output DIR            自定义输出目录(默认为项目根目录下的 output/;其下再分 skills/ 与 plugins/)
  --sync                  打包后同步所有插件的 skill 到 --sync-to 指定的项目目标
  --sync-to PATH          同步目标路径(可多次指定)
  --sync-to-exclude NAME  同步时排除的 skill(可多次; 会顺带移除该目标中此 skill 的历史同步副本)
  --global                ★额外★写入系统全局 ~/.claude/skills/(默认不写,见下)
  --skip-check           跳过打包前的规范硬门(逃生阀,仅硬门自身故障时用,常规不加)
  --no-global             已废弃的空操作。「不写全局」现在就是默认行为,保留本参数只为让
                          既有命令行照常可用,不再有任何效果。
  --help / -h             打印本说明后退出(不打包)
退出码: 0 = 正常; 1 = plugins 目录缺失/无插件; 2 = 参数错误(未知参数、取值缺失)

同步目标:
  - --sync-to 指定的路径(默认且唯一的同步去向; 可用 --sync-to-exclude 排除个别 skill)
  - ~/.claude/skills/ 系统全局 —— **默认不写**,必须显式加 --global 才写入

  ⚠ 为什么默认不写全局(2026-07-01 起的项目约定,2026-08-05 落到代码默认值):
    全局副本脱离 git 仓库上下文(如磐石 auth.<user>.json 会回退成系统用户名而非 git
    用户名),且易污染全局。改为「按项目就近同步」。此前默认写全局、靠每次记得加
    --no-global 来跳过,漏写一次就污染全局;现在反过来——漏写参数是安全失败。

示例:
  # 本项目约定的标准同步命令(只发项目目标,不碰系统全局)
  python scripts/pack_skills.py --sync --sync-to /path/.claude/skills --sync-to-exclude minio-s3
  python scripts/pack_skills.py --sync --sync-to /proj1/.claude/skills --sync-to /proj2/.claude/skills
  # 确需写系统全局时才显式开启
  python scripts/pack_skills.py --sync --global
"""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

# ── Windows 管道编码兜底（勿删；check_skillhub.py 有同款副本，判据全文在那边） ──
# 本脚本满屏 ✅❌⚠📦：Windows 控制台直出走 WriteConsoleW(UTF-8) 没事，但一旦被
# 管道/重定向接走（`python pack_skills.py > build.log`、CI 收集日志），stdout 编码
# 回落到 locale(简中 cp936)，打印到第一个 emoji 就 UnicodeEncodeError 把打包整个打死，
# 且死在半路——包已出了一半、同步做没做完全看不出来。实测：
#   PYTHONIOENCODING=gbk python3 scripts/pack_skills.py | head
# ⚠️ 不许降级成保留 locale + errors='replace'：✅ 与 ❌ 会变成同一个 '?'，
#    日志里再也分不出成功与失败。
def _force_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass  # 兜底本身失败，绝不能反过来把打包弄挂


_force_utf8_stdio()

# config.json 为各技能的真实连接配置(可能含密钥),不打包、不同步,仅分发 config.example.json
# .watch-snapshot.json 为 api-studio-share 的本地监控基线快照(随机器变化的本地状态),同样不打包、不同步
# ⚠️ 这张表必须与根 `.gitignore` 对齐 —— 二者漂移的后果是**「gitignore 掉的东西照样被打进包、
#    再 rsync 进下游项目」**。实测漂移过 5 类:panshi 的审计日志(含操作明细与身份 sub)、
#    panshi 的 references/events/*.jsonl(含个人 bug 数据)、feishu 跑过 `npm install` 后的
#    node_modules(几十 MB)、package-lock.json、以及 .env / .env.local。
#    `config.json` / `auth.*.json` / `.watch-snapshot.json` 这三类最关键的本来就在,故当时未酿成事故。
# `tests` 是 skill 自带的单元测试目录(`check_skillhub.py` 的受控例外之一):**开发期必需、
#   运行期用不到**,故留在 skill 目录里(SKILL 独立性:复制走 skill 要把回归网一起带走),
#   但**不进交付物** —— 下游消费方(base-platform-web)拿到的是能力,不是我们的回归网。
#   ⚠️ 刻意放进 `EXCLUDE_PATTERNS` 而不是 `EXCLUDE_DIR_PREFIXES`:后者**只作用于打包、
#   不作用于 `--sync-to`**(见 `_sync_ignore`),放错地方会出现「zip 里没有、同步目录里却有」。
#   ⚠️ 路径任一段名为 `tests` 都会被排除;新增测试目录前须确认其中没有运行期必须分发的文件。
#   当前各 skill 的 `tests/` 均为纯开发期回归网,故该按路径段匹配的副作用可接受。
#   ⚠️ 这不影响 api-studio 的 rsync 回写 —— 那条命令另有自己的 --exclude 清单,
#   刻意只排 `__pycache__`/`config.json`/`.watch-snapshot.json`,测试照常回写给共同维护方。
# `COST_BASELINE.md` 是**本仓库自己的**试点度量报告(整页「未取到」表格、原案例数据来源
#   与缺失、下次复测计划),对安装插件的下游消费方零使用价值。判据与 `tests` 同形 ——
#   它随插件根被 `plugin_dir.rglob('*')` 扫到、会进 `output/plugins/dev-workflow.zip`。
#   ⚠️ 同样刻意放 `EXCLUDE_PATTERNS` 而不是 `EXCLUDE_DIR_PREFIXES`(理由见上条)。
#   ⚠️ 它不在 `--sync-to` 路径上(那条走 `collect_all_skill_dirs`,只收 skill 目录),
#      加在这里只影响打包;**别因此以为同步侧也需要另加一条**。
EXCLUDE_PATTERNS = {'__pycache__', '.DS_Store', 'Thumbs.db', 'config.json',
                    '.watch-snapshot.json',
                    '.autopilot-panshi-audit.jsonl',
                    'tests', 'COST_BASELINE.md',
                    'node_modules', 'package-lock.json',
                    '.env', '.env.local', '.env.production', '.env.development'}
# 目录级排除(按相对 skill 根的路径前缀匹配):运行期产生的本地数据,不属于交付物
EXCLUDE_DIR_PREFIXES = ('references/events',)

DEFAULT_SYNC_TARGET = Path.home() / '.claude' / 'skills'


def is_secret_file(name: str) -> bool:
    """per-user 凭证文件(如 iflytek-panshi-suite 的 auth.<gitUser>.json,含明文 cookie/账密)
    不打包、不同步;但模板 auth.example.json 照常分发。"""
    if name.startswith('auth.') and name.endswith('.json') and name != 'auth.example.json':
        return True
    return is_private_key_file(name)


_PRIVATE_KEY_PREFIXES = ('id_rsa', 'id_ed25519', 'id_ecdsa', 'id_dsa')
_PRIVATE_KEY_SUFFIXES = ('.pem', '.ppk', '.p12', '.pfx')


def is_private_key_file(name: str) -> bool:
    """私钥/证书类材料(ssh-transfer 等 skill 的验证过程可能在 skill 目录里落文件)。
    根 .gitignore 已拦 `plugins/**/*.pem|id_rsa*|id_ed25519*|*.ppk`,但**打包与 --sync-to
    走文件系统、不看 .gitignore**——实测把私钥放进 ssh-transfer/ 后 zip 与插件包里照样带上
    (被 git 忽略 ≠ 被打包排除)。`.pub` 公钥无害、保持放行。"""
    low = name.lower()
    if low.endswith('.pub'):
        return False
    return low.startswith(_PRIVATE_KEY_PREFIXES) or low.endswith(_PRIVATE_KEY_SUFFIXES)


def should_exclude(path: Path) -> bool:
    """path 由调用方传**相对 skill/plugin 根**的路径(两处调用点都是 `relative_to(...)`)。"""
    for part in path.parts:
        if part in EXCLUDE_PATTERNS:
            return True
    rel = path.as_posix()
    if any(rel.startswith(pfx) for pfx in EXCLUDE_DIR_PREFIXES):
        return True
    return is_secret_file(path.name)


# 供 shutil.copytree(ignore=...) 用：排除 EXCLUDE_PATTERNS(glob) + EXCLUDE_DIR_PREFIXES
# + per-user 凭证文件
def _sync_ignore(src, names):
    """⚠️ **必须与 `should_exclude()` 覆盖同一批东西**。

    此前本函数**只认 `EXCLUDE_PATTERNS`、漏了 `EXCLUDE_DIR_PREFIXES`**，于是
    `references/events/*.jsonl`（panshi 的个人 bug 数据）**在 zip 里被排除、却照样被
    `--sync-to` 同步进下游项目** —— 而 `EXCLUDE_PATTERNS` 上方那段注释正把这一类
    列为「实测漂移过的 5 类」之一，即防线只建了一半。方向是**假绿**：
    看 zip 会以为已经排干净了。
    （复核时 `references/events/` 恰好不存在，故当前无实际泄漏；这是补上潜伏的那一半。）

    `EXCLUDE_DIR_PREFIXES` 是**相对 skill 根**的路径前缀，而 copytree 的 `ignore`
    只拿得到「当前目录 + 该目录下的名字」，故这里按绝对路径反推相对前缀来比。
    """
    ignored = set(shutil.ignore_patterns(*EXCLUDE_PATTERNS)(src, names))
    ignored.update(n for n in names if is_secret_file(n))
    src_path = Path(src)
    for name in names:
        full = (src_path / name).as_posix()
        for pfx in EXCLUDE_DIR_PREFIXES:
            # 前缀是相对 skill 根写的，用 `/<前缀>` 作后缀匹配即可定位到任一 skill 下的同名路径
            if full.endswith("/" + pfx) or ("/" + pfx + "/") in full + "/":
                ignored.add(name)
                break
    return ignored


def zip_directory(source_dir: Path, zip_path: Path):
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(source_dir.rglob('*')):
            if file.is_file() and not should_exclude(file.relative_to(source_dir)):
                arcname = file.relative_to(source_dir.parent)
                zf.write(file, arcname)


def discover_plugins(plugins_root: Path):
    """发现 plugins/ 下所有含 skills/ 子目录的插件，返回 [(plugin_dir, skills_dir), ...]"""
    plugins = []
    for plugin_dir in sorted(plugins_root.iterdir()):
        if not plugin_dir.is_dir():
            continue
        skills_dir = plugin_dir / 'skills'
        if skills_dir.is_dir():
            plugins.append((plugin_dir, skills_dir))
    return plugins


def iter_skill_dirs(skills_dir: Path):
    """遍历一个插件下的所有 skill 目录(含 SKILL.md 者)"""
    for skill_dir in sorted(skills_dir.iterdir()):
        if skill_dir.is_dir() and (skill_dir / 'SKILL.md').exists():
            yield skill_dir


def collect_all_skill_dirs(plugins):
    """跨所有插件收集 skill 目录，返回有序 {name: path}；重名则保留先发现者并告警"""
    result = {}
    for _, skills_dir in plugins:
        for skill_dir in iter_skill_dirs(skills_dir):
            name = skill_dir.name
            if name in result:
                print(f"  ⚠️  跳过重名 skill: {name} (已存在于 {result[name]})")
                continue
            result[name] = skill_dir
    return result


def sync_skills(skill_dirs, extra_targets=None, extra_exclude=None,
                include_global=False):
    """同步 skill 到目标目录。skill_dirs 为 {name: src_path}。

    extra_exclude 中的 skill 仅对 --sync-to 指定的项目目标排除(系统全局始终全量同步),
    并会顺带移除这些目标中该 skill 的历史同步副本(仅限本仓库管理的 skill,
    不会动目标自有的其他 skill)。

    include_global 默认 False —— 系统全局 ~/.claude/skills/ **必须显式 --global 才写**。
    漏写参数时的后果是「少同步一处」而非「污染全局」,是安全失败的一侧。"""
    extra_exclude = set(extra_exclude or ())
    # (目标, 该目标要排除的 skill 集合): 系统全局不排除; 项目目标按 extra_exclude 排除
    targets = [(DEFAULT_SYNC_TARGET, set())] if include_global else []
    for t in (extra_targets or []):
        targets.append((t, extra_exclude))
    if not targets:
        print("\n⚠ 无同步目标: 未指定任何 --sync-to,且未加 --global,不执行同步")
        print("  提示: 系统全局默认不写,需要时显式加 --global")
        return

    print("\n同步 skill 到目标目录...")
    for target, exclude in targets:
        if not target.parent.exists():
            print(f"  ✗ 跳过（父目录不存在）: {target}")
            continue
        target.mkdir(parents=True, exist_ok=True)
        # 先移除该目标中「被排除且属本仓库管理」的 skill 历史副本
        removed = []
        for name in sorted(exclude):
            if name in skill_dirs and (target / name).exists():
                shutil.rmtree(target / name)
                removed.append(name)
        # 再同步(跳过被排除的 skill)
        names = [n for n in sorted(skill_dirs) if n not in exclude]
        for name in names:
            dst = target / name
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(skill_dirs[name], dst, ignore=_sync_ignore)
        msg = f"  ✓ {target} ({len(names)} skills"
        if removed:
            msg += f"; 已移除排除项 {', '.join(removed)}"
        msg += ")"
        print(msg)


KNOWN_FLAGS = {'--sync', '--global', '--no-global', '--skip-check'}
KNOWN_VALUE_FLAGS = {'--output', '--sync-to', '--sync-to-exclude'}


def _take_value(args, i, flag):
    """取 `--flag VALUE` 的 VALUE；缺值或下一项又是个开关就报错退出。

    此前是静默容错：`--sync-to --output=X` 会把 `--output=X` 当成同步目标路径，
    然后只打一行「父目录不存在」跳过——用户以为同步了，其实一个目标都没写。"""
    if i + 1 >= len(args) or args[i + 1].startswith('--'):
        print(f"错误: {flag} 缺少取值")
        sys.exit(2)
    return _require_nonempty(args[i + 1], flag)


def _require_nonempty(value, flag):
    """`--flag=` 这种空取值同样要拦。

    空串会被 Path('') 解析成当前目录 `.`：`--sync-to=` 会把全部 skill 直接
    复制进当前工作目录、`--output=` 会把 zip 打进当前目录，且全程报「✓ 成功」。
    与上面那条「缺值」是同一类事故的另一半写法,此前只堵了空格分隔的一半。"""
    if not value.strip():
        print(f"错误: {flag} 的取值为空")
        sys.exit(2)
    return value


def _run_skillhub_check(project_root):
    """打包前跑一次仓库级规范硬门, 返回 (退出码, 硬门是否自身崩溃)。

    独立子进程调用而非 import: 硬门脚本崩了不能把打包也带崩, 且它的退出码本就是
    对外契约。找不到脚本时返回 0 放行 —— 硬门是加固, 不该成为打包的新单点故障。
    """
    checker = Path(__file__).resolve().parent / 'check_skillhub.py'
    if not checker.exists():
        return 0, False
    print("打包前规范检查 (scripts/check_skillhub.py)...")
    # 子进程编码兜底(Windows): 被管道接走时子进程 stdout 回落到 locale(简中 cp936),
    # 硬门报告里的 🔴🟡 直接 UnicodeEncodeError 把它打死 -> 退出码 1 -> 这里曾误读成
    # 「发现 Critical」, 于是 0 违规的干净仓库被假红堵死打包、屏幕上却一条违规都没有。
    # check_skillhub.py 自身已加 _force_utf8_stdio(), 这里再压一道 PYTHONIOENCODING,
    # 免得下游同步到的是没打这个补丁的旧副本时又栽同一个坑。
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    try:
        # 超时兜底: 硬门在打包路径上是单点, 卡死它等于卡死打包。
        # 超时按「无法执行」放行 —— 加固不该把打包变成不可用。
        r = subprocess.run([sys.executable, str(checker), '--repo-root', str(project_root)],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=120, env=env)
    except subprocess.TimeoutExpired:
        print("⚠ 规范检查超时(>120s), 跳过并继续打包; 请排查 check_skillhub.py 性能")
        return 0, False
    except OSError as e:
        print(f"⚠ 无法执行规范检查: {e}")
        return 0, False
    tail = [ln for ln in r.stdout.splitlines() if ln.strip()]
    for ln in tail[:4] + (['  ...'] + tail[-6:] if len(tail) > 10 else tail[4:]):
        print(f"  {ln}")
    # 硬门非 0 退出时必须把 stderr 露出来: 此前它被 capture_output 吞掉,
    # 硬门崩溃现场对调用者完全不可见, 只剩一句猜出来的「发现 Critical」。
    if r.returncode != 0 and (r.stderr or '').strip():
        print("  ── 硬门 stderr(末 6 行) ──")
        for ln in r.stderr.strip().splitlines()[-6:]:
            print(f"  {ln}")
    # 「硬门自己抛异常」≠「你的产物有 Critical」。不分开就会让人对着一份 0 违规的
    # 报告去找不存在的违规。崩溃单独成一档, 由调用方给出正确措辞。
    #
    # ⚠️ **崩溃判据不能只认 traceback**(本轮审计实测出三个漏网口):
    #   · 被信号杀死(OOM → SIGKILL)时 returncode 是**负数**, 三条分支全不命中 → **打包静默全绿**;
    #   · `sys.exit("fatal: ...")` / argparse 用法错 → exit 1 但无 traceback → 被误报成「发现 Critical」;
    #   · 返回 3 这类未约定码 → 同样静默放行。
    # 静默放行正是本仓库最忌的假绿方向(硬门坏了却以打包成功的形态存在), 故:
    #   **报告尾行缺失** 或 **退出码不在 {0,1,2} 内** 一律按崩溃处理。
    tail_ok = ('✅ 无 Critical' in (r.stdout or '')) or ('Critical' in (r.stdout or ''))
    crashed = (r.returncode not in (0, 1, 2)) or (r.returncode == 1 and not tail_ok)
    return r.returncode, crashed


def _run_shared_segment_check(project_root):
    """打包前跑一次「刻意重复的共享段逐字节一致」硬门, 返回 (退出码, 是否崩)。

    ## 为什么它必须进打包闸门, 而此前只靠 check_skillhub

    `.claude/CLAUDE.md` 的 SKILL 独立性原则禁止跨 SKILL 引用文件,于是同一段判据
    (编排层协议、REQ 编号正则、脱敏契约…)在多个 SKILL 里**各持一份副本**。这本身正确,
    但副本漏改时的失效方向是**两份判据静默分叉、其中一份带着旧缺陷继续全绿**。
    `scripts/check_shared_segment_sync.py` 正是守这条的机器门,却**没接进打包链**——
    它只存在于「有人记得跑它」的世界里。下游实测到过同名脚本(scan_mock_data.py)
    在两处对同一份文件给出相反结论,就是这种分叉的产物。

    ## 口径与 check_skillhub 闸门一致(别再发明第二套)

      · 脚本缺失 → 放行(加固不该成为打包的单点故障);
      · 超时/无法执行 → 放行并提示;
      · 崩溃(退出码不在 {0,1,2} 或 1 且无报告尾行) → 由调用方中止;
      · `2` = 入参/环境错 → 提示但不中止(与 check_skillhub 的 2 同档)。
    幂等、全仓扫(数秒), 且**全仓无哨兵时本身 N/A 跳过 exit 0**, 对存量零影响。
    """
    checker = Path(__file__).resolve().parent / 'check_shared_segment_sync.py'
    if not checker.exists():
        return 0, False
    print("打包前共享段一致性检查 (scripts/check_shared_segment_sync.py)...")
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    try:
        r = subprocess.run([sys.executable, str(checker), '--repo-root', str(project_root)],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=120, env=env)
    except subprocess.TimeoutExpired:
        print("⚠ 共享段检查超时(>120s), 跳过并继续打包")
        return 0, False
    except OSError as e:
        print(f"⚠ 无法执行共享段检查: {e}")
        return 0, False
    tail = [ln for ln in r.stdout.splitlines() if ln.strip()]
    for ln in tail[:4] + (['  ...'] + tail[-6:] if len(tail) > 10 else tail[4:]):
        print(f"  {ln}")
    if r.returncode != 0 and (r.stderr or '').strip():
        print("  ── 共享段检查 stderr(末 6 行) ──")
        for ln in r.stderr.strip().splitlines()[-6:]:
            print(f"  {ln}")
    # 报告尾行 = 「脚本真的跑完了」。该脚本正常的终态有三种措辞:
    #   · 全部一致 → `✅ 各共享段的全部副本逐字节相同`
    #   · 有 Critical → `扫描文件 N 个 | 登记共享段 M 个 | Critical K`(后跟各条 `🔴 [type]`)
    #   · 无哨兵 → `⏭️ 未发现任何共享段哨兵 —— N/A 跳过`
    # ⚠️ 此前只认 `segment_drift`,导致 `unpaired_sentinel` / `segment_singleton` 这类
    #    **真实产物违规**被误判成「脚本自身崩溃」,把维护者引去修一个正常工作的脚本。
    #    判据改为认「报告头/终态行是否出现」,而不是逐条枚举 issue type。
    out = r.stdout or ''
    tail_ok = ('各共享段的全部副本逐字节相同' in out
               or '登记共享段' in out
               or '未发现任何共享段哨兵' in out)
    crashed = (r.returncode not in (0, 1, 2)) or (r.returncode == 1 and not tail_ok)
    return r.returncode, crashed


def main():
    project_root = Path(__file__).resolve().parent.parent
    plugins_root = project_root / 'plugins'

    if '--help' in sys.argv or '-h' in sys.argv:
        print(__doc__.strip())
        return

    output_dir = project_root / 'output'
    do_sync = '--sync' in sys.argv
    # 默认不写系统全局: 必须显式 --global 才写。--no-global 保留为兼容空操作。
    include_global = '--global' in sys.argv
    if '--no-global' in sys.argv:
        print("提示: --no-global 已是默认行为,该参数现为空操作(保留仅为兼容既有命令行)")
    sync_to_paths = []
    sync_to_exclude = []

    args = sys.argv[1:]
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith('--output='):
            output_dir = Path(_require_nonempty(arg.split('=', 1)[1], '--output'))
        elif arg == '--output':
            output_dir = Path(_take_value(args, i, arg))
            i += 1
        elif arg.startswith('--sync-to-exclude='):
            sync_to_exclude.append(_require_nonempty(arg.split('=', 1)[1], '--sync-to-exclude'))
        elif arg == '--sync-to-exclude':
            sync_to_exclude.append(_take_value(args, i, arg))
            i += 1
        elif arg.startswith('--sync-to='):
            sync_to_paths.append(Path(_require_nonempty(arg.split('=', 1)[1], '--sync-to')))
        elif arg == '--sync-to':
            sync_to_paths.append(Path(_take_value(args, i, arg)))
            i += 1
        elif arg not in KNOWN_FLAGS:
            # 静默忽略未知参数最危险的一种：把 --gloabl 这类拼错当成"没加",
            # 结果与预期相反却毫无提示。一律报错退出。
            print(f"错误: 未知参数 {arg}\n可用参数: "
                  f"{' '.join(sorted(KNOWN_FLAGS | KNOWN_VALUE_FLAGS))} --help")
            sys.exit(2)
        i += 1

    if not plugins_root.is_dir():
        print(f"错误: plugins 目录不存在 - {plugins_root}")
        sys.exit(1)

    plugins = discover_plugins(plugins_root)
    if not plugins:
        print(f"错误: 未发现任何含 skills/ 子目录的插件 - {plugins_root}")
        sys.exit(1)

    # 打包前先过规范硬门: 有 Critical 就不该打出包来, 更不该同步到下游项目。
    # --skip-check 是逃生阀(硬门自身出问题时不至于把打包也堵死), 常规不用。
    if '--skip-check' not in sys.argv:
        rc, gate_crashed = _run_skillhub_check(project_root)
        if gate_crashed:
            if rc < 0:
                print(f"\n(硬门被信号 {-rc} 终止 —— 常见于 OOM 被内核杀死)")
            elif rc not in (0, 1, 2):
                print(f"\n(硬门返回未约定的退出码 {rc};全仓约定只有 0/1/2)")
            # 刻意仍然中止: 硬门崩了就等于这一轮没有任何规范保障, 放行会让
            # 「硬门坏了」以打包成功的形态静默存在。但措辞必须说实话 ——
            # 说成「发现 Critical」会让人去改根本没错的产物。
            print("\n❌ 规范硬门自身异常(不是产物违规), 已中止打包。")
            print("   上方 stderr 即异常现场, 修硬门; 确需先出包加 --skip-check。")
            sys.exit(1)
        if rc == 1:
            print("\n❌ 规范硬门发现 Critical 问题, 已中止打包。")
            print("   修完再打包; 确需绕过(硬门自身有问题时)加 --skip-check。")
            sys.exit(1)
        if rc == 2:
            print("⚠ 规范硬门无法执行(输入错误), 继续打包但请排查 check_skillhub.py")

        # 共享段一致性: 同名副本(如四份 flow-orchestration.md / qr_orchestration.py)
        # 必须逐字节相同。漏改会让两份判据静默分叉、其中一份带着旧缺陷继续全绿,
        # 而下游会把两份都当权威。与 check_skillhub 同一套崩溃/放行口径。
        rc2, seg_crashed = _run_shared_segment_check(project_root)
        if seg_crashed:
            if rc2 < 0:
                print(f"\n(共享段检查被信号 {-rc2} 终止 —— 常见于 OOM)")
            elif rc2 not in (0, 1, 2):
                print(f"\n(共享段检查返回未约定的退出码 {rc2};全仓约定只有 0/1/2)")
            print("\n❌ 共享段检查自身异常(不是产物违规), 已中止打包。")
            print("   修 check_shared_segment_sync.py; 确需先出包加 --skip-check。")
            sys.exit(1)
        if rc2 == 1:
            print("\n❌ 同名共享段副本不一致(segment_drift), 已中止打包。")
            print("   改一处必须四处同改; 确需绕过加 --skip-check。")
            sys.exit(1)
        if rc2 == 2:
            print("⚠ 共享段检查无法执行(输入错误), 继续打包但请排查")

    # 两个子目录:skill 独立包 / 标准插件包
    skills_out = output_dir / 'skills'
    plugins_out = output_dir / 'plugins'
    skills_out.mkdir(parents=True, exist_ok=True)
    plugins_out.mkdir(parents=True, exist_ok=True)

    # 清理旧的打包文件(含历史平铺在 output/ 根的旧产物 + 两个子目录)
    for old_zip in list(output_dir.glob('*.zip')) + \
            list(skills_out.glob('*.zip')) + list(plugins_out.glob('*.zip')):
        old_zip.unlink()

    packed = []

    for plugin_dir, skills_dir in plugins:
        # 逐个 skill 打包 → output/skills/{skill}.zip
        for skill_dir in iter_skill_dirs(skills_dir):
            zip_name = f"{skill_dir.name}.zip"
            zip_path = skills_out / zip_name
            zip_directory(skill_dir, zip_path)
            size_kb = zip_path.stat().st_size / 1024
            packed.append((skill_dir.name, zip_name, size_kb))
            print(f"  ✓ skills/{zip_name} ({size_kb:.1f} KB)")

        # 打包标准插件包 → output/plugins/{plugin}.zip
        # (含 plugin.json + README.md + skills/ 全部 skill,解压即得 {plugin}/ 目录、可直接安装)
        plugin_zip_name = f"{plugin_dir.name}.zip"
        plugin_zip_path = plugins_out / plugin_zip_name
        with zipfile.ZipFile(plugin_zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for file in sorted(plugin_dir.rglob('*')):
                if file.is_file() and not should_exclude(file.relative_to(plugin_dir)):
                    arcname = Path(plugin_dir.name) / file.relative_to(plugin_dir)
                    zf.write(file, arcname)
        plugin_size_kb = plugin_zip_path.stat().st_size / 1024
        print(f"  ✓ plugins/{plugin_zip_name} ({plugin_size_kb:.1f} KB)")

    print(f"\n打包完成: {len(packed)} 个 skill 包 → {skills_out}/ ; "
          f"{len(plugins)} 个标准插件包 → {plugins_out}/")

    # 同步
    if do_sync:
        skill_dirs = collect_all_skill_dirs(plugins)
        sync_skills(skill_dirs, extra_targets=sync_to_paths,
                    extra_exclude=sync_to_exclude,
                    include_global=include_global)
    else:
        print("\n提示: 加 --sync --sync-to PATH 可同步 skill 到指定项目目录")
        print("      系统全局 ~/.claude/skills/ 默认不写,需要时显式加 --global")


if __name__ == "__main__":
    main()
