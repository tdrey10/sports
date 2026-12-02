
from datetime import timedelta

from sportsedge.data.sample import SampleProvider
from sportsedge.edge import Settings
from sportsedge.engine import Engine
from sportsedge.insights import add_facts, matchup_facts, streak
from sportsedge.models.ratings import GameResult
from sportsedge.sports import resolve
from sportsedge.tiers import Card


def test_streak_and_matchup_facts():
    t0 = SampleProvider(seed=1).now
    games = [GameResult(str(i), t0 - timedelta(days=10 - i), "A", "B", 3 if i < 6 else 1, 2 if i < 6 else 4)
             for i in range(9)]
    assert streak(games, "A") == ("lost", 3) and streak(games, "B") == ("won", 3)
    facts = matchup_facts(games, "A", "B", t0, "nhl")
    text = " | ".join(facts)
    assert "B (3-6) @ A (6-3)" in text and "B has won 3 straight" in text and "Head to head" in text


def test_sharp_card_gets_game_facts_from_the_scan():
    provider = SampleProvider(seed=5)
    scan = Engine(provider, Settings(), now=provider.now).scan(resolve("nba")[0])
    eid, ctx = next(iter(scan.contexts.items()))
    pick = next(p for p in scan.picks if p.event_id == eid) if any(p.event_id == eid for p in scan.picks) else scan.picks[0]
    ctx = scan.contexts[pick.event_id]
    card = Card(tier="sharp", units=0.5, headline="h", reasons=["price 1", "price 2", "Bet it at this book."],
                sport="nba", sport_name="NBA", pick=pick, home=ctx.home, away=ctx.away)
    add_facts(card, [scan])
    assert 5 <= len(card.reasons) <= 10
    assert card.reasons[:2] == ["price 1", "price 2"] and card.reasons[-1] == "Bet it at this book."
    assert any(r.startswith("Our projected score") for r in card.reasons)


def test_open_picks_posted_before_the_facts_get_them():
    from tests.test_ledger import card as make_card
    from sportsedge.insights import backfill
    from sportsedge.ledger import Ledger

    provider = SampleProvider(seed=5)
    scan = Engine(provider, Settings(), now=provider.now).scan(resolve("nba")[0])
    pick = scan.picks[0]
    ctx = scan.contexts[pick.event_id]
    c = make_card(pick, tier="sharp", units=0.5)
    c.home, c.away, c.reasons = ctx.home, ctx.away, ["price 1", "price 2", "Bet it."]
    L = Ledger()
    (e,) = L.publish([c], provider.now)
    assert backfill(L.entries.values(), [scan]) == 1 and len(e.reasons) >= 8 and e.reasons[-1] == "Bet it."
    assert backfill(L.entries.values(), [scan]) == 0  # once only


def test_cards_show_the_prediction_score_not_the_ratings_alone():
    """Dec 2 fix: a card said 'UNLV 73.9 - San Francisco 84.6' (ratings alone) beside a 52% win chance.
    The projected score now comes from the prediction (Vegas moved toward our ratings)."""
    from sportsedge.insights import game_facts, projected_score, reasons

    provider = SampleProvider(seed=5)
    scan = Engine(provider, Settings(), now=provider.now).scan(resolve("nba")[0])
    pick = next(p for p in scan.picks if not p.is_prop)
    ctx = scan.contexts[pick.event_id]
    pred = scan.predictions[pick.event_id]
    assert projected_score(scan, pick.event_id, pred) == (pred.exp_home, pred.exp_away)  # no prediction: ratings
    scan.projected[pick.event_id] = (101.0, 99.0)
    assert projected_score(scan, pick.event_id, pred) == (101.0, 99.0)
    facts = game_facts([scan], "nba", ctx.home, ctx.away, ctx.event.commence_time)
    assert facts[0] == f"Our projected score: {ctx.away} 99.0 - {ctx.home} 101.0."
    _, bullets = reasons(pick, scan)
    assert f"Projected score: {ctx.away} 99.0 - {ctx.home} 101.0." in bullets


def test_runner_attaches_prediction_scores_and_never_breaks_the_board(monkeypatch):
    from sportsedge import forecasts, runner

    provider = SampleProvider(seed=5)
    scan = Engine(provider, Settings(), now=provider.now).scan(resolve("nba")[0])
    built = forecasts.build([scan], Settings(), provider.now, None)
    assert built
    runner._attach_projections([scan], Settings(), provider.now, None)
    f = built[0]
    assert scan.projected[f.event_id] == (f.home_score, f.away_score)

    def boom(*a, **k):
        raise RuntimeError("no study")

    monkeypatch.setattr(forecasts, "build", boom)
    scan.projected.clear()
    runner._attach_projections([scan], Settings(), provider.now, None)  # logs, does not raise
    assert scan.projected == {}
