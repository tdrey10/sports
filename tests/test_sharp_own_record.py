"""Owner, Nov 29: "make sure everything is backed by actual data" - sharp value bets on our own record only."""

from types import SimpleNamespace as NS

from sportsedge import sharp


def _card(sport):
    return NS(sport=sport, units=1.0, proven="x", evidence=None, reasons=["r"])


def test_money_only_when_our_own_picks_beat_the_close():
    good = {"ncaaf:sharp": {"picks": 12, "beat": 11 / 12, "avg_clv": 0.028}}
    c = _card("ncaaf")
    sharp.apply_own_record(c, good)
    assert c.units == 0.5 and c.evidence["kind"] == "CLV" and "11 of our last 12" in c.evidence["text"]


def test_no_record_or_a_coin_flip_record_is_no_money():
    for clv in ({}, {"nfl:sharp": {"picks": 30, "beat": 0.55, "avg_clv": 0.01}},
                {"nfl:sharp": {"picks": 6, "beat": 1.0, "avg_clv": 0.05}},
                {"nfl:sharp": {"picks": 40, "beat": 0.8, "avg_clv": -0.01}}):
        c = _card("nfl")
        sharp.apply_own_record(c, clv)
        assert c.units == 0 and c.evidence is None and c.reasons[-1].startswith("No money yet")
    c = _card("nba")  # not a sport the method covers
    sharp.apply_own_record(c, {"nba:sharp": {"picks": 50, "beat": 0.9, "avg_clv": 0.03}})
    assert c.units == 0
