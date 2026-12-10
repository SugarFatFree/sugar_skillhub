"""
notify.py — 小黑盒通知轮询（@ 提及 / 评论回复）。

⚠️ 这是「常驻长轮询」形态：只有调用方**显式**执行 `notify` 子命令时才会运行，skill 本身不会常驻。
   默认单次轮询（--once）；持续轮询用 --watch --interval N，请自行用日志/管道消费输出。

端点（需 pkey 登录态）：
  GET /bbs/app/user/message   @ 提及：message_type=16/17；评论回复：list_type=0
响应解析对多变结构做候选键降级（result/data 下的 items/messages/list）。
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heybox_client as hb  # noqa: E402

PATH_MESSAGES = "/bbs/app/user/message"


def _id(node: Dict[str, Any], *keys: str) -> str:
    for k in keys:
        v = node.get(k)
        if v not in (None, ""):
            return str(v)
    return ""


def _first(node: Dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if node.get(k) not in (None, "", []):
            return node[k]
    return None


def parse_notifications(payload: Any, kind: str) -> List[Dict[str, Any]]:
    """把通知响应规整成 [{id, kind, sender_uid, sender, post_id, comment_id, text, create_at}]。"""
    body = (payload.get("result") or payload.get("data") or {}) if isinstance(payload, dict) else {}
    raw = _first(body, "items", "messages", "list") if isinstance(body, dict) else body
    out: List[Dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        sender = item.get("sender") or item.get("user_a") or item.get("user") or {}
        sender = sender if isinstance(sender, dict) else {}
        comment = item.get("comment") or item
        comment = comment if isinstance(comment, dict) else {}
        post = item.get("post") or item.get("link") or {}
        post = post if isinstance(post, dict) else {}
        out.append({
            "id": _id(item, "notification_id", "message_id", "id"),
            "kind": kind,
            "sender_uid": _id(sender, "uid", "heybox_id", "user_id"),
            "sender": _id(sender, "username", "nickname", "name"),
            "post_id": _id(item, "post_id", "link_id", "linkid") or _id(post, "post_id", "link_id", "id"),
            "comment_id": _id(comment, "comment_a_id", "comment_id", "reply_id", "id"),
            "text": _id(comment, "comment_a_text", "text", "content") or _id(item, "text", "content"),
            "create_at": item.get("create_at") or item.get("time"),
        })
    return out


def fetch(cookies: Dict[str, str], kind: str = "reply", offset: int = 0, limit: int = 20,
          cursor: Optional[str] = None) -> Dict[str, Any]:
    """单次拉取通知（**不循环、不定时**）。kind: reply(评论回复) / mention(@ 提及)。

    需要「持续监控」由调用方用 Agent 的定时器周期性执行本命令，并把返回的 next_cursor 回传。
    """
    if not cookies:
        raise RuntimeError("通知轮询需要登录 Cookie（先 login-wait 扫码登录）")
    params: Dict[str, Any] = {"offset": offset, "limit": limit, "no_more": "false", "os_type": "web",
                              "heybox_id": cookies.get("heybox_id", "-1")}
    if kind == "mention":
        params["message_type"] = 16
    else:
        params["list_type"] = 0
    signed = hb.sign_params(PATH_MESSAGES, {**hb.WEB_CLIENT_PARAMS, **{k: str(v) for k, v in params.items()}})
    payload = hb.http_get(PATH_MESSAGES, signed, cookies=cookies, referer=hb.WEB_BASE + "/")
    items = parse_notifications(payload, kind)
    result = {"kind": kind, "offset": offset, "fetched": len(items), "notifications": items}
    if cursor is not None:
        result.update(filter_new(items, cursor))
    return result


def filter_new(notifications: List[Dict[str, Any]], cursor: Optional[str]) -> Dict[str, Any]:
    """从一批通知里挑出「比游标更新」的条目（不做任何 sleep / 循环）。

    cursor 上一次返回的 next_cursor；`fetch` 子命令据此增量返回，调度交给 Agent 定时器。
    """
    items = list(notifications or [])
    new_items = items
    next_cursor = cursor
    # 用 id 字符串比较增量（游标仅做「是否已见」的粗粒度判断）
    if cursor:
        ids = [str(n.get("id") or "") for n in items]
        if cursor in ids:
            idx = ids.index(cursor)
            new_items = items[:idx]
    if items:
        next_cursor = str(items[0].get("id") or cursor or "")
    return {"new": new_items, "count": len(new_items), "next_cursor": next_cursor}
