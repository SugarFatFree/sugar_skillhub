"""
parse.py — 把小红书接口的原始响应规整成统一、稳定的字段结构。

上游字段名随改版变化频繁，这里按「候选键降级 + 类型收敛」提取，缺项给空值而非报错，
保证调用方拿到稳定的 schema（见 references/xhs-web-api.md「输出 schema」）。
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List, Optional

_NOTE_ID_RE = re.compile(r"/(?:explore|discovery/item)/([0-9a-zA-Z]+)")
_XSEC_RE = re.compile(r"[?&]xsec_token=([^&]+)")

# 首页推荐分类
HOME_CATEGORIES = {
    "推荐": "homefeed_recommend", "穿搭": "homefeed.fashion_v3", "美食": "homefeed.food_v3",
    "彩妆": "homefeed.cosmetics_v3", "影视": "homefeed.movie_and_tv_v3", "职场": "homefeed.career_v3",
    "情感": "homefeed.love_v3", "家居": "homefeed.household_product_v3", "游戏": "homefeed.gaming_v3",
    "旅行": "homefeed.travel_v3", "健身": "homefeed.fitness_v3",
}


def normalize_category(value: str) -> str:
    """把「美食」这类中文或已是的 homefeed_xxx 归一成接口值。"""
    if not value:
        return "homefeed_recommend"
    return HOME_CATEGORIES.get(value, value)


_SHORT_RE = re.compile(r"https?://xhslink\.(?:cn|com)/[0-9A-Za-z/_?=&%-]+", re.IGNORECASE)


def is_short_link(text: str) -> bool:
    return bool(_SHORT_RE.search(text or ""))


def extract_short_link(text: str) -> Optional[str]:
    m = _SHORT_RE.search(text or "")
    return m.group(0) if m else None


def nowatermark_image(url: str) -> str:
    """把带尺寸/水印后缀的图片地址还原为原图：去掉 query，保留 fileId 直连。

    小红书图片 CDN 形如 `https://sns-webpic.../<fileId>!nd_dft_wlteh_webp_3`，
    去掉 `!...` 后缀与 query 即可拿到无水印原图（fileId 直连 sns-img-qc）。
    """
    if not url:
        return url
    base = url.split("?", 1)[0]
    # 去掉 `!` 之后的处理参数
    if "!" in base:
        base = base.split("!", 1)[0]
    return base


def extract_note_ref(text: str) -> Dict[str, Optional[str]]:
    """从分享链接中抽取 note_id 与 xsec_token。"""
    if not text:
        return {"note_id": None, "xsec_token": None}
    m = _NOTE_ID_RE.search(text)
    token = _XSEC_RE.search(text)
    note_id = m.group(1) if m else None
    xsec_token = urllib.parse.unquote(token.group(1)) if token else None
    return {"note_id": note_id, "xsec_token": xsec_token}


def _pick(node: Dict[str, Any], *keys: str) -> str:
    for k in keys:
        v = node.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def parse_search(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """解析 /search/notes：items 里可能有 note_card（图文/视频）。"""
    data = payload.get("data") or payload.get("result") or {}
    items = data.get("items") if isinstance(data, dict) else None
    notes: List[Dict[str, Any]] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        card = item.get("note_card") if isinstance(item.get("note_card"), dict) else item
        note_id = _pick(item, "id") or _pick(card, "note_id", "id")
        if not note_id:
            continue
        user = card.get("user") if isinstance(card.get("user"), dict) else {}
        interact = card.get("interact_info") if isinstance(card.get("interact_info"), dict) else {}
        cover = card.get("cover") if isinstance(card.get("cover"), dict) else {}
        notes.append({
            "note_id": note_id,
            "xsec_token": _pick(item, "xsec_token") or _pick(card, "xsec_token"),
            "title": _pick(card, "display_title", "title"),
            "type": _pick(card, "type"),
            "author": _pick(user, "nickname", "nick_name"),
            "user_id": _pick(user, "user_id", "userid"),
            "liked_count": _pick(interact, "liked_count"),
            "cover": _pick(cover, "url_default", "url"),
        })
    return notes


def parse_note(payload: Dict[str, Any]) -> Dict[str, Any]:
    """解析 /feed：返回标题、正文、图片、视频、作者、互动数。"""
    data = payload.get("data") or payload.get("result") or {}
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise RuntimeError("没拿到笔记内容（可能已删除、需登录，或 xsec_token 失效）")
    first = items[0] if isinstance(items[0], dict) else {}
    card = first.get("note_card") if isinstance(first.get("note_card"), dict) else first
    user = card.get("user") if isinstance(card.get("user"), dict) else {}
    interact = card.get("interact_info") if isinstance(card.get("interact_info"), dict) else {}

    images: List[str] = []
    for img in card.get("image_list") or []:
        if isinstance(img, dict):
            url = _pick(img, "url_default", "url", "url_pre")
            if url:
                images.append(url)
    video = ""
    v = card.get("video")
    if isinstance(v, dict):
        media = v.get("media") if isinstance(v.get("media"), dict) else {}
        stream = media.get("stream") if isinstance(media.get("stream"), dict) else {}
        for key in ("h264", "h265", "av1"):
            arr = stream.get(key)
            if isinstance(arr, list) and arr and isinstance(arr[0], dict):
                video = _pick(arr[0], "master_url")
                if video:
                    break

    tags = [t.get("name") for t in (card.get("tag_list") or []) if isinstance(t, dict) and t.get("name")]
    return {
        "note_id": _pick(first, "id") or _pick(card, "note_id"),
        "title": _pick(card, "title", "display_title"),
        "description": _pick(card, "desc", "description"),
        "type": _pick(card, "type"),
        "author": _pick(user, "nickname", "nick_name"),
        "user_id": _pick(user, "user_id", "userid"),
        "url": f"https://www.xiaohongshu.com/explore/{_pick(first, 'id')}" if _pick(first, "id") else "",
        "stats": {
            "liked": _int(interact.get("liked_count")),
            "collected": _int(interact.get("collected_count")),
            "comment": _int(interact.get("comment_count")),
            "shared": _int(interact.get("shared_count")),
        },
        "images": images,
        "video": video,
        "tags": tags,
    }


def parse_homefeed(payload: Dict[str, Any]) -> Dict[str, Any]:
    """解析 /homefeed：items 里是笔记卡片，结构近 search（note_card）。"""
    data = payload.get("data") or payload.get("result") or {}
    items = data.get("items") if isinstance(data, dict) else None
    notes: List[Dict[str, Any]] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        card = item.get("note_card") if isinstance(item.get("note_card"), dict) else item
        note_id = _pick(item, "id") or _pick(card, "note_id", "id")
        if not note_id:
            continue
        user = card.get("user") if isinstance(card.get("user"), dict) else {}
        interact = card.get("interact_info") if isinstance(card.get("interact_info"), dict) else {}
        cover = card.get("cover") if isinstance(card.get("cover"), dict) else {}
        notes.append({
            "note_id": note_id,
            "xsec_token": _pick(item, "xsec_token") or _pick(card, "xsec_token"),
            "title": _pick(card, "display_title", "title"),
            "type": _pick(card, "type"),
            "author": _pick(user, "nickname", "nick_name"),
            "user_id": _pick(user, "user_id", "userid"),
            "liked_count": _pick(interact, "liked_count"),
            "cover": _pick(cover, "url_default", "url"),
        })
    return {
        "notes": notes,
        "cursor_score": _pick(data, "cursor_score") if isinstance(data, dict) else "",
    }


def parse_sub_comments(payload: Dict[str, Any]) -> Dict[str, Any]:
    """解析子评论响应：data.comments[]。"""
    data = payload.get("data") or payload.get("result") or {}
    rows = data.get("comments") if isinstance(data, dict) else None
    out: List[Dict[str, Any]] = []
    for c in rows if isinstance(rows, list) else []:
        if not isinstance(c, dict):
            continue
        user = c.get("user_info") if isinstance(c.get("user_info"), dict) else {}
        out.append({
            "comment_id": _pick(c, "id"),
            "content": _pick(c, "content"),
            "author": _pick(user, "nickname"),
            "like_count": _pick(c, "like_count"),
        })
    return {"sub_comments": out,
            "cursor": _pick(data, "cursor") if isinstance(data, dict) else "",
            "has_more": bool(data.get("has_more")) if isinstance(data, dict) else False}


def parse_comments(payload: Dict[str, Any]) -> Dict[str, Any]:
    """解析 /comment/page：顶层评论 + 每条的少量子评论。"""
    data = payload.get("data") or payload.get("result") or {}
    comments_raw = data.get("comments") if isinstance(data, dict) else None
    comments: List[Dict[str, Any]] = []
    for c in comments_raw if isinstance(comments_raw, list) else []:
        if not isinstance(c, dict):
            continue
        user = c.get("user_info") if isinstance(c.get("user_info"), dict) else {}
        subs = []
        for s in c.get("sub_comments") or []:
            if isinstance(s, dict):
                su = s.get("user_info") if isinstance(s.get("user_info"), dict) else {}
                subs.append({
                    "comment_id": _pick(s, "id"),
                    "content": _pick(s, "content"),
                    "author": _pick(su, "nickname"),
                    "like_count": _pick(s, "like_count"),
                })
        comments.append({
            "comment_id": _pick(c, "id"),
            "content": _pick(c, "content"),
            "author": _pick(user, "nickname"),
            "like_count": _pick(c, "like_count"),
            "sub_comments": subs,
        })
    return {
        "comments": comments,
        "cursor": _pick(data, "cursor") if isinstance(data, dict) else "",
        "has_more": bool(data.get("has_more")) if isinstance(data, dict) else False,
    }


def parse_user_notes(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = payload.get("data") or payload.get("result") or {}
    notes = parse_search({"data": {"items": data.get("notes") or []}})
    return {"notes": notes, "cursor": _pick(data, "cursor") if isinstance(data, dict) else "",
            "has_more": bool(data.get("has_more")) if isinstance(data, dict) else False}
