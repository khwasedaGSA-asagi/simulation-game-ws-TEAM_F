import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config as C  # noqa: E402
import engine as E  # noqa: E402
import simulate  # noqa: E402
import store  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PATH", str(tmp_path / "t.db"))
    store.init()


@pytest.mark.parametrize("n,periods", [(2, 3), (2, 4), (3, 3), (6, 4), (10, 4)])
def test_books_balance(n, periods):
    for seed in range(40):
        g = simulate.play(seed, n, periods)
        json.dumps(g, allow_nan=False)
        for t in g["teams"]:
            assert len(t["reports"]) == periods
            prev = t["capital"]
            for r in t["reports"]:
                b, cf, pl = r["bs"], r["cf"], r["pl"]
                assert b["cash"] + b["rou"] + b["stars"] == pytest.approx(
                    b["loan"] + b["emergency"] + b["lease"] + b["equity"], abs=1e-6)
                assert cf["opening"] + cf["op"] + cf["invest"] + cf["fin"] == pytest.approx(cf["closing"], abs=1e-6)
                assert b["equity"] == pytest.approx(prev + pl["ni"], abs=1e-6)
                assert b["cash"] >= 0
                prev = b["equity"]
        assert sorted(t["rank"] for t in g["teams"]) == list(range(1, n + 1))


def test_books_balance_under_extreme_decisions():
    g = E.new_game(["A", "B", "C"], 4, 1)
    while g["phase"] != "finished":
        tgt = {1: "XL", 2: "S", 3: "L"}.get(g["period"])
        g = E.advance(g, {
            "A": dict(training=1e9, price=1e9, staff=0, community=1e9, borrow=1e9,
                      stadium="order", target=tgt, bids=[1e9]),
            "B": dict(training=float("nan"), price=0, borrow=-1e9, stadium="option", target="M",
                      exercise=True, bids=["x"]),
            "C": dict(bids=[-5])})
    assert g["auctions"][0]["results"][0]["team"] == "A"
    for t in g["teams"]:
        for r in t["reports"]:
            b = r["bs"]
            assert b["cash"] + b["rou"] + b["stars"] == pytest.approx(
                b["loan"] + b["emergency"] + b["lease"] + b["equity"], abs=1e-6)
    json.dumps(g, allow_nan=False)


def test_first_price_auction():
    g = E.new_game(list("ABCDE"), 3, 5)
    g2 = E.advance(g, {k: dict(bids=v) for k, v in
                       {"A": [200, 190], "B": [150, 100], "C": [0, 29]}.items()})
    res = {r["team"]: r["price"] for r in g2["auctions"][0]["results"]}
    assert res == {"A": 200, "B": 100}      # Aは1人まで。2人目はBが自分の入札額で獲得
    invest = {t["name"]: t["reports"][0]["cf"]["invest"] for t in g2["teams"]}
    assert invest == {"A": -200, "B": -100, "C": 0, "D": 0, "E": 0}     # 落札額だけ支払う


def test_impairment_steps():
    lease = dict(years=4, rou=400.0)
    assert E.impairment_test(lease, 50, 0.9, 0)["loss"] == 0            # 兆候なし
    assert not E.impairment_test(lease, 101, 0.5, 0)["recognized"]      # 割引前CFが簿価以上
    x = E.impairment_test(lease, 50, 0.5, 0)
    assert x["loss"] == pytest.approx(400 - 50 * E.pv_annuity(C.IMPAIR_RATE, 4))
    assert E.impairment_test(lease, -10, 0.5, 0)["loss"] == 400


def test_stadium_timing():
    def run(first, second):
        g = E.new_game(["A", "B", "C"], 3, 9)
        g = E.advance(g, {"A": first})
        a = g["teams"][0]["reports"][0]
        g = E.advance(g, {"A": second})
        return a, g["teams"][0]["reports"][1]
    r1, r2 = run(dict(stadium="order", target="M"), {})
    assert (r1["stadium"], r2["stadium"]) == ("S", "M")
    r1, r2 = run(dict(stadium="option", target="M"), dict(exercise=True))
    assert r1["pl"]["option"] > 0 and r2["stadium"] == "M"
    r1, r2 = run(dict(stadium="option", target="M"), dict(exercise=False))
    assert r2["stadium"] == "S" and r2["pl"]["option"] == 0


def test_salary_is_sticky_downward():
    assert E.next_salary(200, 80) == 640
    assert E.next_salary(640, 40) == 480


def test_store_flow(db):
    code = store.create("t", 3)
    assert store.join(code, "A") == ("A", False)
    assert store.join(code, " A ") == ("A", True)
    auto = [store.join(code, "")[0] for _ in range(2)]
    for _ in range(C.MAX_TEAMS - 3):
        store.add_cpu(code)
    names = [m["team"].removesuffix(store.CPU_MARK) for m in store.load(code)["members"]]
    assert len(set(names)) == C.MAX_TEAMS and set(auto) < set(C.TEAM_NAMES)
    with pytest.raises(store.GameError):
        store.join(code, "")                # 満員
    with pytest.raises(store.GameError):
        store.join(code, "<b>")
    with pytest.raises(store.GameError):
        store.check_room("XXXXX")
    store.start(code)
    with pytest.raises(store.GameError):
        store.join(code, "D")
    with pytest.raises(store.GameError):
        store.join(code, "")
    assert store.join(code, "A") == ("A", True)
    store.submit(code, "A", 1, "decision", dict(bids=[700]))
    before = store.load(code)["state"]
    store.advance(code, 1, "decision")
    store.advance(code, 1, "decision")      # 二重クリック
    s = store.load(code)["state"]
    assert (s["period"], s["phase"]) == (2, "decision")
    assert s["auctions"][0]["results"][0]["price"] == 700
    with pytest.raises(store.GameError):
        store.submit(code, "A", 1, "decision", {})
    saved = store.backup(code)
    store.undo(code)
    assert store.load(code)["state"] == before
    v = store.version(code)
    assert store.restore(saved) == code and store.version(code) > v
    with pytest.raises(store.GameError):
        store.restore("{}")


def test_start_needs_two_teams(db):
    code = store.create("t", 3)
    store.join(code, "A")
    with pytest.raises(store.GameError):
        store.start(code)
    store.join(code, "B")
    store.start(code)
    assert len(store.load(code)["state"]["teams"]) == 2


def test_room_code_is_digits(db):
    code = store.create("t", 3)
    assert len(code) == 5 and code.isascii() and code.isdigit()
    assert store.clean_code(" １２３ ４５ ") == "12345"
