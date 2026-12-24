"""ゲームの計算エンジン。画面や保存方法には依存しない。

1期の流れ: 全チームが入札と意思決定を同時に提出 → 落札者の決定 → 決算 → 次の期
状態はすべて JSON にできる dict で持つ。
"""
import copy
import math
import random

import config as C


# ---------------------------------------------------------------- 状態の作成
def pv_annuity(rate, years):
    return (1 - (1 + rate) ** -years) / rate


def new_lease(key):
    s = C.STADIUMS[key]
    liability = s["rent"] * pv_annuity(C.LEASE_RATE, C.LEASE_YEARS)
    return dict(key=key, years=C.LEASE_YEARS, liability=liability,
                rou=liability + s["init"])


def new_team(name, cpu=None):
    s = C.START
    lease = new_lease(s["stadium"])
    return dict(
        name=name, cpu=cpu, cash=s["cash"], loan=s["loan"], emergency=0.0,
        lease=lease, equity=s["cash"] + lease["rou"] - s["loan"] - lease["liability"],
        capital=s["cash"] + lease["rou"] - s["loan"] - lease["liability"],
        strength=s["strength"], salary=salary_tier(s["strength"]), stars=[],
        fans=s["fans"], satisfaction=s["satisfaction"], sustain=0.0,
        unhappy=0, op_loss=0, nol=0.0, rank_pct=0.5, rank=None,
        order=None, option=None, won=None, last_decision=None, reports=[])


def new_game(names, periods, seed, cpus=()):
    """cpus: [(チーム名, 方針)]"""
    n = len(names) + len(cpus)
    if not C.MIN_TEAMS <= n <= C.MAX_TEAMS:
        raise ValueError(f"チーム数は{C.MIN_TEAMS}〜{C.MAX_TEAMS}にしてください")
    if periods not in (3, 4):
        raise ValueError("期数は3か4にしてください")
    game = dict(period=1, periods=periods, phase="decision", seed=str(seed),
                teams=[new_team(x) for x in names] + [new_team(x, p) for x, p in cpus],
                league=[], auctions=[], prices=float(C.REF_PRICE), stars=[])
    game["stars"] = make_stars(game)
    return game


def rng(game, label):
    return random.Random(f"{game['seed']}/{game['period']}/{label}")


def rank_to_pct(rank, n):
    """1位=1.0, 最下位=0.0"""
    return (n - rank) / (n - 1)


# ---------------------------------------------------------------- スター入札
STAR_NAMES = ["疾風のエース", "鉄壁の守護神", "天才司令塔", "豪腕ストライカー", "ベテラン主将",
              "海外帰りの点取り屋", "十代の新星", "走る精密機械", "逆境の仕事人",
              "魅せるドリブラー", "静かなる大砲", "不屈の副将"]


def make_stars(game):
    n = len(game["teams"])
    count = 1 if n <= 4 else 2 if n <= 7 else 3
    r = rng(game, "stars")
    used = {s["name"] for a in game["auctions"] for s in a["stars"]}
    names = r.sample([x for x in STAR_NAMES if x not in used], count)
    stars = []
    for name in names:
        low = r.randint(3, 6)
        high = low + r.randint(3, 6)
        stars.append(dict(name=name, low=low, high=high, power=round(r.uniform(low, high), 1)))
    return stars


def sanitize_bids(team, bids, stars):
    """手元現金を超える入札は現金まで、最低入札額未満は0にする。"""
    out = []
    for i in range(len(stars)):
        b = _num(bids[i] if i < len(bids or []) else 0, 0, 0, max(0, team["cash"]))
        b = math.floor(b)
        out.append(b if b >= C.STAR_MIN_BID else 0)
    return out


def run_auction(game, bids):
    """1stプライス・封印入札。最高額の入札者が自分の入札額を支払う。1チーム1期1人まで。"""
    assert game["phase"] == "decision"
    r = rng(game, "auction")
    clean = [sanitize_bids(t, bids.get(t["name"]), game["stars"]) for t in game["teams"]]
    offers = [(clean[ti][si], r.random(), ti, si)
              for ti in range(len(clean)) for si in range(len(game["stars"])) if clean[ti][si] > 0]
    taken_t, taken_s, results = set(), set(), []
    for t in game["teams"]:
        t["won"] = None
    for amount, _, ti, si in sorted(offers, reverse=True):
        if ti in taken_t or si in taken_s:
            continue
        taken_t.add(ti)
        taken_s.add(si)
        t, s = game["teams"][ti], game["stars"][si]
        t["cash"] -= amount
        star = dict(name=s["name"], low=s["low"], high=s["high"], power=s["power"],
                    book=float(amount), years=C.STAR_YEARS)
        t["stars"].append(star)
        t["won"] = dict(name=s["name"], price=amount)
        results.append(dict(star=s["name"], team=t["name"], price=amount))
    game["auctions"].append(dict(
        period=game["period"], stars=game["stars"], results=results,
        bids={t["name"]: clean[i] for i, t in enumerate(game["teams"])}))


# ---------------------------------------------------------------- 意思決定
def _num(x, default, lo, hi):
    try:
        x = float(x)
    except (TypeError, ValueError):
        x = float(default)
    if not math.isfinite(x):
        x = float(default)
    return min(max(x, lo), hi)


def loan_limit(team):
    return C.LOAN_BASE_LIMIT + C.LOAN_EQUITY_MULT * max(0, team["equity"])


def default_decision(team):
    last = team["last_decision"] or {}
    return dict(training=last.get("training", 150), price=last.get("price", C.REF_PRICE),
                staff=last.get("staff", 80), community=last.get("community", 0),
                borrow=0, stadium="keep", target=None, exercise=False)


def sanitize(game, team, d):
    base = default_decision(team)
    d = {**base, **(d or {})}
    out = dict(
        training=_num(d["training"], base["training"], 0, C.MAX_TRAINING),
        price=_num(d["price"], base["price"], C.PRICE_MIN, C.PRICE_MAX),
        staff=int(_num(d["staff"], base["staff"], 0, C.MAX_STAFF)),
        community=_num(d["community"], base["community"], 0, C.MAX_COMMUNITY),
        borrow=_num(d["borrow"], 0, -team["loan"], max(0, loan_limit(team) - team["loan"])),
        exercise=bool(d["exercise"]) and team["option"] is not None,
        stadium="keep", target=None)
    current = (team["option"] if out["exercise"] else team["order"]) or team["lease"]["key"]
    if (d["stadium"] in ("order", "option") and d["target"] in C.STADIUMS
            and d["target"] != current and game["period"] < game["periods"]):
        out["stadium"], out["target"] = d["stadium"], d["target"]
    return out


# ---------------------------------------------------------------- 変数間の関係
def salary_tier(strength):
    return next(pay for limit, pay in C.SALARY_TIERS if strength < limit)


def next_salary(current, strength):
    """上がるのは即時、下がるのは1期1段階まで(人件費の下方硬直性)。"""
    pays = [p for _, p in C.SALARY_TIERS]
    want = salary_tier(strength)
    if want >= current:
        return want
    return max(want, pays[pays.index(current) - 1])


def next_strength(strength, training):
    return min(100.0, strength * (1 - C.STRENGTH_DECAY) + C.STRENGTH_K * math.sqrt(training))


def upkeep_training(strength):
    """今の戦力を維持するのに必要な強化費。"""
    return (strength * C.STRENGTH_DECAY / C.STRENGTH_K) ** 2


def demand_per_game(fans, rank_pct, satisfaction, price, ref_price, factor=1.0):
    """1試合の来場希望者。順位が高いほど値上げで客が離れにくい。"""
    sens = C.PRICE_SENS * (1.2 - 0.4 * rank_pct)
    return (fans * (0.85 + 0.30 * rank_pct) * (0.80 + 0.40 * satisfaction / 100)
            * math.exp(-sens * (price / ref_price - 1)) * factor)


def next_satisfaction(sat, rank_pct, service, price, ref_price, crowd, comfort):
    svc = 30 * (min(service, 1.2) - 1) if service >= 1 else -60 * (1 - service)
    target = (50 + 25 * (2 * rank_pct - 1) + svc
              - min(15, max(-15, 35 * (price / ref_price - 1)))
              - min(15, 30 * max(0, crowd - 1)) + comfort)
    return min(100.0, max(0.0, 0.4 * sat + 0.6 * target))


def next_fans(fans, rank_pct, sat, community, unhappy):
    growth = (0.12 * (2 * rank_pct - 1) + 0.4 * (sat - 50) / 100
              + 0.012 * math.sqrt(community) * sat / 60)
    if unhappy >= 2:
        growth -= 0.12
    return min(C.FANS_MAX, max(C.FANS_MIN, fans * (1 + min(0.5, max(-0.35, growth)))))


def loan_rate(loan, equity):
    lev = 2.0 if equity <= 0 else min(2.0, loan / equity)
    return C.LOAN_RATE_MIN + C.LOAN_RATE_SPREAD * lev / 2


def goods_revenue(attendance, sat):
    return attendance * C.HOME_GAMES * C.GOODS_PER_VISITOR * (0.6 + 0.8 * sat / 100) / 1e6


def sponsor(fans, rank_pct):
    return C.SPONSOR_BASE + C.SPONSOR_PER_1000_FANS * fans / 1000 + C.SPONSOR_RANK * rank_pct


def prize(rank, n):
    return C.PRIZE_MAX * rank_to_pct(rank, n) ** 1.5


def reference_price(teams, decisions):
    """相場 = 基準価格とリーグ平均価格の中間。"""
    avg = sum(decisions[t["name"]]["price"] for t in teams) / len(teams)
    return 0.5 * C.REF_PRICE + 0.5 * avg


# ---------------------------------------------------------------- 減損
def impairment_test(lease, stadium_cf, occupancy, op_loss):
    """兆候 → 認識(割引前) → 測定(割引後)の3段階。"""
    signs = []
    if occupancy < C.IMPAIR_OCCUPANCY:
        signs.append(f"稼働率{occupancy:.0%}")
    if op_loss >= 2:
        signs.append("2期連続の営業赤字")
    n, book = lease["years"], lease["rou"]
    undiscounted = stadium_cf * n
    recoverable = max(0.0, stadium_cf * pv_annuity(C.IMPAIR_RATE, n)) if n else 0.0
    recognized = bool(signs) and undiscounted < book and n > 0
    return dict(signs=signs, book=book, years=n, cf=stadium_cf, undiscounted=undiscounted,
                recoverable=recoverable, recognized=recognized,
                loss=max(0.0, book - recoverable) if recognized else 0.0)


# ---------------------------------------------------------------- 決算
def move_stadium(team, key):
    """旧リースを終了し新リースを開始。戻り値は移転損益(縮小時は違約金を含む)。"""
    old = team["lease"]
    down = C.STADIUMS[key]["capacity"] < C.STADIUMS[old["key"]]["capacity"]
    fee = old["liability"] * C.DOWNSIZE_PENALTY if down else 0.0
    gain = old["liability"] - old["rou"] - fee
    team["cash"] -= fee + C.STADIUMS[key]["init"]
    team["lease"] = new_lease(key)
    return gain, C.STADIUMS[key]["init"], fee


def run_period(game, decisions):
    assert game["phase"] == "decision"
    teams, n, p = game["teams"], len(game["teams"]), game["period"]
    r = rng(game, "period")
    dec = {t["name"]: sanitize(game, t, decisions.get(t["name"])) for t in teams}
    econ = r.choices(list(C.ECON), C.ECON_FORECAST[p])[0]
    event = r.choice(C.EVENTS)
    ref = reference_price(teams, dec)

    # 順位: 戦力+スター+運
    ratings = []
    for t in teams:
        t["strength"] = next_strength(t["strength"], dec[t["name"]]["training"])
        t["star_effect"] = 0.0
        for s in t["stars"]:
            s["slump"] = r.random() < C.STAR_SLUMP_PROB
            t["star_effect"] += s["power"] * (C.STAR_SLUMP_EFFECT if s["slump"] else 1)
        ratings.append(t["strength"] + t["star_effect"] + r.gauss(0, C.RATING_SD))
    order = sorted(range(n), key=lambda i: -ratings[i])
    for pos, i in enumerate(order, 1):
        teams[i]["new_rank"] = pos

    for t in teams:
        _settle(game, t, dec[t["name"]], C.ECON[econ], event, ref, n)
    for t in teams:                         # 全チームの戦力が決まってから評価する
        _value(t, teams, ref)
    for pos, t in enumerate(sorted(teams, key=lambda t: -t["reports"][-1]["value"]), 1):
        t["reports"][-1]["value_rank"] = pos

    game["prices"] = sum(d["price"] for d in dec.values()) / n
    game["league"].append(dict(period=p, econ=econ, event=event["name"], text=event["text"],
                               ref_price=ref))
    if p >= game["periods"]:
        game["phase"] = "finished"
        return
    game["period"] += 1
    game["stars"] = make_stars(game)
    for t in teams:
        t["won"] = None


def _settle(game, t, d, econ, event, ref, n):
    p = game["period"]
    rep = dict(period=p, decision=d, rank=t.pop("new_rank"), strength=t["strength"],
               star_effect=t.pop("star_effect"), fans=t["fans"], notes=[])
    if t["won"]:
        rep["notes"].append(f"スター選手「{t['won']['name']}」を{t['won']['price']:,}百万円で獲得")
    opening_cash = t["cash"] + (t["won"]["price"] if t["won"] else 0)
    opening_equity = t["equity"]
    invest_cf = -(t["won"]["price"] if t["won"] else 0)
    move_gain = fee = 0.0

    # --- スタジアム:発注済みの移転、またはオプション行使 ---
    target = t["order"]
    if d["exercise"]:
        target = t["option"]
        rep["notes"].append("オプションを行使し、当期から新スタジアムを使用")
    elif t["option"]:
        rep["notes"].append("オプションを放棄(損失はオプション料に限定)")
    t["order"] = t["option"] = None
    if target and target != t["lease"]["key"]:
        move_gain, init, fee = move_stadium(t, target)
        invest_cf -= init
    option_fee = 0.0
    if d["stadium"] == "order":
        t["order"] = d["target"]
    elif d["stadium"] == "option":
        t["option"] = d["target"]
        option_fee = C.STADIUMS[d["target"]]["rent"] * C.OPTION_RATE
    lease, st = t["lease"], C.STADIUMS[t["lease"]["key"]]

    # --- 観客 ---
    rp = rank_to_pct(rep["rank"], n)
    fan_rp = 0.5 * t["rank_pct"] + 0.5 * rp         # 前期の順位も客足に残る
    demand = demand_per_game(t["fans"], fan_rp, t["satisfaction"], d["price"], ref,
                             econ * event.get("demand", 1))
    att = min(demand, st["capacity"], d["staff"] * C.STAFF_MAX_VISITORS)
    occupancy = att / st["capacity"]
    service = d["staff"] * C.STAFF_PER_VISITORS / att if att else 1.0

    # --- 収益 ---
    ticket = att * C.HOME_GAMES * d["price"] / 1e6
    goods = goods_revenue(att, t["satisfaction"])
    spons = sponsor(t["fans"], t["rank_pct"])       # 前期の順位で契約
    prz = prize(rep["rank"], n)
    dist = C.DISTRIBUTION + event.get("dist", 0)
    revenue = ticket + goods + spons + prz + dist

    # --- 費用 ---
    t["salary"] = next_salary(t["salary"], t["strength"])
    goods_cost = goods * C.GOODS_COST_RATE
    staff_cost = d["staff"] * C.STAFF_COST * event.get("staff", 1)
    maint = st["maint"] * event.get("maint", 1)
    dep = lease["rou"] / lease["years"]
    amort = sum(s["book"] / s["years"] for s in t["stars"])
    costs = dict(goods_cost=goods_cost, staff=staff_cost, salary=t["salary"],
                 training=d["training"], amort=amort, dep=dep, maint=maint,
                 community=d["community"], option=option_fee, admin=C.ADMIN)
    op = revenue - sum(costs.values())

    # --- 財務 ---
    t["loan"] += d["borrow"]
    rate = loan_rate(t["loan"], opening_equity)
    lease_int = lease["liability"] * C.LEASE_RATE
    interest = t["loan"] * rate + lease_int
    ordinary = op - interest

    # --- 償却後に減損テスト ---
    lease["rou"] -= dep
    lease["liability"] += lease_int - st["rent"]
    lease["years"] -= 1
    t["op_loss"] = t["op_loss"] + 1 if op < 0 else 0
    cf = C.IMPAIR_ALLOC * (ticket + goods - goods_cost) - maint
    test = impairment_test(lease, cf, occupancy, t["op_loss"])
    lease["rou"] -= test["loss"]
    star_loss = 0.0
    for s in t["stars"]:
        s["book"] -= s["book"] / s["years"]
        s["years"] -= 1
        if s["slump"]:
            star_loss += s["book"] * 0.5
            s["book"] *= 0.5
            rep["notes"].append(f"{s['name']}がケガ・不調で戦力低下")
        s.pop("slump")
    t["stars"] = [s for s in t["stars"] if s["years"] > 0]

    # --- 税金(繰越欠損金を控除) ---
    pretax = ordinary - test["loss"] - star_loss + move_gain
    used = min(t["nol"], max(0, pretax))
    tax = max(0, pretax - used) * C.TAX
    t["nol"] += max(0, -pretax) - used

    # --- キャッシュ・フロー ---
    noncash = dep + amort
    op_cf = op + noncash - interest - tax
    lease_principal = st["rent"] - lease_int
    fin_cf = d["borrow"] - lease_principal - t["emergency"] - fee
    cash = opening_cash + op_cf + invest_cf + fin_cf
    emergency = em_fee = 0.0
    if cash < 0:
        em_fee = -cash * C.EMERGENCY_FEE
        emergency = -cash + em_fee
        fin_cf += emergency
        op_cf -= em_fee
        cash = 0.0
        rep["notes"].append("資金ショート。緊急借入が発生(手数料10%)")
    ni = pretax - tax - em_fee
    t["cash"], t["emergency"] = cash, emergency
    t["equity"] += ni

    # --- 顧客・組織の更新(次期に効く) ---
    sat = next_satisfaction(t["satisfaction"], rp, service, d["price"], ref,
                            demand / max(att, 1), st["comfort"])
    t["unhappy"] = t["unhappy"] + 1 if sat < 40 else 0
    t["fans"] = next_fans(t["fans"], rp, sat, d["community"], t["unhappy"])
    t["satisfaction"], t["rank_pct"], t["rank"] = sat, rp, rep["rank"]
    t["sustain"] = t["sustain"] * 0.8 + d["community"]
    t["last_decision"] = d

    # --- 管理会計 ---
    variable = goods_cost
    contribution = revenue - variable
    unit_margin = d["price"] + (goods - goods_cost) * 1e6 / (att * C.HOME_GAMES) if att else 0
    fixed = sum(costs.values()) - variable
    other = spons + prz + dist
    bep = max(0, fixed - other) * 1e6 / unit_margin / C.HOME_GAMES if unit_margin else None
    debt = t["loan"] + emergency + lease["liability"]
    invested = debt + t["equity"]
    avg_eq = (opening_equity + t["equity"]) / 2
    rep.update(
        stadium=lease["key"], capacity=st["capacity"], demand=demand, attendance=att,
        occupancy=occupancy, service=service, satisfaction=sat, next_fans=t["fans"],
        pl=dict(ticket=ticket, goods=goods, sponsor=spons, prize=prz, dist=dist,
                revenue=revenue, **costs, op=op, interest=interest, ordinary=ordinary,
                impairment=test["loss"], star_loss=star_loss, move_gain=move_gain,
                em_fee=em_fee, tax=tax, ni=ni),
        bs=dict(cash=cash, rou=lease["rou"], stars=sum(s["book"] for s in t["stars"]),
                loan=t["loan"], emergency=emergency, lease=lease["liability"],
                capital=t["capital"], retained=t["equity"] - t["capital"], equity=t["equity"]),
        cf=dict(opening=opening_cash, op=op_cf, invest=invest_cf, fin=fin_cf, closing=cash),
        impairment=test, rate=rate, contribution=contribution,
        dol=contribution / op if op > 0 else None, bep=bep,
        roe=ni / avg_eq if avg_eq > 0 else None,
        roic=op * (1 - C.TAX) / invested if invested > 0 else None)
    t["reports"].append(rep)


# ---------------------------------------------------------------- 株主価値
def expected_rank_pct(team, teams):
    """実力(スターと運を除く戦力)から見た翌期の期待順位。"""
    sd = C.RATING_SD * math.sqrt(2)
    wins = [0.5 * (1 + math.erf((team["strength"] - o["strength"]) / sd / math.sqrt(2)))
            for o in teams if o is not team]
    return sum(wins) / len(wins)


def _value(t, teams, ref):
    """株主価値 = 期末純資産 + 将来の超過利益(残余利益)の現在価値。

    翌期予想は「運なし・平常の景気・現戦力を維持する強化費を払う」前提で、
    決算と同じ関係式から作る。最終期だけ投資を止める作戦は、
    戦力とファンの低下を通じて翌期予想に跳ね返る。
    """
    rep, n = t["reports"][-1], len(teams)
    lease, st, price = t["lease"], C.STADIUMS[t["lease"]["key"]], rep["decision"]["price"]
    rp = expected_rank_pct(t, teams)
    att = min(st["capacity"], demand_per_game(
        t["fans"], 0.5 * t["rank_pct"] + 0.5 * rp, t["satisfaction"], price, ref))
    goods = goods_revenue(att, t["satisfaction"])
    revenue = (att * C.HOME_GAMES * price / 1e6 + goods * (1 - C.GOODS_COST_RATE)
               + sponsor(t["fans"], t["rank_pct"]) + C.PRIZE_MAX * rp ** 1.5 + C.DISTRIBUTION)
    debt = t["loan"] + t["emergency"]
    cost = (att / C.STAFF_PER_VISITORS * C.STAFF_COST + salary_tier(t["strength"])
            + upkeep_training(t["strength"]) + st["maint"] + C.ADMIN
            + lease["rou"] / lease["years"] + lease["liability"] * C.LEASE_RATE
            + t["loan"] * loan_rate(t["loan"], t["equity"]) + t["emergency"] * C.EMERGENCY_FEE)
    pre = revenue - cost
    ni = pre * (1 - C.TAX) if pre > 0 else pre
    lev = 3.0 if t["equity"] <= 0 else min(3.0, (debt + lease["liability"]) / t["equity"])
    coe = (C.COE_BASE + C.COE_LEVERAGE * lev
           - C.COE_SUSTAIN_CUT * min(1, t["sustain"] / C.COE_SUSTAIN_FULL))
    residual = ni - coe * max(0, t["equity"])
    mult = sum(C.VALUE_FADE ** (y - 1) / (1 + coe) ** y for y in range(1, C.VALUE_YEARS + 1))
    value = t["equity"] + residual * mult
    invested = debt + lease["liability"] + max(0, t["equity"])
    after_tax_debt = (t["loan"] * rep["rate"] + t["emergency"] * C.EMERGENCY_FEE
                      + lease["liability"] * C.LEASE_RATE) * (1 - C.TAX)
    wacc = (max(0, t["equity"]) * coe + after_tax_debt) / invested if invested else coe
    rep.update(value=value, forecast_ni=ni, forecast_rank_pct=rp, coe=coe, residual=residual,
               multiplier=mult, pbr=value / t["equity"] if t["equity"] > 0 else None,
               wacc=wacc, spread=rep["roic"] - wacc if rep["roic"] is not None else None)


# ---------------------------------------------------------------- CPUチーム
CPU_STYLES = {"堅実型": 0.8, "強化型": 1.5, "拡大型": 1.1, "地域密着型": 0.9}


def bot_bids(game, team):
    r = rng(game, "bid" + team["name"])
    w = {"強化型": 24, "拡大型": 22}.get(team["cpu"], 18)
    bids = [(s["low"] + s["high"]) / 2 * w * r.uniform(0.6, 1.3) for s in game["stars"]]
    return [min(b, team["cash"] * 0.5) for b in bids]


def bot_decision(game, team):
    style = team["cpu"]
    r = rng(game, "dec" + team["name"])
    d = default_decision(team)
    d["training"] = 170 * CPU_STYLES[style] * r.uniform(0.85, 1.15)
    d["community"] = {"地域密着型": 120, "拡大型": 60}.get(style, 25)
    if game["period"] == game["periods"]:
        d["community"] *= 0.7
    if team["option"]:
        d["exercise"] = team["rank_pct"] >= 0.5 and team["cash"] > 150
    key = (team["option"] if d["exercise"] else None) or team["order"] or team["lease"]["key"]
    cap = C.STADIUMS[key]["capacity"]
    exp = demand_per_game(team["fans"], team["rank_pct"], team["satisfaction"], 3000, 3000)
    d["price"] = min(4500, max(2600, 2900 * (1 + 0.6 * (exp / cap - 1))))
    att = min(cap, demand_per_game(team["fans"], team["rank_pct"], team["satisfaction"],
                                   d["price"], 3000))
    d["staff"] = round(att / C.STAFF_PER_VISITORS * 1.05)
    keys = list(C.STADIUMS)
    if exp > cap * 1.05 and key != "XL" and key != "L":
        d["target"] = keys[keys.index(key) + 1]
        d["stadium"] = "option" if style in ("堅実型", "地域密着型") else "order"
    if team["cash"] - max(bot_bids(game, team), default=0) < 250:
        d["borrow"] = 200
    return d


# ---------------------------------------------------------------- 進行の補助
def advance(game, submissions):
    """提出を締め切り、落札者の決定と決算まで行った新しい状態を返す。

    提出内容は意思決定の dict で、入札額は "bids" に入れる。CPU も人間と同じく、
    落札結果を知らない時点で意思決定する。
    """
    g = copy.deepcopy(game)
    if g["phase"] != "decision":
        return g
    subs = {k: v or {} for k, v in submissions.items()}
    for t in g["teams"]:
        if t["cpu"]:
            subs[t["name"]] = {**bot_decision(g, t), "bids": bot_bids(g, t)}
    run_auction(g, {name: d.get("bids") for name, d in subs.items()})
    run_period(g, subs)
    return g


def plan(game, team, decision, visitors, bid=0):
    """入力中の意思決定の採算見込み。来場者数はプレイヤーの想定値、賞金は0とする。

    bid を渡すと、その額でスターを落札できた場合の見込みになる。
    """
    t, d = copy.deepcopy(team), sanitize(game, team, decision)
    init = fee = 0.0
    target = t["option"] if d["exercise"] else t["order"]
    if target and target != t["lease"]["key"]:
        _, init, fee = move_stadium(t, target)
    st = C.STADIUMS[t["lease"]["key"]]
    att = min(visitors, st["capacity"], d["staff"] * C.STAFF_MAX_VISITORS)
    strength = next_strength(t["strength"], d["training"])
    salary = next_salary(t["salary"], strength)
    dep = t["lease"]["rou"] / t["lease"]["years"]
    amort = sum(s["book"] / s["years"] for s in t["stars"]) + bid / C.STAR_YEARS
    option_fee = C.STADIUMS[d["target"]]["rent"] * C.OPTION_RATE if d["stadium"] == "option" else 0
    fixed = (salary + d["training"] + d["staff"] * C.STAFF_COST + st["maint"] + d["community"]
             + C.ADMIN + dep + amort + option_fee)
    other = sponsor(t["fans"], t["rank_pct"]) + C.DISTRIBUTION
    margin = d["price"] + goods_revenue(1, t["satisfaction"]) * 1e6 / C.HOME_GAMES * (
        1 - C.GOODS_COST_RATE)
    contribution = att * C.HOME_GAMES * margin / 1e6
    loan = t["loan"] + d["borrow"]
    lease_int = t["lease"]["liability"] * C.LEASE_RATE
    interest = loan * loan_rate(loan, t["equity"]) + lease_int
    op = contribution + other - fixed
    cash = (team["cash"] - bid - init - fee + d["borrow"] - t["emergency"] + op + dep + amort - interest
            - (st["rent"] - lease_int))
    return dict(strength=strength, salary=salary, fixed=fixed, other=other, margin=margin,
                bep=max(0, fixed - other) * 1e6 / margin / C.HOME_GAMES, attendance=att,
                capacity=st["capacity"], op=op, interest=interest, cash_before_tax=cash)
