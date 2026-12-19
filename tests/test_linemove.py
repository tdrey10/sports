from sportsedge import linemove as lm

START = "2026-12-05T01:00:00+00:00"


def _game():
    return {"start": START, "home": "H", "away": "A", "snaps": {
        "home": [("2026-12-04T20:00:00+00:00", -110.0), ("2026-12-04T23:00:00+00:00", -150.0)],
        "away": [("2026-12-04T20:00:00+00:00", -110.0), ("2026-12-04T23:00:00+00:00", 130.0)]}}


def test_out_bets_the_other_team_and_back_bets_his_team():
    inj = [
        {"seen_at": "2026-12-04T19:00:00+00:00", "event_id": "1", "start": START, "side": "away",
         "tier": "Starter", "was": "questionable", "now": "out"},
        {"seen_at": "2026-12-04T19:30:00+00:00", "event_id": "1", "start": START, "side": "away",
         "tier": "Starter", "was": "questionable", "now": "out"},  # same news again: one bet
        {"seen_at": "2026-12-04T19:00:00+00:00", "event_id": "1", "start": START, "side": "home",
         "tier": "Starter", "was": "out", "now": "active"},
        {"seen_at": "2026-12-04T19:00:00+00:00", "event_id": "1", "start": START, "side": "home",
         "tier": "Bench", "was": "active", "now": "out"},  # bench player: ignored
    ]
    sigs = lm.signals(inj)
    assert [(s["side"], s["signal"]) for s in sigs] == [("home", "out"), ("home", "back")]


def test_clv_uses_first_price_after_news_and_no_vig_close():
    b = lm.bets({"1": _game()}, [{"event_id": "1", "side": "home", "signal": "out",
                                   "at": "2026-12-04T19:00:00+00:00"}])[0]
    assert b["price"] == -110.0
    assert b["close_fair"] > 0.57  # the line moved our way after the news
    assert b["clv"] > 0


def test_no_bet_after_start_or_without_a_close():
    g = _game()
    assert lm.entry_price(g, "home", START) is None
    g["snaps"]["away"] = []
    assert lm.close_fair(g) is None
