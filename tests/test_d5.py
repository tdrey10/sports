"""The D503 engine (owner, Oct 24): rebuilt from its published spec."""

from datetime import datetime, timedelta, timezone

from sportsedge.d5.board import Side, choose, choose_early, dog_units, early_spots, lock_units, night_picks
from sportsedge.d5.model import dec, no_vig
from tests.test_ledger import make_pick

NOW = datetime(2026, 10, 24, 15, 0, tzinfo=timezone.utc)  # Saturday 8 AM PT


def side(odds, p, own, p_market=None, sport="nhl", eid="g1", side="home", reasons=("the stronger team",),
         start=None, **kw):
    start = start or NOW + timedelta(hours=8)
    pm = p_market if p_market is not None else 1 / dec(odds)
    pk = make_pick(market="h2h", american=odds, point=None, side=side, event_id=eid, sport=sport, market_prob=pm)
    s = Side(sport, eid, "Home", "Away", side, "Home" if side == "home" else "Away", "Away", start, pk, odds, pm, p,
             own, own, 20.0, 0.0, {}, 1 if side == "home" else -1, reasons=list(reasons), team_games=10, **kw)
    return s


def test_no_vig_and_decimal():
    assert round(no_vig(-150, 130), 3) == 0.58 and dec(-150) == 1 + 100 / 150


def test_lock_sizing_ladder():
    thin = side(-140, 0.60, 0.59)  # own beats -140 (58.3%) by under 3%
    assert lock_units(thin) == 0.5
    strong = side(-140, 0.64, 0.64)
    assert lock_units(strong) == 1.0  # no weighed read: 1u
    strong.w_p = 0.64
    assert lock_units(strong) == 3.0  # weighed and own read both beat the price: Max Play


def test_lock_never_past_minus_200_and_never_forced():
    too_short = side(-210, 0.75, 0.75, eid="a")  # owner, Dec 23: -200 is the limit (was -150)
    fair = side(-140, 0.58, 0.58, eid="b")  # no edge
    board = choose([too_short, fair], NOW)
    assert not [t for t, *_ in board if t == "lock"]
    assert all(s.odds >= -200 for _, _, s, _ in board)


def test_dog_needs_the_gate_and_is_held_to_one_unit_until_proven():
    dog = side(140, 0.46, 0.46, p_market=0.40, sport="nfl", eid="d", side="away")
    dog.dog_score, dog.dog_p = 9.0, 0.49  # past the NFL gate of 8
    assert dog_units(dog) == 2.0  # his ladder
    board = choose([dog], NOW)
    assert [(t, u) for t, u, *_ in board] == [("dog", 1.0)]  # owner's rule: no blind test, no big units
    assert dog.notes[0].startswith("His ladder says 2u; capped at 1u")
    assert dog_units(side(120, 0.5, 0.5, sport="nba")) == 0.5  # NBA dogs are ½u
    ungated = side(140, 0.46, 0.46, p_market=0.40, sport="nfl", eid="e", side="away")
    assert not [t for t, *_ in choose([ungated], NOW) if t == "dog"]


def test_early_spots_bye_and_both_sides_cancel():
    later = NOW + timedelta(days=1)  # Sunday
    bye = side(130, 0.46, 0.46, p_market=0.43, sport="nfl", eid="x", side="away", start=later, rest=14, rest_opp=7)
    hit, total = early_spots(bye)
    assert hit == ["bye"] and total >= 0.05
    assert [(t, u) for t, u, *_ in choose_early([bye], NOW)] == [("early", 1.0)]
    other = side(130, 0.46, 0.46, p_market=0.43, sport="nfl", eid="x", side="home", start=later, rest=14, rest_opp=7)
    assert choose_early([bye, other], NOW) == []
    same_day = side(130, 0.46, 0.46, p_market=0.43, sport="nfl", eid="y", start=NOW + timedelta(hours=5),
                    rest=14, rest_opp=7)
    assert choose_early([same_day], NOW) == []  # never on the game's own date


def test_every_nfl_game_gets_a_pick_on_monday_night():
    monday = datetime(2026, 10, 26, 18, 0, tzinfo=timezone.utc)
    a = side(-120, 0.53, 0.53, sport="nfl", eid="m", start=monday + timedelta(hours=6), reasons=())
    b = side(100, 0.47, 0.47, sport="nfl", eid="m", side="away", start=monday + timedelta(hours=6), reasons=())
    picks = night_picks([a, b], monday, [], set())
    assert len(picks) == 1 and picks[0][0] == "lean"


def test_elo_matches_the_spec_on_our_history():
    from sportsedge.d5.data import load
    from sportsedge.d5.features import tune_elo

    # The spec's model.json (nfl K 20, HFA 40) was fit on the games before November 2026. Every new
    # week of results moves the live refit (week 11 of 2026 moved HFA to 20, which broke this check
    # on Nov 16 and blocked that day's merge), so the spec check reads the history it was fit on.
    cut = datetime(2026, 11, 1, tzinfo=timezone.utc)
    assert tune_elo([g for g in load("nfl") if g.start < cut], "nfl") == (20, 40)


def test_live_elo_refit_stays_on_the_grid():
    """The daily refit reads every game we hold; whatever it lands on must be one of the grid's values."""
    from sportsedge.d5.data import load
    from sportsedge.d5.features import BASE_K, tune_elo

    k, hfa = tune_elo(load("nfl"), "nfl")
    assert k in {BASE_K["nfl"] * m for m in (0.5, 0.75, 1, 1.5, 2)} and hfa in (0, 20, 40, 60, 80, 100)


def test_qb_key_is_his_adjusted_yards_per_attempt():
    from types import SimpleNamespace as NS

    from sportsedge.d5.qb import QBIndex, starters

    rows = [NS(team="A", player="Starter", stats={"passing.C/ATT_A": 30, "passing.YDS": 300, "passing.TD": 2, "passing.INT": 0}),
            NS(team="A", player="Backup", stats={"passing.C/ATT_A": 3, "passing.YDS": 20}),
            NS(team="B", player="Other", stats={"passing.C/ATT_A": 30, "passing.YDS": 200, "passing.TD": 1, "passing.INT": 1}),
            NS(team="B", player="Runner", stats={"rushing.YDS": 90})]
    qbs = starters(rows)
    assert qbs["A"][0] == "Starter" and qbs["B"][0] == "Other"
    idx = QBIndex({"g1": {"date": "2026-10-10T19:00:00+00:00", "teams": qbs}})
    a = (300 + 40 + 480) / 110
    b = (200 + 20 - 45 + 480) / 110
    assert abs(idx.key_edge("A", "B", NOW) - (a - b) / 2) < 1e-9
    assert idx.key_edge("A", "Unknown", NOW) == 0.0  # a QB we haven't seen is never guessed
    assert idx.key_edge("A", "B", datetime(2026, 10, 1, tzinfo=timezone.utc)) == 0.0  # only starts before the game


def test_his_published_blend_and_weights_are_used():
    from sportsedge.d5.features import FEATURES
    from sportsedge.d5.model import SportModel, published

    m = published(SportModel("ncaaf", 37.5, 100, [0.0] * (len(FEATURES) + 1), blend=[0.0, 0.0, 0.0, 0.11]))
    assert m.blend == [0.0, 0.0112, -0.0651, 0.2029] and m.fit_blend == [0.0, 0.0, 0.0, 0.11]
    assert m.w[1 + FEATURES.index("key")] == 0.309
    assert published(m).fit_blend == [0.0, 0.0, 0.0, 0.11]  # applying it twice keeps our own fit


def test_dog_score_bye_and_ice_cold_fire():
    from types import SimpleNamespace as NS

    from sportsedge.d5.board import _dog_scores
    from sportsedge.d5.features import TeamState

    dog = side(310, 0.288, 0.288, p_market=0.234, sport="ncaaf", eid="i", side="home")
    fav = side(-395, 0.712, 0.712, p_market=0.766, sport="ncaaf", eid="i", side="away")
    dog.team, fav.team = "Illinois", "Oregon"
    td = TeamState(last=dog.start - timedelta(days=14), last_won=True, margins=[20, 15, -10, -12, 1], streak=1)
    tf = TeamState(last=dog.start - timedelta(days=7), last_won=True, margins=[10, 7], streak=2)
    _dog_scores([dog, fav], NS(teams={"Illinois": td, "Oregon": tf}))
    notes = " ".join(dog.notes)
    assert "off a bye" in notes  # 14 days off (the old check read rest capped at 10 and never fired)
    assert "ice cold" in notes
    assert round(dog.dog_score, 2) == round(5.4 - 1, 2)  # his Illinois: +5.4 base, +2 bye, -3 ice cold = 4.4
    assert dog.dog_p is not None  # past the college gate of 4


def test_audit_names_why_we_missed_his_pick(tmp_path):
    from sportsedge.d5 import audit

    his = [{"date": "2026-10-24", "kind": "dog", "units": 2.0, "american": 310,
            "legs": [{"game_id": "ncaaf:g9", "home": True, "team": "Illinois", "market": "ml", "p": 0.288,
                      "dog_score": 4.39, "reasons": ["better QB play lately"]}]},
           {"date": "2026-10-24", "kind": "dog", "units": 2.0, "american": 180,
            "legs": [{"game_id": "ncaaf:g8", "home": True, "team": "Wyoming", "market": "ml"}]},
           {"date": "2026-10-24", "kind": "lean", "units": 0, "legs": [{"game_id": "ncaaf:g7", "market": "ml"}]}]
    ours = side(310, 0.288, 0.288, p_market=0.234, sport="ncaaf", eid="g9", reasons=())
    ours.dog_score = 1.6
    caught = side(180, 0.40, 0.40, p_market=0.34, sport="ncaaf", eid="g8")
    rows = audit.run(his, [ours, caught], {("g8", "home"): "dog"}, NOW, tmp_path / "a.json", days=("2026-10-24",))
    assert [r["status"] for r in rows] == ["missed", "caught"]  # leans are not money picks
    assert any("under the NCAAF gate of 4" in w for w in rows[0]["why"])
    assert any("no reason" in w for w in rows[0]["why"])
    assert len(audit.json.loads((tmp_path / "a.json").read_text())) == 2


def test_a_gated_dog_needs_no_other_reason():
    from sportsedge.d5.board import good

    dog = side(180, 0.40, 0.40, p_market=0.34, sport="ncaaf", reasons=())
    assert not good(dog)
    dog.dog_score, dog.dog_p = 7.1, 0.41  # past the college gate: his Wyoming +180
    assert good(dog)


def test_injuries_cost_what_the_player_means_not_his_position_group():
    """Owner, Oct 25: the 49ers were a 3u Lock with Bosa and two starting receivers out, because the
    Falcons' backup RB and WR (two position groups) cost Atlanta more than all of it."""
    from sportsedge.d5.board import _injury_pen

    niners = {"qb": "Brock Purdy", "tiers": {"Nick Bosa": "Key", "Mike Evans": "Starter", "Deebo Samuel Sr.": "Starter",
                                             "Garret Wallow": "Rotation", "Brock Purdy": "Key"}}
    falcons = {"qb": "Michael Penix Jr.", "tiers": {"Brian Robinson Jr.": "Starter", "Beaux Collins": "Bench",
                                                    "Michael Penix Jr.": "Key"}}
    sf_out = [("Nick Bosa", "DE"), ("Mike Evans", "WR"), ("Deebo Samuel Sr.", "WR"), ("Garret Wallow", "LB")]
    atl_out = [("Brian Robinson Jr.", "RB"), ("Beaux Collins", "WR"), ("Billy Bowman Jr.", "S")]
    assert _injury_pen("nfl", atl_out) == (0.10, False)  # the old position table: two groups
    sf, _ = _injury_pen("nfl", sf_out, niners)
    atl, _ = _injury_pen("nfl", atl_out, falcons)
    assert round(sf, 3) == 0.085 and round(atl, 3) == 0.02  # Bosa matters; a backup doesn't
    assert _injury_pen("nfl", [("Brock Purdy", "QB")], niners) == (0.08, True)
    assert _injury_pen("nfl", [("Mac Jones", "QB")], niners) == (0.0, False)  # the backup QB out
    assert _injury_pen("nfl", sf_out + [("Brock Purdy", "QB")], niners)[0] == 0.10  # capped
    assert round(_injury_pen("ncaaf", sf_out, niners)[0], 4) == 0.0425  # college: half the points


def test_a_lock_far_over_the_market_is_one_unit():
    far = side(-142, 0.71, 0.68, p_market=0.567, sport="nfl")
    far.w_p = 0.71
    assert lock_units(far) == 1.0  # 14 points over the market: we're missing something
    near = side(-142, 0.64, 0.64, p_market=0.58, sport="nfl")
    near.w_p = 0.64
    assert lock_units(near) == 3.0


def test_the_nhl_lock_is_picked_on_its_own_board():
    """It passed blind as the best Lock on an NHL-only board; another sport's bigger Lock can't hide it."""
    from sportsedge.d5.board import nhl_lock

    nba = side(-140, 0.70, 0.70, p_market=0.58, sport="nba", eid="n1")
    nhl = side(-130, 0.62, 0.62, p_market=0.565, sport="nhl", eid="h1")
    for s in (nba, nhl):
        s.w_p = s.p
    chosen = choose([nba, nhl], NOW)
    assert [(t, s.sport) for t, _, s, _ in chosen if t == "lock"] == [("lock", "nba")]
    got = nhl_lock(chosen, [nba, nhl], NOW)
    assert [(t, s.sport) for t, _, s, _ in got if t == "lock"] == [("lock", "nhl")]
    assert nhl_lock(chosen, [nba, nhl], NOW, taken={"lock"}) == chosen  # a Lock already posted today


def test_early_needs_a_45_percent_winner_that_beats_the_price():
    # Nov 13: the Steelers posted as an early play at +150 on a 38% read (-5.6% edge).
    later = NOW + timedelta(days=1)
    long_shot = side(150, 0.38, 0.38, p_market=0.37, sport="nfl", eid="p", side="away", start=later,
                     rest=14, rest_opp=7, streak=4)
    hit, total = early_spots(long_shot)
    assert hit == ["bye"] and total >= 0.05  # the spot hits...
    assert choose_early([long_shot], NOW) == []  # ...but a 38% dog is no early value
    no_edge = side(110, 0.46, 0.46, p_market=0.44, sport="nfl", eid="q", side="away", start=later, rest=14, rest_opp=7)
    assert early_spots(no_edge)[0] == ["bye"] and early_spots(no_edge)[1] >= 0.05
    assert choose_early([no_edge], NOW) == []  # 46% at +110 (needs 47.6%): doesn't beat the price
    real = side(130, 0.46, 0.46, p_market=0.43, sport="nfl", eid="r", side="away", start=later, rest=14, rest_opp=7)
    assert [t for t, *_ in choose_early([real], NOW)] == ["early"]
