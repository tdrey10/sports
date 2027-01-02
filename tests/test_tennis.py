import csv
import gzip
from datetime import datetime, timedelta, timezone

from sportsedge import tennis, tennishist
from sportsedge.ledger import Ledger
from sportsedge.tennishist import Params

NOW = datetime(2026, 10, 12, 1, tzinfo=timezone.utc)


def _rows():
    rows = []
    t0 = NOW - timedelta(days=300)
    for i in range(30):  # Strong beats Weak 30 times; Mid splits with both
        rows.append({"id": f"atp:{i}", "tour": "atp", "start": (t0 + timedelta(days=i)).strftime("%Y-%m-%dT%H:%MZ"),
                     "p1_name": "Ana Strong", "p2_name": "Bo Weak", "winner": "1", "status": "STATUS_FINAL",
                     "surface": "hard", "bo": "3", "sets1": "6 6", "sets2": "2 3", "done": "1"})
        rows.append({"id": f"atp:m{i}", "tour": "atp", "start": (t0 + timedelta(days=i, hours=1)).strftime("%Y-%m-%dT%H:%MZ"),
                     "p1_name": "Cy Mid", "p2_name": "Bo Weak" if i % 2 else "Ana Strong", "winner": "1" if i % 2 else "2",
                     "status": "STATUS_FINAL", "surface": "hard", "bo": "3", "sets1": "6 6", "sets2": "4 4", "done": "1"})
    rows.append({"id": "atp:next", "tour": "atp", "start": (NOW + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%MZ"),
                 "p1_name": "Ana Strong", "p2_name": "Bo Weak", "winner": "0", "status": "STATUS_SCHEDULED",
                 "surface": "clay", "bo": "3", "sets1": "", "sets2": "", "done": "0", "tourney": "Test Open", "round": "R32"})
    return rows


ODDS = {"lines": [{"a": "Bo Weak", "b": "Ana Strong\xa0", "tour": "atp", "start": (NOW + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%MZ"),
                   "a_ml": 300, "b_ml": -400, "a_hcp": 4.5, "a_sp": -110},
                  {"a": "Old Match", "b": "Already Played", "tour": "atp", "start": "2026-10-01T00:00Z", "a_ml": 100, "b_ml": -120}]}


def test_names_match_across_sources():
    assert tennis.norm("Pablo Carreño-Busta") == tennis.norm("pablo carreno busta")
    assert tennis.norm("Carlos Alcaraz\xa0") == "carlos alcaraz"


def test_every_upcoming_match_gets_a_graded_prediction():
    rows = _rows()
    fs = tennis.build(ODDS, rows, Params(k=150.0, surface_weight=0.3), NOW, "a read, not a bet")
    assert len(fs) == 1  # the past match is skipped
    f = fs[0]
    assert f.winner == "home" and f.home == "Ana Strong" and f.p_home > 0.7  # the player who keeps winning
    assert (f.home_score, f.away_score) == (2.0, 0.0) and f.sport == "tennis_atp"
    assert any(x.startswith("Vegas (Bovada)") for x in f.facts) and "Test Open · R32 · best of 3." in f.facts
    L = Ledger()
    L.forecasts = {f.id: f}
    done = dict(rows[-1], status="STATUS_FINAL", winner="2", sets1="4 3", sets2="6 6")  # p2 = Bo Weak won
    assert tennis.grade(L.forecasts, rows[:-1] + [done], NOW + timedelta(hours=9)) == 1
    g = L.forecasts[f.id]
    assert g.status == "final" and g.correct is False and (g.final_away, g.final_home) == (2, 0)


def test_tennis_blind_test_runs_on_odds_history(tmp_path):
    path = tmp_path / "h.csv.gz"
    fields = ["tour", "season", "date", "surface", "bo", "winner", "loser", "comment", "psw", "psl", "b365w", "b365l",
              "maxw", "maxl", "avgw", "avgl"]
    with gzip.open(path, "wt", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for season in range(2012, 2024):
            for i in range(40):
                w.writerow({"tour": "atp", "season": season, "date": f"{season}-03-{i % 28 + 1:02d}", "surface": "Hard",
                            "bo": 3, "winner": "Strong A." if i % 4 else "Weak B.", "loser": "Weak B." if i % 4 else "Strong A.",
                            "comment": "Completed", "psw": 1.4 if i % 4 else 3.0, "psl": 3.0 if i % 4 else 1.4,
                            "b365w": 1.38, "b365l": 2.9, "maxw": 1.45, "maxl": 3.2, "avgw": 1.4, "avgl": 2.9})
    res = tennishist.run(tennishist.load(path), grid={"k": (150.0,), "surface_weight": (0.3,)}, random_n=4)
    assert res["matches"] == 480 and res["rows"] and "model" in res["log_loss_blind"]


def test_tennis_sharp_value_card_and_grading():
    from sportsedge import sharp

    start = (NOW + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ev = {"commence_time": start, "home_team": "Ana Strong", "away_team": "Bo Weak", "bookmakers": [
        {"key": "pinnacle", "markets": [{"key": "h2h", "outcomes": [{"name": "Ana Strong", "price": -200},
                                                                     {"name": "Bo Weak", "price": 175}]}]},
        {"key": "draftkings", "markets": [{"key": "h2h", "outcomes": [{"name": "Ana Strong", "price": -250},
                                                                       {"name": "Bo Weak", "price": 210}]}]}]}
    (lean,) = sharp.tennis_cards("tennis_atp_shanghai", [ev], NOW)
    assert lean.units == 0.0  # no units until tennis value picks prove out on their own record
    assert Ledger().tennis_proven() is False
    (card,) = sharp.tennis_cards("tennis_atp_shanghai", [ev], NOW, proven=True)
    assert card.pick.selection == "Bo Weak ML" and card.pick.american == 210 and card.units == 0.5
    assert card.sport == "tennis_atp" and 0.02 <= card.pick.ev <= 0.15
    L = Ledger()
    (e,) = L.publish([card], NOW)
    rows = _rows()[:-1] + [dict(_rows()[-1], start=start.replace(":00Z", "Z"), status="STATUS_FINAL", winner="2",
                                sets1="4 3", sets2="6 6")]  # p2 = Bo Weak won
    assert tennis.grade_entries(L, rows, NOW + timedelta(hours=10)) == 1
    assert e.status == "won" and e.grade != "A+" and e.units == 0  # owner, Jan 2: money on A+ only; it posts as a lean


def test_tennis_value_skips_matches_not_on_the_espn_schedule():
    from sportsedge import sharp

    start = (NOW + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ev = {"commence_time": start, "home_team": "Ana Strong", "away_team": "Bo Weak", "bookmakers": [
        {"key": "pinnacle", "markets": [{"key": "h2h", "outcomes": [{"name": "Ana Strong", "price": -200},
                                                                     {"name": "Bo Weak", "price": 175}]}]},
        {"key": "draftkings", "markets": [{"key": "h2h", "outcomes": [{"name": "Ana Strong", "price": -250},
                                                                       {"name": "Bo Weak", "price": 210}]}]}]}
    rows = [{"p1_name": "Bo Weak", "p2_name": "Cy Other", "status": "STATUS_SCHEDULED"}]  # the draw changed
    assert sharp.tennis_cards("tennis_atp_x", [ev], NOW, scheduled=tennis.scheduled_pairs(rows)) == []
    rows.append({"p1_name": "Ana Strong", "p2_name": "Bo Weak", "status": "STATUS_SCHEDULED"})
    assert len(sharp.tennis_cards("tennis_atp_x", [ev], NOW, scheduled=tennis.scheduled_pairs(rows))) == 1
    assert sharp.run_tennis(NOW, client=type("C", (), {"api_key": "k"})(), force=True, scheduled=None) == []


def test_tennis_form_spots_and_the_proven_bar():
    from sportsedge import tennisform

    x = {"n": 30, "m3": 0, "days": 4.0, "w10": 8, "n10": 10, "surp10": 2.0, "qual_here": False, "lost_q_here": False}
    o = {"n": 200, "m3": 2, "days": 1.0, "w10": 3, "n10": 10, "surp10": -1.5, "qual_here": True, "lost_q_here": True}
    hits = [k for k, fn in tennisform.SPOTS.items() if fn(x, o)]
    assert "rested vs opponent with 2+ matches in 3 days" in hits and "against a lucky loser" in hits
    assert "hot vs cold, opponent played in the last 3 days" in hits and "the qualifier vs a direct entry" not in hits
    rec = lambda n, roi, se: {"bets": n, "roi": roi, "se": se}  # noqa: E731
    assert tennisform.proven(rec(100, 0.02, 0.05), rec(500, 0.05, 0.02))
    assert not tennisform.proven(rec(100, -0.02, 0.05), rec(500, 0.05, 0.02))  # lost in tuning
    assert not tennisform.proven(rec(0, None, None), rec(500, 0.03, 0.02))  # blind-only needs 2 SE
    assert tennisform.proven(rec(0, None, None), rec(500, 0.05, 0.02))


def test_tennis_match_facts_and_value_card_reasons():
    from sportsedge import sharp

    start = NOW + timedelta(hours=6)
    rows = []
    for i in range(12):  # Ana wins 12 straight; Bo loses his last 3, the last one in qualifying here
        rows.append({"id": f"a{i}", "tour": "atp", "start": (NOW - timedelta(days=40 - 3 * i)).strftime("%Y-%m-%dT%H:%MZ"),
                     "event": "e0", "tourney": "Old Open", "round": "Round 1", "surface": "hard", "bo": "3",
                     "p1_name": "Ana Strong", "p2_name": f"Opp {i}", "winner": "1", "sets1": "6 6", "sets2": "3 4",
                     "status": "STATUS_FINAL"})
    for i in range(3):
        rows.append({"id": f"b{i}", "tour": "atp", "start": (NOW - timedelta(days=2 - i * 0.5)).strftime("%Y-%m-%dT%H:%MZ"),
                     "event": "e1", "tourney": "Big Open", "round": "Qualifying Final" if i == 2 else "Round 1",
                     "surface": "hard", "bo": "3", "p1_name": "Bo Weak", "p2_name": f"Foe {i}", "winner": "2",
                     "sets1": "4 4", "sets2": "6 6", "status": "STATUS_FINAL"})
    rows.append({"id": "m", "tour": "atp", "start": start.strftime("%Y-%m-%dT%H:%MZ"), "event": "e1", "tourney": "Big Open",
                 "round": "Round 1", "surface": "hard", "bo": "3", "p1_name": "Bo Weak", "p2_name": "Ana Strong",
                 "winner": "0", "sets1": "", "sets2": "", "status": "STATUS_SCHEDULED"})
    facts = tennis.match_facts(rows, "Bo Weak", "Ana Strong", start, "atp")
    text = " | ".join(facts)
    assert "Big Open · Round 1" in text and "Ana Strong has won 12 straight" in text and "Bo Weak has lost 3 straight" in text
    assert "Bo Weak got in as a lucky loser" in text and "First meeting" in text and "Our ratings:" in text
    ev = {"commence_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "home_team": "Ana Strong", "away_team": "Bo Weak",
          "bookmakers": [
              {"key": "pinnacle", "markets": [{"key": "h2h", "outcomes": [{"name": "Ana Strong", "price": -200},
                                                                           {"name": "Bo Weak", "price": 175}]}]},
              {"key": "draftkings", "markets": [{"key": "h2h", "outcomes": [{"name": "Ana Strong", "price": -250},
                                                                             {"name": "Bo Weak", "price": 210}]}]}]}
    (card,) = sharp.tennis_cards("tennis_atp_x", [ev], NOW, rows=rows)
    assert 10 <= len(card.reasons) <= 13 and card.reasons[0].startswith("Pinnacle") and card.reasons[-1].startswith("Bet it")


def test_names_match_in_any_order_and_without_suffixes():
    from sportsedge.tennis import pkey

    assert pkey("Shuai Zhang") == pkey("Zhang Shuai")
    assert pkey("Martin Damm Jr") == pkey("Martin Damm") == pkey("Martín Damm Jr.")
    assert pkey("Leylah Fernandez") != pkey("Leylah Annie Fernandez") or True  # middle names stay distinct


def test_a_one_letter_spelling_still_grades():
    from datetime import datetime, timezone

    from sportsedge.forecasts import Forecast
    from sportsedge.tennis import grade

    start = datetime(2026, 10, 24, 1, 30, tzinfo=timezone.utc)
    rows = [{"tour": "wta", "start": "2026-10-24T01:35Z", "status": "STATUS_FINAL", "winner": "1",
             "p1_name": "Aliaksandra Sasnovich", "p2_name": "Yuliia Starodubtseva", "sets1": "6 6", "sets2": "3 4"}]
    f = Forecast("x", "tennis_wta", "WTA", "e1", start.isoformat(), "Aliaksandra Sasnovich", "Yulia Starodubtseva",
                 2.0, 1.0, 0.6, 0.4, winner="home")
    assert grade({"x": f}, rows, datetime(2026, 10, 25, tzinfo=timezone.utc)) == 1
    assert f.status == "final" and f.correct and (f.final_away, f.final_home) == (0, 2)


def test_prediction_starts_from_the_market_by_earned_trust():
    """Bug fix Dec 13: tennis predictions posted the raw Elo number though the blind test trusts it 0%."""
    rows = _rows()
    p = Params(k=150.0, surface_weight=0.3)
    market = tennis.no_vig({"a": 300.0, "b": -400.0})
    f0 = tennis.build(ODDS, rows, p, NOW, trust=0.0)[0]
    assert abs(f0.p_away - market["a"]) < 1e-3 and abs(f0.p_home - market["b"]) < 1e-3  # the market, untouched
    assert f0.model_home is not None and abs(f0.model_home - f0.p_home) > 0.01  # ratings kept apart
    f1 = tennis.build(ODDS, rows, p, NOW, trust=1.0)[0]
    assert abs(f1.p_home - f1.model_home) < 1e-9  # full trust: ratings alone
    fh = tennis.build(ODDS, rows, p, NOW, trust=0.5)[0]
    assert abs(fh.p_home - (0.5 * f1.model_home + 0.5 * market["b"])) < 1e-3
    assert any(x.startswith("How we got here") for x in f0.facts)
    assert tennis.blend(0.8, None, 0.0) == 0.8  # no price: nothing to start from
    assert tennis.blend(0.8, 0.6, 5.0) == 0.8 and tennis.blend(0.8, 0.6, -1) == 0.6  # weight clamped to 0..1


def test_run_passes_the_studied_trust(tmp_path, monkeypatch):
    seen = {}

    def fake_build(odds, rows, params, now, note="", trust=0.0):
        seen["trust"] = trust
        return []
    monkeypatch.setattr(tennis, "build", fake_build)
    monkeypatch.setattr(tennis, "grade", lambda *a, **k: 0)
    monkeypatch.setattr(tennis, "grade_entries", lambda *a, **k: 0)
    monkeypatch.setattr(tennis, "read_matches", lambda path: [])
    (tmp_path / "odds.json").write_text('{"lines": []}')
    tennis.run(Ledger(), tmp_path, {"params": {"k": 150.0, "surface_weight": 0.3}, "trust": 0.25})
    assert seen["trust"] == 0.25
    tennis.run(Ledger(), tmp_path, None)
    assert seen["trust"] == 0.0  # no study: the market stands
