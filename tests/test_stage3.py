"""Tests for the exit game, with answers worked out by hand. Run: python -m pytest"""
import sys
from itertools import product
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from game import Assumptions, Owner, expected_gains, full_game, play, price_drop, starters_needed, summary, tipping_shares, worst_ending  # noqa: E402
import test_stage2 as two  # noqa: E402
from test_app import client  # noqa: E402, F401

SAME = Assumptions(gain=0.03, cost=0.01, strength=1, spread=0)  # everyone leaves once the drop passes 4%
FOUR = [Owner(name, 100, w) for name, w in (("A", .1), ("B", .2), ("C", .3), ("D", .4))]


def test_price_drop_grows_with_the_square_root():
    assert price_drop(0, 100, 0.02, SAME) == 0
    assert price_drop(100, 100, 0.02, SAME) == pytest.approx(0.02)
    assert price_drop(400, 100, 0.02, SAME) == pytest.approx(0.04)
    assert price_drop(400, 100, 0.02, Assumptions(strength=2)) == pytest.approx(0.08)
    assert price_drop(1e12, 1, 0.5, SAME) == 0.95


def test_tipping_point_is_where_hold_and_sell_are_equal():
    tip = tipping_shares(SAME.gain, 100, 0.02, SAME)
    assert tip == pytest.approx(400)
    assert SAME.gain - price_drop(tip, 100, 0.02, SAME) == pytest.approx(-SAME.cost)


def test_exactly_equal_means_hold():
    # Three sell 300 shares: drop is 0.02 x sqrt(300 / 75) = 4%, exactly the limit. The fourth stays.
    assert play(FOUR, {"A", "B", "C"}, 75, 0.02, SAME) == [["A", "B", "C"]]
    assert play(FOUR, {"A", "B", "C"}, 74, 0.02, SAME) == [["A", "B", "C"], ["D"]]


def test_funds_that_expect_least_leave_first_and_set_off_the_next():
    rules = Assumptions(gain=0.04, cost=0, strength=1, spread=0.5)
    assert expected_gains(FOUR, rules) == pytest.approx({"A": 0.02, "B": 0.04 * (1 - 1 / 6), "C": 0.04 * (1 + 1 / 6), "D": 0.06})
    # Move 3%, 100 shares a day. One seller: 3.0%. Two: 4.24%. Three: 5.2%.
    assert play(FOUR, {"D"}, 100, 0.03, rules) == [["D"], ["A"], ["B"], ["C"]]
    assert play(FOUR, {"A"}, 100, 0.03, rules) == [["A"]]  # B's limit is 3.33%, so one seller isn't enough


def test_nobody_starts_so_nobody_sells():
    assert play(FOUR, set(), 1, 0.5, SAME) == [[]]


def test_starters_needed_and_when_a_run_is_impossible():
    # Limit 4%, move 2%, 45 shares a day: it takes more than 180 shares, so 2 funds, and then the other 2 follow.
    assert starters_needed(FOUR, 45, 0.02, SAME) == 2
    assert starters_needed(FOUR, 60, 0.02, SAME) is None  # that would take 3 of the 4, which isn't a run
    assert starters_needed(FOUR, 1000, 0.02, SAME) is None
    assert summary(FOUR, 1000, 0.02, SAME)["tip"] is None
    assert summary(FOUR, 60, 0.02, SAME)["tip"] == pytest.approx(240 / 400)


@pytest.mark.parametrize("adv", [10, 40, 60, 75, 90, 200])
@pytest.mark.parametrize("spread", [0, 0.5, 1])
def test_worst_ending_matches_checking_every_possibility(adv, spread):
    """List all 16 combinations, keep those where nobody wants to change their mind, and compare the largest."""
    rules = Assumptions(gain=0.03, cost=0.005, strength=1, spread=spread)
    owners = [Owner("A", 50, .1), Owner("B", 100, .2), Owner("C", 150, .3), Owner("D", 200, .4)]
    gains, stable = expected_gains(owners, rules), []
    for choice in product([False, True], repeat=4):
        selling = {o.fund for o, sells in zip(owners, choice) if sells}
        def best_to_sell(o):
            others = sum(x.shares for x in owners if x.fund in selling and x is not o)
            return gains[o.fund] - price_drop(others, adv, 0.02, rules) < -rules.cost
        if all(best_to_sell(o) == (o.fund in selling) for o in owners):
            stable.append(selling)
    assert set() in stable  # staying calm always works
    assert worst_ending(owners, adv, 0.02, rules) == max(stable, key=len)


def test_full_game_adds_up():
    game = full_game(FOUR, {"D"}, 100, 0.03, Assumptions(gain=0.04, cost=0, strength=1, spread=0.5))
    assert [r["sold"] for r in game["rounds"]] == [0.25, 0.5, 0.75, 1]
    assert game["rounds"][-1]["drop"] == pytest.approx(game["full_drop"]) == pytest.approx(0.06)
    assert game["holding"] == [] and sum(o["share"] for o in game["owners"]) == 1
    assert game["curve"][0]["hold"] == 0.04 and game["curve"][-1]["hold"] == pytest.approx(-0.02)


def test_normal_daily_move_ignores_one_wild_day(tmp_path, monkeypatch):
    import market
    db = two.make(tmp_path, monkeypatch, now={1: [(two.A, "COM", 100, 10)]}, before={}, volume=[], tickers=[(two.A, "AAA", 10)])
    db.execute("DETACH market")
    prices, price = [], 100.0
    for i in range(20):
        prices.append((f"2026-09-{i + 1:02d}", "AAA", 1000, price))
        price *= 0.6 if i == 10 else 1.01 if i % 2 else 1 / 1.01
    market.save(two.Q, prices, [("AAA", "CS")], [("20260929", two.A, "AAA", "x", 1)], tmp_path / "market.duckdb")
    db.execute(f"ATTACH '{tmp_path / 'market.duckdb'}' AS market (READ_ONLY)")
    from math import log
    assert db.execute("SELECT daily_move FROM securities(?, DATE '9999-12-31')", [two.Q]).fetchone()[0] == pytest.approx(1.4826 * log(1.01))


def test_app_plays_the_same_game(client):  # noqa: F811
    import app as web
    for stock in web.data["board"]["stocks"]:
        stock["daily_move"] = 0.02
    url = f"/api/game/{two.A}"
    game = client.get(url, params={"gain": 1, "cost": 0, "spread": 0}).json()
    assert game["rounds"][0]["funds"] == ["Fund 1"]  # the biggest owner starts
    assert game["tip"] == pytest.approx(50 * (0.01 / 0.02) ** 2 / 90)
    assert client.get(url, params={"start": ["Fund 2", "Fund 3"]}).json()["rounds"][0]["funds"] == ["Fund 2", "Fund 3"]
    assert client.get(url, params={"start": ""}).json()["rounds"][0]["funds"] == []
    assert client.get(url, params={"gain": -1}).status_code == 422
    assert [g["cusip"] for g in client.get("/api/games").json()]
    assert client.get("/api/game/NOPE").status_code == 404
    assert client.get(url).json()["price"]["close"] > 0
    rough = client.get(url, params={"market": "rough"}).json()
    assert rough["move"] == rough["moves"]["rough"] == pytest.approx(2 * rough["moves"]["calm"])  # no saved prices here
    bad = client.get(url.replace("/game/", "/shock/"), params={"news": 50, "limit": 10}).json()
    assert bad["forced"] == bad["owners"] and bad["total"] > 0.5 and bad["move"] == rough["move"]


def test_the_gain_needed_to_stay_is_where_the_choice_flips():
    from dataclasses import replace
    owners = [Owner("A", 600, 0.1), Owner("B", 400, 0.1)]
    rules = Assumptions()
    needed = full_game(owners, {"A"}, 100, 0.02, rules)["needed_gain"]
    assert needed > 0
    assert full_game(owners, {"A"}, 100, 0.02, replace(rules, gain=needed + 0.001))["tip"] is None
    assert full_game(owners, {"A"}, 100, 0.02, replace(rules, gain=needed - 0.001))["tip"] is not None
    assert full_game(owners, {"A"}, 1e9, 0.02, rules)["needed_gain"] == 0  # the drop is smaller than the cost


def test_bad_news_forces_funds_out_one_after_another():
    from game import loss_limits, shock
    owners = [Owner("Big", 100, 0.10), Owner("Mid", 100, 0.05), Owner("Small", 100, 0.01)]
    assert loss_limits(owners, 0.2) == pytest.approx({"Big": 0.1, "Mid": 0.2, "Small": 0.3})
    quiet = shock(owners, 100, 0.12, Assumptions(), 0.05, 0.2)
    assert (quiet["forced"], quiet["crowd"], len(quiet["holding"])) == (0, 0, 3)
    hit = shock(owners, 100, 0.12, Assumptions(), 0.10, 0.2)
    assert [r["funds"] for r in hit["rounds"]] == [["Big"], ["Mid"]] and hit["holding"] == ["Small"]
    assert hit["rounds"][0]["total"] == pytest.approx(1 - 0.9 * 0.88)  # 20.8%, which is past Mid's 20%
    assert hit["total"] == pytest.approx(1 - 0.9 * (1 - 0.12 * 2 ** 0.5)) and hit["news"] + hit["crowd"] == pytest.approx(hit["total"])
    assert shock(owners[:1], 100, 0.12, Assumptions(), 0.2, 0.2)["forced"] == 1  # a lone owner has the average limit


def test_prices_handle_splits_gaps_and_worst_days(tmp_path, monkeypatch):
    import json
    from datetime import date, timedelta
    import prices
    days = [d for d in (date(2026, 1, 5) + timedelta(n) for n in range(60)) if d.weekday() < 5]
    close = 100.0
    for i, d in enumerate(days):
        close *= 0.9 if i == 30 else 1.01 if i % 2 else 0.99
        rows = [["AB.C", 5, close / 10 if i >= 20 else close], ["ABpC", 5, 1]]  # a 10-for-1 split on day 20
        if i != 40:
            rows.append(["GAP", 5, 50 if i < 40 else 5])  # a day is missing, so the fall across it isn't a one-day fall
        (tmp_path / f"volume-{d}.json").write_text(json.dumps(rows))
    (tmp_path / "volume-2026-04-01.json").write_text("[]")  # a holiday
    (tmp_path / "splits-a.json").write_text(json.dumps([["AB.C", str(days[20]), 1, 10]]))
    (tmp_path / "splits-b.json").write_text(json.dumps([["AB.C", str(days[20]), 1, 10]]))  # the same split, saved twice
    monkeypatch.setattr(prices, "PRICES_DB", tmp_path / "p.duckdb")
    assert prices.build(tmp_path, prices.PRICES_DB) == len(days)
    found = prices.worst_days("ABC", 2)
    assert found["worst"][0] == {"day": days[30], "fall": pytest.approx(0.1)} and found["worst"][1]["fall"] == pytest.approx(0.01)
    assert prices.worst_days("GAP")["worst"] == [] and prices.worst_days("NOPE") is None
    assert prices.latest()["ABC"] == (pytest.approx(close / 10), days[-1])
    assert prices.rough_months()["ABC"][0] == pytest.approx(0.01 * 1.4826, rel=0.01)
