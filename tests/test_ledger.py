import json
from datetime import datetime, timedelta, timezone

import pytest

from sportsedge.cli import main
from sportsedge.data.sample import SampleProvider
from sportsedge.edge import Pick, Settings
from sportsedge.engine import Engine
from sportsedge.ledger import Ledger, grade
from sportsedge.models.props import PlayerGame
from sportsedge.models.ratings import GameResult, fit_ratings
from sportsedge.runner import run_cycle, simulate_history
from sportsedge.site import build_data, render_html
from sportsedge.sports import SPORTS, resolve
from sportsedge.tiers import Card, build_cards, units_for

NOW = datetime(2026, 10, 8, 18, tzinfo=timezone.utc)
START = NOW + timedelta(hours=2)


def make_pick(market="spreads", side="home", point=-3.5, american=-110, player=None, ev=0.05, kelly=0.02,
              event_id="ev1", sport="nfl", win_prob=0.55, market_prob=0.52):
    return Pick(
        sport=sport, event_id=event_id, commence_time=START, matchup="Away @ Home", market=market,
        market_label=market, selection="sel", side=side, point=point, player=player, book="fanduel",
        american=american, model_prob=0.6, market_prob=market_prob, win_prob=win_prob, push_prob=0.0,
        fair_american=-120, ev=ev, kelly=kelly, stake=None, projection="", books=4,
    )


def card(pick, tier="value", units=1.0):
    return Card(tier=tier, units=units, headline="h", reasons=["r"], sport=pick.sport, proven="test",
                sport_name="NFL", pick=pick, home="Home", away="Away")


def final(hs, as_):
    return GameResult("espn1", START, "Home", "Away", hs, as_, state="post")


@pytest.mark.parametrize("market,side,point,hs,as_,status", [
    ("spreads", "home", -3.5, 24, 20, "won"),
    ("spreads", "home", -3.0, 23, 20, "push"),
    ("spreads", "away", 3.5, 22, 20, "won"),
    ("spreads", "away", 3.5, 24, 20, "lost"),
    ("spreads", "home", -0.75, 21, 20, "half_won"),
    ("spreads", "home", -0.25, 20, 20, "half_lost"),
    ("totals", "over", 44.5, 24, 20, "lost"),
    ("totals", "under", 44.5, 24, 20, "won"),
    ("h2h", "away", None, 24, 20, "lost"),
    ("h2h", "draw", None, 1, 1, "won"),
])
def test_grading_game_lines(market, side, point, hs, as_, status):
    L = Ledger()
    (e,) = L.publish([card(make_pick(market, side, point, american=100))], NOW)
    grade(e, final(hs, as_), None, NOW + timedelta(hours=5))
    assert e.status == status
    expected = {"won": 1.0, "lost": -1.0, "push": 0.0, "half_won": 0.5, "half_lost": -0.5}[status]
    assert e.profit == pytest.approx(expected)


def test_grading_props_and_void():
    L = Ledger()
    p = make_pick("player_rush_yds", "over", 60.5, player="Ty Runner", american=-110)
    (e,) = L.publish([card(p)], NOW)
    box = [PlayerGame("espn1", START, "Ty Runner", "Home", {"rushing.YDS": 75.0})]
    grade(e, final(20, 10), box, NOW)
    assert e.status == "won" and e.result_value == 75
    e.status = "pending"
    grade(e, final(20, 10), [], NOW)
    assert e.status == "void" and e.profit == 0


def test_publish_keeps_first_price_and_one_play_per_game():
    L = Ledger()
    L.publish([card(make_pick(american=-110))], NOW)
    assert L.publish([card(make_pick(american=+105))], NOW) == []
    # A different market on the same game is not a second unit play...
    assert L.publish([card(make_pick("totals", "over", 44.5))], NOW) == []
    # ...but a prop on that game is fine.
    assert len(L.publish([card(make_pick("player_receptions", "over", 4.5, player="X"))], NOW)) == 1
    assert next(iter(L.entries.values())).odds == -110


def test_line_tracking_and_clv():
    L = Ledger()
    (e,) = L.publish([card(make_pick(american=+120, market_prob=0.45))], NOW)

    class Scan:
        picks = [make_pick(american=-105, market_prob=0.52)]
    L.update_prices([Scan()], NOW + timedelta(hours=1))
    assert e.current_odds == -105 and e.close_fair == 0.52
    assert e.clv == pytest.approx(0.52 * 2.2 - 1)
    assert len(e.history) == 2


def test_clv_reprices_our_number_when_the_line_moves():
    # Bug (Nov 24): once a spread/total moved, the close stayed frozen at the posting price.
    from sportsedge.ledger import fair_at_point

    L = Ledger()
    (e,) = L.publish([card(make_pick("totals", "under", 48.5, american=-110, market_prob=0.5))], NOW)

    class Scan:
        picks = [make_pick("totals", "under", 47.5, american=-110, market_prob=0.5)]
    L.update_prices([Scan()], NOW + timedelta(hours=1))
    # The market now hangs 47.5 at a coin flip: our Under 48.5 is better than a coin flip.
    assert e.current_point == 47.5 and e.close_point == 47.5
    assert e.close_fair == pytest.approx(fair_at_point("nfl", "totals", "under", 48.5, 47.5, 0.5))
    assert e.close_fair > 0.52 and e.clv > 0
    # Moving against us is worse than the post, not frozen at it.
    assert fair_at_point("nfl", "totals", "under", 48.5, 49.5, 0.5) < 0.5
    assert fair_at_point("nfl", "totals", "over", 48.5, 49.5, 0.5) > 0.5
    assert fair_at_point("nfl", "spreads", "away", 8.5, 9.5, 0.5) < 0.5  # +8.5 when +9.5 is out: worse
    assert fair_at_point("ncaaf", "spreads", "away", 35.5, 34.5, 0.5) > 0.5


def test_clv_unknown_when_a_moved_line_cannot_be_repriced():
    from sportsedge.ledger import fair_at_point

    assert fair_at_point("nhl", "totals", "under", 6.5, 5.5, 0.5) is None  # count sport
    assert fair_at_point("nfl", "totals", "under", 48.5, 40.5, 0.5) is None  # too big a move
    L = Ledger()
    (e,) = L.publish([card(make_pick("totals", "under", 6.5, american=-130, market_prob=0.55, sport="nhl", win_prob=0.6))], NOW)

    class Scan:
        picks = [make_pick("totals", "under", 5.5, american=114, market_prob=0.45, sport="nhl")]
    L.update_prices([Scan()], NOW + timedelta(hours=1))
    assert e.current_point == 5.5 and e.clv is None  # not the posting price passed off as the close
    # Old ledger rows (no close_point) whose line moved: unknown too; same line: as before.
    e.close_point = None
    e.current_point = 6.5
    assert e.clv == pytest.approx(0.55 * (1 + 100 / 130) - 1)


def test_a_moved_player_prop_gets_no_fake_clv():
    # Bug (Nov 27): the "no fake CLV" guard covered spreads and totals only, so a prop whose line moved
    # (Under 10.5 -> 9.5) kept its close frozen at the posting number and showed the vig as its CLV
    # (NBA props: 0 of 29 beat the close, though 8 of the 9 moved lines went our way).
    L = Ledger()
    prop = make_pick("player_points", "under", 10.5, american=-115, player="Josh Hart", market_prob=0.5)
    (e,) = L.publish([card(prop)], NOW)

    class Scan:
        picks = [make_pick("player_points", "under", 10.5, american=-115, player="Josh Hart", market_prob=0.5)]
    L.update_prices([Scan()], NOW + timedelta(minutes=30))  # re-read at our number first
    assert e.close_point == 10.5 and e.clv == pytest.approx(0.5 * (1 + 100 / 115) - 1)
    Scan.picks = [make_pick("player_points", "under", 9.5, american=-115, player="Josh Hart", market_prob=0.5)]
    L.update_prices([Scan()], NOW + timedelta(hours=1))
    assert e.current_point == 9.5 and e.close_point == 10.5 and e.clv is None
    assert L.clv_trust(START + timedelta(hours=1)) == {}  # an unknown close never moves the props' trust



def test_prop_line_moves_counts_started_money_props_by_which_way_the_number_went():
    # Review of Dec 26: props have no CLV (assumed prices), so the number they closed at is the only check
    # on whether the book came our way. Under wants the line to fall, over wants it to rise.
    L = Ledger()
    closes = [("under", 10.5, 9.5), ("under", 20.5, 22.5), ("over", 5.5, 6.5), ("under", 8.5, 8.5)]
    L.publish([card(make_pick("player_points", side, line, american=-115, player=f"P{i}", market_prob=0.5,
                              event_id=f"ev{i}")) for i, (side, line, _) in enumerate(closes)], NOW)
    for i, (_, _, close) in enumerate(closes):
        e = next(e for e in L.entries.values() if e.player == f"P{i}")
        e.current_point, e.units = close, 0.5
    after = START + timedelta(hours=1)
    assert L.prop_line_moves(NOW)["props"] == 0  # not started: the number can still move
    assert L.prop_line_moves(after) == {"props": 4, "toward": 2, "against": 1, "same": 1, "points": 0.0}
    next(e for e in L.entries.values() if e.player == "P0").units = 0.0  # a no-unit lean
    next(e for e in L.entries.values() if e.player == "P1").status = "void"  # scratched
    assert L.prop_line_moves(after) == {"props": 2, "toward": 1, "against": 0, "same": 1, "points": 1.0}


def test_an_assumed_prop_price_has_no_clv():
    # Bug (Dec 3): ESPN shows prop lines but no prop prices, so props post at an assumed -115 ("draftkings_est")
    # and the "close" is a flat 50%: every prop read exactly -6.5% CLV and beat the close 0 times in 54, which
    # dragged the NBA CLV down and paused nba:props in clv_trust on prices nobody ever quoted.
    L = Ledger()
    prop = make_pick("player_points", "under", 10.5, american=-115, player="Josh Hart", market_prob=0.5)
    prop.book = "draftkings_est"
    (e,) = L.publish([card(prop)], NOW)
    assert e.book == "draftkings_est" and e.close_fair == 0.5
    assert e.clv is None and e.to_dict()["clv"] is None
    assert L.clv_trust(START + timedelta(hours=1)) == {}
    e.book, e.current_book = "draftkings", "draftkings_est"  # a real price closing on an assumed one: still unknown
    assert e.clv is None
    e.current_book = "fanduel"  # real prices both ends: CLV as before
    assert e.clv == pytest.approx(0.5 * (1 + 100 / 115) - 1)

def test_refresh_grades_and_tracks_live():
    L = Ledger()
    (e,) = L.publish([card(make_pick())], NOW)
    live = GameResult("espn1", START, "Home", "Away", None, None, state="in", detail="Q3", live_home=14, live_away=10)
    L.refresh(lambda s, a, b: [live], lambda s, g: [], START + timedelta(hours=1))
    assert e.status == "live" and e.live["detail"] == "Q3"
    L.refresh(lambda s, a, b: [final(27, 20)], lambda s, g: [], START + timedelta(hours=4))
    assert e.status == "won" and e.final == "Away 20 @ Home 27"


def test_save_load_roundtrip(tmp_path):
    L = Ledger()
    L.publish([card(make_pick())], NOW)
    L.save(tmp_path / "l.json")
    L2 = Ledger.load(tmp_path / "l.json")
    assert list(L2.entries) == list(L.entries)


def test_learn_weights_prefers_the_better_source():
    L = Ledger()
    import random
    rng = random.Random(0)
    for i in range(200):
        truth = rng.uniform(0.3, 0.7)
        model = min(max(truth + rng.gauss(0, 0.2), 0.05), 0.95)  # noisy model, sharp market
        (e,) = L.publish([card(make_pick(event_id=f"e{i}", market_prob=truth), units=0.0)], NOW)
        e.model_prob = model
        e.status = "won" if rng.random() < truth else "lost"
    w = L.learn_weights()
    assert w["nfl:game"] >= 0.7


def test_units_from_kelly():
    assert units_for(make_pick(kelly=0.012)) == 1.0
    assert units_for(make_pick(kelly=0.001)) == 0.0  # owner: not worth the money, no units
    assert units_for(make_pick(kelly=0.2)) == 3.0


def test_build_cards_tiers():
    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c, props=True) for c in resolve("nba,nhl,mlb")]
    cards = build_cards(scans, engine.settings, provider.now)
    tiers = [c.tier for c in cards]
    assert tiers.count("lock") <= 1 and tiers.count("dog") <= 1 and tiers.count("prop") <= 1
    lean_heads = [c for c in cards if c.reasons and c.reasons[0].startswith(("Lean ", "Today's most likely winner"))]
    assert all(c.units > 0 for c in cards if c.tier != "lean" and c not in lean_heads)
    assert all(c.units == 0 and c.tier in ("lock", "dog") and not c.best_rank for c in lean_heads)
    assert all(c.units == 0 for c in cards if c.tier == "lean")
    assert all(c.headline and c.reasons for c in cards)
    again = build_cards(scans, engine.settings, provider.now, taken_today={"lock", "dog", "prop"})
    assert not {"lock", "dog", "prop"} & {c.tier for c in again}


def test_rest_effects_are_learned():
    import random
    rng = random.Random(2)
    teams = [f"T{i}" for i in range(12)]
    games, t = [], NOW - timedelta(days=150)
    for k in range(1500):
        h, a = rng.sample(teams, 2)
        t += timedelta(hours=2.4)
        games.append((k, t, h, a))
    from sportsedge.models.ratings import rest_days, is_b2b
    raw = [GameResult(f"g{k}", t, h, a, 0, 0) for k, t, h, a in games]
    rest = rest_days(raw)
    results = []
    for g in raw:
        hb, ab = is_b2b(rest[(g.event_id, g.home)]), is_b2b(rest[(g.event_id, g.away)])
        hs = 110 + 2 - 4 * hb + rng.gauss(0, 8)
        as_ = 110 - 4 * ab + rng.gauss(0, 8)
        results.append(GameResult(g.event_id, g.date, g.home, g.away, hs, as_))
    r = fit_ratings(results, NOW, 1e6, 1.0, rest_effects=True)
    assert r.b2b_off == pytest.approx(-4, abs=1.5)


def test_simulated_history_and_dashboard(tmp_path):
    provider = SampleProvider(seed=11)
    L = Ledger()
    sports = resolve("nba,nhl")
    legacy = Settings(engine="legacy")  # made-up teams: the old board's mechanics (D503 needs real history)
    brains = simulate_history(provider, sports, L, legacy, days=4, props=False)
    res = run_cycle(provider, sports, L, legacy, provider.now)
    assert any(e.settled for e in L.entries.values())
    stats = L.stats(provider.now)
    # Made-up teams pass no blind test, so every pick is 0u (owner's rule): they're graded with the leans.
    assert stats["overall"]["won"] + stats["overall"]["lost"] == 0
    assert stats["all_picks"]["won"] + stats["all_picks"]["lost"] > 0
    data = build_data(L, {**brains, **res.brains}, res.weights, sports, provider.now, demo=True)
    html = render_html(data)
    assert html.startswith("<!doctype html>") and "<title>Script Leaks</title>" in html.split("<body>")[0]
    assert "__DATA__" not in html
    json.dumps(data)  # serialisable


def test_cli_run_demo(tmp_path, capsys):
    args = ["run", "nba", "--demo", "--history-days", "2",
            "--data-dir", str(tmp_path / "data"), "--site", str(tmp_path / "site")]
    assert main(args) == 0
    assert (tmp_path / "site" / "index.html").exists()
    assert (tmp_path / "data" / "demo-ledger.json").exists()
    assert main(args + ["--scores-only"]) == 0
    assert "dashboard:" in capsys.readouterr().out


def test_best_bets_ranked_by_edge_score():
    from sportsedge.tiers import BEST_BETS, BEST_MIN_SCORE
    from sportsedge.edge import growth
    safe = make_pick(american=-110, win_prob=0.56, ev=0.07)
    longshot = make_pick(american=450, win_prob=0.20, ev=0.10)
    assert growth(safe) > growth(longshot)
    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c, props=True) for c in resolve("nba,nhl")]
    cards = build_cards(scans, engine.settings, provider.now)
    ranks = sorted(c.best_rank for c in cards if c.best_rank)
    assert ranks == list(range(1, len(ranks) + 1)) and len(ranks) <= BEST_BETS
    best = sorted((c for c in cards if c.best_rank), key=lambda c: c.best_rank)
    assert [c.score for c in best] == sorted((c.score for c in best), reverse=True)
    assert all(c.score >= BEST_MIN_SCORE and not c.pick.warnings for c in best)
    assert len([c for c in build_cards(scans, engine.settings, provider.now, best_taken=BEST_BETS) if c.best_rank]) == 0


def test_key_numbers_learned_by_brain():
    import random
    from dataclasses import replace
    from sportsedge.brain import with_shapes
    rng = random.Random(3)
    def pts():
        return sum(rng.choice([0, 0, 3, 7]) for _ in range(4))
    games = [GameResult(f"g{i}", NOW - timedelta(days=200 - i / 5), "A", "B", pts(), pts()) for i in range(800)]
    cfg = with_shapes(SPORTS["nfl"], games, NOW)
    assert cfg.margin_shape[3] > 1.3 and cfg.margin_shape[7] > 1.3
    assert SPORTS["nfl"].margin_shape == {}  # the global config is untouched


def test_pitcher_factor_and_parse():
    from sportsedge.data.espn import _parse_event
    from sportsedge.models.game import pitcher_factor
    assert pitcher_factor(2.5) < 1 < pitcher_factor(6.0)
    ev = {"id": "1", "date": "2026-10-08T23:05Z", "status": {"type": {"completed": False, "state": "pre"}},
          "competitions": [{"competitors": [
              {"homeAway": "home", "team": {"displayName": "Yankees"},
               "probables": [{"athlete": {"displayName": "Gerrit Cole"}, "statistics": [
                   {"abbreviation": "W", "displayValue": "9"}, {"abbreviation": "L", "displayValue": "4"},
                   {"abbreviation": "ERA", "displayValue": "2.95"}]}]},
              {"homeAway": "away", "team": {"displayName": "Red Sox"}}]}]}
    g = _parse_event(ev)
    assert g.home_pitcher == "Gerrit Cole" and g.home_pitcher_era == 2.95 and g.away_pitcher == ""
    assert g.home_pitcher_decisions == 13
    assert pitcher_factor(6.0, 0) == 1.0  # one bad start says nothing yet


def test_prop_matchup_and_usage_factors():
    from sportsedge.models.props import matchup_factor, usage_factor
    spec = SPORTS["nba"].props["player_rebounds"]
    lines = []
    for i in range(10):
        for team, opp in (("Soft", f"X{i}"), ("Hard", f"Y{i}")):
            ev = f"{team}{i}"
            lines.append(PlayerGame(ev, NOW, f"{team} big", team, {"REB": 10.0}))
            lines.append(PlayerGame(ev, NOW, f"{opp} big", opp, {"REB": 14.0 if team == "Soft" else 8.0}))
    assert matchup_factor(spec, lines, "Soft") > 1.02
    assert matchup_factor(spec, lines, "Hard") < 0.98
    team_lines = [PlayerGame(f"t{i}", NOW + timedelta(days=i), p, "T", {"REB": v})
                  for i in range(5) for p, v in (("Star", 12.0), ("Role", 6.0))]
    f, gone = usage_factor(spec, team_lines, "T", {"Star"})
    assert gone == ["Star"] and f == pytest.approx(1.25)
    assert usage_factor(spec, team_lines, "T", set()) == (1.0, [])


def test_best_rank_promotes_existing_and_numbers_without_gaps():
    L = Ledger()
    early = make_pick(event_id="a")
    L.publish([card(early, tier="early")], NOW)
    c1 = card(early, tier="value"); c1.best_rank = 1
    c2 = card(make_pick(event_id="b")); c2.best_rank = 2
    L.publish([c2, c1], NOW)
    ranks = sorted((e.event_id, e.best_rank) for e in L.entries.values())
    assert ranks == [("a", 1), ("b", 2)]


def test_spread_headline_wording():
    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(SPORTS["nfl"])]
    from sportsedge.insights import reasons
    spreads = [p for p in scans[0].picks if p.market == "spreads"]
    for p in spreads[:6]:
        headline, _ = reasons(p, scans[0])
        assert ("laying" in headline) == (p.point < 0)
        assert "to win by" in headline or "to lose by" in headline


def test_props_limited_by_sport_and_window():
    provider = SampleProvider(seed=4)
    L = Ledger()
    res = run_cycle(provider, resolve("nba,nhl"), L, Settings(), provider.now,
                    props=True, props_sports={"nba"}, props_hours=6)
    by_sport = {s.sport.key: s for s in res.scans}
    assert not any(p.is_prop for p in by_sport["nhl"].picks)
    nba_props = [p for p in by_sport["nba"].picks if p.is_prop]
    assert nba_props and all(p.commence_time <= provider.now + timedelta(hours=6) for p in nba_props)


def test_cli_page_from_saved_ledger(tmp_path):
    L = Ledger()
    L.publish([card(make_pick())], NOW)
    (tmp_path / "data").mkdir()
    L.save(tmp_path / "data" / "ledger.json")
    out = tmp_path / "page.html"
    assert main(["page", "--data-dir", str(tmp_path / "data"), "--out", str(out)]) == 0
    html = out.read_text()
    assert html.startswith("<title>Script Leaks</title>") and "__DATA__" not in html


def test_longshots_capped_at_half_unit():
    assert units_for(make_pick(american=600, kelly=0.03)) == 0.5
    assert units_for(make_pick(american=250, kelly=0.03)) == 3.0


def test_cards_show_the_numbers_and_locks_pass_every_check():
    from sportsedge.tiers import LOCK_MAX_GAP, LOCK_MIN_PROB

    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c, props=True) for c in resolve("nba,nhl,mlb")]
    cards = build_cards(scans, engine.settings, provider.now)
    games = [c for c in cards if not c.pick.is_prop]
    assert games and all(any(r.startswith("Season ") for r in c.reasons) for c in games)
    assert all(any(r.startswith("Last 5") for r in c.reasons) for c in games)
    team_picks = [c for c in games if c.pick.market in ("h2h", "spreads") and c.pick.side in ("home", "away")]
    assert team_picks and all(any(r.startswith("Upset") for r in c.reasons) for c in team_picks)
    for c in cards:
        if c.tier == "lock" and c.units > 0:  # a real (units) Lock; the daily no-unit Lock is checked elsewhere
            p = c.pick
            assert p.model_prob >= LOCK_MIN_PROB and not p.warnings
            assert abs(p.model_prob - p.market_prob) <= LOCK_MAX_GAP
    props = [c for c in cards if c.pick.is_prop]
    assert props and all("of the last" in c.pick.projection for c in props)


def test_every_daily_lock_has_its_own_record():
    from sportsedge.ledger import Ledger

    ledger = Ledger()
    ledger.publish([card(make_pick(), tier="lock", units=0.0)], START)
    for e in ledger.entries.values():
        e.status, e.profit = "won", 0.91
    stats = ledger.stats(START)
    assert stats["lock_all"]["won"] == 1  # a no-unit daily Lock still counts in the Lock's own record
    assert stats["by_tier"].get("lock", {"won": 0})["won"] == 0  # but not in the money record


def test_home_screen_site_has_its_icon_and_name(tmp_path):
    import json as _json

    from sportsedge.site import write_app

    index = write_app(tmp_path, {"entries": [], "stats": {}})
    html = index.read_text()
    assert '<link rel="apple-touch-icon" href="apple-touch-icon.png">' in html
    assert 'apple-mobile-web-app-title" content="Script Leaks"' in html
    manifest = _json.loads((tmp_path / "manifest.webmanifest").read_text())
    assert manifest["short_name"] == "Script Leaks" and manifest["display"] == "standalone"
    for icon in ["apple-touch-icon.png"] + [i["src"] for i in manifest["icons"]]:
        assert (tmp_path / icon).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_board_drops_at_8am_local():
    from dataclasses import replace

    from sportsedge.data.sample import SampleProvider
    from sportsedge.ledger import Ledger
    from sportsedge.runner import run_cycle
    from sportsedge.sports import resolve

    provider = SampleProvider(seed=5)
    hour = provider.now.astimezone(Ledger().tz).hour
    held = run_cycle(provider, resolve("nba,nhl"), Ledger(), Settings(board_hour=hour + 1, engine="legacy"), provider.now)
    assert held.published == 0  # before the board drops: lines watched, nothing posted
    open_ = run_cycle(provider, resolve("nba,nhl"), Ledger(), Settings(board_hour=hour, engine="legacy"), provider.now)
    assert open_.published > 0


def test_withdraw_uses_the_settings_favorite_limit():
    # The limit lives in one place (Settings.max_favorite); the ledger must not hard-code its own.
    import inspect

    from sportsedge.ledger import Ledger
    src = inspect.getsource(Ledger.withdraw)
    assert "settings.max_favorite" in src and "-150" not in src


def test_page_data_carries_espn_scoreboards_for_live_scores():
    # The page pulls live scores from ESPN itself between engine runs; it needs each sport's path.
    from datetime import datetime, timezone

    data = build_data(Ledger(), {}, {}, resolve("nhl,ncaaf"), datetime(2026, 10, 10, tzinfo=timezone.utc))
    assert data["espn"]["nhl"] == {"path": "hockey/nhl", "groups": None}
    assert data["espn"]["ncaaf"]["groups"] == "80"  # college boards need the division group
    html = render_html(data)
    assert "site.api.espn.com/apis/site/v2/sports/" in html and "pollScores" in html


def test_daily_lock_promotes_a_side_already_posted_as_a_lean():
    from datetime import timedelta

    now = START - timedelta(hours=5)
    led = Ledger()
    p = make_pick(event_id="a", american=-120, win_prob=0.58)
    led.publish([card(p, tier="lean", units=0.0)], now)
    added = led.publish([card(p, tier="lock", units=0.0)], now + timedelta(minutes=30))
    (e,) = led.entries.values()
    assert e.tier == "lock" and added == [e]  # the lean became today's Lock, not a skipped duplicate
    assert "lock_lean" in led.taken_today(now)


def test_a_small_stake_lock_stays_while_it_beats_break_even():
    s = Settings(proven=set())
    L = Ledger()
    p = make_pick(market="h2h", side="home", point=None, american=-130, win_prob=0.60, ev=0.04)
    (e,) = L.publish([card(p, tier="lock", units=0.5)], NOW)
    assert not L.withdraw(s, NOW)  # unproven, but the Lock's small stake is the owner's rule
    e.win_prob = 0.55  # -130 needs 56.5%
    assert L.withdraw(s, NOW) == [e] and e.status == "void"


def test_record_by_sport_counts_every_graded_pick_and_the_unit_plays():
    L = Ledger()
    picks = [("nfl", 1.0, "won", 0.91), ("nfl", 0.0, "lost", -1.0), ("nhl", 0.0, "won", 1.2), ("nhl", 0.0, "void", 0.0)]
    for i, (sport, units, status, profit) in enumerate(picks):
        p = make_pick(event_id=f"e{i}", sport=sport)
        (e,) = L.publish([card(p, tier="value" if units else "lean", units=units)], NOW)
        e.status, e.profit = status, profit
    by = L.stats(NOW)["by_sport"]
    assert (by["nfl"]["won"], by["nfl"]["lost"]) == (1, 0)  # unit plays
    assert (by["nfl"]["all"]["won"], by["nfl"]["all"]["lost"]) == (1, 1)  # every graded pick
    assert by["nhl"]["won"] + by["nhl"]["lost"] == 0 and by["nhl"]["all"]["won"] == 1  # void left out
    assert abs(by["nhl"]["all"]["roi"] - 1.2) < 1e-9  # a lean counts as 1 unit risked


def test_overall_record_counts_every_pick_put_out():
    L = Ledger()
    for i, (units, status, profit) in enumerate([(1.0, "won", 0.91), (0.0, "lost", -1.0), (0.0, "won", 1.5),
                                                  (0.0, "void", 0.0)]):
        (e,) = L.publish([card(make_pick(event_id=f"e{i}"), tier="value" if units else "lean", units=units)], NOW)
        e.status, e.profit = status, profit
    st = L.stats(NOW)
    assert (st["all_picks"]["won"], st["all_picks"]["lost"]) == (2, 1)  # void left out
    assert (st["overall"]["won"], st["overall"]["lost"]) == (1, 0)  # money plays only
    assert abs(st["all_picks"]["units"] - 1.41) < 1e-9


def test_a_series_pick_is_graded_on_its_own_game_not_last_nights():
    """Owner, Oct 28: the Brewers won Wednesday, but the pick was graded with Tuesday's 4-3 loss (the same two
    teams 24 hours earlier). Here the home -3.5 pick lost on that score and won its own game. Grading matches the ESPN event id, else the nearest game in time."""
    L = Ledger()
    (e,) = L.publish([card(make_pick(event_id="g3"))], NOW)
    tuesday = GameResult("g2", START - timedelta(days=1), "Home", "Away", 4, 3, state="post")
    wednesday_live = GameResult("g3", START, "Home", "Away", None, None, state="in", live_home=1, live_away=2)
    L.refresh(lambda s, a, b: [tuesday, wednesday_live], lambda s, g: [], START + timedelta(hours=2, minutes=30))
    assert e.status == "live"  # not "lost" on Tuesday's score
    wednesday = GameResult("g3", START, "Home", "Away", 9, 2, state="post")
    L.refresh(lambda s, a, b: [tuesday, wednesday], lambda s, g: [], START + timedelta(hours=4))
    assert e.status == "won" and e.final == "Away 2 @ Home 9"


def test_a_pick_graded_on_the_wrong_game_is_regraded_and_says_so():
    L = Ledger()
    (e,) = L.publish([card(make_pick(event_id="g3"))], NOW)
    tuesday = GameResult("g2", START - timedelta(days=1), "Home", "Away", 4, 3, state="post")
    grade(e, tuesday, None, START + timedelta(hours=3))  # the old bug's result
    assert e.status == "lost"
    wednesday = GameResult("g3", START, "Home", "Away", 9, 2, state="post")
    assert L.refresh(lambda s, a, b: [tuesday, wednesday], lambda s, g: [], START + timedelta(hours=5)) == 1
    assert e.status == "won" and e.profit > 0 and e.final == "Away 2 @ Home 9"
    assert e.reasons[-1].startswith("Regraded: first graded lost")
    assert L.refresh(lambda s, a, b: [tuesday, wednesday], lambda s, g: [], START + timedelta(hours=6)) == 0  # once


def test_a_proven_money_pick_is_never_pulled_and_one_pulled_by_mistake_goes_back_up():
    """Owner, Oct 29: Boston College +245 (a proven spot, grade A) was pulled as a 'Dog of the Day' under 40%."""
    from types import SimpleNamespace

    L = Ledger()
    (e,) = L.publish([card(make_pick(market="h2h", point=None, american=245, win_prob=0.32), tier="dog", units=0.5)], NOW)
    e.grade, e.scorecard = "A", {"validation": "Made $15 for every $100 on 167 past games."}
    settings = SimpleNamespace(max_favorite=-150)
    assert L.withdraw(settings, NOW) == [] and e.status == "pending"
    e.status, e.profit = "void", 0.0  # the old bug
    e.reasons = ["Pulled: we only had them winning 32%. Dog of the Day is for dogs we think can actually win."] + e.reasons
    L.withdraw(settings, NOW)
    assert e.status == "pending" and not e.reasons[0].startswith("Pulled")


def test_a_proven_pick_luck_could_explain_comes_down():
    """Owner, Oct 31: only spots that clearly beat luck keep their money."""
    from types import SimpleNamespace

    from sportsedge.ledger import _beats_luck

    card = lambda v: SimpleNamespace(scorecard={"validation": v})  # noqa: E731
    assert not _beats_luck(card("CFB factors: fade. Blind 94 bets +10.6% (standard error 8.7%); tuning 61 bets +1.5%."))
    assert _beats_luck(card("NFL wind. Blind 146 bets +14.6% (standard error 7.7%); tuning 120 bets +5.0%."))
    assert _beats_luck(card(""))


def test_a_formula_early_lean_under_45_or_without_an_edge_is_pulled():
    # Nov 13: a D503 formula early lean (Steelers +150 at 38%, -5.6% edge) stayed on the board because
    # formula picks were never re-checked. The owner's early rule (45%+ and beats the price) covers them too.
    from sportsedge.ledger import ENGINE_MARK

    s = Settings(proven=set())
    L = Ledger()
    long_shot = make_pick(market="h2h", event_id="e1", point=None, american=150, win_prob=0.38, ev=-0.056)
    real = make_pick(market="h2h", event_id="e2", point=None, american=130, win_prob=0.47, ev=0.08)
    no_edge = make_pick(market="h2h", event_id="e3", point=None, american=-105, win_prob=0.50, ev=-0.02)
    for p in (long_shot, real, no_edge):
        c = card(p, tier="early", units=0.0)
        c.reasons = ["r", ENGINE_MARK]
        L.publish([c], NOW)
    pulled = {e.event_id for e in L.withdraw(s, NOW)}
    assert pulled == {"e1", "e3"}
    gone = next(e for e in L.entries.values() if e.event_id == "e1")
    assert gone.status == "void" and gone.reasons[0].startswith("Pulled: we only had them winning 38%")


def test_a_formula_dog_under_the_floor_is_pulled():
    from sportsedge.ledger import ENGINE_MARK

    L = Ledger()
    p = make_pick(market="h2h", point=None, american=200, win_prob=0.36, ev=0.08)
    c = card(p, tier="dog", units=0.0)
    c.reasons = ["r", ENGINE_MARK]
    L.publish([c], NOW)
    assert [e.status for e in L.withdraw(Settings(proven=set()), NOW)] == ["void"]


def test_sharp_money_picks_get_their_own_tier_record():
    # Bug fix Dec 21: by_tier skipped the Sharp Value tier, so its money record never showed in the breakdown.
    from sportsedge.ledger import Ledger

    ledger = Ledger()
    ledger.publish([card(make_pick(), tier="sharp", units=1.0)], START)
    for e in ledger.entries.values():
        e.status, e.profit = "won", 0.91
    stats = ledger.stats(START)
    assert stats["by_tier"]["sharp"]["won"] == 1
    assert stats["by_tier"]["value"]["won"] == 0  # not counted under another tier
