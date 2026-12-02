"""Plain-English reasons for a pick, built from the same data the model used."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from .edge import Pick
from .engine import EventContext, SportScan
from .models.ratings import GameResult
from .odds import implied_prob

SEASON_GAP_DAYS = 60
EASTERN = ZoneInfo("America/New_York")


def game_day(d: datetime) -> datetime:
    """A game's start in US Eastern time, for the dates on the cards. Starts are kept in UTC, so a
    Sunday night game (02:45 UTC Monday) would otherwise print as Monday. Naive times are UTC."""
    if not isinstance(d, datetime):
        return d  # a plain date has no time zone to fix
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(EASTERN)


def season_games(results: list[GameResult], team: str, before: datetime) -> list[GameResult]:
    """The team's completed games this season (stops at the last long break)."""
    games = sorted(
        (g for g in results if g.completed and team in (g.home, g.away) and g.date < before),
        key=lambda g: g.date,
    )
    season: list[GameResult] = []
    for g in reversed(games):
        if season and (season[-1].date - g.date) > timedelta(days=SEASON_GAP_DAYS):
            break
        season.append(g)
    return list(reversed(season))


def record(games: list[GameResult], team: str) -> tuple[int, int, int]:
    w = l = t = 0
    for g in games:
        mine, theirs = (g.home_score, g.away_score) if g.home == team else (g.away_score, g.home_score)
        if mine > theirs:
            w += 1
        elif mine < theirs:
            l += 1
        else:
            t += 1
    return w, l, t


def fmt_record(r: tuple[int, int, int]) -> str:
    return f"{r[0]}-{r[1]}" + (f"-{r[2]}" if r[2] else "")


def last_game_line(games: list[GameResult], team: str, short: str) -> str | None:
    if not games:
        return None
    g = games[-1]
    home = g.home == team
    mine, theirs = (g.home_score, g.away_score) if home else (g.away_score, g.home_score)
    opp = g.away if home else g.home
    when = game_day(g.date).strftime("%a %-m/%-d")
    score = f"{mine:.0f}-{theirs:.0f}"
    if mine > theirs:
        verb = "blowout of" if _blowout(mine, theirs) else "win over"
        return f"{short} fresh off a {score} {verb} {opp} ({when})."
    if mine < theirs:
        return f"{short} coming off a {score} loss to {opp} ({when})."
    return f"{short} drew {score} with {opp} last time out ({when})."


def _blowout(a: float, b: float) -> bool:
    return a - b >= max(14, 0.25 * (a + b)) if a + b > 12 else a - b >= 3


def _split_top(text: str) -> list[str]:
    """Split on '; ' outside parentheses."""
    out, depth, cur = [], 0, ""
    i = 0
    while i < len(text):
        ch = text[i]
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0 and text.startswith("; ", i):
            out.append(cur.strip())
            cur, i = "", i + 2
            continue
        cur += ch
        i += 1
    return [x for x in out + [cur.strip()] if x]


def pick_team(pick: Pick, ctx: EventContext) -> str | None:
    return {"home": ctx.home, "away": ctx.away}.get(pick.side)


def reasons(pick: Pick, scan: SportScan) -> tuple[str, list[str]]:
    """(headline, supporting bullets) for a pick."""
    ctx = scan.contexts.get(pick.event_id)
    pred = scan.predictions.get(pick.event_id)
    implied = implied_prob(pick.american)
    our = pick.win_prob
    bullets: list[str] = []
    odds = f"{pick.american:+.0f}"

    if pick.is_prop:
        headline = (
            f"We make this {our:.0%} to cash; {odds} only needs {implied:.0%}." if pick.ev > 0
            else f"No edge: we make this {our:.0%} to cash and {odds} needs {implied:.0%}."
        )
        if pick.projection:
            parts = _split_top(pick.projection)
            bullets.append(f"Projection: {parts[0]}.")
            bullets += [x[0].upper() + x[1:] + "." for x in parts[1:] if x]
        if ctx:
            bullets += matchup_facts(scan.results, ctx.home, ctx.away, ctx.event.commence_time, scan.sport.key,
                                     scan.ratings, None, ctx.neutral)[:5]
    else:
        team = pick_team(pick, ctx) if ctx else None
        if pick.market == "h2h" and team and pick.ev <= 0:
            headline = f"Nah at {odds}: {team} wins {our:.0%} by our numbers and the price needs {implied:.0%}. No juice here."
        elif pick.market == "h2h" and team:
            if pick.american > 0:
                headline = f"Books are sleeping on {team} at {odds}. We got em winning {our:.0%}, the price pays like {implied:.0%}."
            else:
                headline = f"{team} wins this {our:.0%} of the time by our numbers. {odds} only needs {implied:.0%}. Free money vibes."
        elif pick.market == "h2h":
            headline = f"Draw comes in {our:.0%} on our numbers vs {implied:.0%} priced."
        elif pick.market == "spreads" and team and pred:
            margin = pred.exp_margin if pick.side == "home" else -pred.exp_margin
            outcome = f"to win by {margin:.1f}" if margin >= 0 else f"to lose by {-margin:.1f}"
            line = f"laying {-pick.point:g}" if pick.point < 0 else f"getting {pick.point:g}"
            headline = f"We got {team} {outcome}, so {line} at {odds} cashes {our:.0%} of the time."
        elif pick.market == "totals" and pred:
            headline = f"We see {pred.exp_total:.1f} total. {pick.selection} hits {our:.0%} of the time."
        else:
            headline = f"Our number {our:.0%} vs {implied:.0%} implied by {odds}."

        if ctx and pred:
            ph, pa = projected_score(scan, pick.event_id, pred)
            bullets.append(f"Projected score: {ctx.away} {pa:.1f} - {ctx.home} {ph:.1f}.")
            before = ctx.event.commence_time
            hg = season_games(scan.results, ctx.home, before)
            ag = season_games(scan.results, ctx.away, before)
            if hg or ag:
                bullets.append(
                    f"{ctx.away} ({fmt_record(record(ag, ctx.away))}) @ {ctx.home} ({fmt_record(record(hg, ctx.home))})."
                )
            order = [ctx.home, ctx.away] if pick.side == "home" else [ctx.away, ctx.home]
            for t in order:
                line = last_game_line(hg if t == ctx.home else ag, t, t)
                if line:
                    bullets.append(line)
                    break
            rest = _rest_line(ctx)
            if rest:
                bullets.append(rest)
            if ctx.home_pitcher or ctx.away_pitcher:
                def sp(name, era, sv):
                    if era is not None:
                        return f"{name} ({era:.2f} ERA)"
                    if sv:
                        return f"{name} ({sv[0]:.3f} career save %, {sv[1]:,.0f} shots)"
                    return name or "TBD"
                label = "Starting goalies" if scan.sport.key == "nhl" else "Starters"
                bullets.append(
                    f"{label}: {sp(ctx.away_pitcher, ctx.away_pitcher_era, ctx.away_goalie_sv)} vs "
                    f"{sp(ctx.home_pitcher, ctx.home_pitcher_era, ctx.home_goalie_sv)}."
                )

        if ctx and pred:
            bullets.extend(stat_lines(pick, scan, ctx, pred))

    if pick.market_prob is not None:
        bullets.append(
            f"Model {pick.model_prob:.0%} · market (no-vig) {pick.market_prob:.0%} · blended {pick.win_prob:.0%} → fair {pick.fair_american:+.0f}."
        )
    bullets.append(f"Best number: {odds} at {pretty_book(pick.book)} (checked {pick.books} books).")
    if ctx:
        for team, players in ctx.injuries.items():
            if players:
                more = f" +{len(players) - 4} more" if len(players) > 4 else ""
                bullets.append(f"{team} missing: {', '.join(players[:4])}{more}.")
        if not scan.sport.has_injury_feed:
            bullets.append("No injury report is published for this league, so this one rides on form, scoring, "
                           "head to head and the number.")
    return headline, bullets


FORM_GAMES = 5
UNIT = {"nfl": "points", "ncaaf": "points", "nba": "points", "ncaab": "points", "mlb": "runs", "nhl": "goals"}
MAX_FACTS = 10


def streak(games: list[GameResult], team: str) -> tuple[str, int] | None:
    """The team's current run: ("won", 4) or ("lost", 2)."""
    out, n = None, 0
    for g in reversed(games):
        mine, theirs = (g.home_score, g.away_score) if g.home == team else (g.away_score, g.home_score)
        r = "won" if mine > theirs else "lost" if mine < theirs else "tied"
        if out is None:
            out = r
        if r != out:
            break
        n += 1
    return (out, n) if out else None


def matchup_facts(results: list[GameResult], home: str, away: str, before: datetime, sport: str,
                  ratings=None, ctx: EventContext | None = None, neutral: bool = False) -> list[str]:
    """Facts about a game from the season's results (and the ESPN context when there is one):
    records, streaks, last games, scoring, form, splits, head to head, power rank, starters,
    rest and injuries. For picks whose own reasons are about the price (sharp value, live)."""
    out: list[str] = []
    unit = _unit(sport)
    hg, ag = season_games(results, home, before), season_games(results, away, before)
    if hg or ag:
        out.append(f"{away} ({fmt_record(record(ag, away))}) @ {home} ({fmt_record(record(hg, home))}).")
    runs = []
    for team, games in ((away, ag), (home, hg)):
        s = streak(games, team)
        if s and s[1] >= 2 and s[0] != "tied":
            runs.append(f"{team} has {s[0]} {s[1]} straight")
    if runs:
        out.append("Streaks: " + "; ".join(runs) + ".")
    for team, games in ((away, ag), (home, hg)):
        line = last_game_line(games, team, team)
        if line:
            out.append(line)
    sides = []
    for team, games in ((away, ag), (home, hg)):
        pg = _per_game(games, team)
        if pg:
            sides.append(f"{team} {pg[0]:.1f} scored / {pg[1]:.1f} allowed")
    if sides:
        out.append(f"Season {unit} per game: " + "; ".join(sides) + ".")
    forms = [f for f in (_form(ag, away), _form(hg, home)) if f]
    if forms:
        out.append(f"Last {FORM_GAMES}: " + "; ".join(forms) + ".")
    if not neutral:
        hh, ar = [g for g in hg if g.home == home], [g for g in ag if g.away == away]
        if len(hh) >= 2 and len(ar) >= 2:
            out.append(f"Splits: {home} {fmt_record(record(hh, home))} at home; {away} {fmt_record(record(ar, away))} on the road.")
    h2h = [g for g in hg if away in (g.home, g.away)]
    if h2h:
        g = h2h[-1]
        out.append(f"Head to head this season: {home} {fmt_record(record(h2h, home))} "
                   f"(last: {g.away} {g.away_score:.0f} - {g.home} {g.home_score:.0f}, {game_day(g.date):%-m/%-d}).")
    if ratings is not None:
        ranks = power_ranks(SimpleNamespace(ratings=ratings))
        if home in ranks and away in ranks:
            out.append(f"Power rank: {away} #{ranks[away]} vs {home} #{ranks[home]} (of {len(ranks)}).")
    if ctx is not None:
        shots = [f"{t} {f[0]:.1f} for / {f[1]:.1f} against (last {f[2]})" for t in (away, home)
                 if (f := (getattr(ctx, "shot_form", None) or {}).get(t))]
        if shots:
            out.append("Shots on target per game: " + "; ".join(shots) + ".")
        rest = _rest_line(ctx)
        if rest:
            out.append(rest)
        if ctx.home_pitcher or ctx.away_pitcher:
            out.append(_starters(ctx, sport))
        for team, players in ctx.injuries.items():
            if players:
                more = f" +{len(players) - 4} more" if len(players) > 4 else ""
                out.append(f"{team} missing: {', '.join(players[:4])}{more}.")
    return out


def _starters(ctx: EventContext, sport: str) -> str:
    def sp(name, era, sv):
        if era is not None:
            return f"{name} ({era:.2f} ERA)"
        if sv:
            return f"{name} ({sv[0]:.3f} career save %, {sv[1]:,.0f} shots)"
        return name or "TBD"
    label = "Starting goalies" if sport == "nhl" else "Starters"
    return (f"{label}: {sp(ctx.away_pitcher, ctx.away_pitcher_era, ctx.away_goalie_sv)} vs "
            f"{sp(ctx.home_pitcher, ctx.home_pitcher_era, ctx.home_goalie_sv)}.")


def projected_score(scan: SportScan, event_id: str, pred) -> tuple[float, float]:
    """(home, away) the card shows: the prediction (Vegas moved toward our ratings, forecasts.py) when
    there is one, else our ratings alone. Owner's rule: predictions start from the Vegas line."""
    got = getattr(scan, "projected", {}).get(event_id)
    return got if got else (pred.exp_home, pred.exp_away)


def find_context(scan: SportScan, home: str, away: str, when: datetime) -> tuple[str, EventContext] | None:
    for eid, c in scan.contexts.items():
        if c.home == home and c.away == away and abs((c.event.commence_time - when).total_seconds()) < 12 * 3600:
            return eid, c
    return None


def game_facts(scans: list[SportScan], sport: str, home: str, away: str, when: datetime) -> list[str]:
    scan = next((s for s in scans if s.sport.key == sport), None)
    if scan is None or not home:
        return []
    found = find_context(scan, home, away, when)
    ctx = found[1] if found else None
    facts = []
    if found and found[0] in scan.predictions:
        ph, pa = projected_score(scan, found[0], scan.predictions[found[0]])
        facts.append(f"Our projected score: {away} {pa:.1f} - {home} {ph:.1f}.")
    return facts + matchup_facts(scan.results, home, away, when, sport, scan.ratings, ctx,
                                 ctx.neutral if ctx else False)


def merge_facts(reasons: list[str], facts: list[str], keep_first: int = 2) -> list[str]:
    """The card's own price lines first, the facts, then its closing note: MAX_FACTS lines or so."""
    room = max(MAX_FACTS - len(reasons), 5)
    return reasons[:keep_first] + facts[:room] + reasons[keep_first:]


FEW = 6  # a pick with fewer reason lines than this was posted before the facts: it gets them


def add_facts(card, scans: list[SportScan], keep_first: int = 2) -> None:
    """Give a price-only card (sharp value) the game facts."""
    facts = game_facts(scans, card.sport, card.home, card.away, card.pick.commence_time)
    card.reasons = merge_facts(card.reasons, facts, keep_first)


def backfill(entries, scans: list[SportScan]) -> int:
    """Open game picks posted before the facts existed get them now. Returns picks updated."""
    n = 0
    for e in entries:
        if e.settled or e.status == "void" or e.sport.startswith("tennis_") or e.player \
                or len(e.reasons or []) >= FEW:
            continue
        facts = game_facts(scans, e.sport, e.home, e.away, e.start)
        if facts:
            e.reasons = merge_facts(list(e.reasons or []), facts)
            n += 1
    return n


def _unit(sport: str) -> str:
    return UNIT.get(sport, "goals")  # every other key is a soccer league


def _per_game(games: list[GameResult], team: str) -> tuple[float, float] | None:
    if not games:
        return None
    pf = sum(g.home_score if g.home == team else g.away_score for g in games) / len(games)
    pa = sum(g.away_score if g.home == team else g.home_score for g in games) / len(games)
    return pf, pa


def _form(games: list[GameResult], team: str) -> str | None:
    last = games[-FORM_GAMES:]
    if len(last) < 3:
        return None
    pf, pa = _per_game(last, team)
    return f"{team} {fmt_record(record(last, team))} (avg margin {pf - pa:+.1f})"


def power_ranks(scan: SportScan) -> dict[str, int]:
    r = scan.ratings
    if r is None:
        return {}
    teams = [t for t in r.off if r.games_played.get(t, 0) >= 3]
    net = sorted(teams, key=lambda t: r.off[t] + r.deff.get(t, 0.0), reverse=True)
    return {t: i + 1 for i, t in enumerate(net)}


def track_record(scan: SportScan, home_prob: float) -> tuple[float, float, int] | None:
    """The backtest bucket nearest this win probability: (predicted, actual, games)."""
    cal = [c for c in (scan.brain.calibration if scan.brain else []) if c[2] >= 15]
    if not cal:
        return None
    return min(cal, key=lambda c: abs(c[0] - home_prob))


def stat_lines(pick: Pick, scan: SportScan, ctx: EventContext, pred) -> list[str]:
    """The numbers behind a game pick: scoring, form, venue splits, head-to-head,
    power rank, the chance of an upset and how the model has done at this confidence."""
    out: list[str] = []
    before = ctx.event.commence_time
    unit = _unit(scan.sport.key)
    hg = season_games(scan.results, ctx.home, before)
    ag = season_games(scan.results, ctx.away, before)

    sides = []
    for team, games in ((ctx.away, ag), (ctx.home, hg)):
        pg = _per_game(games, team)
        if pg:
            sides.append(f"{team} {pg[0]:.1f} scored / {pg[1]:.1f} allowed")
    if sides:
        out.append(f"Season {unit} per game: " + "; ".join(sides) + ".")

    forms = [f for f in (_form(ag, ctx.away), _form(hg, ctx.home)) if f]
    if forms:
        out.append(f"Last {FORM_GAMES}: " + "; ".join(forms) + ".")

    if not ctx.neutral:
        home_at_home = [g for g in hg if g.home == ctx.home]
        away_on_road = [g for g in ag if g.away == ctx.away]
        if len(home_at_home) >= 2 and len(away_on_road) >= 2:
            out.append(
                f"Splits: {ctx.home} {fmt_record(record(home_at_home, ctx.home))} at home; "
                f"{ctx.away} {fmt_record(record(away_on_road, ctx.away))} on the road."
            )

    h2h = [g for g in hg if ctx.away in (g.home, g.away)]
    if h2h:
        g = h2h[-1]
        out.append(
            f"Head to head this season: {ctx.home} {fmt_record(record(h2h, ctx.home))}"
            f" (last: {g.away} {g.away_score:.0f} - {g.home} {g.home_score:.0f}, {game_day(g.date):%-m/%-d})."
        )

    ranks = power_ranks(scan)
    if ctx.home in ranks and ctx.away in ranks:
        n = len(ranks)
        out.append(f"Power rank: {ctx.away} #{ranks[ctx.away]} vs {ctx.home} #{ranks[ctx.home]} (of {n}).")

    team = pick_team(pick, ctx)
    if team and pick.market in ("h2h", "spreads"):
        p_win = pred.p_home if team == ctx.home else pred.p_away
        p_fav = max(pred.p_home, pred.p_away)
        if p_win >= p_fav:
            out.append(f"Upset risk: {1 - p_win - pred.p_draw:.0%} chance {ctx.away if team == ctx.home else ctx.home} wins outright.")
        else:
            out.append(f"Upset chance: {team} wins outright {p_win:.0%} of the time on our numbers.")
        if pick.american > 0 and p_win < p_fav:
            case = upset_case(team, ctx, hg, ag, ranks)
            if case:
                out.append("Upset case: " + "; ".join(case) + ".")
        home_prob = pred.p_home
        tr = track_record(scan, home_prob)
        if tr:
            pred_p, actual, n = tr
            if team == ctx.away:
                pred_p, actual = 1 - pred_p, 1 - actual
            out.append(
                f"Track record: teams we gave a {pred_p:.0%} chance to win outright won {actual:.0%} of the time "
                f"({n} recent games tested)."
            )
    return out


def upset_case(team: str, ctx: EventContext, hg, ag, ranks: dict[str, int]) -> list[str]:
    """Where the underdog is actually the better side on paper."""
    opp = ctx.away if team == ctx.home else ctx.home
    mine, theirs = (hg, ag) if team == ctx.home else (ag, hg)
    case = []
    a, b = mine[-FORM_GAMES:], theirs[-FORM_GAMES:]
    if len(a) >= 3 and len(b) >= 3:
        ra, rb = record(a, team), record(b, opp)
        if ra[0] / len(a) > rb[0] / len(b):
            case.append(f"hotter lately ({fmt_record(ra)} vs {fmt_record(rb)} in the last {FORM_GAMES})")
    pa, pb = _per_game(mine, team), _per_game(theirs, opp)
    if pa and pb and pa[1] < pb[1]:
        case.append(f"better defense ({pa[1]:.1f} allowed vs {pb[1]:.1f})")
    if team in ranks and opp in ranks and ranks[team] < ranks[opp]:
        case.append(f"higher power rank (#{ranks[team]} vs #{ranks[opp]})")
    rest_mine = ctx.home_rest if team == ctx.home else ctx.away_rest
    rest_opp = ctx.away_rest if team == ctx.home else ctx.home_rest
    if rest_mine and rest_opp and rest_mine - rest_opp >= 2 and rest_mine < 20:
        case.append(f"more rest ({rest_mine:.0f} days vs {rest_opp:.0f})")
    if team == ctx.home and not ctx.neutral:
        case.append("home field")
    return case


def _rest_line(ctx: EventContext) -> str | None:
    if ctx.home_b2b != ctx.away_b2b:
        tired = ctx.home if ctx.home_b2b else ctx.away
        return f"{tired} on the second night of a back-to-back."
    if ctx.home_rest and ctx.away_rest and abs(ctx.home_rest - ctx.away_rest) >= 3 and max(ctx.home_rest, ctx.away_rest) < 20:
        fresher = ctx.home if ctx.home_rest > ctx.away_rest else ctx.away
        return f"Rest edge: {fresher} ({max(ctx.home_rest, ctx.away_rest):.0f} days vs {min(ctx.home_rest, ctx.away_rest):.0f})."
    return None


BOOK_NAMES = {
    "draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "caesars": "Caesars",
    "williamhill_us": "Caesars", "pinnacle": "Pinnacle", "betrivers": "BetRivers", "espnbet": "ESPN BET",
    "fanatics": "Fanatics", "bovada": "Bovada", "betonlineag": "BetOnline", "mybookieag": "MyBookie",
    "hardrockbet": "Hard Rock", "ballybet": "Bally Bet", "lowvig": "LowVig", "betus": "BetUS",
    "bet365": "bet365", "draftkings_est": "DraftKings (price not shown by ESPN, assumed -115; take it at -115 or better)",
}


def pretty_book(key: str) -> str:
    return BOOK_NAMES.get(key, key.replace("_", " ").title())


# Owner, Nov 5: "what I really want it to say... why else you're picking these teams to win. Whether that be
# they've won five straight at home following a back-to-back or any sort of stat." Only the stats that back
# the side we picked, in plain words, most telling first.
CASE_MARK = "📈 "
CASE_MAX = 4
CASE_SPORTS = ("nfl", "ncaaf", "nba", "ncaab", "nhl", "mlb", "wnba")


def _won(g: GameResult, team: str) -> bool:
    mine, theirs = (g.home_score, g.away_score) if g.home == team else (g.away_score, g.home_score)
    return mine > theirs


def case_for(results: list[GameResult], team: str, opp: str, team_home: bool, before: datetime, sport: str,
             ctx: EventContext | None = None, neutral: bool = False, ratings=None) -> list[str]:
    """Plain lines on why `team` should win, from this season's results: (score, line) pairs, best first."""
    unit = _unit(sport)
    tg, og = season_games(results, team, before), season_games(results, opp, before)
    found: list[tuple[float, str]] = []
    s = streak(tg, team)
    if s and s[0] == "won" and s[1] >= 3:
        found.append((2 + s[1] / 2, f"{team} have won {s[1]} straight."))
    os_ = streak(og, opp)
    if os_ and os_[0] == "lost" and os_[1] >= 3:
        found.append((1.5 + os_[1] / 2, f"{opp} have lost {os_[1]} straight."))
    if not neutral:
        mine = [g for g in tg if (g.home == team) == team_home]
        where = "at home" if team_home else "on the road"
        if len(mine) >= 3:
            w, l, _ = record(mine, team)
            if w / len(mine) >= 0.65:
                found.append((2 + w / len(mine), f"{team} are {w}-{l} {where} this season."))
        theirs = [g for g in og if (g.home == opp) == (not team_home)]
        owhere = "on the road" if team_home else "at home"
        if len(theirs) >= 3:
            w, l, _ = record(theirs, opp)
            if l / len(theirs) >= 0.65:
                found.append((1.8 + l / len(theirs), f"{opp} are just {w}-{l} {owhere}."))
    last = tg[-10:]
    if len(last) >= 5:
        w, l, _ = record(last, team)
        pf, pa = _per_game(last, team)
        if w / len(last) >= 0.6 and pf > pa:
            found.append((1.5 + w / len(last), f"{w}-{l} in their last {len(last)}, winning by {pf - pa:.1f} {unit} a game."))
    if tg and not _won(tg[-1], team):
        after = [tg[i + 1] for i in range(len(tg) - 1) if not _won(tg[i], team)]
        if len(after) >= 3:
            w, l, _ = record(after, team)
            if w / len(after) >= 0.65:
                found.append((1.6 + w / len(after), f"Coming off a loss, and they're {w}-{l} after a loss this season."))
    if ctx is not None:
        t_b2b, o_b2b = (ctx.home_b2b, ctx.away_b2b) if team_home else (ctx.away_b2b, ctx.home_b2b)
        if o_b2b and not t_b2b:
            found.append((2.4, f"{opp} played last night; {team} come in rested."))
        tr, orr = (ctx.home_rest, ctx.away_rest) if team_home else (ctx.away_rest, ctx.home_rest)
        if tr and orr and tr - orr >= 3 and tr < 20:
            found.append((1.7, f"Rest edge: {team} have had {tr:.0f} days off, {opp} {orr:.0f}."))
        missing = (ctx.injuries or {}).get(opp) or []
        if missing:
            more = f" and {len(missing) - 3} more" if len(missing) > 3 else ""
            found.append((1.9 + min(len(missing), 4) / 4, f"{opp} are missing {', '.join(missing[:3])}{more}."))
    meet = sorted((g for g in results if g.completed and {g.home, g.away} == {team, opp} and g.date < before),
                  key=lambda g: g.date)[-5:]
    if len(meet) >= 2:
        w = sum(_won(g, team) for g in meet)
        if w / len(meet) >= 0.6:
            found.append((1.4 + w / len(meet), f"Won {w} of the last {len(meet)} meetings with {opp}."))
    tp, op = _per_game(tg, team), _per_game(og, opp)
    if tp and op and len(tg) >= 3 and len(og) >= 3:
        mine_net, their_net = tp[0] - tp[1], op[0] - op[1]
        if mine_net - their_net >= {"nhl": 0.6, "mlb": 0.8}.get(sport, 4.0):
            found.append((1.3, f"They outscore teams by {mine_net:+.1f} a game; {opp} are at {their_net:+.1f}."))
    if ratings is not None:
        ranks = power_ranks(SimpleNamespace(ratings=ratings))
        if team in ranks and opp in ranks and ranks[opp] - ranks[team] >= 8:
            found.append((1.2, f"#{ranks[team]} in our power ranks; {opp} are #{ranks[opp]} (of {len(ranks)})."))
    found.sort(key=lambda x: -x[0])
    return [line for _, line in found[:CASE_MAX]]


def _case_side(pick_or_entry) -> str | None:
    market = getattr(pick_or_entry, "market", "")
    side = getattr(pick_or_entry, "side", "")
    return side if market in ("h2h", "spreads") and side in ("home", "away") else None


def add_case(obj, scans: list[SportScan], when: datetime | None = None) -> bool:
    """Put the 'why this team' lines on a card or ledger entry (once). True when lines were added."""
    pick = getattr(obj, "pick", obj)
    reasons = list(obj.reasons or [])
    if getattr(pick, "player", None) or any(r.startswith(CASE_MARK) for r in reasons):
        return False
    sport = getattr(obj, "sport", None) or pick.sport
    side = _case_side(pick)
    if sport not in CASE_SPORTS or side is None:
        return False
    scan = next((s for s in scans if s.sport.key == sport), None)
    home, away = getattr(obj, "home", None) or pick.home, getattr(obj, "away", None) or pick.away
    start = when or getattr(obj, "start", None) or pick.commence_time
    if scan is None or not home:
        return False
    found = find_context(scan, home, away, start)
    ctx = found[1] if found else None
    team, opp = (home, away) if side == "home" else (away, home)
    lines = case_for(scan.results, team, opp, side == "home", start, sport, ctx, ctx.neutral if ctx else False,
                     scan.ratings)
    if not lines:
        return False
    keep = min(len(reasons), 2)
    obj.reasons = reasons[:keep] + [CASE_MARK + x for x in lines] + reasons[keep:]
    return True
