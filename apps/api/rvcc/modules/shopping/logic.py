"""Pure helpers for shopping lists: turning Home Assistant's answers into list items and categories.

No I/O here, so the rules (metadata join, quantities as text, category order) are easy to test.
"""

from typing import Any

# Buy Me a Pie's own display order of its 29 product groups. Group 0 (uncategorized) comes last and
# has no colour. Colours always come from the integration, never from here.
GROUP_ORDER: tuple[int, ...] = (7, 6, 5, 4, 3, 2, 1, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22,
                                23, 24, 25, 26, 27, 28, 0)
STATUSES = ("needs_action", "completed")


def is_shopping_list(attributes: dict | None) -> bool:
    """A Buy Me a Pie list: a todo entity whose attributes carry source_list_id."""
    return isinstance(attributes, dict) and attributes.get("source_list_id") not in (None, "")


def list_name(entity_id: str, attributes: dict | None, friendly: str | None = None) -> str:
    attrs = attributes or {}
    name = attrs.get("source_list_name") or friendly or attrs.get("friendly_name")
    if name:
        return str(name)[:80]
    return entity_id.split(".", 1)[-1].replace("buymeapie_", "").replace("_", " ").title()


def outstanding(state: str | None) -> int | None:
    """The entity state is the number of items still to buy. None when unknown (never 0 for unknown)."""
    try:
        n = int(float(str(state)))
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def _int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _text(v: Any) -> str:
    """Quantities are text ("2", "2 lb", "1 gallon"); numbers from JSON are shown as they are."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def metadata_by_uid(raw: Any) -> dict[str, dict]:
    """item_metadata as {uid: {group_id, amount, color}}. Accepts a dict keyed by uid or a list of dicts with uid."""
    out: dict[str, dict] = {}
    if isinstance(raw, dict):
        for uid, m in raw.items():
            if isinstance(m, dict):
                out[str(uid)] = m
    elif isinstance(raw, list):
        for m in raw:
            if isinstance(m, dict) and m.get("uid") is not None:
                out[str(m["uid"])] = m
    return out


def join_items(items: Any, metadata: Any) -> list[dict]:
    """Items from todo.get_items joined with the entity's item_metadata by uid.

    Items without a uid are dropped (they could not be checked off or deleted safely).
    """
    meta = metadata_by_uid(metadata)
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or not it.get("uid"):
            continue
        uid = str(it["uid"])
        m = meta.get(uid, {})
        group = _int(m.get("group_id"))
        group = group if group is not None and group >= 0 else 0
        quantity = _text(it.get("description")) or _text(m.get("amount"))
        color = m.get("color") if group != 0 and isinstance(m.get("color"), str) else None
        out.append({
            "uid": uid,
            "name": _text(it.get("summary")),
            "quantity": quantity,
            "status": it.get("status") if it.get("status") in STATUSES else "needs_action",
            "group_id": group,
            "color": color,
        })
    return out


def _cat(gid: int, value: Any) -> dict:
    if isinstance(value, str):
        return {"group_id": gid, "name": "", "color": value}
    v = value if isinstance(value, dict) else {}
    color = v.get("color") if isinstance(v.get("color"), str) else None
    name = v.get("name") or v.get("title") or ""
    return {"group_id": gid, "name": str(name)[:60], "color": None if gid == 0 else color}


def categories(raw: Any) -> list[dict]:
    """The category palette in Buy Me a Pie's order. Accepts a list of dicts or {group_id: colour or dict}.

    Known groups follow GROUP_ORDER; any group Buy Me a Pie adds later keeps its place in the answer,
    after the known ones and before group 0. Never sorted numerically.
    """
    found: list[dict] = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            gid = _int(k)
            if gid is not None:
                found.append(_cat(gid, v))
    elif isinstance(raw, list):
        for v in raw:
            if isinstance(v, dict):
                gid = _int(v.get("group_id", v.get("id")))
                if gid is not None:
                    found.append(_cat(gid, v))
    seen: set[int] = set()
    unique = []
    for c in found:
        if c["group_id"] not in seen:
            seen.add(c["group_id"])
            unique.append(c)
    rank = {g: i for i, g in enumerate(GROUP_ORDER)}
    known = sorted((c for c in unique if c["group_id"] in rank and c["group_id"] != 0), key=lambda c: rank[c["group_id"]])
    extra = [c for c in unique if c["group_id"] not in rank]
    zero = [c for c in unique if c["group_id"] == 0]
    return known + extra + zero


def item_text(name: str, quantity: str | None) -> str:
    """The add_item shorthand: "Milk:2". A name already written as shorthand is passed on unchanged."""
    name = name.strip()
    q = (quantity or "").strip()
    return f"{name}:{q}" if q else name


def products(raw: Any, limit: int) -> list[dict]:
    """search_products answer -> [{name, group_id, color, use_count}]."""
    out = []
    for p in raw if isinstance(raw, list) else []:
        if not isinstance(p, dict) or not p.get("title"):
            continue
        gid = _int(p.get("group_id"))
        gid = gid if gid is not None and gid >= 0 else 0
        out.append({"name": str(p["title"])[:120], "group_id": gid,
                    "color": p.get("color") if gid and isinstance(p.get("color"), str) else None,
                    "use_count": _int(p.get("use_count")) or 0})
    return out[:limit]


def cache_key(entity_id: str) -> str:
    return f"list:{entity_id}"

