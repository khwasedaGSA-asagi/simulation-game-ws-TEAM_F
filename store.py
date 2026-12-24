"""SQLite による保存。複数人の同時アクセスはトランザクションで直列化する。"""
import json
import os
import re
import secrets
import sqlite3
import time
import unicodedata
from contextlib import contextmanager

import config as C
import engine as E

PATH = os.environ.get("GAME_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "game_v3.db"))
CPU_MARK = "(CPU)"
NAME_RE = re.compile(r"[\w ー・\-]{1,16}")


class GameError(Exception):
    """プレイヤーにそのまま見せるエラー。"""


@contextmanager
def tx():
    con = sqlite3.connect(PATH, timeout=20, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def init():
    with tx() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS games(code TEXT PRIMARY KEY, title TEXT,
            periods INTEGER, state TEXT, version INTEGER, created REAL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS members(code TEXT, team TEXT, cpu TEXT,
            PRIMARY KEY(code, team))""")
        con.execute("""CREATE TABLE IF NOT EXISTS subs(code TEXT, period INTEGER, phase TEXT,
            team TEXT, payload TEXT, PRIMARY KEY(code, period, phase, team))""")
        con.execute("""CREATE TABLE IF NOT EXISTS history(code TEXT, step INTEGER, state TEXT,
            PRIMARY KEY(code, step))""")


def _row(con, code):
    row = con.execute("SELECT * FROM games WHERE code=?", (code,)).fetchone()
    if not row:
        raise GameError("そのルームコードは見つかりません")
    return row


def _bump(con, code, state=None):
    if state is None:
        con.execute("UPDATE games SET version=version+1 WHERE code=?", (code,))
    else:
        con.execute("UPDATE games SET version=version+1, state=? WHERE code=?",
                    (json.dumps(state, ensure_ascii=False), code))


# ---------------------------------------------------------------- ロビー
def create(title, periods):
    with tx() as con:
        while True:                         # 数字5桁。使用中の番号は避ける
            code = str(secrets.randbelow(90000) + 10000)
            if not con.execute("SELECT 1 FROM games WHERE code=?", (code,)).fetchone():
                break
        con.execute("INSERT INTO games VALUES(?,?,?,NULL,1,?)",
                    (code, title.strip()[:40] or C.GAME_TITLE, periods, time.time()))
    return code


def clean_code(text):
    """全角数字や空白まじりの入力も受け付ける。"""
    return "".join(unicodedata.normalize("NFKC", text).split()).upper()


def check_room(code):
    with tx() as con:
        _row(con, code)


def join(code, team):
    """新しいチーム名なら登録、登録済みなら同じチームに入る。空欄なら名前を自動で付ける。

    戻り値は (チーム名, 登録済みだったか)。
    """
    team = " ".join(team.split())
    if team and not NAME_RE.fullmatch(team):
        raise GameError("チーム名は16文字以内の文字・数字・スペースにしてください")
    with tx() as con:
        g = _row(con, code)
        members = {m["team"]: m["cpu"] for m in con.execute(
            "SELECT * FROM members WHERE code=? ORDER BY rowid", (code,))}
        if members.get(team):
            raise GameError("CPUチームの名前は使えません")
        if team in members:
            return team, True
        if g["state"]:
            names = "、".join(n for n, cpu in members.items() if not cpu)
            raise GameError(f"ゲームは開始済みです。登録済みのチーム名を入力してください:{names}")
        _room(con, code)
        team = team or _free_name(members)
        con.execute("INSERT INTO members VALUES(?,?,NULL)", (code, team))
        _bump(con, code)
    return team, False


def _free_name(used):
    taken = {name.removesuffix(CPU_MARK) for name in used}
    return secrets.choice([x for x in C.TEAM_NAMES if x not in taken])


def _room(con, code):
    n = con.execute("SELECT COUNT(*) FROM members WHERE code=?", (code,)).fetchone()[0]
    if n >= C.MAX_TEAMS:
        raise GameError(f"満員です(最大{C.MAX_TEAMS}チーム)")


def add_cpu(code):
    with tx() as con:
        if _row(con, code)["state"]:
            raise GameError("ゲームは開始済みです")
        _room(con, code)
        used = {r["team"] for r in con.execute("SELECT team FROM members WHERE code=?", (code,))}
        styles = list(E.CPU_STYLES)
        k = sum(name.endswith(CPU_MARK) for name in used)
        con.execute("INSERT INTO members VALUES(?,?,?)",
                    (code, _free_name(used) + CPU_MARK, styles[k % len(styles)]))
        _bump(con, code)


def remove_member(code, team):
    with tx() as con:
        if _row(con, code)["state"]:
            raise GameError("ゲームは開始済みです")
        con.execute("DELETE FROM members WHERE code=? AND team=?", (code, team))
        _bump(con, code)


def start(code):
    with tx() as con:
        g = _row(con, code)
        if g["state"]:
            return
        ms = con.execute("SELECT * FROM members WHERE code=? ORDER BY rowid", (code,)).fetchall()
        try:
            state = E.new_game([m["team"] for m in ms if not m["cpu"]], g["periods"],
                               secrets.token_hex(8), [(m["team"], m["cpu"]) for m in ms if m["cpu"]])
        except ValueError as e:
            raise GameError(str(e)) from e
        _bump(con, code, state)


# ---------------------------------------------------------------- 進行
def load(code):
    with tx() as con:
        g = dict(_row(con, code))
        g["members"] = [dict(team=m["team"], cpu=m["cpu"]) for m in con.execute(
            "SELECT * FROM members WHERE code=? ORDER BY rowid", (code,))]
    g["state"] = json.loads(g["state"]) if g["state"] else None
    return g


def version(code):
    with tx() as con:
        return _row(con, code)["version"]


def submit(code, team, period, phase, payload):
    with tx() as con:
        s = json.loads(_row(con, code)["state"] or "{}")
        if (s.get("period"), s.get("phase")) != (period, phase):
            raise GameError("すでに締め切られました。画面を更新してください")
        con.execute("INSERT OR REPLACE INTO subs VALUES(?,?,?,?,?)",
                    (code, period, phase, team, json.dumps(payload)))


def submission(code, team, period, phase):
    with tx() as con:
        r = con.execute("SELECT payload FROM subs WHERE code=? AND team=? AND period=? AND phase=?",
                        (code, team, period, phase)).fetchone()
    return json.loads(r[0]) if r else None


def submitted(code, period, phase):
    with tx() as con:
        return {r[0] for r in con.execute(
            "SELECT team FROM subs WHERE code=? AND period=? AND phase=?", (code, period, phase))}


def advance(code, period, phase):
    """締め切って次へ。二重クリックしても1回しか進まない。"""
    with tx() as con:
        raw = _row(con, code)["state"]
        s = json.loads(raw)
        if (s["period"], s["phase"]) != (period, phase) or phase == "finished":
            return
        subs = {r["team"]: json.loads(r["payload"]) for r in con.execute(
            "SELECT * FROM subs WHERE code=? AND period=? AND phase=?", (code, period, phase))}
        new = E.advance(s, subs)
        step = con.execute("SELECT COUNT(*) FROM history WHERE code=?", (code,)).fetchone()[0]
        con.execute("INSERT INTO history VALUES(?,?,?)", (code, step, raw))
        _bump(con, code, new)


def undo(code):
    """直前の締め切りを取り消す。提出内容は残る。"""
    with tx() as con:
        r = con.execute("SELECT * FROM history WHERE code=? ORDER BY step DESC", (code,)).fetchone()
        if not r:
            raise GameError("取り消せる操作がありません")
        now, prev = json.loads(_row(con, code)["state"]), json.loads(r["state"])
        con.execute("DELETE FROM history WHERE code=? AND step=?", (code, r["step"]))
        if now["phase"] != "finished":
            con.execute("DELETE FROM subs WHERE code=? AND period=? AND phase=?",
                        (code, now["period"], now["phase"]))
        _bump(con, code, prev)


# ---------------------------------------------------------------- バックアップ
TABLES = {"games": 6, "members": 3, "subs": 5, "history": 3}


def backup(code):
    with tx() as con:
        _row(con, code)
        return json.dumps({t: [list(r) for r in con.execute(
            f"SELECT * FROM {t} WHERE code=?", (code,))] for t in TABLES}, ensure_ascii=False)


def restore(text):
    try:
        data = json.loads(text)
        code = data["games"][0][0]
        ok = all(len(r) == n and r[0] == code for t, n in TABLES.items() for r in data[t])
        ok = ok and len(data["games"]) == 1 and re.fullmatch(r"[0-9]{5}", code)
        state = json.loads(data["games"][0][3] or "null")
        ok = ok and (state is None or state["phase"] in ("decision", "finished"))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise GameError("バックアップファイルを読み込めません") from e
    if not ok:
        raise GameError("バックアップファイルが壊れているか、古い形式です")
    with tx() as con:
        cur = con.execute("SELECT version FROM games WHERE code=?", (code,)).fetchone()
        for t, n in TABLES.items():
            con.execute(f"DELETE FROM {t} WHERE code=?", (code,))
            con.executemany(f"INSERT INTO {t} VALUES({','.join('?' * n)})", data[t])
        if cur:                             # 開いている画面に変更を気づかせる
            con.execute("UPDATE games SET version=? WHERE code=?", (cur["version"] + 1, code))
    return code
