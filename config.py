"""ゲームの数値設定。バランス調整は原則このファイルだけを変更する。

金額の単位は百万円。チケット価格だけは円。
"""

GAME_TITLE = "BEYOND THE SCORE"
GAME_SUBTITLE = "勝利の先の価値をつかめ — スポーツクラブ経営バトル"
VERSION = "6"                   # 入口に表示。公開サイトに更新が届いたか確認するため、変更のたびに上げる
MIN_TEAMS, MAX_TEAMS = 2, 10
# チーム名を空欄にしたとき、とCPUチームに付ける名前(架空。MAX_TEAMS以上の数が必要)
TEAM_NAMES = ["東京ファルコンズ", "大阪サンダーズ", "札幌スノーウルブズ", "仙台コメッツ",
              "横浜オルカズ", "名古屋グリフォンズ", "京都フェニックス", "神戸タイタンズ",
              "広島レッドフォックス", "福岡ライトニング", "金沢サムライズ", "沖縄マンタズ"]
HOME_GAMES = 20                 # 1期のホームゲーム数

# ---- 期首の状態(全チーム共通) ----
START = dict(cash=700.0, loan=300.0, strength=50.0, fans=8000.0,
             satisfaction=50.0, stadium="S")

# ---- スタジアム(リース) capacity=席, rent=年間リース料, init=移転時の内装工事, maint=年間維持費 ----
STADIUMS = {
    "S": dict(name="小型(市民球場)", capacity=8000, rent=100, init=50, maint=60, comfort=0),
    "M": dict(name="中型", capacity=15000, rent=165, init=100, maint=85, comfort=3),
    "L": dict(name="大型", capacity=25000, rent=280, init=220, maint=145, comfort=6),
    "XL": dict(name="超大型ドーム", capacity=40000, rent=450, init=450, maint=230, comfort=8),
}
LEASE_YEARS = 5
LEASE_RATE = 0.04               # リース負債の割引率
DOWNSIZE_PENALTY = 0.20         # 縮小時の違約金(リース負債残高に対する割合)
OPTION_RATE = 0.25              # オプション料(移転先の年間リース料に対する割合)

# ---- 戦力 ----
STRENGTH_DECAY = 0.15           # 何もしないと毎期15%低下
STRENGTH_K = 0.612              # 強化費の効き(平方根で逓減)
MAX_TRAINING = 1000
RATING_SD = 7.0                 # 順位を決めるときの運の大きさ
SALARY_TIERS = [(45, 150), (52, 200), (59, 270), (66, 360), (74, 480), (83, 640), (999, 850)]

# ---- スター選手 ----
STAR_MIN_BID = 30
STAR_YEARS = 2
STAR_SLUMP_PROB = 0.20          # ケガ・不調の確率(毎期)
STAR_SLUMP_EFFECT = 0.3         # 不調時に発揮できる割合

# ---- 観客 ----
REF_PRICE = 3000                # 円
PRICE_MIN, PRICE_MAX = 1000, 8000
PRICE_SENS = 1.3
FANS_MIN, FANS_MAX = 3000, 45000
MAX_COMMUNITY = 400
STAFF_PER_VISITORS = 100        # 観客100人にアルバイト1人が標準
STAFF_MAX_VISITORS = 150        # 1人が対応できる上限。超えた客は入場できない
STAFF_COST = 0.8                # 1人1期の人件費
MAX_STAFF = 600

# ---- その他の収益・費用 ----
GOODS_PER_VISITOR = 900         # 円
GOODS_COST_RATE = 0.5
PRIZE_MAX = 220
SPONSOR_BASE, SPONSOR_PER_1000_FANS, SPONSOR_RANK = 150, 8, 80
DISTRIBUTION = 50               # リーグ分配金
ADMIN = 150
TAX = 0.30

# ---- 財務 ----
LOAN_BASE_LIMIT = 500
LOAN_EQUITY_MULT = 1.0
LOAN_RATE_MIN, LOAN_RATE_SPREAD = 0.02, 0.05
EMERGENCY_FEE = 0.10            # 資金ショート時の緊急借入手数料(毎期)

# ---- 減損 ----
IMPAIR_ALLOC = 0.45             # 試合収入の粗利のうちスタジアムに帰属させる割合
IMPAIR_OCCUPANCY = 0.60         # 稼働率がこれ未満なら兆候あり
IMPAIR_RATE = 0.06              # 使用価値の割引率

# ---- 株主価値(最終スコア) ----
COE_BASE = 0.10
COE_SUSTAIN_CUT = 0.02          # 地域投資の蓄積で下がる最大幅
COE_SUSTAIN_FULL = 400          # 上限まで下がるのに必要な蓄積額
COE_LEVERAGE = 0.02             # 有利子負債/純資産 1倍につき上昇
VALUE_YEARS = 5
VALUE_FADE = 0.80               # 超過利益は毎年20%ずつ薄れる

# ---- 景気:(好況, 平常, 不況)の確率。開始前に公表する ----
ECON = {"好況": 1.15, "平常": 1.00, "不況": 0.82}
ECON_FORECAST = {1: (0.25, 0.55, 0.20), 2: (0.40, 0.45, 0.15),
                 3: (0.20, 0.40, 0.40), 4: (0.30, 0.40, 0.30)}

# ---- リーグ共通イベント(毎期1つ、等確率) ----
EVENTS = [
    dict(name="平穏なシーズン", text="特別な出来事はなかった。"),
    dict(name="代表チームの快進撃", text="競技人気が高まり、観客需要が8%増えた。", demand=1.08),
    dict(name="悪天候の続く夏", text="観客需要が8%減った。", demand=0.92),
    dict(name="最低賃金の引き上げ", text="アルバイト人件費が25%増えた。", staff=1.25),
    dict(name="資材・電気代の高騰", text="スタジアム維持費が25%増えた。", maint=1.25),
    dict(name="放映権の大型契約", text="リーグ分配金が60百万円増えた。", dist=60),
]
