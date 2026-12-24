"""SQLite による保存。複数人の同時アクセスはトランザクションで直列化する。"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager

import config as C
import engine as E

PATH = os.environ.get("GAME_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "game.db"))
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
        con.execute("""CREATE TABLE IF NOT EXISTS games(code TEXT PRIMARY KEY, host TEXT, title TEXT,
            periods INTEGER, state TEXT, version INTEGER, created REAL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS members(code TEXT, team TEXT, pin TEXT, cpu TEXT,
            PRIMARY KEY(code, team))""")
        con.execute("""CREATE TABLE IF NOT EXISTS subs(code TEXT, period INTEGER, phase TEXT,
            team TEXT, payload TEXT, PRIMARY KEY(code, period, phase, team))""")
        con.execute("""CREATE TABLE IF NOT EXISTS history(code TEXT, step INTEGER, state TEXT,
            PRIMARY KEY(code, step))""")


def _hash(pin, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000).hex()


def _match(pin, stored):
    return hmac.compare_digest(_hash(pin, stored.split("$")[0]), stored)


def _check_pin(pin):
    if not 4 <= len(pin) <= 32:
        raise GameError("暗証番号は4文字以上にしてください")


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
def create(title, periods, pin):
    _check_pin(pin)
    code = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(5))
    with tx() as con:
        con.execute("INSERT INTO games VALUES(?,?,?,?,NULL,1,?)",
                    (code, _hash(pin), title.strip()[:40] or "経営ゲーム", periods, time.time()))
    return code


def login_host(code, pin):
    with tx() as con:
        if not _match(pin, _row(con, code)["host"]):
            raise GameError("主催者の暗証番号が違います")


def join(code, team, pin):
    """新しいチーム名なら登録、既存ならPINを照合して再入室。"""
    team = " ".join(team.split())
    if not NAME_RE.fullmatch(team):
        raise GameError("チーム名は16文字以内の文字・数字・スペースにしてください")
    _check_pin(pin)
    with tx() as con:
        g = _row(con, code)
        m = con.execute("SELECT * FROM members WHERE code=? AND team=?", (code, team)).fetchone()
        if m:
            if m["cpu"] or not _match(pin, m["pin"]):
                raise GameError("このチーム名は登録済みです。暗証番号が違います")
            return team
        if g["state"]:
            raise GameError("ゲームは開始済みです。登録したチーム名と暗証番号で入ってください")
        _room(con, code)
        con.execute("INSERT INTO members VALUES(?,?,?,NULL)", (code, team, _hash(pin)))
        _bump(con, code)
    return team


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
        k = next(i for i in range(1, 99) if f"CPU{i}" not in used)
        con.execute("INSERT INTO members VALUES(?,?,NULL,?)",
                    (code, f"CPU{k}", list(E.CPU_STYLES)[(k - 1) % len(E.CPU_STYLES)]))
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
TABLES = {"games": 7, "members": 4, "subs": 5, "history": 3}


def backup(code):
    with tx() as con:
        _row(con, code)
        return json.dumps({t: [list(r) for r in con.execute(
            f"SELECT * FROM {t} WHERE code=?", (code,))] for t in TABLES}, ensure_ascii=False)


def restore(text, pin):
    try:
        data = json.loads(text)
        code, host = data["games"][0][0], data["games"][0][1]
        ok = all(len(r) == n and r[0] == code for t, n in TABLES.items() for r in data[t])
        ok = ok and len(data["games"]) == 1 and _match(pin, host)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise GameError("バックアップファイルを読み込めません") from e
    if not ok:
        raise GameError("暗証番号が違うか、ファイルが壊れています")
    with tx() as con:
        cur = con.execute("SELECT host, version FROM games WHERE code=?", (code,)).fetchone()
        if cur and not _match(pin, cur["host"]):
            raise GameError("同じコードの別ルームがあるため復元できません")
        for t, n in TABLES.items():
            con.execute(f"DELETE FROM {t} WHERE code=?", (code,))
            con.executemany(f"INSERT INTO {t} VALUES({','.join('?' * n)})", data[t])
        if cur:                             # 開いている画面に変更を気づかせる
            con.execute("UPDATE games SET version=? WHERE code=?", (cur["version"] + 1, code))
    return code
