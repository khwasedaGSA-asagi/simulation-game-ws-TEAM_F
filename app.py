"""スポーツチーム経営ゲーム(Streamlit)。  streamlit run app.py"""
import html
import io
from urllib.parse import urlencode, urlsplit, urlunsplit

import altair as alt
import pandas as pd
import segno
import streamlit as st

import config as C
import engine as E
import store
from rules import RULES

st.set_page_config(page_title=C.GAME_TITLE, page_icon="🏟️", layout="wide")
store.init()
ss = st.session_state
STADIUM = {k: v["name"] for k, v in C.STADIUMS.items()}


def yen(x):
    return "—" if x is None else f"{x:,.0f}"


def pct(x):
    return "—" if x is None else f"{x:.1%}"


def ratio(x):
    return "—" if x is None else f"{x:.2f}倍"


def attempt(fn, *args):
    """store の処理を呼び、GameError は画面に出す。成功なら (True, 戻り値)。"""
    try:
        return True, fn(*args)
    except store.GameError as e:
        st.error(str(e))
        return False, None


def table(rows, **kw):
    df = pd.DataFrame(rows)
    fmt = {c: st.column_config.NumberColumn(format="localized") for c in df.select_dtypes("number")}
    st.dataframe(df, hide_index=True, width="stretch", column_config=fmt, **kw)


# ================================================================ 入口
def login():
    st.title(f"🏟️ {C.GAME_TITLE}")
    st.markdown(f"#### {C.GAME_SUBTITLE}")
    st.write("チームを強くし、スタジアムを満員にし、**株主価値**をいちばん高めたクラブが優勝です。")
    st.caption(f"バージョン {C.VERSION}({C.MIN_TEAMS}〜{C.MAX_TEAMS}チーム対戦)")
    room, manage = (store.clean_code(st.query_params.get(k, "")) for k in ("room", "manage"))
    if room:
        join_page(room)
        return
    if manage:
        host_return(manage)
        return
    join, host, rule = st.tabs(["チームで参加", "主催する", "ルール"])
    with join, st.form("join"):
        code = store.clean_code(st.text_input("ルームコード(数字5桁)"))
        team = st.text_input("チーム名(空欄なら自動で付きます)")
        st.caption("同じチームの人は同じチーム名を入れてください。入り直すときも同じ名前で戻れます。")
        if st.form_submit_button("参加する", type="primary"):
            enter_team(code, team)
    with host:
        with st.form("create"):
            st.subheader("新しいルームを作る")
            title = st.text_input("ゲーム名(変更できます)", C.GAME_TITLE, max_chars=40)
            periods = st.radio("期数", [3, 4], index=1, horizontal=True)
            if st.form_submit_button("ルームを作る", type="primary"):
                ok, code = attempt(store.create, title, periods)
                if ok:
                    enter_host(code)
        with st.form("rehost"):
            st.subheader("作ったルームに戻る")
            code = store.clean_code(st.text_input("ルームコード", key="rehost_code"))
            if st.form_submit_button("主催者として入る") and attempt(store.check_room, code)[0]:
                enter_host(code)
        with st.form("restore"):
            st.subheader("バックアップから復元")
            file = st.file_uploader("バックアップファイル", type="json")
            if st.form_submit_button("復元する") and file:
                try:
                    text = file.getvalue().decode("utf-8")
                except UnicodeDecodeError:
                    text = ""
                ok, code = attempt(store.restore, text)
                if ok:
                    enter_host(code)
    with rule:
        st.markdown(RULES)


def enter_team(code, team):
    ok, joined = attempt(store.join, code, team)
    if ok:
        name, existed = joined
        if existed:
            st.toast(f"登録済みの「{name}」に入りました")
        ss.update(code=code, role="team", team=name)
        st.query_params.from_dict({"room": code, "team": name})
        st.rerun()


def join_page(code):
    """QRコードや参加用URLから開いたときの画面。ルームコードの入力はいらない。"""
    ok, room = attempt(store.load, code)
    if ok:
        teams = [m["team"] for m in room["members"] if not m["cpu"]]
        st.header(f"ルーム {code} に参加")
        if not room["state"]:
            with st.form("quick"):
                team = st.text_input("チーム名(空欄なら自動で付きます)")
                if st.form_submit_button("新しいチームで参加する", type="primary", width="stretch"):
                    enter_team(code, team)
        if teams:
            with st.form("existing"):
                mine = st.query_params.get("team")
                team = st.selectbox("登録済みのチームに入る(2人目以降・入り直し)", teams,
                                    teams.index(mine) if mine in teams else 0)
                if st.form_submit_button("このチームに入る", width="stretch"):
                    enter_team(code, team)
    top_button()


def host_return(code):
    st.header(f"ルーム {code} の主催者画面に戻る")
    if st.button("主催者として戻る", type="primary") and attempt(store.check_room, code)[0]:
        enter_host(code)
    top_button()


def top_button():
    if st.button("トップ画面へ"):
        st.query_params.clear()
        st.rerun()


def enter_host(code):
    ss.update(code=code, role="host", team=None)
    st.query_params.from_dict({"manage": code})
    st.rerun()


def join_url(code):
    """参加用URL。Streamlit Cloud ではアプリが /~/+/ の下で動くため、その部分を除く。"""
    u = urlsplit(st.context.url or "")
    if not u.netloc:
        return None
    local = u.hostname in ("localhost", "127.0.0.1")
    path = u.path.split("/~/")[0].rstrip("/") + "/"
    return urlunsplit((u.scheme if local else "https", u.netloc, path, urlencode({"room": code}), ""))


def invite(code):
    """大きなルームコードと参加用QRコード。"""
    left, right = st.columns([3, 2], vertical_alignment="center")
    left.html(f"""<div style="background:#1F4A7F;color:#fff;border-radius:12px;padding:24px 12px;
        text-align:center"><div style="font-size:1.4rem">ルームコード</div>
        <div style="font-size:clamp(3.5rem,9vw,7.5rem);font-weight:800;line-height:1.15;
        letter-spacing:.08em;font-variant-numeric:tabular-nums">{html.escape(code)}</div></div>""")
    url = join_url(code)
    if url:
        png = io.BytesIO()
        segno.make(url, error="m").save(png, kind="png", scale=10, border=4)
        with right:
            st.image(png.getvalue(), width=260)
            st.markdown("**📱 スマホで読み込むと参加画面が開きます**")
        st.caption("QRを使わない人には、このURLを送ってください。")
        st.code(url, language=None)


@st.fragment(run_every=4)
def watch(seen):
    """他の参加者の操作で進行したときだけ画面全体を更新する。"""
    try:
        if store.version(ss.code) != seen:
            st.rerun()
    except store.GameError:
        pass


# ================================================================ 主催者
def host_page(room):
    s = room["state"]
    st.title(f"🎛️ {room['title']} — 主催者画面")
    if not s:
        invite(room["code"])
        st.subheader(f"参加チーム {len(room['members'])}/{C.MAX_TEAMS}(最少{C.MIN_TEAMS})")
        for m in room["members"]:
            a, b = st.columns([5, 1])
            a.write(f"・{m['team']}" + (f"・{m['cpu']}" if m["cpu"] else ""))
            if b.button("外す", key="rm" + m["team"]) and attempt(
                    store.remove_member, ss.code, m["team"])[0]:
                st.rerun()
        a, b = st.columns(2)
        if a.button("CPUチームを追加", disabled=len(room["members"]) >= C.MAX_TEAMS,
                    width="stretch") and attempt(store.add_cpu, ss.code)[0]:
            st.rerun()
        if b.button("ゲームを開始", type="primary", width="stretch",
                    disabled=len(room["members"]) < C.MIN_TEAMS) and attempt(store.start, ss.code)[0]:
            st.rerun()
        return
    with st.expander(f"ルームコード {room['code']}・参加用QRコード(入り直し用)"):
        invite(room["code"])
    st.header(heading(s))
    if s["phase"] != "finished":
        progress(s["period"], s["phase"], [t["name"] for t in s["teams"] if not t["cpu"]])
    with st.expander("取り消し・バックアップ"):
        sure = st.checkbox("直前の締め切りを取り消す(今の期の提出は消えます)", key=f"u{room['version']}")
        if st.button("1つ前に戻す", disabled=not sure) and attempt(store.undo, ss.code)[0]:
            st.rerun()
        st.download_button("バックアップを保存", store.backup(ss.code), f"backup_{ss.code}.json",
                           "application/json")
        st.caption("無料サーバーは再起動でデータが消えることがあります。毎期の保存をお勧めします。"
                   "ファイルには全チームの提出内容が含まれるため、対戦中は中を見ないでください。")
    if s["phase"] == "finished":
        final_page(s, None)
    history_tabs(s, None)


@st.fragment(run_every=4)
def progress(period, phase, humans):
    done = store.submitted(ss.code, period, phase)
    st.progress(len(done) / len(humans) if humans else 1.0, f"提出 {len(done)}/{len(humans)}")
    st.write(" / ".join(f"{'✅' if h in done else '⏳'} {h}" for h in humans) or "全チームCPU")
    waiting = len(humans) - len(done)
    st.caption("未提出のまま締めると、前期と同じ内容(入札・借入・移転はなし)になります。")
    sure = waiting <= 0 or st.checkbox(f"未提出が{waiting}チームあるが締め切る", key=f"f{period}{phase}")
    if st.button("締め切って次へ", type="primary", disabled=not sure):
        store.advance(ss.code, period, phase)
        st.rerun()


# ================================================================ チーム
def heading(s):
    return "🏆 最終結果" if s["phase"] == "finished" else (
        f"第{s['period']}期 / 全{s['periods']}期 — 経営の意思決定")


def team_page(room):
    s = room["state"]
    st.title(f"🏟️ {ss.team}")
    if not s:
        st.info(f"ルーム {room['code']}:主催者の開始を待っています。自動で切り替わります。")
        st.write("参加中:" + "、".join(m["team"] for m in room["members"]))
        st.markdown(RULES)
        return
    t = next((x for x in s["teams"] if x["name"] == ss.team), None)
    if t is None:
        st.error("このチームは参加していません。退出して入り直してください。")
        return
    st.header(heading(s))
    if s["phase"] == "finished":
        final_page(s, t)
    else:
        status(t, len(s["teams"]))
        g, n, b = C.ECON_FORECAST[s["period"]]
        st.info(f"📰 今期の景気予想:好況 {g:.0%} / 平常 {n:.0%} / 不況 {b:.0%}"
                "(観客需要 +15% / ±0 / −18%)")
        decision_form(s, t)
    history_tabs(s, t)


def status(t, n):
    cols = st.columns(6)
    last = t["reports"][-1] if t["reports"] else None
    cols[0].metric("現金(百万円)", yen(t["cash"]))
    cols[1].metric("借入金(百万円)", yen(t["loan"] + t["emergency"]))
    cols[2].metric("前期順位", f"{t['rank']}位 / {n}" if t["rank"] else "—")
    cols[3].metric("戦力", f"{t['strength']:.0f}")
    cols[4].metric("ファン(人/試合)", yen(t["fans"]))
    cols[5].metric("株主価値(百万円)", yen(last["value"]) if last else "—")
    extra = [f"スタジアム:{STADIUM[t['lease']['key']]}(残{t['lease']['years']}年)",
             f"満足度 {t['satisfaction']:.0f}"]
    extra += [f"★{x['name']}(残{x['years']}期)" for x in t["stars"]]
    if t["order"]:
        extra.append(f"今期から{STADIUM[t['order']]}へ移転")
    st.caption(" / ".join(extra))


def snap(old, new, lo, hi, step):
    """バーで動かした値をきりのよい値にそろえる。少しだけ動かしたときは1段階進める。"""
    if 0 < abs(new - old) < step:
        new = old + (step if new > old else -step)
    elif new not in (lo, hi):
        new = round(new / step) * step
    return min(hi, max(lo, new))


def _from_box(key, bar):
    ss[bar] = ss[key]


def _from_bar(key, bar, lo, hi, step):
    ss[key] = ss[bar] = snap(ss[key], ss[bar], lo, hi, step)


def amount(box, label, lo, hi, value, step, key, help=None):
    """直接入力・±ボタンとスライドバーのどちらでも変えられる数値入力。値は常に連動する。"""
    bar = key + "_bar"
    ss.setdefault(key, min(hi, max(lo, int(value))))
    ss.setdefault(bar, ss[key])
    with box:
        st.number_input(label, lo, hi, step=step, key=key, help=help,
                        on_change=_from_box, args=(key, bar))
        if lo < hi:
            st.slider(label + "(スライドバー)", lo, hi, step=1, key=bar,
                      label_visibility="collapsed", on_change=_from_bar,
                      args=(key, bar, lo, hi, step))
    return ss[key]


def bid_inputs(s, t, prior):
    st.markdown("**① スター選手の入札**")
    st.caption("他チームに見えない一発勝負。**最高額のチームが自分の入札額を支払います**。"
               f"獲得は1期1人まで、契約は{C.STAR_YEARS}期で均等に償却。結果は決算で分かり、"
               "落札できなければ支払いはありません。")
    cash = int(max(0, t["cash"]))
    prior = prior or [0] * len(s["stars"])
    bids = []
    for i, (col, x) in enumerate(zip(st.columns(len(s["stars"])), s["stars"])):
        with col, st.container(border=True):
            st.markdown(f"⭐ **{x['name']}**")
            st.caption(f"戦力 +{x['low']}〜{x['high']}(実際の値は不明)")
            bids.append(amount(st.container(), "入札額(百万円、0は見送り)", 0, cash, prior[i], 10,
                               f"bid{s['period']}_{i}"))
    st.caption(f"最低{C.STAR_MIN_BID}、上限は手元現金 {cash:,}。毎期{C.STAR_SLUMP_PROB:.0%}の確率でケガ・不調になり、"
               "その期の効果は3割に落ち、残った契約簿価の半分を減損します。")
    if any(0 < b < C.STAR_MIN_BID for b in bids):
        st.warning(f"{C.STAR_MIN_BID}未満の入札は無効です。")
    return bids


def decision_form(s, t):
    p = s["period"]
    prior = store.submission(ss.code, ss.team, p, "decision")
    d = E.sanitize(s, t, prior)
    k = f"_{p}"
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("7つの意思決定")
        bids = bid_inputs(s, t, (prior or {}).get("bids"))
        a, b = st.columns(2)
        training = amount(a, "② 強化費(百万円)", 0, C.MAX_TRAINING, d["training"], 10, "tr" + k,
                          "戦力が上がるが効果は逓減。戦力の段階が上がると選手給与(固定費)も上がる")
        price = amount(b, "③ チケット価格(円)", C.PRICE_MIN, C.PRICE_MAX, d["price"], 100, "pr" + k,
                       "相場(基準3,000円とリーグ平均の中間)との差が客数と満足度に効く")
        a, b = st.columns(2)            # 行ごとに分け、スマホでも番号順に並べる
        staff = amount(a, "④ アルバイト(人)", 0, C.MAX_STAFF, d["staff"], 5, "sf" + k,
                       "観客100人に1人が標準。不足すると満足度が下がり、1人150人を超える客は入れない")
        community = amount(b, "⑤ ファン・地域投資(百万円)", 0, C.MAX_COMMUNITY, d["community"], 10, "cm" + k,
                           "次期のファンが増え、蓄積すると株主資本コストが最大2%下がる")
        lo, hi = -int(t["loan"]), int(max(0, E.loan_limit(t) - t["loan"]))
        borrow = (amount(st.container(), f"⑥ 新規借入(百万円、{lo:,}〜+{hi:,}。返済はマイナス)",
                         lo, hi, d["borrow"], 10, "bo" + k) if lo < hi else 0)
        st.markdown("**⑦ スタジアム(リアルオプション)**")
        exercise = False
        if t["option"]:
            exercise = st.radio(f"購入済みオプション:{STADIUM[t['option']]}へ移転する権利",
                                [False, True], int(d["exercise"]), key="ex" + k, horizontal=True,
                                format_func=lambda x: "行使する(今期から使用)" if x else "放棄する")
        action, target = "keep", None
        if p < s["periods"]:
            acts = {"keep": "何もしない", "order": "発注する(来期から必ず移転)",
                    "option": "オプションを買う(来期の順位を見て決める)"}
            action = st.radio("来期に向けて", list(acts), list(acts).index(d["stadium"]),
                              format_func=acts.get, key="sa" + k)
            if action != "keep":
                current = t["option"] if exercise else t["order"] or t["lease"]["key"]
                keys = [x for x in C.STADIUMS if x != current]
                target = st.selectbox("移転先", keys,
                                      keys.index(d["target"]) if d["target"] in keys else 0,
                                      format_func=STADIUM.get, key="st" + k + str(exercise))
                x = C.STADIUMS[target]
                st.caption(f"収容{x['capacity']:,}人・リース料{x['rent']}/期・内装工事{x['init']}・維持費{x['maint']}/期"
                           + (f"・オプション料{x['rent'] * C.OPTION_RATE:.0f}(今期の費用)" if action == "option" else ""))
        else:
            st.caption("最終期のため、新しい発注・オプション購入はできません。")
        with st.expander("スタジアムの比較"):
            stadium_table()
    choice = dict(training=training, price=price, staff=staff, community=community, borrow=borrow,
                  stadium=action, target=target, exercise=exercise, bids=bids)
    with right:
        planner(s, t, choice, k)
    send(s, choice)


def stadium_table():
    rows = []
    for x in C.STADIUMS.values():
        lease = x["rent"] * E.pv_annuity(C.LEASE_RATE, C.LEASE_YEARS)
        rows.append({"種類": x["name"], "収容(人)": x["capacity"], "リース料/期": x["rent"],
                     "内装工事": x["init"], "維持費/期": x["maint"],
                     "使用権資産": round(lease + x["init"]),
                     "減価償却費/期": round((lease + x["init"]) / C.LEASE_YEARS)})
    table(rows)


def planner(s, t, choice, k):
    with st.container(border=True):
        st.subheader("🧮 採算の見込み(CVP)")
        last = t["reports"][-1]["attendance"] if t["reports"] else 7000
        visitors = st.slider("来場者数の想定(人/試合)", 0, 40000, int(last // 500 * 500), 500, key="vi" + k)
        x = E.plan(s, t, choice, visitors)
        a, b = st.columns(2)
        a.metric("損益分岐点(人/試合)", yen(x["bep"]))
        b.metric("営業利益の見込み", yen(x["op"]))
        a.metric("固定費", yen(x["fixed"]))
        b.metric("期末現金の見込み", yen(x["cash_before_tax"]))
        st.caption(f"戦力 {t['strength']:.0f} → {x['strength']:.0f}、選手給与 {t['salary']} → {x['salary']}。"
                   "賞金は0、税金は含まず、景気と順位の影響も含みません(単位:百万円)。")
        top = max(choice["bids"], default=0)
        won = E.plan(s, t, choice, visitors, top) if top >= C.STAR_MIN_BID else x
        if won is not x:
            st.info(f"上は落札できない場合です。**{top:,}で落札できた場合**:"
                    f"営業利益 {yen(won['op'])}、期末現金 {yen(won['cash_before_tax'])}")
        if x["attendance"] < visitors:
            st.warning(f"定員またはアルバイト数の制約で {x['attendance']:,.0f}人までしか入れません。")
        if x["bep"] > x["capacity"]:
            st.warning("満員でも営業黒字にならない計画です(賞金を除く)。")
        if won["cash_before_tax"] < 0:
            st.error(("" if x["cash_before_tax"] < 0 else "落札できた場合、") + "資金ショートの見込みです。不足分は手数料10%の緊急借入になります。")


def send(s, payload):
    period, phase = s["period"], s["phase"]
    if st.button("すべての意思決定を提出する", type="primary", width="stretch", key=f"send{period}"):
        if attempt(store.submit, ss.code, ss.team, period, phase, payload)[0]:
            st.toast("提出しました")
    saved = store.submission(ss.code, ss.team, period, phase)
    if saved is None:
        st.warning("まだ提出していません。")
    elif saved == payload:
        st.success("✅ この内容で提出済みです。締め切りまでは出し直せます。全チームの提出後、主催者が締め切ると決算が出ます。")
    else:
        st.warning("提出済みの内容から変更されています。反映するにはもう一度提出してください。")


# ================================================================ 結果
def history_tabs(s, me):
    done = len(s["league"])
    if not done:
        with st.expander("📖 ルール"):
            st.markdown(RULES)
        return
    st.divider()
    a, b = st.columns([3, 1])
    a.subheader("📊 決算レポート")
    p = b.selectbox("期", list(range(done, 0, -1)), format_func=lambda x: f"第{x}期", key=f"view{done}")
    ev = s["league"][p - 1]
    st.write(f"景気:**{ev['econ']}** / 出来事:**{ev['event']}** — {ev['text']}")
    names = [t["name"] for t in s["teams"]]
    tabs = st.tabs(["順位表", "財務諸表", "経営分析", "減損テスト", "推移", "ルール"])
    with tabs[0]:
        league_table(s, p)
    if me:
        who = me
    else:
        with tabs[1]:
            who = s["teams"][names.index(st.selectbox("チーム", names, key="who"))]
    rep = who["reports"][p - 1]
    with tabs[1]:
        st.markdown(f"**{who['name']}** 第{p}期(単位:百万円)")
        for note in rep["notes"]:
            st.write("・" + note)
        statements(rep)
    with tabs[2]:
        analysis(who["name"], rep)
    with tabs[3]:
        impairment(who["name"], rep)
    with tabs[4]:
        charts(s, me["name"] if me else None)
    with tabs[5]:
        st.markdown(RULES)


def league_table(s, p):
    reps = [(t, t["reports"][p - 1]) for t in s["teams"]]
    table([{"リーグ順位": r["rank"], "チーム": t["name"], "株主価値": round(r["value"]),
            "価値の順位": r["value_rank"], "純利益": round(r["pl"]["ni"]), "PBR": ratio(r["pbr"]),
            "戦力": round(r["strength"]), "スター効果": round(r["star_effect"], 1),
            "価格(円)": round(r["decision"]["price"]), "観客/試合": round(r["attendance"]),
            "稼働率": pct(r["occupancy"]), "スタジアム": STADIUM[r["stadium"]]}
           for t, r in sorted(reps, key=lambda x: x[1]["rank"])])
    if p <= len(s["auctions"]):
        for x in s["auctions"][p - 1]["results"]:
            st.caption(f"⭐ {x['star']} → {x['team']}({x['price']:,}百万円)")


def lines(pairs):
    return [{"科目": a, "金額": round(b)} for a, b in pairs]


def statements(r):
    pl, bs, cf = r["pl"], r["bs"], r["cf"]
    a, b, c = st.columns(3)
    with a:
        st.markdown("**損益計算書**")
        table(lines([
            ("チケット収入", pl["ticket"]), ("グッズ・飲食", pl["goods"]), ("スポンサー", pl["sponsor"]),
            ("賞金", pl["prize"]), ("リーグ分配金", pl["dist"]), ("【収益合計】", pl["revenue"]),
            ("グッズ・飲食原価", pl["goods_cost"]), ("選手給与", pl["salary"]), ("強化費", pl["training"]),
            ("スター契約の償却", pl["amort"]), ("アルバイト人件費", pl["staff"]),
            ("減価償却費(使用権資産)", pl["dep"]), ("スタジアム維持費", pl["maint"]),
            ("ファン・地域投資", pl["community"]), ("オプション料", pl["option"]), ("一般管理費", pl["admin"]),
            ("【営業利益】", pl["op"]), ("支払利息", pl["interest"]), ("【経常利益】", pl["ordinary"]),
            ("減損損失(スタジアム)", pl["impairment"]), ("減損損失(選手契約)", pl["star_loss"]),
            ("移転損益", pl["move_gain"]), ("法人税等(30%)", pl["tax"]),
            ("緊急借入手数料", pl["em_fee"]), ("【当期純利益】", pl["ni"])]), height=940)
    with b:
        st.markdown("**貸借対照表**")
        table(lines([
            ("現金", bs["cash"]), ("使用権資産(スタジアム)", bs["rou"]), ("選手契約(無形資産)", bs["stars"]),
            ("【資産合計】", bs["cash"] + bs["rou"] + bs["stars"]),
            ("借入金", bs["loan"]), ("緊急借入金", bs["emergency"]), ("リース負債", bs["lease"]),
            ("【負債合計】", bs["loan"] + bs["emergency"] + bs["lease"]),
            ("資本金", bs["capital"]), ("利益剰余金", bs["retained"]), ("【純資産合計】", bs["equity"])]),
            height=430)
        if bs["equity"] < 0:
            st.error("債務超過です。新規借入の枠が縮み、資本コストが上がります。")
    with c:
        st.markdown("**キャッシュ・フロー計算書**")
        table(lines([("期首現金", cf["opening"]), ("営業活動", cf["op"]), ("投資活動", cf["invest"]),
                     ("財務活動", cf["fin"]), ("【期末現金】", cf["closing"])]))
        st.caption("リース料のうち利息は営業活動、元本返済は財務活動に入ります。"
                   "減価償却費・償却・減損は現金の出ない費用です。")


def analysis(name, r):
    st.markdown(f"**{name} の株主価値(最終スコア)**")
    a, b, c, d = st.columns(4)
    a.metric("① 期末純資産", yen(r["bs"]["equity"]))
    b.metric("② 超過利益の現在価値", yen(r["value"] - r["bs"]["equity"]))
    c.metric("株主価値 ①+②", yen(r["value"]))
    d.metric("PBR(株主価値÷純資産)", ratio(r["pbr"]))
    st.caption(f"翌期予想純利益 {yen(r['forecast_ni'])} − 株主資本コスト {pct(r['coe'])} × 純資産"
               f" = 超過利益 {yen(r['residual'])}。これが毎年20%ずつ薄れながら5年続くとみて"
               f" {r['multiplier']:.2f} 倍します。予想は運とスターを除いた戦力で計算します。")
    st.markdown("**経営指標**")
    a, b, c, d = st.columns(4)
    a.metric("営業レバレッジ(DOL)", ratio(r["dol"]), help="貢献利益÷営業利益。営業赤字のときは計算しない")
    b.metric("損益分岐点(人/試合)", yen(r["bep"]))
    c.metric("ROE", pct(r["roe"]))
    d.metric("ROICスプレッド", pct(r["spread"]), help="ROIC−WACC。プラスなら資本コストを上回る")
    a.metric("ROIC", pct(r["roic"]))
    b.metric("WACC", pct(r["wacc"]))
    c.metric("借入金利", pct(r["rate"]))
    d.metric("満足度", f"{r['satisfaction']:.0f}")
    st.caption(f"来場希望 {r['demand']:,.0f}人/試合に対し、入場 {r['attendance']:,.0f}人"
               f"(定員 {r['capacity']:,}人、稼働率 {pct(r['occupancy'])})。"
               f"ファンは {r['fans']:,.0f} → {r['next_fans']:,.0f}人。")


def impairment(name, r):
    x = r["impairment"]
    st.markdown(f"**{name}:使用権資産(スタジアム)の減損テスト**")
    table([
        {"手順": "1. 兆候", "判定": "あり:" + "、".join(x["signs"]) if x["signs"] else "なし",
         "内容": f"稼働率{C.IMPAIR_OCCUPANCY:.0%}未満、または2期連続の営業赤字"},
        {"手順": "2. 認識", "判定": "減損を認識" if x["recognized"] else "認識しない",
         "内容": f"割引前将来CF {yen(x['undiscounted'])}(年{yen(x['cf'])}×残{x['years']}年)と帳簿価額 {yen(x['book'])} を比較"},
        {"手順": "3. 測定", "判定": f"減損損失 {yen(x['loss'])}",
         "内容": f"帳簿価額 − 回収可能価額 {yen(x['recoverable'])}(割引率{C.IMPAIR_RATE:.0%}の使用価値)"}])
    st.caption("将来CFは「試合収入の粗利×45%−維持費」です。減損すると当期の利益は減りますが、"
               "翌期以降の減価償却費は軽くなります。")


def charts(s, me):
    rows = [{"期": f"第{r['period']}期", "チーム": t["name"], "株主価値": round(r["value"]),
             "リーグ順位": r["rank"], "自チーム": t["name"] == me}
            for t in s["teams"] for r in t["reports"]]
    df = pd.DataFrame(rows)
    st.caption("青が自チーム、灰色が他チーム。線に触れるとチーム名が出ます。" if me else
               "線に触れるとチーム名が出ます。")
    for col, field, rev in zip(st.columns(2), ["株主価値", "リーグ順位"], [False, True]):
        axis = alt.Axis(tickMinStep=1, format="d") if rev else alt.Axis(format=",d")
        base = alt.Chart(df).encode(
            x=alt.X("期:N", title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y(field + ":Q", title=field + ("(百万円)" if not rev else ""), axis=axis,
                    scale=alt.Scale(reverse=rev, zero=False)),
            detail="チーム:N", tooltip=["チーム", "期", field],
            color=alt.condition("datum['自チーム']", alt.value("#2a78d6"), alt.value("#9a9994")))
        col.altair_chart((base.mark_line(strokeWidth=2) + base.mark_circle(size=90, opacity=1))
                         .properties(height=300), width="stretch")
    st.markdown("**株主価値の推移(百万円)**")
    st.dataframe(df.pivot(index="チーム", columns="期", values="株主価値"), width="stretch")


def final_page(s, me):
    teams = sorted(s["teams"], key=lambda t: t["reports"][-1]["value_rank"])
    top = teams[0]
    if me is top:
        st.balloons()
    st.success(f"🏆 優勝は **{top['name']}**(株主価値 {yen(top['reports'][-1]['value'])} 百万円)")

    def ranks(fn):
        vals = {t["name"]: fn(t) for t in teams}
        return {k: 1 + sum(o > v for o in vals.values()) for k, v in vals.items()}

    def mean(t, key):
        return sum(r[key] if r[key] is not None else -9 for r in t["reports"]) / len(t["reports"])

    ref = {"PBR": ranks(lambda t: t["reports"][-1]["pbr"] or -9),
           "平均ROE": ranks(lambda t: mean(t, "roe")),
           "平均ROICスプレッド": ranks(lambda t: mean(t, "spread"))}
    table([{"総合順位": t["reports"][-1]["value_rank"], "チーム": t["name"],
            "株主価値": round(t["reports"][-1]["value"]),
            "うち純資産": round(t["reports"][-1]["bs"]["equity"]),
            "うち超過利益": round(t["reports"][-1]["value"] - t["reports"][-1]["bs"]["equity"]),
            "最終リーグ順位": t["rank"],
            **{f"参考:{k}順": v[t["name"]] for k, v in ref.items()}} for t in teams])
    st.caption("勝敗は株主価値だけで決まります。参考の3列は、別の指標なら順位がどう変わるかを振り返るためのものです。")


# ================================================================ 起動
def main():
    if "code" not in ss:
        login()
        return
    ok, room = attempt(store.load, ss.code)
    with st.sidebar:
        st.write(f"ルーム **{ss.code}**")
        st.write("主催者" if ss.role == "host" else ss.team)
        if st.button("退出する"):
            for key in ("code", "role", "team"):
                ss.pop(key, None)
            st.query_params.clear()
            st.rerun()
    if not ok:
        return
    watch(room["version"])
    (host_page if ss.role == "host" else team_page)(room)


main()
