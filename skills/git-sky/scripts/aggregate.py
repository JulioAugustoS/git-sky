"""Agregações puras (sem I/O) para o git-sky."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def get_zone(tz: str):
    """ZoneInfo(tz); em UTC sem tzdata (Windows) cai em `timezone.utc`. ValueError se inválido."""
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        if tz.strip().upper() == "UTC":
            return timezone.utc
        raise ValueError("fuso inválido: %s" % tz)


def calendar_stats(days: List[Dict[str, Any]], window_to: str) -> Dict[str, Any]:
    """Estatísticas do calendário de contribuições até `window_to` (inclusive)."""
    kept = sorted((d for d in days if d["date"] <= window_to), key=lambda d: d["date"])
    active = [d for d in kept if d["count"] > 0]

    longest = run = 0
    prev: Optional[date] = None
    for d in active:
        cur = date.fromisoformat(d["date"])
        run = run + 1 if prev is not None and cur - prev == timedelta(days=1) else 1
        longest = max(longest, run)
        prev = cur

    biggest = None
    for d in active:  # ordenado por data: só substitui se estritamente maior
        if biggest is None or d["count"] > biggest["count"]:
            biggest = {"date": d["date"], "count": d["count"]}

    return {
        "days": [{"date": d["date"], "count": d["count"]} for d in kept],
        "active_days": len(active),
        "longest_streak": longest,
        "biggest_day": biggest,
    }


def pr_stats(prs: List[Dict[str, Any]]) -> Dict[str, Any]:
    opened = len(prs)
    merged = sum(1 for p in prs if p["merged"])
    return {
        "prs_opened": opened,
        "prs_merged": merged,
        "merge_rate": round(merged * 100.0 / opened, 1) if opened else 0.0,
        "lines_added": sum(p["additions"] for p in prs),
        "lines_deleted": sum(p["deletions"] for p in prs),
    }


def distinct_reviewed(review_pr_ids: List[str]) -> int:
    return len(set(review_pr_ids))


def languages(repo_commits: List[Dict[str, Any]], top: int = 5) -> List[Dict[str, Any]]:
    """Top linguagens ponderadas por commits; pct sobre TODOS os commits com linguagem conhecida (o top pode somar < 100)."""
    totals: Dict[str, int] = {}
    for rc in repo_commits:
        lang = rc.get("language")
        if lang is None:
            continue
        totals[lang] = totals.get(lang, 0) + rc["commits"]
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[:top]
    total_known = sum(totals.values())
    if total_known <= 0:
        return []
    return [{"name": n, "pct": round(c * 100.0 / total_known, 1)} for n, c in ranked]


def _shift(hour: int) -> str:
    if hour < 6:
        return "madrugada"
    if hour < 12:
        return "manha"
    if hour < 18:
        return "tarde"
    return "noite"


def _parse_utc(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))  # 3.9 não aceita "Z"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def clock(timestamps_utc: List[str], tz: str) -> Optional[Dict[str, Any]]:
    zone = get_zone(tz)
    if not timestamps_utc:
        return None
    by_hour = [0] * 24
    for ts in timestamps_utc:
        by_hour[_parse_utc(ts).astimezone(zone).hour] += 1
    peak = by_hour.index(max(by_hour))  # index() devolve a menor hora no empate
    return {"by_hour": by_hour, "peak_hour": peak, "shift": _shift(peak)}


def first_commit(dates: List[str]) -> Optional[str]:
    """Menor entre datas ISO (`YYYY-MM-DD`) ou datetimes ISO, como `YYYY-MM-DD`."""
    if not dates:
        return None
    return min(d[:10] for d in dates)


def window(year: int, now: datetime) -> Dict[str, Any]:
    today = now.date()
    if year > today.year:
        raise ValueError("ano futuro: %d" % year)
    start = date(year, 1, 1)
    partial = year == today.year
    end = today if partial else date(year, 12, 31)
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "partial": partial,
        "days_elapsed": (end - start).days + 1,
    }
