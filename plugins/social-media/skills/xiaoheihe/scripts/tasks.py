"""
tasks.py — 小黑盒「每日任务 / 营销」类写操作：签到、领券、关注、删帖、发游戏评价。

所有接口都需要 pkey 登录态（Cookie），按 App/Web 契约签名（hkey + 写请求 _rnd）。
这些属营销/任务自动化，平台风控较严，调用方须自行确保账号合规、控制频率。
日志只记结论，不打印 Cookie。

参考端点（2026-12 由 yowiv08/heybox 等公开实现整理，随上游可能变化）：
  签到           GET  /task/sign_v3/sign
  签到状态       GET  /task/sign_v3/get_sign_state
  任务列表       GET  /task/list_v2/
  领券详情/列表  GET  /mall/coupon/center/detail/   (query: cate=game&limit&lastval&need_is_get)
  领取单券       GET  /mall/coupon/center/get/       (query: item_id&session)
  关注用户       POST /bbs/app/profile/follow/user/web
  删帖           POST /bbs/app/link/delete           (form: link_id)
  发游戏评价     POST /bbs/app/api/link/post          (form: link_tag=3&appid&score&text&game_impression_post_type=2)
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heybox_client as hb  # noqa: E402

# ── 端点 ────────────────────────────────────────────────────────────────────
PATH_SIGN = "/task/sign_v3/sign"
PATH_SIGN_STATE = "/task/sign_v3/get_sign_state"
PATH_TASK_LIST = "/task/list_v2/"
PATH_COUPON_DETAIL = "/mall/coupon/center/detail/"
PATH_COUPON_GET = "/mall/coupon/center/get/"
PATH_FOLLOW = "/bbs/app/profile/follow/user/web"
PATH_DELETE_POST = "/bbs/app/link/delete"
PATH_POST = "/bbs/app/api/link/post"

# 定时抢券 / 0元抽奖
PATH_COUPON_SPECIAL = "/mall/coupon/center/detail_special/"
PATH_COUPON_RUSH = "/mall/coupon/center/get_time_limit/"
PATH_ROLL_ROOMS = "/store/roll_room_v2/room_list"
PATH_ROLL_HOME = "/store/roll_room_v2/get_home_info"
PATH_ROLL_TICKETS = "/store/roll_room_v2/ticket_list"
PATH_ROLL_JOIN = "/store/roll_room_v2/join"
PATH_ROLL_REPORT = "/store/roll_room_v2/data_report"
PATH_ROLL_FOLLOW = "/bbs/app/profile/follow/user/web"
DATA_BASE = "https://data.xiaoheihe.cn"


def _require_cookies(cookies: Dict[str, str]) -> Dict[str, str]:
    if not cookies:
        raise RuntimeError("该操作需要登录 Cookie（先用 login-wait 扫码登录，或 --cookie 提供）")
    return cookies


def _get_signed(path: str, params: Dict[str, Any], cookies: Dict[str, str],
                now: Optional[int] = None) -> Any:
    signed = hb.sign_params(path, {**hb.WEB_CLIENT_PARAMS, "heybox_id": cookies.get("heybox_id", "-1"),
                                   **{k: str(v) for k, v in params.items()}}, now=now)
    return hb.http_get(path, signed, cookies=cookies, referer=hb.WEB_BASE + "/")


def _post_signed(path: str, form: Dict[str, Any], cookies: Dict[str, str]) -> Any:
    params = hb.write_params(path, {"heybox_id": cookies.get("heybox_id", "-1")})
    return hb.http_post(path, params, {k: str(v) for k, v in form.items()}, cookies=cookies,
                        referer=hb.WEB_BASE + "/")


# ── 签到 ────────────────────────────────────────────────────────────────────


def sign(cookies: Dict[str, str]) -> Dict[str, Any]:
    """每日签到；state=ignore 表示今天已签。"""
    _require_cookies(cookies)
    resp = _get_signed(PATH_SIGN, {}, cookies)
    if isinstance(resp, dict) and resp.get("status") not in ("ok", ""):
        return {"ok": False, "msg": resp.get("msg") or resp.get("status"), "raw": resp}
    state = ((resp.get("result") or {}).get("state")) if isinstance(resp, dict) else None
    if state == "ignore":
        return {"ok": True, "already": True, "msg": "今日已签到"}
    import time
    time.sleep(0.8)
    final = _get_signed(PATH_SIGN_STATE, {}, cookies)
    result = final.get("result") or {} if isinstance(final, dict) else {}
    return {
        "ok": final.get("status") == "ok" if isinstance(final, dict) else False,
        "already": False,
        "coin": result.get("sign_in_coin"),
        "exp": result.get("sign_in_exp"),
        "streak": result.get("sign_in_streak"),
        "state": result.get("state"),
    }


def task_list(cookies: Dict[str, str]) -> Dict[str, Any]:
    _require_cookies(cookies)
    resp = _get_signed(PATH_TASK_LIST, {}, cookies)
    result = resp.get("result") or {} if isinstance(resp, dict) else {}
    tasks = result.get("tasks") or result.get("list") or []
    return {"coin": result.get("coin"), "count": len(tasks) if isinstance(tasks, list) else 0,
            "tasks": [
                {"task_id": t.get("task_id"), "title": t.get("title"), "state": t.get("state"),
                 "award": t.get("award_text") or t.get("award")}
                for t in tasks if isinstance(t, dict)
            ] if isinstance(tasks, list) else []}


# ── 领券 ────────────────────────────────────────────────────────────────────


def _is_claimable(item: Dict[str, Any]) -> bool:
    return (not item.get("is_get")) and (not item.get("is_limit")) and item.get("state") == 0


def claim_coupons(cookies: Dict[str, str], max_pages: int = 50, limit: int = 20,
                  delay_s: float = 0.3, dry_run: bool = False) -> Dict[str, Any]:
    """分页扫描可领券并逐张领取。返回成功/失败统计与明细。"""
    _require_cookies(cookies)
    import time
    targets: List[Dict[str, Any]] = []
    seen = set()
    lastval = "0"
    session: Optional[int] = None
    for page in range(1, max_pages + 1):
        params = {"primary_id": "", "sub_id": "", "cate": "game", "app_version": "999.0.4",
                  "limit": str(limit), "lastval": lastval, "need_is_get": "0"}
        resp = _get_signed(PATH_COUPON_DETAIL, params, cookies)
        if not isinstance(resp, dict) or resp.get("status") != "ok":
            raise RuntimeError(f"领券列表失败: {resp.get('msg') if isinstance(resp, dict) else resp}")
        result = resp.get("result") or {}
        if session is None and isinstance(result.get("session"), int):
            session = result["session"]
        for item in result.get("games") or []:
            if not isinstance(item, dict) or not _is_claimable(item):
                continue
            iid = str(item.get("id") or "")
            if iid and iid not in seen:
                seen.add(iid)
                targets.append({"id": iid, "name": item.get("name")})
        nxt = result.get("lastval")
        if result.get("need_is_get") == 1 or not nxt or str(nxt) == lastval:
            break
        lastval = str(nxt)

    if dry_run:
        return {"dry_run": True, "claimable_count": len(targets), "targets": targets}

    ok_count = 0
    detail: List[Dict[str, Any]] = []
    for t in targets:
        # 每次领取前刷新会话（页面过期时）
        if session is None:
            session = _refresh_coupon_session(cookies)
        resp = _get_signed(PATH_COUPON_GET, {"item_id": t["id"], "session": session}, cookies)
        r = resp.get("result") if isinstance(resp, dict) else {}
        success = isinstance(r, dict) and r.get("success") == 1
        if not success and isinstance(r, dict) and "过期" in str(r.get("error_msg", "")):
            session = _refresh_coupon_session(cookies)
            resp = _get_signed(PATH_COUPON_GET, {"item_id": t["id"], "session": session}, cookies)
            r = resp.get("result") if isinstance(resp, dict) else {}
            success = isinstance(r, dict) and r.get("success") == 1
        ok_count += 1 if success else 0
        detail.append({"item_id": t["id"], "name": t.get("name"), "ok": success})
        if isinstance(resp, dict) and resp.get("status") == "login":
            break
        if delay_s:
            time.sleep(delay_s)
    return {"ok": ok_count, "failed": len(detail) - ok_count, "detail": detail}


def _refresh_coupon_session(cookies: Dict[str, str]) -> Optional[int]:
    resp = _get_signed(PATH_COUPON_DETAIL, {"primary_id": "", "sub_id": "", "cate": "game",
                                            "app_version": "999.0.4", "limit": "20",
                                            "lastval": "0", "need_is_get": "0"}, cookies)
    result = resp.get("result") if isinstance(resp, dict) else {}
    s = result.get("session") if isinstance(result, dict) else None
    return s if isinstance(s, int) else None


# ── 关注 / 删帖 / 游戏评价 ───────────────────────────────────────────────────


def follow_user(cookies: Dict[str, str], user_id: str) -> Dict[str, Any]:
    _require_cookies(cookies)
    resp = _post_signed(PATH_FOLLOW, {"user_id": str(user_id)}, cookies)
    return {"ok": isinstance(resp, dict) and resp.get("status") in ("ok", ""),
            "user_id": user_id, "msg": resp.get("msg") if isinstance(resp, dict) else None}


def delete_post(cookies: Dict[str, str], link_id: str) -> Dict[str, Any]:
    _require_cookies(cookies)
    resp = _post_signed(PATH_DELETE_POST, {"link_id": str(link_id)}, cookies)
    return {"ok": isinstance(resp, dict) and resp.get("status") in ("ok", ""), "link_id": link_id}


def game_review(cookies: Dict[str, str], appid: str, score: int, text: str) -> Dict[str, Any]:
    """发游戏评价帖（link_tag=3）。"""
    _require_cookies(cookies)
    form = {
        "link_tag": "3", "appid": str(appid), "score": str(score),
        "text": json.dumps([{"type": "text", "text": text}], ensure_ascii=False),
        "game_impression_post_type": "2",
    }
    params = hb.write_params(PATH_POST, {"h_src": ""})
    resp = hb.http_post(PATH_POST, params, form, cookies=cookies, referer=hb.WEB_BASE + "/")
    ok = isinstance(resp, dict) and resp.get("status") in ("ok", "")
    return {"ok": ok, "link_id": (resp.get("result") or {}).get("link_id") if ok else None,
            "msg": resp.get("msg") if isinstance(resp, dict) else None}


# ── 定时抢券（单次，有界窗口，无内部长睡/调度）────────────────────────────────
#
# 设计：脚本本身**不等待开抢时刻**（定时交由 Agent 定时器）。调用方在「开抢时刻」触发本命令，
# 脚本只在 `window_seconds` 窗口内并发重试抢券，结束即返回。
# 若要提前 N 秒预热，用 --prewarm 只在窗口开始前 ≤N 秒时短暂 sleep；不做跨分钟级等待。


def _special_targets(cookies: Dict[str, str]) -> List[Dict[str, Any]]:
    resp = _get_signed(PATH_COUPON_SPECIAL, {}, cookies)
    if not isinstance(resp, dict) or resp.get("status") not in ("ok", ""):
        raise RuntimeError(f"限时券列表失败: {resp.get('msg') if isinstance(resp, dict) else resp}")
    special = (resp.get("result") or {}).get("special") or {}
    targets: List[Dict[str, Any]] = []
    for group in ("processing", "not_start", "closed"):
        for item in special.get(group) or []:
            if not isinstance(item, dict):
                continue
            act_id = str(item.get("act_id") or "")
            pool_id = str(item.get("id") or "")
            if not item.get("is_limit") or not act_id:
                continue
            targets.append({"act_id": act_id, "pool_id": pool_id,
                            "name": item.get("name") or item.get("tag"), "group": group,
                            "is_get": bool(item.get("is_get"))})
    # 去重 act:pool
    seen, uniq = set(), []
    for t in targets:
        k = f"{t['act_id']}:{t['pool_id']}"
        if k not in seen:
            seen.add(k)
            uniq.append(t)
    return uniq


def _rush_session(cookies: Dict[str, str]) -> Optional[int]:
    resp = _get_signed(PATH_COUPON_DETAIL, {"primary_id": "", "sub_id": "", "cate": "flash_sale",
                                             "app_version": "999.0.4", "limit": "20",
                                             "lastval": "0", "need_is_get": "0"}, cookies)
    result = resp.get("result") if isinstance(resp, dict) else {}
    s = result.get("session") if isinstance(result, dict) else None
    return s if isinstance(s, int) else None


def _rush_one(cookies: Dict[str, str], act_id: str, pool_id: str, session: Optional[int]) -> Dict[str, Any]:
    params = hb.sign_params(PATH_COUPON_RUSH, {**hb.WEB_CLIENT_PARAMS,
                                               "heybox_id": cookies.get("heybox_id", "-1")})
    resp = hb.http_post(PATH_COUPON_RUSH, params,
                        {"act_id": act_id, "pool_id": pool_id, "session": session or ""},
                        cookies=cookies, referer=hb.WEB_BASE + "/")
    r = resp.get("result") if isinstance(resp, dict) else {}
    ok = isinstance(r, dict) and r.get("success") == 1
    msg = ""
    if isinstance(r, dict):
        msg = str(r.get("error_msg") or "")
    terminal = any(x in msg for x in ("已抢光", "已结束", "已领取", "已抢过", "库存不足"))
    return {"act_id": act_id, "pool_id": pool_id, "ok": ok, "terminal": terminal,
            "msg": msg or (resp.get("msg") if isinstance(resp, dict) else "")}


def rush_coupons(cookies: Dict[str, str], window_seconds: float = 5.0, interval: float = 0.25,
                 parallel: int = 6, prewarm: float = 0.0, targets: Optional[List[str]] = None,
                 dry_run: bool = False) -> Dict[str, Any]:
    """在 window_seconds 窗口内并发抢限时券（**单次调用，无跨分钟等待**）。

    targets：可选 ["act_id:pool_id", ...] 指定目标；否则自动发现 detail_special 的限时券。
    dry_run：只列出目标，不抢。
    """
    _require_cookies(cookies)
    if targets:
        parsed = []
        for raw in targets:
            act, _, pool = raw.partition(":")
            parsed.append({"act_id": act.strip(), "pool_id": pool.strip(), "name": raw})
        items = parsed
    else:
        items = _special_targets(cookies)
        items = [t for t in items if not t.get("is_get") and t.get("group") != "closed"]

    if not items:
        return {"ok": True, "msg": "无进行中/待开始的限时券", "targets": []}
    if dry_run:
        return {"dry_run": True, "count": len(items), "targets": items}

    import time as _t
    if prewarm > 0:
        _t.sleep(min(prewarm, 30))  # 仅窗口前短暂预热，不做分钟级等待
    session = _rush_session(cookies)
    results: List[Dict[str, Any]] = []
    done = set()
    deadline = _t.time() + max(1.0, window_seconds)
    while _t.time() < deadline and len(done) < len(items):
        pending = [it for it in items if f"{it['act_id']}:{it['pool_id']}" not in done]
        for i in range(0, len(pending), max(1, parallel)):
            batch = pending[i:i + max(1, parallel)]
            for it in batch:
                r = _rush_one(cookies, it["act_id"], it["pool_id"], session)
                results.append(r)
                if r["ok"] or r["terminal"]:
                    done.add(f"{it['act_id']}:{it['pool_id']}")
            if _t.time() >= deadline:
                break
        if len(done) >= len(items):
            break
        _t.sleep(interval)
    success = sum(1 for r in results if r["ok"])
    return {"ok": success > 0 or len(done) == len(items), "success": success,
            "done": len(done), "total": len(items),
            "result": results[-max(len(items), 1):]}


# ── 0 元抽奖（单次：发现活动 → 做可自动完成的任务 → 参与）──────────────────────


def _roll_rooms(cookies: Dict[str, str], pages: int = 10, limit: int = 15) -> List[Dict[str, Any]]:
    awards, seen = [], set()
    for page in range(pages):
        resp = _get_signed(PATH_ROLL_ROOMS, {"limit": limit, "offset": page * limit}, cookies)
        if not isinstance(resp, dict) or resp.get("status") not in ("ok", ""):
            break
        rows = resp.get("result")
        if not isinstance(rows, list) or not rows:
            break
        for it in rows:
            aid = str(it.get("award_id") or "") if isinstance(it, dict) else ""
            if aid and aid not in seen and it.get("status") == 0:
                seen.add(aid)
                awards.append({"award_id": aid, "award_name": it.get("award_name")})
        if len(rows) < limit:
            break
    return awards


def _roll_home(cookies: Dict[str, str], award_id: str) -> Dict[str, Any]:
    resp = _get_signed(PATH_ROLL_HOME, {"os_type": "web", "award_id": award_id}, cookies)
    if not isinstance(resp, dict) or resp.get("status") not in ("ok", ""):
        raise RuntimeError(f"抽奖详情失败: {resp.get('msg') if isinstance(resp, dict) else resp}")
    return resp.get("result") or {}


def _roll_tasks(home: Dict[str, Any]) -> List[Dict[str, Any]]:
    tasks = list(home.get("front_task") or []) + list(home.get("task_list") or [])
    return [t for t in tasks if isinstance(t, dict)]


def _roll_join(cookies: Dict[str, str], award_id: str) -> Dict[str, Any]:
    params = hb.sign_params(PATH_ROLL_JOIN, {**hb.WEB_CLIENT_PARAMS,
                                             "os_type": "web", "heybox_id": cookies.get("heybox_id", "-1")})
    return hb.http_post(PATH_ROLL_JOIN, params, {"award_id": award_id}, cookies=cookies,
                        referer=hb.WEB_BASE + "/")


def _roll_follow(cookies: Dict[str, str], user_id: str) -> Dict[str, Any]:
    return _post_signed(PATH_ROLL_FOLLOW, {"following_id": str(user_id)}, cookies)


def _roll_share(cookies: Dict[str, str], award_id: str, task: Dict[str, Any]) -> Dict[str, Any]:
    """分享任务：上报 data_report（task_key=share_act）。分享链接抓取/多端上报从简，风控下可能不生效。"""
    return hb.http_post(PATH_ROLL_REPORT, hb.sign_params(PATH_ROLL_REPORT, dict(hb.WEB_CLIENT_PARAMS)),
                        {"report_type": "1", "task_type": str(task.get("task_key") or ""),
                         "task_id": str(task.get("task_id") or "")}, cookies=cookies,
                        referer=hb.WEB_BASE + "/")


def _extract_follow_uid(task: Dict[str, Any]) -> str:
    import urllib.parse
    proto = str(task.get("jump_protocol") or "")
    if proto.startswith("heybox://"):
        try:
            obj = json.loads(urllib.parse.unquote(proto[len("heybox://"):]))
            uid = str(obj.get("user_id") or "")
            return uid if uid.isdigit() else ""
        except ValueError:
            return ""
    return ""


def roll_awards(cookies: Dict[str, str], max_awards: int = 10, auto_join: bool = True,
                auto_tasks: bool = True, dry_run: bool = False,
                award_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """0 元抽奖（单次）：发现进行中活动，尽可能自动完成可做任务，然后参与。

    只处理「能纯 HTTP 自动完成」的任务（关注 / 部分分享上报）；Steam 心愿单、浏览停留等需客户端行为的任务
    会跳过并在结果中标注 unsupported。
    """
    _require_cookies(cookies)
    awards = ([{"award_id": a, "award_name": ""} for a in award_ids]
              if award_ids else _roll_rooms(cookies))
    if not awards:
        return {"ok": True, "msg": "未发现进行中的抽奖活动", "awards": []}
    awards = awards[:max_awards]
    if dry_run:
        return {"dry_run": True, "count": len(awards), "awards": awards}

    summary = []
    for a in awards:
        aid = a["award_id"]
        try:
            home = _roll_home(cookies, aid)
            joined = bool(home.get("joined"))
            done_follow, done_share, skipped = 0, 0, []
            if auto_tasks:
                for t in _roll_tasks(home):
                    if t.get("finished"):
                        continue
                    key = str(t.get("task_key") or "")
                    if key in ("focus_on", "focus_on_homeowner"):
                        uid = _extract_follow_uid(t)
                        if uid:
                            r = _roll_follow(cookies, uid)
                            done_follow += 1 if isinstance(r, dict) and r.get("status") in ("ok", "") else 0
                        else:
                            skipped.append("follow(no uid)")
                    elif key == "share_act":
                        _roll_share(cookies, aid, t)
                        done_share += 1
                    else:
                        skipped.append(key or t.get("task_id"))
            joined_now = False
            if auto_join and not joined:
                _roll_join(cookies, aid)
                home = _roll_home(cookies, aid)
                joined_now = bool(home.get("joined"))
            tasks_now = _roll_tasks(home)
            all_done = bool(home.get("joined")) and (not tasks_now or all(t.get("finished") for t in tasks_now))
            summary.append({"award_id": aid, "name": a.get("award_name"), "joined": bool(home.get("joined")),
                            "joined_now": joined_now, "follow_done": done_follow, "share_done": done_share,
                            "all_done": all_done, "skipped": skipped})
        except Exception as exc:  # 单个活动失败不影响其它
            summary.append({"award_id": aid, "error": str(exc)[:120]})
    return {"ok": True, "processed": len(summary), "awards": summary}
