"""Stats & why for NBA player props (Dec 16).

Owner rule: every pick's "Stats & why" carries 5-10 facts. Game picks get them from
insights.matchup_facts, but player props skipped that (insights.backfill leaves out e.player), so
127 of 129 posted props showed only their 3 price/proof lines. This reads the player's own box
scores already saved by nbaplayers.collect (data/players/nba/<season>.json), earlier games only,
and adds: recent average vs the season, how often the last 10 went the pick's way at today's
line, the last 3 games, minutes, starts and the range. Facts only: nothing here changes a price,
a win chance or units.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import re
import unicodedata

from .nbaplayers import COLS, load_season, season_of

MARK = "📊 "  # every prop fact starts with this, so a pick never gets them twice
STAT = {"player_points": ("pts", "points"), "player_rebounds": ("reb", "rebounds"),
        "player_assists": ("ast", "assists"), "player_threes": ("tpm", "threes")}
MIN_GAMES = 3


def norm(name: str) -> str:
    """'Nikola Jokić' and 'Nikola Jokic', 'Jaren Jackson Jr.' and 'Jaren Jackson': books and ESPN spell names differently."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s)
    return " ".join(w for w in s.split() if w not in ("jr", "sr", "ii", "iii", "iv"))


def game_log(store: dict, player: str, before: datetime) -> list[dict]:
    """The player's games before ``before`` that the player got on the floor for, oldest first."""
    want = norm(player)
    out = []
    for g in store.values():
        try:
            when = datetime.fromisoformat(g["date"])
        except (KeyError, ValueError, TypeError):
            continue
        if when >= before:
            continue
        for row in g.get("players") or []:
            r = dict(zip(COLS, row))
            if norm(r.get("name")) == want and (r.get("min") or 0) > 0:
                out.append({**r, "date": when})
                break
    return sorted(out, key=lambda r: r["date"])


def _n(x: float) -> str:
    return f"{x:g}" if float(x).is_integer() else f"{x:.1f}"


def facts(log: list[dict], market: str, side: str, line: float | None) -> list[str]:
    """5-6 plain facts from the player's earlier games (none with fewer than MIN_GAMES)."""
    if market not in STAT or len(log) < MIN_GAMES:
        return []
    key, word = STAT[market]
    vals = [float(r.get(key) or 0) for r in log]
    last10, last5 = log[-10:], log[-5:]
    v10 = vals[-10:]
    avg = lambda xs: sum(xs) / len(xs)  # noqa: E731
    out = [f"{MARK}Averaging {avg(v10):.1f} {word} over the last {len(v10)} games "
           f"({avg(vals):.1f} on the season, {len(vals)} games)."]
    if line is not None and side in ("over", "under"):
        hit = sum(1 for v in v10 if (v > line if side == "over" else v < line))
        out.append(f"{MARK}Went {side} {_n(line)} in {hit} of the last {len(v10)}.")
    out.append(f"{MARK}Last 3 games: {', '.join(_n(v) for v in vals[-3:][::-1])} {word} (most recent first).")
    mins = [float(r.get("min") or 0) for r in log]
    out.append(f"{MARK}Playing {avg([float(r.get('min') or 0) for r in last5]):.1f} minutes a game over the last "
               f"{len(last5)} ({avg(mins):.1f} on the season).")
    starts = sum(1 for r in last10 if r.get("starter"))
    out.append(f"{MARK}Started {starts} of the last {len(last10)}.")
    out.append(f"{MARK}Range over the last {len(v10)}: {_n(min(v10))} to {_n(max(v10))} {word}.")
    return out


def backfill(entries, root: Path | str = "data") -> int:
    """Open NBA prop picks get the player's facts (once). Returns picks updated."""
    stores: dict[int, dict] = {}
    n = 0
    for e in entries:
        if (e.settled or e.status == "void" or e.sport != "nba" or not e.player or e.market not in STAT
                or any(str(r).startswith(MARK) for r in (e.reasons or []))):
            continue
        season = season_of(e.start)
        if season not in stores:
            stores[season] = load_season(root, season)
        lines = facts(game_log(stores[season], e.player, e.start), e.market, (e.side or "").lower(), e.point)
        if lines:
            rs = list(e.reasons or [])
            e.reasons = rs[:2] + lines + rs[2:]
            n += 1
    return n
