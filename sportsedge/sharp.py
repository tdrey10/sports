"""Sharp value: regular sportsbooks priced better than Pinnacle's fair line.

Pinnacle takes big bets from professionals, so its no-vig price is about the most
accurate probability there is. When DraftKings, FanDuel, BetMGM or another US book
pays more than that fair price by 2%+ (and -170 or better), the bet is +EV without
relying on our own model. It's the standard method of value-betting software.

Odds come from The Odds API (free plan: 500 requests a month, key in
ODDS_API_KEY). One check of one sport's moneylines across Pinnacle and up to nine US
books costs 1 request, spent only on sports in season with a game in the next 36 hours.
Checks are paced (see paced_checks): the month's requests are spread over the half-hourly
daytime runs, each checking the sport with the most games about to start. Each pick is matched to its ESPN
game so it is graded and its closing line value tracked like every other pick; the
adaptive layer pauses sharp value in a sport whose picks keep losing to the close.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import requests

from .data.base import NameMatcher
from .edge import Pick
from .odds import american_to_decimal, decimal_to_american, kelly_fraction, no_vig
from .sports import SportConfig
from .tiers import Card

log = logging.getLogger(__name__)

API = "https://api.the-odds-api.com/v4"
SHARP = "pinnacle"
US_BOOKS = ("draftkings", "fanduel", "betmgm", "williamhill_us", "espnbet", "betrivers", "fanatics",
            "ballybet", "hardrockbet")
BOOK_NAMES = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "williamhill_us": "Caesars",
              "espnbet": "ESPN BET", "betrivers": "BetRivers", "fanatics": "Fanatics", "ballybet": "Bally Bet",
              "hardrockbet": "Hard Rock"}
MARKETS = ("h2h",)  # moneylines only: one request per sport keeps the free plan's 500 a month
SPORTS = ("nfl", "nba", "nhl", "mlb", "ncaaf")  # the biggest markets, where Pinnacle's line is sharpest
MIN_EV = 0.02
MAX_EV = 0.15  # bigger than this is almost always a stale or wrong price
# Football: the price-shopping study (shopstudy, NFL + college football 2020+, pooled) is PROVEN
# at a 2%+ edge over the other books' consensus, but the 4%+ slice lost in every tuning variant
# (-20% to -36%): a price that far off is stale or wrong. So football takes 2% to 4% only.
MAX_EV_BY_SPORT = {"nfl": 0.04, "ncaaf": 0.04}
# Owner, Nov 29 ("make sure everything is backed by actual data"): the old proof was a price-shopping study on a
# borrowed archive (Devon's repo) that never beat luck (75 blind bets, +19.8%, swing 17.7%: z 1.1). Now a sport's
# value bets carry money only on OUR OWN record: our posted picks beat the closing line often enough that it isn't
# luck (OWN_MIN_PICKS+ picks, beat-the-close share z >= OWN_MIN_Z vs a coin flip, average CLV above zero).
SHOP_PROVEN = {k: "Price shopping: our own picks beat the closing line" for k in ("nfl", "ncaaf")}
OWN_MIN_PICKS = 10
OWN_MIN_Z = 1.65


def own_record(stat: dict | None) -> dict | None:
    """Evidence from our own closing-line record for one sport's sharp picks, or None if it isn't proven yet."""
    if not stat or stat.get("picks", 0) < OWN_MIN_PICKS or (stat.get("avg_clv") or 0) <= 0:
        return None
    n, beat = stat["picks"], stat["beat"]
    z = (beat - 0.5) / (0.25 / n) ** 0.5
    if z < OWN_MIN_Z:
        return None
    won = round(beat * n)
    return {"kind": "CLV", "blind_bets": n, "blind_roi": stat["avg_clv"], "blind_se": None,
            "text": f"Our own record: {won} of our last {n} price-shopping picks in this sport beat the closing line, "
                    f"by {stat['avg_clv']:+.1%} on average. Beating the close that often isn't luck."}


def apply_own_record(card: Card, clv: dict) -> None:
    """Money only where our own closing-line record proves the method; otherwise a tracked lean."""
    ev = own_record(clv.get(f"{card.sport}:sharp")) if card.sport in SHOP_PROVEN else None
    if ev is None:
        card.units, card.proven, card.evidence = 0.0, "", None
        card.reasons = card.reasons + ["No money yet: our own price-shopping picks in this sport haven't beaten the "
                                       "closing line often enough to prove it."]
    else:
        card.evidence, card.units = ev, min(card.units, 0.5)  # a beat-the-close proof bets half a unit, like CLV spots


MAX_FAVORITE = -170
MAX_DOG = 300  # owner's rule: no pregame dog above +300 (tiers.DAILY_MAX_DOG); Nov 7 posted Rutgers +920
MAX_UNITS = 1.0  # new method: small until its CLV record is in
CORE_HOURS_UTC = (19, 0)  # about noon and 5 PM Pacific: tennis checks
SATURDAY_HOUR_UTC = 15  # on Saturdays the 8 AM check is core: the early college football kickoffs
UPCOMING_HOURS = 36  # only spend a request on a sport with a game starting within this window
CREDIT_FLOOR = 40
CREDITS_PER_SPORT = 1  # one market, up to ten books


# Paced checks (owner, Oct 17: "it should check every 30 mins"). The free plan's 500 requests a
# month can't check every sport every half hour (that's 5,000+), so the month's requests are
# spread evenly over the half-hourly daytime runs: each paced run checks the one sport with the
# most games starting in the next PACE_HOURS, so the slate about to play gets checked about every
# hour (more early in the month), right when its lines move. Tennis keeps its own small reserve.
PACE_HOURS = 6
DAY_RUNS = 24  # half-hourly runs, about 8 AM to 8 PM Pacific
DAY_HOURS_UTC = tuple(range(15, 24)) + (0, 1, 2)
TENNIS_PER_DAY = 3


def due(now: datetime) -> bool:
    """Every daytime run may check (paced by the month's budget); overnight runs don't."""
    return now.hour in DAY_HOURS_UTC


def is_core(now: datetime) -> bool:
    return now.hour in CORE_HOURS_UTC or (now.weekday() == 5 and now.hour == SATURDAY_HOUR_UTC)


def _days_left(now: datetime) -> int:
    nxt = datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=now.tzinfo)
    return max((nxt.date() - now.date()).days, 1)


def paced_checks(remaining: float | None, now: datetime) -> int:
    """How many sports this run may check: the requests left (above the floor and tennis's
    reserve) spread evenly over the daytime runs left this month."""
    if remaining is None:
        return 0
    days = _days_left(now)
    spare = remaining - CREDIT_FLOOR - days * TENNIS_PER_DAY
    if spare < CREDITS_PER_SPORT:
        return 0
    rate = spare / (days * DAY_RUNS)  # requests per run
    slot = int(now.timestamp() // 1800)
    return min(int((slot + 1) * rate) - int(slot * rate), len(SPORTS))


def affordable(remaining: float | None, cost: int, now: datetime, core: bool) -> bool:
    """A forced check runs while credits last above the floor."""
    if remaining is None:
        return core
    return remaining - CREDIT_FLOOR >= cost


class SharpClient:
    def __init__(self, api_key: str | None = None, session: requests.Session | None = None):
        self.api_key = api_key or os.environ.get("ODDS_API_KEY")
        self.session = session or requests.Session()
        self.remaining: float | None = None

    def _track(self, resp) -> None:
        try:
            self.remaining = float(resp.headers.get("x-requests-remaining"))
        except (TypeError, ValueError):
            pass

    def active(self) -> set[str]:
        resp = self.session.get(f"{API}/sports", params={"apiKey": self.api_key}, timeout=20)  # free
        self._track(resp)
        resp.raise_for_status()
        return {s["key"] for s in resp.json() if s.get("active")}

    def odds(self, cfg: SportConfig, markets: tuple[str, ...] = MARKETS) -> list[dict]:
        """Each market costs one credit per request."""
        resp = self.session.get(f"{API}/sports/{cfg.odds_key}/odds", params={
            "apiKey": self.api_key, "markets": ",".join(markets), "oddsFormat": "american",
            "bookmakers": ",".join((SHARP,) + US_BOOKS),
        }, timeout=20)
        self._track(resp)
        resp.raise_for_status()
        return resp.json()


STALE_MINUTES = 30  # owner's +EV spec: reject stale prices; a book that hasn't updated in this long is skipped


def fresh(b: dict, now: datetime | None) -> bool:
    """Whether a bookmaker's prices were updated within STALE_MINUTES of now (no stamp or no now: yes)."""
    stamp = b.get("last_update")
    if now is None or not stamp:
        return True
    try:
        seen = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return True
    return now - seen <= timedelta(minutes=STALE_MINUTES)


def _prices(ev: dict, now: datetime | None = None) -> dict[str, dict[tuple, dict[str, float]]]:
    """book -> (market, point key) -> side -> american price; books with stale prices left out."""
    home, away = ev["home_team"], ev["away_team"]
    out: dict[str, dict] = {}
    for b in ev.get("bookmakers", []):
        if not fresh(b, now):
            continue
        for m in b.get("markets", []):
            for o in m.get("outcomes", []):
                name = o.get("name")
                side = "home" if name == home else "away" if name == away else "draw" if str(name).lower() == "draw" else None
                if side is None:
                    continue
                point = o.get("point")
                # Both sides of a spread share one line: key it by the home team's point.
                line = None if m["key"] == "h2h" else (point if side == "home" else -point if point is not None else None)
                out.setdefault(b["key"], {}).setdefault((m["key"], line), {})[side] = (float(o["price"]), point)
    return out


def find_value(cfg: SportConfig, ev: dict, now: datetime) -> list[dict]:
    """Every US-book price that beats Pinnacle's no-vig line by MIN_EV or more (stale books left out)."""
    prices = _prices(ev, now)
    sharp = prices.get(SHARP)
    if not sharp:
        return []
    out = []
    for (market, line), sides in sharp.items():
        if market == "h2h" and cfg.draws and "draw" not in sides:
            continue
        fair = no_vig({s: p for s, (p, _) in sides.items()})
        for book, mk in prices.items():
            if book == SHARP or (market, line) not in mk:
                continue
            for side, (price, point) in mk[(market, line)].items():
                q = fair.get(side)
                if q is None or price < MAX_FAVORITE or (market == "h2h" and price > MAX_DOG):
                    continue
                ev_ = q * american_to_decimal(price) - 1
                if MIN_EV <= ev_ <= MAX_EV_BY_SPORT.get(cfg.key, MAX_EV):
                    out.append({"market": market, "side": side, "point": point, "book": book, "price": price,
                                "fair": q, "ev": ev_, "sharp_price": sides[side][0]})
    return out


def cards(cfg: SportConfig, events: list[dict], espn_games: list, now: datetime,
          paused: bool = False) -> list[Card]:
    """The best sharp-value bet per game, matched to its ESPN game (so it is graded and tracked)."""
    if paused:
        return []
    by_teams = {}
    for g in espn_games:
        by_teams.setdefault((g.home, g.away), []).append(g)
    matcher = NameMatcher({t for pair in by_teams for t in pair})
    out = []
    for ev in events:
        start = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        if start <= now or start > now + timedelta(hours=36):
            continue
        home, away = matcher.match(ev["home_team"]), matcher.match(ev["away_team"])
        game = next((g for g in by_teams.get((home, away), [])
                     if abs((g.date - start).total_seconds()) < 6 * 3600), None)
        if game is None:
            continue
        found = find_value(cfg, ev, now)
        if not found:
            continue
        v = max(found, key=lambda x: x["ev"])
        team = game.home if v["side"] == "home" else game.away if v["side"] == "away" else "Draw"
        if v["market"] == "h2h":
            selection, label = (f"{team} ML" if team != "Draw" else "Draw"), "Moneyline"
        else:
            selection, label = f"{team} {v['point']:+g}", "Spread"
        dec = american_to_decimal(v["price"])
        kelly = 0.25 * kelly_fraction(v["fair"], 1 - v["fair"], dec)
        book = BOOK_NAMES.get(v["book"], v["book"])
        pick = Pick(
            sport=cfg.key, event_id=game.event_id, commence_time=game.date, matchup=f"{game.away} @ {game.home}",
            market=v["market"], market_label=label, selection=selection, side=v["side"], point=v["point"],
            player=None, book=book, american=v["price"], model_prob=v["fair"], market_prob=v["fair"],
            win_prob=v["fair"], push_prob=0.0, fair_american=round(decimal_to_american(1 / v["fair"])),
            ev=v["ev"], kelly=kelly, stake=None, projection="", books=len(_prices(ev)),
        )
        units = min(max(round(kelly * 100 * 2) / 2, 0.5), MAX_UNITS)
        headline = (f"{book} pays {v['price']:+.0f}; Pinnacle's fair price is {pick.fair_american:+.0f} "
                    f"({v['fair']:.0%}). That's a {v['ev']:.1%} edge.")
        reasons = [
            f"Pinnacle (the sharpest book) has {selection} at {v['sharp_price']:+.0f}; without its margin that's "
            f"{v['fair']:.1%} to win.",
            f"{book} pays {v['price']:+.0f}: {v['ev']:+.1%} expected value per bet.",
            "Bet it at this book at this number or better. If the line moves, the edge is gone.",
        ]
        out.append(Card(tier="sharp", units=units, headline=headline, reasons=reasons, sport=cfg.key,
                        sport_name=cfg.name, pick=pick, home=game.home, away=game.away,
                        proven=SHOP_PROVEN.get(cfg.key, ""), evidence=None))
    return out


def run(sports: list[SportConfig], provider, now: datetime, clv_trust: dict | None = None,
        client: SharpClient | None = None, force: bool = False) -> list[Card]:
    """One check across the sports in season, within the free plan's limit.

    The sports list and ESPN schedules are free; a request is only spent on a sport in season
    with a game starting soon. Extra (non-core) checks only run when the budget allows."""
    client = client or SharpClient()
    if not client.api_key:
        return []
    try:
        active = client.active()  # free, and it reports the requests left this month
    except requests.RequestException as exc:
        log.warning("Odds API unavailable: %s", exc)
        return []
    todo = []
    for cfg in sports:
        if cfg.key not in SPORTS or cfg.odds_key not in active:
            continue
        try:
            games = provider.game_results(cfg, now - timedelta(hours=6), now + timedelta(days=2))
        except requests.RequestException as exc:
            log.warning("sharp value %s schedule failed: %s", cfg.key, exc)
            continue
        soon = sum(1 for g in games if now < g.date <= now + timedelta(hours=PACE_HOURS))
        if force and any(now < g.date <= now + timedelta(hours=UPCOMING_HOURS) for g in games):
            todo.append((cfg, games, soon))
        elif soon:
            todo.append((cfg, games, soon))
    if force:
        if not affordable(client.remaining, len(todo) * CREDITS_PER_SPORT, now, True):
            print("sharp value: forced check skipped, the month's requests are at the floor")
            return []
    else:
        n = paced_checks(client.remaining, now)
        left = "unknown" if client.remaining is None else f"{client.remaining:.0f}"
        if not n or not todo:
            print(f"sharp value: paced, no check this run ({len(todo)} sports with games in {PACE_HOURS}h, "
                  f"{left} requests left)")
            return []
        todo = sorted(todo, key=lambda t: t[2], reverse=True)[:n]  # the slate about to play first
    out = []
    for cfg, games, _ in todo:
        if client.remaining is not None and client.remaining - CREDITS_PER_SPORT < CREDIT_FLOOR:
            print(f"sharp value: stopping, {client.remaining:.0f} Odds API requests left this month")
            break
        try:
            events = client.odds(cfg)
        except requests.RequestException as exc:
            log.warning("sharp value %s failed: %s", cfg.key, exc)
            continue
        paused = (clv_trust or {}).get(f"{cfg.key}:sharp") == 0.0
        out += cards(cfg, events, games, now, paused=paused)
    if client.remaining is not None:
        print(f"sharp value: {len(out)} picks from {len(todo)} sports; {client.remaining:.0f} Odds API requests left this month")
    return out


# ---------------------------------------------------------------------- tennis
# The tennis blind test (tennishist, 2012+ ATP/WTA closing odds) found the best price across ~40
# books beating Pinnacle's no-vig price by 2%-15% made money (+6.8% blind, STRONG), but that
# "best" is often a stale price at an obscure book. The test closest to what we can bet, one big
# book (Bet365) against Pinnacle, did not prove out (-0.6% tuning, +2.7% blind). So tennis value
# picks carry no units until their own graded record proves out (Ledger.tennis_proven: 60+
# picks, ROI minus one standard error above zero, the older half profitable too).
# Each live tournament is one request a check, so tennis runs on core checks only and
# on at most TENNIS_MAX_KEYS tournaments.
TENNIS_PREFIXES = ("tennis_atp_", "tennis_wta_")
TENNIS_MAX_KEYS = 3
TENNIS_HOURS = 24
TENNIS_MAX_UNITS = 0.5


def tennis_cards(key: str, events: list[dict], now: datetime, proven: bool = False,
                 scheduled: set | None = None, rows: list[dict] | None = None) -> list[Card]:
    """``scheduled``: player pairs on ESPN's schedule. A match the books list but ESPN doesn't is
    skipped: late draw changes (a lucky loser in, a withdrawal) leave stale prices behind."""
    from .tennis import norm

    tour = "atp" if key.startswith("tennis_atp") else "wta"
    cfg = SimpleNamespace(key=f"tennis_{tour}", draws=False)
    out = []
    for ev in events:
        start = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        if start <= now or start > now + timedelta(hours=TENNIS_HOURS):
            continue
        home, away = ev["home_team"], ev["away_team"]
        if scheduled is not None and tuple(sorted((norm(home), norm(away)))) not in scheduled:
            continue
        found = [v for v in find_value(cfg, ev, now) if v["market"] == "h2h"]
        if not found:
            continue
        v = max(found, key=lambda x: x["ev"])
        player = home if v["side"] == "home" else away
        dec = american_to_decimal(v["price"])
        kelly = 0.25 * kelly_fraction(v["fair"], 1 - v["fair"], dec)
        book = BOOK_NAMES.get(v["book"], v["book"])
        pick = Pick(
            sport=cfg.key, event_id=f"{norm(away)}|{norm(home)}", commence_time=start, matchup=f"{away} vs {home}",
            market="h2h", market_label="Moneyline", selection=f"{player} ML", side=v["side"], point=None,
            player=None, book=book, american=v["price"], model_prob=v["fair"], market_prob=v["fair"],
            win_prob=v["fair"], push_prob=0.0, fair_american=round(decimal_to_american(1 / v["fair"])),
            ev=v["ev"], kelly=kelly, stake=None, projection="", books=len(_prices(ev)),
        )
        units = min(max(round(kelly * 100 * 2) / 2, 0.5), TENNIS_MAX_UNITS) if proven else 0.0
        headline = (f"{book} pays {v['price']:+.0f} on {player}; Pinnacle's fair price is {pick.fair_american:+.0f} "
                    f"({v['fair']:.0%}). That's a {v['ev']:.1%} edge.")
        reasons = [
            f"Pinnacle (the sharpest book) has {player} at {v['sharp_price']:+.0f}; without its margin that's "
            f"{v['fair']:.1%} to win.",
            f"{book} pays {v['price']:+.0f}: {v['ev']:+.1%} expected value per bet.",
            f"Win chance {v['fair']:.0%}: this is a price edge, not a prediction that {player} wins. "
            f"Even a good price loses {1 - v['fair']:.0%} of the time; the edge only shows over many bets.",
            ("Units: our tennis value picks proved out on their own graded record." if proven else
             "No units yet: the 2012+ test of one big book (Bet365) against Pinnacle did not prove out, so tennis "
             "value picks stay leans until their own record does (60+ picks, profitable beyond luck)."),
            "Bet it at this book at this number or better. If the line moves, the edge is gone. "
            "The match must start for the bet to stand (retirement rules vary by book).",
        ]
        if rows:
            from .insights import MAX_FACTS
            from .tennis import match_facts

            facts = match_facts(rows, away, home, start, tour)
            reasons = reasons[:3] + facts[:max(MAX_FACTS - len(reasons), 8)] + reasons[3:]
        out.append(Card(tier="sharp", units=units, headline=headline, reasons=reasons, sport=cfg.key,
                        sport_name=f"Tennis · {tour.upper()}", pick=pick, home=home, away=away,
                        proven="Tennis value: its own graded record" if proven else "",
                        evidence={"kind": "RECORD", "text": "Tennis value: our own graded tennis value picks passed their record test.",
                                  "why": "Its own graded record passed; no separate blind study."} if proven else None))
    return out


def run_tennis(now: datetime, client: SharpClient | None = None, force: bool = False,
               clv_trust: dict | None = None, proven: bool = False, scheduled: set | None = None,
               rows: list[dict] | None = None) -> list[Card]:
    """Tennis sharp value on the core checks (or when forced), a few tournaments at most."""
    client = client or SharpClient()
    if not client.api_key or not (force or is_core(now)) or scheduled is None:
        return []  # no ESPN schedule to confirm the draw: no tennis picks
    try:
        active = sorted(k for k in client.active() if k.startswith(TENNIS_PREFIXES))
    except requests.RequestException as exc:
        log.warning("Odds API unavailable: %s", exc)
        return []
    out = []
    for key in active[:TENNIS_MAX_KEYS]:
        if client.remaining is not None and client.remaining - CREDITS_PER_SPORT < CREDIT_FLOOR:
            print(f"tennis sharp value: stopping, {client.remaining:.0f} Odds API requests left this month")
            break
        tour = "atp" if key.startswith("tennis_atp") else "wta"
        if (clv_trust or {}).get(f"tennis_{tour}:sharp") == 0.0:
            continue
        try:
            events = client.odds(SimpleNamespace(odds_key=key))
        except requests.RequestException as exc:
            log.warning("tennis sharp value %s failed: %s", key, exc)
            continue
        out += tennis_cards(key, events, now, proven=proven, scheduled=scheduled, rows=rows)
    print(f"tennis sharp value: {len(out)} picks from {min(len(active), TENNIS_MAX_KEYS)} tournaments"
          + (f"; {client.remaining:.0f} requests left" if client.remaining is not None else ""))
    return out
