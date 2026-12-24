"""CPU同士で多数回プレーし、数値バランスを確認する。  python simulate.py [回数]"""
import statistics as S
import sys
from collections import defaultdict

import config as C
import engine as E


def play(seed, n=6, periods=4, override=None):
    styles = list(E.CPU_STYLES)
    g = E.new_game([], periods, seed, [(f"T{i}", styles[i % 4]) for i in range(n)])
    while g["phase"] != "finished":
        if override and g["phase"] == "decision":
            g = override(g)
        else:
            g = E.advance(g, {})
    return g


def main(runs=400):
    style_rank, vals, agree, imp, em, ni, pbr, stad = (defaultdict(list), [], [], [], [], [], [],
                                                       defaultdict(int))
    for s in range(runs):
        g = play(s)
        for t in g["teams"]:
            last = t["reports"][-1]
            style_rank[t["cpu"]].append(last["value_rank"])
            vals.append(last["value"])
            stad[last["stadium"]] += 1
            pbr.append(last["pbr"] or 0)
            imp.append(any(r["pl"]["impairment"] > 0 for r in t["reports"]))
            em.append(any(r["bs"]["emergency"] > 0 for r in t["reports"]))
            ni.append(sum(r["pl"]["ni"] for r in t["reports"]))
        champ = min(g["teams"], key=lambda t: t["reports"][-1]["value_rank"])
        agree.append(champ["rank"] == 1)
    print("株主価値 5%/中央/95%:", [round(S.quantiles(vals, n=20)[i]) for i in (0, 9, 18)])
    print("累計純利益 中央値:", round(S.median(ni)), " PBR中央値:", round(S.median(pbr), 2))
    print("方針別の平均総合順位:", {k: round(S.mean(v), 2) for k, v in style_rank.items()})
    print("リーグ1位=総合優勝の割合:", S.mean(agree))
    print("減損を経験:", S.mean(imp), " 資金ショートを経験:", S.mean(em))
    print("最終スタジアム:", dict(stad))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 400)
