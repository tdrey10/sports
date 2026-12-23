"""Injury news after a money play is posted (owner, Dec 22: the Gui Santos under stayed up for 7 hours after
Steph Curry was ruled out - "7 hours is a lot of time to make an adjustment").

Every cycle (every 30 minutes), each open money play is checked against the injury log
(data/injuries/<sport>/*.csv). News that hurts the bet pulls its money before the game:

- a points under: a rotation teammate goes out, doubtful or questionable (his shots go to our guy);
- a side (moneyline or spread): a key player or starter on OUR team goes out or doubtful;
- an over: a key player or starter on either team goes out or doubtful (fewer points).

News that helps the bet (the other team's starter out, any starter out on an under) leaves it alone.
"""

from __future__ import annotations

import csv
import logging
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

BAD = {"out", "doubtful"}
PROP_BAD = BAD | {"questionable"}
GAME_TIERS = {"Key", "Starter"}
PROP_TIERS = {"Key", "Starter", "Rotation"}
# News logged in the same run as the post (or just before it) can miss the posting check (Gui Santos: Curry went
# questionable the minute the under posted), so news from shortly before the post counts too.
GRACE = timedelta(minutes=45)
PULLED = "Pulled before the game: {who} ({team}) went {now} after we posted, and that hurts this bet."


def _latest(root: Path, sport: str, event_id: str) -> dict[str, dict]:
    """player -> his latest injury-log row for this game."""
    out: dict[str, dict] = {}
    folder = root / "injuries" / sport
    for f in sorted(folder.glob("*.csv")) if folder.exists() else ():
        with f.open(newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("event_id") == event_id and r.get("player") and r["seen_at"] >= out.get(r["player"], {}).get("seen_at", ""):
                    out[r["player"]] = r
    return out


def hurts(e, rows: dict[str, dict], team_of: dict[str, str] | None = None) -> dict | None:
    """The injury-log row that hurts this open bet, if any (news from GRACE before the post on)."""
    since = (datetime.fromisoformat(e.created_at) - GRACE).isoformat()
    fresh = [r for r in rows.values() if r["seen_at"] >= since and (r.get("now") or "").lower() != (r.get("was") or "").lower()]
    if e.player:
        if e.side != "under" or not team_of or e.player not in team_of:
            return None
        return next((r for r in fresh if r["player"] != e.player and r.get("tier") in PROP_TIERS
                     and (r.get("now") or "").lower() in PROP_BAD and team_of.get(r["player"]) == team_of[e.player]), None)
    bad = [r for r in fresh if r.get("tier") in GAME_TIERS and (r.get("now") or "").lower() in BAD]
    if e.market in ("h2h", "spreads"):
        return next((r for r in bad if r.get("side") == e.side), None)
    if e.market == "totals" and e.side == "over":
        return next(iter(bad), None)
    return None


def pull(ledger, root, now: datetime) -> list:
    """Pull the money off open money plays hurt by news since they posted. Returns the pulled entries."""
    root = Path(root)
    team_of = None
    done = []
    for e in ledger.entries.values():
        if e.status != "pending" or e.units <= 0 or e.start <= now or not e.event_id:
            continue
        if e.player and team_of is None:
            try:
                from .propusage import current

                team_of = current(root).team_of
            except Exception as exc:  # noqa: BLE001  (no box scores: props can't be checked, games still are)
                log.warning("news check: no box scores (%s)", exc)
                team_of = {}
        r = hurts(e, _latest(root, e.sport, str(e.event_id)), team_of)
        if r is None:
            continue
        e.status, e.profit, e.graded_at = "void", 0.0, now.isoformat()
        e.reasons = [PULLED.format(who=r["player"], team=r.get("team") or "his team", now=r["now"].lower())] + list(e.reasons or [])
        print(f"news check: pulled {e.selection} ({e.matchup}): {r['player']} {r['now']}")
        done.append(e)
    return done


__all__ = ["hurts", "pull"]
