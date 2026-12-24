"""1チームだけ方針を変えたときの成績を比べ、一択の必勝法がないか確認する。"""
import copy
import statistics as S
import sys
from multiprocessing import Pool

import engine as E

BASE = dict(training=170, community=40)


def trial(over, bid=20, runs=120, periods=4, n=6):
    ranks, vals, league = [], [], []
    for s in range(runs):
        g = E.new_game(["私"], periods, s, [(f"T{i}", list(E.CPU_STYLES)[i % 4]) for i in range(n - 1)])
        while g["phase"] != "finished":
            me = copy.deepcopy(g["teams"][0])
            me["cpu"] = "堅実型"
            if g["phase"] == "auction":
                sub = [min(me["cash"] * .5, (x["low"] + x["high"]) / 2 * bid) for x in g["stars"]]
            else:
                sub = {**E.bot_decision(g, me), **BASE}
                o = over(g, me, sub) if callable(over) else over
                sub.update(o)
            g = E.advance(g, {"私": sub})
        r = g["teams"][0]["reports"][-1]
        ranks.append(r["value_rank"]); vals.append(r["value"]); league.append(r["rank"])
    return f"総合順位{S.mean(ranks):.2f} 優勝{S.mean(x == 1 for x in ranks):.0%} 価値{S.median(vals):.0f} リーグ{S.mean(league):.2f}"


def order(key, at):
    return lambda g, t, d: (dict(stadium="order", target=key) if g["period"] == at
                            else dict(stadium="keep"))


def option(key):
    return lambda g, t, d: dict(
        stadium="option" if t["lease"]["key"] == "S" and not t["option"] else "keep",
        target=key, exercise=t["option"] is not None and t["rank_pct"] >= 0.6)


def cases():
    out = [(f"強化費{v}", dict(training=v), 20) for v in (0, 80, 170, 250, 350, 500, 800)]
    out += [("最終期だけ強化費0",
             lambda g, t, d: dict(training=0) if g["period"] == g["periods"] else {}, 20)]
    out += [(f"地域投資{v}", dict(community=v), 20) for v in (0, 40, 120, 250)]
    out += [(f"価格x{v}", lambda g, t, d, v=v: dict(price=d["price"] * v), 20)
            for v in (0.7, 0.85, 1.15, 1.4)]
    out += [(f"人員x{v}", lambda g, t, d, v=v: dict(staff=d["staff"] * v), 20)
            for v in (0.7, 1.15, 1.5)]
    out += [(f"入札{v}/戦力1", {}, v) for v in (0, 15, 20, 25, 35, 50, 70)]
    for label, tr, bid in (("並", 170, 0), ("強豪", 280, 28)):
        out += [(f"{label}:移転なし", lambda g, t, d, tr=tr: dict(stadium="keep", training=tr), bid)]
        for key, at in (("M", 1), ("M", 2), ("L", 2), ("XL", 2)):
            out += [(f"{label}:{key}へ{at}期に発注", lambda g, t, d, tr=tr, f=order(key, at): dict(
                training=tr, **f(g, t, d)), bid)]
        out += [(f"{label}:Mのオプション", lambda g, t, d, tr=tr, f=option("M"): dict(
            training=tr, **f(g, t, d)), bid)]
    return out


def run_case(args):
    i, runs = args
    label, over, bid = cases()[i]
    return f"{label:　<14} {trial(over, bid=bid, runs=runs)}"


def main(runs=120):
    with Pool() as pool:
        for line in pool.imap(run_case, [(i, runs) for i in range(len(cases()))]):
            print(line)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 120)
