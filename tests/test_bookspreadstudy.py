import gzip
import json
from argparse import Namespace
from pathlib import Path

from sportsedge import bookspreadstudy as bs
from sportsedge import cli


def _books(n=6, home=-150, away=130, **extra):
    b = {f"b{i}": [home, away] for i in range(n)}
    b.update(extra)
    return b


def test_dispersion_is_zero_when_every_book_agrees_and_grows_when_they_split():
    assert bs.dispersion(_books()) == 0.0
    assert bs.dispersion(_books(odd=[-250, 200])) > 0.02


def test_lone_mover_finds_the_book_two_points_off_the_others():
    books = _books(odd=[-200, 170])  # the odd book likes the home side more
    b, likes_home, dev = bs.lone_mover(books)
    assert b == "odd" and likes_home and dev >= bs.DEV
    assert bs.lone_mover(_books()) is None  # all agree: no mover
    assert bs.lone_mover({"a": [-150, 130], "b": [-200, 170]}) is None  # too few books


def test_median_price_skips_the_mover_and_stays_american():
    books = _books(odd=[-300, 250])
    assert bs.med_price(books, True, skip="odd") == -150
    assert bs.med_price(books, False, skip="odd") == 130
    assert bs.med_price({"a": [100, -120], "b": [100, -120]}, True) == 100


def test_follow_bets_the_movers_side_at_the_other_books_price():
    g = {"season": 2021, "home_won": True, "books": _books(odd=[-200, 170])}
    spots, every = bs.spots_for(g, {"lo": -1, "hi": 1})
    got = dict(spots)
    # home won at the others' -150: +0.667 for follow; fade loses the away side
    assert abs(got["follow the lone mover"] - 100 / 150) < 1e-9
    assert got["fade the lone mover"] == -1.0
    assert "follow odd when it moves alone" in got
    assert len(every) == 2


def test_dog_and_favorite_spots_by_dispersion():
    g = {"season": 2024, "home_won": False, "books": _books()}  # every book agrees
    spots, _ = bs.spots_for(g, {"lo": 0.0, "hi": 1.0})
    names = [v for v, _ in spots]
    assert "dog ML: books agree (bottom 20%)" in names
    assert "lock-price fav ML: books agree (bottom 20%)" in names
    assert not any("disagree" in n for n in names)


def _archive(tmp: Path, n=120):
    (tmp / "results").mkdir(parents=True)
    rows, lines = [], []
    for i in range(n):
        season = 2021 if i < n // 2 else 2024
        start = f"{season}-10-{i % 28 + 1:02d}T18:00Z"
        rows.append(f"g{i},nfl,{start},final,1,2,Home{i},Away{i},{20 if i % 3 else 10},17")
        books = _books(home=-150 - (i % 2) * 10, away=130 + (i % 2) * 8)
        if i % 2:
            books["odd"] = [-220, 180]
        lines.append(json.dumps({"snap": start.replace("18:00Z", "00:00Z").replace(f"-{i % 28 + 1:02d}T",
                                                                                  f"-{i % 28 + 1:02d}T"),
                                 "id": f"e{i}", "t": start, "h": f"Home{i} Hawks", "a": f"Away{i} Owls", "b": books}))
    (tmp / "results" / "nfl-2021-10.csv").write_text(
        "id,league,start,status,home,away,home_name,away_name,home_score,away_score\n" + "\n".join(rows))
    with gzip.open(tmp / "americanfootball_nfl.jsonl.gz", "wt") as fh:
        fh.write("\n".join(lines))
    with gzip.open(tmp / "americanfootball_ncaaf.jsonl.gz", "wt") as fh:
        fh.write("")


def test_run_splits_tuning_and_blind_with_a_luck_control(tmp_path):
    _archive(tmp_path)
    res = bs.run(tmp_path, hours=(6,), random_n=10)
    follow = [r for r in res["rows"] if r["sport"] == "nfl" and r["variant"] == "follow the lone mover"][0]
    assert follow["in_sample"]["bets"] == 30 and follow["blind"]["bets"] == 30
    assert res["control"]["spots"] == 20  # 10 per sport and hour (ncaaf has no games but still counts)
    assert "luck control" in bs.report(res)
    # per-book variants report pooled football only
    assert not any(r["variant"].endswith("when it moves alone") and r["sport"] != "football" for r in res["rows"])


def test_shop_study_command_also_saves_the_book_study(tmp_path):
    src = tmp_path / "_src" / "shop"
    _archive(src)
    assert cli.cmd_shop_study(Namespace(data_dir=str(tmp_path), fetch=False)) == 0
    saved = json.loads((tmp_path / "book_study.json").read_text())
    assert saved["rows"] and "control" in saved
    assert (tmp_path / "shop_study.json").exists()


def test_the_workflow_saves_the_book_study_and_the_log_has_it():
    root = Path(__file__).resolve().parents[1]
    wf = (root / ".github" / "workflows" / "sportsedge.yml").read_text()
    assert "data/book_study.json" in wf
    log = json.loads((root / "data" / "study_log.json").read_text())
    assert any(e["date"] == "2026-12-19" and "lone mover" in e["idea"] for e in log)
