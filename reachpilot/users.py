"""Who may come in: accounts, passwords and sessions, in a file of their own. What a user has searched and written is not here, see space.py.

A password is kept as a hash that takes a computer a quarter of a second to try. The key in the browser's cookie is kept as a hash too, so whoever
steals this file can log in nowhere. There is no mail to reset a password with: every user gets a recovery code once, and whoever runs the app can
make a new one with  python -m reachpilot.users reset anna@example.org"""

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

COST = 2**15  # scrypt: 32 MB and about a quarter of a second for one try, three rounds as OWASP asks for
IDLE, LONGEST = 14 * 86400, 60 * 86400  # a session ends when it was not used, and at the latest after two months
SHORTEST = 10
FEW, WINDOW = 5, 15 * 60  # wrong passwords for one address from one computer in a quarter of an hour
MANY = {"mail": 40, "from": 60, "new": 20}  # the same over all computers, over all addresses, and new accounts from one computer
USUAL = set(
    """passwort password passwort1 passwort12 passwort123 password1 password12 password123 1234567890 12345678910 123456789012 0123456789 qwertzuiop
    qwertyuiop hallohallo iloveyou123 ichliebedich schatz12345 geheim1234 geheim12345 abcdefghij aaaaaaaaaa 1111111111 0000000000 1q2w3e4r5t
    reachpilot reachpilot1 reachpilot123 willkommen willkommen1 willkommen123 changeme123 administrator""".split()
)
_TABLES = """
CREATE TABLE IF NOT EXISTS user (id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password TEXT NOT NULL,
  recovery TEXT NOT NULL, owner INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS one_owner ON user (owner) WHERE owner = 1;
CREATE TABLE IF NOT EXISTS session (key TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES user (id) ON DELETE CASCADE, created REAL NOT NULL,
  seen REAL NOT NULL, agent TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS session_user ON session (user_id);
CREATE TABLE IF NOT EXISTS miss (what TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS miss_what ON miss (what, at);
"""


class Refused(ValueError):
    """The reason is written for the user."""


class TooOften(Refused):
    pass


@dataclass(frozen=True)
class User:
    id: str
    email: str
    name: str
    owner: bool = False  # the first account: it has the searches from before there were accounts, and the mailbox from .env


_working = threading.BoundedSemaphore(4)  # a crowd at the door must not take all memory


def _scrypt(password: str, salt: bytes, cost: int) -> bytes:
    with _working:
        return hashlib.scrypt(password.encode(), salt=salt, n=cost, r=8, p=3, maxmem=256 * cost * 8, dklen=32)


def hashed(password: str) -> str:
    salt = secrets.token_bytes(16)
    return "$".join(("scrypt", str(COST), base64.b64encode(salt).decode(), base64.b64encode(_scrypt(password, salt, COST)).decode()))


def fits(password: str, kept: str) -> bool:
    _, cost, salt, key = kept.split("$")
    return hmac.compare_digest(_scrypt(password, base64.b64decode(salt), int(cost)), base64.b64decode(key))


def _digest(secret: str) -> str:
    """For long random keys a quick hash is enough: nobody can try them all."""
    return hashlib.sha256(secret.encode()).hexdigest()


def _plain(code: str) -> str:
    return re.sub(r"[^A-Z2-7]", "", code.upper())


def new_code() -> str:
    raw = base64.b32encode(secrets.token_bytes(15)).decode()
    return "-".join(raw[i : i + 4] for i in range(0, 24, 4))


def good_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 200 or not re.fullmatch(r"[^\s@<>\"',;:\\]+@[^\s@<>\"',;:\\]+\.[^\s@<>\"',;:\\.]{2,}", email):
        raise Refused("Das ist keine gültige E-Mail-Adresse.")
    return email


def check_password(password: str, email: str = "", name: str = "") -> None:
    low = password.lower()
    if len(password) < SHORTEST:
        raise Refused(f"Das Passwort braucht mindestens {SHORTEST} Zeichen.")
    if len(password) > 200:
        raise Refused("Das Passwort ist zu lang.")
    mine = [w for w in (email.split("@")[0], email, "".join(name.lower().split())) if len(w) > 3]
    if low in USUAL or len(set(low)) < 5 or any(low.strip("0123456789!?. ") == w for w in mine):
        raise Refused("Dieses Passwort ist leicht zu erraten. Nimm zum Beispiel vier Wörter, die nichts miteinander zu tun haben.")


class Users:
    def __init__(self, folder: Path, now: Callable[[], float] = time.time) -> None:
        self.folder, self.now = folder, now
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)  # other accounts on this computer have no business here
        file = folder / "accounts.db"
        self._db = sqlite3.connect(file, check_same_thread=False, isolation_level=None, timeout=15)
        self._db.executescript("PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=15000; PRAGMA secure_delete=ON;" + _TABLES)
        os.chmod(file, 0o600)
        self._lock = threading.RLock()
        self._fresh: dict[str, tuple[float, User]] = {}  # every picture on a page asks who is there
        self._nobody = hashed(secrets.token_hex(16))

    def _all(self, sql: str, *values) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, values).fetchall()

    def _one(self, sql: str, *values) -> tuple | None:
        return next(iter(self._all(sql, *values)), None)

    # --- too many tries -----------------------------------------------------------------------------------------------------------------------
    def _misses(self, what: str, window: float = WINDOW) -> int:
        return self._one("SELECT count(*) FROM miss WHERE what = ? AND at > ?", what, self.now() - window)[0]

    def _miss(self, *whats: str) -> None:
        self._all("DELETE FROM miss WHERE at < ?", self.now() - 86400)
        for what in whats:
            self._all("INSERT INTO miss VALUES (?, ?)", what, self.now())

    def _stop_guessing(self, email: str, sender: str) -> tuple[str, str, str]:
        both, mail, place = f"both:{email}|{sender}", f"mail:{email}", f"from:{sender}"
        if self._misses(both) >= FEW or self._misses(mail) >= MANY["mail"] or self._misses(place) >= MANY["from"]:
            raise TooOften("Zu viele Versuche. Bitte warte 15 Minuten.")
        return both, mail, place

    # --- accounts -----------------------------------------------------------------------------------------------------------------------------
    def many(self) -> int:
        return self._one("SELECT count(*) FROM user")[0]

    def exists(self, user: User) -> bool:
        return self._one("SELECT 1 FROM user WHERE id = ?", user.id) is not None

    def everybody(self) -> list[User]:
        return [User(i, e, n, bool(o)) for i, e, n, o in self._all("SELECT id, email, name, owner FROM user ORDER BY created")]

    def register(self, email: str, name: str, password: str, sender: str = "") -> tuple[User, str]:
        """The new user and the recovery code, which is shown this once."""
        email, name = good_email(email), " ".join(name.split())[:80]
        if not name:
            raise Refused("Bitte gib deinen Namen an.")
        check_password(password, email, name)
        if self._misses(f"new:{sender}", 3600) >= MANY["new"]:
            raise TooOften("Von hier wurden gerade viele Konten angelegt. Bitte versuch es später noch einmal.")
        self._miss(f"new:{sender}")
        code, kept, number = new_code(), hashed(password), secrets.token_hex(16)
        with self._lock:
            owner = self.many() == 0
            try:
                values = (number, email, name, kept, _digest(_plain(code)), int(owner), self.now())
                self._all("INSERT INTO user VALUES (?, ?, ?, ?, ?, ?, ?)", *values)
            except sqlite3.IntegrityError as e:
                raise Refused("Zu dieser E-Mail-Adresse gibt es schon ein Konto. Du kannst dich einloggen.") from e
        return User(number, email, name, owner), code

    def login(self, email: str, password: str, sender: str = "") -> User:
        """The same answer and the same time whether the address or the password is wrong."""
        email = email.strip().lower()[:200]
        keys = self._stop_guessing(email, sender)
        row = self._one("SELECT id, email, name, owner, password FROM user WHERE email = ?", email)
        right = fits(password[:200], row[4] if row else self._nobody)
        if not row or not right:
            self._miss(*keys)
            raise Refused("E-Mail-Adresse oder Passwort stimmt nicht.")
        self._all("DELETE FROM miss WHERE what = ?", keys[0])
        return User(row[0], row[1], row[2], bool(row[3]))

    def recover(self, email: str, code: str, password: str, sender: str = "") -> tuple[User, str]:
        """A new password for the recovery code. The code is used up, all sessions end, and there is a new code."""
        email = email.strip().lower()[:200]
        keys = self._stop_guessing(email, sender)
        row = self._one("SELECT id, email, name, owner, recovery FROM user WHERE email = ?", email)
        if not hmac.compare_digest(_digest(_plain(code[:100])), row[4] if row else _digest(secrets.token_hex())) or not row:
            self._miss(*keys)
            raise Refused("E-Mail-Adresse oder Wiederherstellungs-Code stimmt nicht.")
        user = User(row[0], row[1], row[2], bool(row[3]))
        self.set_password(user, password)
        return user, self.fresh_code(user)

    def fresh_code(self, user: User) -> str:
        code = new_code()
        self._all("UPDATE user SET recovery = ? WHERE id = ?", _digest(_plain(code)), user.id)
        return code

    def confirm(self, user: User, password: str, sender: str = "") -> None:
        """Before anything that cannot be undone."""
        self.login(user.email, password, sender)

    def set_password(self, user: User, password: str) -> None:
        check_password(password, user.email, user.name)
        self._all("UPDATE user SET password = ? WHERE id = ?", hashed(password), user.id)
        self.end_all(user)

    def remove(self, user: User) -> None:
        self._all("DELETE FROM user WHERE id = ?", user.id)
        self._forget(user)

    # --- sessions -----------------------------------------------------------------------------------------------------------------------------
    def begin(self, user: User, agent: str = "") -> str:
        """The key for the cookie. It exists only there."""
        key, now = secrets.token_urlsafe(32), self.now()
        self._all("DELETE FROM session WHERE seen < ? OR created < ?", now - IDLE, now - LONGEST)
        self._all("INSERT INTO session VALUES (?, ?, ?, ?, ?)", _digest(key), user.id, now, now, agent[:200])
        return key

    def who(self, key: str) -> User | None:
        if not key or len(key) > 100:
            return None
        digest, now = _digest(key), self.now()
        known = self._fresh.get(digest)
        if known and now - known[0] < 20:
            return known[1]
        ask = "SELECT u.id, u.email, u.name, u.owner, s.seen FROM session s JOIN user u ON u.id = s.user_id "
        ask += "WHERE s.key = ? AND s.seen > ? AND s.created > ?"
        with self._lock:  # nobody may be remembered who was thrown out in this moment
            row = self._one(ask, digest, now - IDLE, now - LONGEST)
            if not row:
                self._fresh.pop(digest, None)
                return None
            if now - row[4] > 3600:
                self._all("UPDATE session SET seen = ? WHERE key = ?", now, digest)
            user = User(row[0], row[1], row[2], bool(row[3]))
            if len(self._fresh) > 5000:
                self._fresh.clear()
            self._fresh[digest] = (now, user)
        return user

    def end(self, key: str) -> None:
        with self._lock:
            self._all("DELETE FROM session WHERE key = ?", _digest(key))
            self._fresh.pop(_digest(key), None)

    def end_all(self, user: User, but: str = "") -> None:
        with self._lock:
            self._all("DELETE FROM session WHERE user_id = ? AND key != ?", user.id, _digest(but))
            self._forget(user)

    def _forget(self, user: User) -> None:
        with self._lock:
            self._fresh = {k: v for k, v in self._fresh.items() if v[1].id != user.id}

    def sessions(self, user: User) -> int:
        return self._one("SELECT count(*) FROM session WHERE user_id = ? AND seen > ?", user.id, self.now() - IDLE)[0]

    def close(self) -> None:
        with self._lock:
            self._db.close()


def main(args: list[str]) -> int:
    from reachpilot.settings import get_settings
    from reachpilot.space import accounts_folder

    users = Users(accounts_folder(get_settings()))
    if args == ["list"]:
        for u in users.everybody():
            print(u.email, "(owner)" if u.owner else "")
        return 0
    if len(args) > 2 and args[0] == "add":  # also the first account, where the app runs behind a proxy or in a container
        from getpass import getpass

        try:
            user, code = users.register(args[1], " ".join(args[2:]), getpass("Password: "))
        except Refused as e:
            print(e)
            return 1
        print(f"Created {user.email}. Recovery code, shown only now: {code}")
        return 0
    found = next((u for u in users.everybody() if len(args) == 2 and args[0] == "reset" and u.email == args[1].strip().lower()), None)
    if not found:
        print("python -m reachpilot.users list | add <email> <name> | reset <email>")
        return 1
    print(f"New recovery code for {found.email}: {users.fresh_code(found)}\nEnter it at /recover together with a new password.")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
