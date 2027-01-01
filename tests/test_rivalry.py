"""Owner, Oct 29: his picks vs our leans, graded the same way."""

import csv
from datetime import datetime, timedelta, timezone

from sportsedge import rivalry
from sportsedge.ledger import Ledger
from sportsedge.models.ratings import GameResult

NOW = datetime(2026, 10, 30, 15, tzinfo=timezone.utc)
START = NOW + timedelta(hours=8)


def snapshots(root):
    (root / "odds" / "nba").mkdir(parents=True)
    with (root / "odds" / "nba" / "2026-10.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["seen_at", "event_id", "start", "home", "away", "market", "side", "point", "book", "price"])
        w.writeheader()
        w.writerow({"seen_at": NOW.isoformat(), "event_id": "g1", "start": START.isoformat(), "home": "Los Angeles Lakers",
                    "away": "Boston Celtics", "market": "h2h", "side": "home", "point": "", "book": "draftkings", "price": -120})


def test_your_pick_is_saved_on_the_right_game_and_graded_like_ours(tmp_path):
    snapshots(tmp_path)
    msg = rivalry.add(tmp_path, "nba", "Lakers", -120, NOW)
    assert msg.startswith("Saved: Los Angeles Lakers ML at -120")
    assert rivalry.add(tmp_path, "nba", "Lakers", -120, NOW).startswith("Already have it")
    L = Ledger.load(rivalry.path(tmp_path))
    final = GameResult("g1", START, "Los Angeles Lakers", "Boston Celtics", 110, 100, state="post")
    L.refresh(lambda s, a, b: [final], lambda s, g: [], START + timedelta(hours=4))
    L.save(rivalry.path(tmp_path))
    board = rivalry.scoreboard(Ledger(), tmp_path)
    assert board["you"]["won"] == 1 and abs(board["you"]["units"] - 100 / 120) < 0.01
    assert board["your_picks"][0]["status"] == "won"


def test_a_team_with_no_game_coming_up_says_so(tmp_path):
    snapshots(tmp_path)
    try:
        rivalry.add(tmp_path, "nba", "Knicks", 150, NOW)
    except ValueError as exc:
        assert "no upcoming NBA game" in str(exc)
    else:
        raise AssertionError("should not save a pick without a game")


def test_a_pick_sent_in_chat_waits_in_the_inbox_and_is_filed_once(tmp_path):
    snapshots(tmp_path)
    assert rivalry.send(tmp_path, "nba", "Lakers", -120, NOW).startswith("In: Los Angeles Lakers")
    assert rivalry._file_inbox(tmp_path) == 1 and rivalry._file_inbox(tmp_path) == 0
    assert len(Ledger.load(rivalry.path(tmp_path)).entries) == 1


def test_the_doctors_parlay_is_filed_and_settles_on_its_legs(tmp_path):
    """Owner, Oct 29: 'Also track my parlay I give you. Can you call it The Doctor vs Grim.'"""
    snapshots(tmp_path)
    with (tmp_path / "odds" / "nba" / "2026-10.csv").open("a", newline="") as f:
        csv.writer(f).writerow([NOW.isoformat(), "g2", START.isoformat(), "Miami Heat", "Atlanta Hawks", "h2h", "home", "",
                                "draftkings", -150])
    legs = [rivalry.parse_leg("nba|Lakers|-120"), rivalry.parse_leg("nba|Heat|-150")]
    assert rivalry.send_parlay(tmp_path, legs, NOW).startswith("In: 2-leg parlay")
    assert rivalry._file_parlays(tmp_path) == 1 and rivalry._file_parlays(tmp_path) == 0
    L = Ledger.load(tmp_path / rivalry.LEGS)
    finals = [GameResult("g1", START, "Los Angeles Lakers", "Boston Celtics", 110, 100, state="post"),
              GameResult("g2", START, "Miami Heat", "Atlanta Hawks", 99, 101, state="post")]
    L.refresh(lambda s, a, b: finals, lambda s, g: [], START + timedelta(hours=4))
    L.save(tmp_path / rivalry.LEGS)
    board = rivalry.scoreboard(Ledger(), tmp_path)
    assert board["names"] == {"you": "The Doctor", "us": "Grim"}
    assert board["parlays"]["you"]["lost"] == 1 and board["your_parlays"][0]["status"] == "lost"
    assert rivalry.parse_leg("nfl|Bills|-110|spread -3.5")[3:5] == ("spreads", -3.5)


def test_a_changed_pick_is_taken_back_before_its_game(tmp_path):
    """Owner, Oct 29: "I'm gonna change my pick. Panthers +3 1/2 instead of Packers.\""""
    snapshots(tmp_path)
    rivalry.send(tmp_path, "nba", "Lakers", -110, NOW, "spreads", -3.5)
    rivalry._file_inbox(tmp_path)
    rivalry.cancel(tmp_path, "nba", "Lakers", NOW + timedelta(hours=1), "spreads")
    rivalry.send(tmp_path, "nba", "Celtics", -110, NOW + timedelta(hours=1), "spreads", 3.5)
    rivalry._file_inbox(tmp_path)
    picks = {e.selection: e.status for e in Ledger.load(rivalry.path(tmp_path)).entries.values()}
    assert picks == {"Los Angeles Lakers -3.5": "void", "Boston Celtics +3.5": "pending"}
    rivalry._file_inbox(tmp_path)  # filing again changes nothing
    assert {e.selection: e.status for e in Ledger.load(rivalry.path(tmp_path)).entries.values()} == picks


def test_grim_posts_the_money_plays_and_one_best_pick_on_a_day_without_one():
    """Owner, Oct 31: 'Have Grim post only the money plays but there has to be picks every day.'"""
    from tests.test_ledger import card, make_pick

    L = Ledger()
    day1 = datetime(2026, 11, 2, 18, tzinfo=timezone.utc)
    day2 = day1 + timedelta(days=1)
    money = make_pick(market="h2h", point=None, american=120, event_id="m1", win_prob=0.5, market_prob=0.45)
    lean_a = make_pick(market="h2h", point=None, american=-110, event_id="l1", win_prob=0.52, market_prob=0.51)
    lean_b = make_pick(market="h2h", point=None, american=-110, event_id="l2", win_prob=0.55, market_prob=0.50)
    lean_c = make_pick(market="h2h", point=None, american=-110, event_id="l3", win_prob=0.6, market_prob=0.6)
    import dataclasses
    picks = [dataclasses.replace(money, commence_time=day1), dataclasses.replace(lean_a, commence_time=day1),
             dataclasses.replace(lean_b, commence_time=day2), dataclasses.replace(lean_c, commence_time=day2)]
    L.publish([card(picks[0], units=0.5)] + [card(p, tier="lean", units=0.0) for p in picks[1:]], day1 - timedelta(days=1))
    got = sorted(e.event_id for e in rivalry.grim_picks(L))
    assert got == ["l2", "m1"]  # day 1: the money play only; day 2: the lean that beats the market by the most


def test_player_props_keep_their_own_record_apart_from_straight_picks(tmp_path):
    """Owner, Nov 10: 'Prop picks shouldn't count against my record. It should have its own like parlays does.'"""
    snapshots(tmp_path)
    rivalry.add(tmp_path, "nba", "Lakers", -120, NOW)
    rivalry.add(tmp_path, "nba", "Lakers", 1100, NOW, market="player_points@LeBron James", point=40.5, side="over")
    board = rivalry.scoreboard(Ledger(), tmp_path)
    assert board["you"]["pending"] == 1 and board["props"]["you"]["pending"] == 1
    assert [p["selection"] for p in board["your_picks"]] == ["Los Angeles Lakers ML"]
    assert len(board["your_props"]) == 1 and "LeBron" in board["your_props"][0]["selection"]


def _tennis(root, status="STATUS_SCHEDULED", winner=""):
    f = root / "_src" / "tennis" / "matches.csv"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "tour", "start", "event", "tourney", "round", "surface", "bo", "p1", "p1_name", "p2", "p2_name",
                    "winner", "sets1", "sets2", "status", "done", "cc1", "cc2", "venue"])
        w.writerow(["wta:1", "wta", START.strftime("%Y-%m-%dT%H:%MZ"), "e", "Chennai Open", "Final", "hard", 3, 1,
                    "Magda Linette", 2, "Janice Tjen", winner, "", "", status, "", "", "", ""])


def test_a_tennis_moneyline_is_filed_on_its_match_and_graded_on_the_result(tmp_path):
    """Owner, Nov 10: 'The contest is all sports. Add everything.'"""
    _tennis(tmp_path)
    assert rivalry.add(tmp_path, "tennis", "Linette", 165, NOW).startswith("Saved: Magda Linette ML at +165")
    _tennis(tmp_path, "STATUS_FINAL", "1")
    from sportsedge import tennis

    L = Ledger.load(rivalry.path(tmp_path))
    tennis.grade_entries(L, tennis.read_matches(tmp_path / "_src" / "tennis" / "matches.csv"), START + timedelta(hours=3))
    e = next(iter(L.entries.values()))
    assert e.sport == "tennis_wta" and e.status == "won" and abs(e.profit - 1.65) < 0.01


def test_a_teaser_keeps_its_own_record_at_its_price(tmp_path):
    snapshots(tmp_path)
    with (tmp_path / "odds" / "nba" / "2026-10.csv").open("a", newline="") as f:
        csv.writer(f).writerow([NOW.isoformat(), "g2", START.isoformat(), "Miami Heat", "Atlanta Hawks", "h2h", "home", "",
                                "draftkings", -150])
    rivalry.send_parlay(tmp_path, [rivalry.parse_leg("nba|Lakers|-110|spread 2"), rivalry.parse_leg("nba|Heat|-110|spread 3")],
                        NOW, teaser=-120)
    assert rivalry._file_parlays(tmp_path) == 0  # not a parlay
    assert rivalry._file_parlays(tmp_path, legs_file=rivalry.TEASER_LEGS, teasers=True) == 1
    tl = Ledger.load(tmp_path / rivalry.TEASER_LEGS)
    finals = {"g1": GameResult("g1", START, "Los Angeles Lakers", "Boston Celtics", 100, 101, state="post"),
              "g2": GameResult("g2", START, "Miami Heat", "Atlanta Hawks", 99, 100, state="post")}
    tl.refresh(lambda s, a, b: list(finals.values()), lambda s, g: [], START + timedelta(hours=4))
    tl.save(tmp_path / rivalry.TEASER_LEGS)
    board = rivalry.scoreboard(Ledger(), tmp_path)
    assert board["teasers"]["you"]["won"] == 1 and abs(board["teasers"]["you"]["units"] - 100 / 120) < 0.01
    assert board["parlays"]["you"]["won"] == 0


def test_grims_daily_pick_needs_a_real_edge_or_there_is_none():
    """Owner, Nov 24: 'We need wins, not guesses.'"""
    from types import SimpleNamespace as N

    day = datetime(2026, 11, 25, 20, tzinfo=timezone.utc)
    flip = N(start=day, status="pending", player=None, units=0.0, tier="lean", odds=-110, win_prob=0.53, market_prob=0.52)
    led = N(entries={"a": flip}, day_of=lambda when: "2026-11-25")
    assert rivalry.grim_picks(led) == []
    real = N(start=day, status="pending", player=None, units=0.0, tier="lean", odds=120, win_prob=0.50, market_prob=0.45)
    led.entries["b"] = real
    assert rivalry.grim_picks(led) == [real]


def test_an_old_inbox_pick_never_lands_on_a_game_weeks_later(tmp_path):
    """Jan 1: the inbox is re-filed every run; once a pick's own game rolled out of the saved snapshots,
    it latched onto that team's next game a month later. A pick only counts on a game near when it was sent."""
    snapshots(tmp_path)
    later = START + timedelta(days=30)
    with (tmp_path / "odds" / "nba" / "2026-10.csv").open("a", newline="") as f:
        csv.writer(f).writerow([NOW.isoformat(), "g9", later.isoformat(), "Los Angeles Lakers", "Miami Heat", "h2h",
                                "home", "", "draftkings", -130])
    assert rivalry.add(tmp_path, "nba", "Lakers", -120, NOW).startswith("Saved: Los Angeles Lakers ML")
    gone = NOW + timedelta(days=3)  # the first game is over; the next one is weeks after the pick was sent
    try:
        rivalry.add(tmp_path, "nba", "Heat", -120, gone - timedelta(days=3))
    except ValueError:
        pass
    else:
        raise AssertionError("a pick sent Oct 30 must not land on a game a month later")
    assert [e.event_id for e in Ledger.load(rivalry.path(tmp_path)).entries.values()] == ["g1"]
