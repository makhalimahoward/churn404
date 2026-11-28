"""Churn404 accounts: sign-up requests, IT Administrator approval, roles and sessions.
Standard library only. Passwords are stored as scrypt hashes, never as plain text.

The first person to create an account on a fresh database becomes the IT Administrator.
Or create one from the terminal (run once, on the bank laptop):
    python accounts.py "Farai Sibanda" farai
"""
import argparse, getpass, hashlib, pathlib, re, secrets, sqlite3, threading, time

ROLES = {"rm": "Account Relationship Manager", "marketing": "Marketing Head of Department",
         "it_admin": "IT Administrator"}
REQUESTABLE = ["rm", "marketing"]          # the public form cannot ask for IT Administrator
BRANCHES = ["Bulawayo Main", "Harare Main", "Borrowdale", "Gweru", "Mutare", "Samora Machel"]
SESSION_HOURS = 12
USERNAME = re.compile(r"^[a-z0-9._-]{3,30}$")
_FIRST_RUN_LOCK = threading.Lock()


class AccountError(Exception):
    """A message that can be shown to the person as it is."""


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, username TEXT NOT NULL UNIQUE,
        pw_hash TEXT NOT NULL, role TEXT, branch TEXT, status TEXT NOT NULL,
        requested_role TEXT, requested_branch TEXT, created_at TEXT NOT NULL,
        decided_at TEXT, decided_by TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at REAL NOT NULL)""")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(users)")]
    if "email" in cols and "username" not in cols:   # older database: keep the accounts, rename the column
        conn.execute("ALTER TABLE users RENAME COLUMN email TO username")


def _scrypt(pw, salt):
    return hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)


def hash_pw(pw):
    salt = secrets.token_bytes(16)
    return salt.hex() + "$" + _scrypt(pw, salt).hex()


def check_pw(pw, stored):
    salt_hex, digest = stored.split("$")
    return secrets.compare_digest(_scrypt(pw, bytes.fromhex(salt_hex)).hex(), digest)


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def public(row):
    return {"id": row["id"], "name": row["name"], "username": row["username"], "role": row["role"],
            "role_label": ROLES.get(row["role"] or "", ""), "branch": row["branch"],
            "status": row["status"]}


def is_first_run(conn):
    """True until the very first account exists."""
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def _new_session(conn, user_id):
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token,user_id,expires_at) VALUES (?,?,?)",
                 (token, user_id, time.time() + SESSION_HOURS * 3600))
    return token


def signup(conn, name, username, pw, requested_role, requested_branch):
    """The very first account becomes the IT Administrator and is signed in at once.
    Everyone after that waits for approval. Returns (message, token, user); token and user are None
    when the account is only a request."""
    name = (name or "").strip()[:80]
    username = (username or "").strip().lower()
    if len(name) < 2:
        raise AccountError("Enter your full name")
    if not USERNAME.match(username):
        raise AccountError("Username: 3 to 30 characters, using letters, numbers, dot, dash or underscore")
    if len(pw or "") < 8:
        raise AccountError("Use a password of at least 8 characters")
    with _FIRST_RUN_LOCK:   # two people cannot both be "first"
        first = is_first_run(conn)
        if not first:
            if requested_role not in REQUESTABLE:
                raise AccountError("Choose Relationship Manager or Marketing Head")
            if requested_branch not in BRANCHES:
                raise AccountError("Choose your branch")
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise AccountError("That username is taken. Log in instead, or pick another")
        if first:
            cur = conn.execute("""INSERT INTO users (name,username,pw_hash,role,status,created_at,decided_at,decided_by)
                                  VALUES (?,?,?,?,?,?,?,?)""",
                               (name, username, hash_pw(pw), "it_admin", "approved", _now(), _now(), "setup"))
            token = _new_session(conn, cur.lastrowid)
            row = conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
            conn.commit()   # inside the lock, so the next caller sees this account
            return "IT Administrator account created.", token, public(row)
        conn.execute("""INSERT INTO users (name,username,pw_hash,status,requested_role,requested_branch,created_at)
                        VALUES (?,?,?,?,?,?,?)""",
                     (name, username, hash_pw(pw), "pending", requested_role, requested_branch, _now()))
        conn.commit()
    return "Request sent. Your IT Administrator will approve it and set your role.", None, None


def login(conn, username, pw):
    row = conn.execute("SELECT * FROM users WHERE username=?",
                       ((username or "").strip().lower(),)).fetchone()
    if not row or not check_pw(pw or "", row["pw_hash"]):
        raise AccountError("Username or password is wrong")
    if row["status"] == "pending":
        raise AccountError("Your request is waiting for IT Administrator approval")
    if row["status"] == "rejected":
        raise AccountError("This account is not allowed to use Churn404")
    return _new_session(conn, row["id"]), public(row)


def me(conn, token):
    if not token:
        return None
    row = conn.execute("""SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id
                          WHERE s.token=? AND s.expires_at>? AND u.status='approved'""",
                       (token, time.time())).fetchone()
    return public(row) if row else None


def logout(conn, token):
    conn.execute("DELETE FROM sessions WHERE token=?", (token,))


def list_users(conn, status):
    rows = conn.execute("SELECT * FROM users WHERE status=? ORDER BY created_at", (status,)).fetchall()
    return [dict(public(r), requested_role=r["requested_role"],
                 requested_branch=r["requested_branch"], created_at=r["created_at"]) for r in rows]


def decide(conn, admin, user_id, status, role, branch):
    """Approve (with a role, and a branch for Relationship Managers) or reject one request."""
    if admin["role"] != "it_admin":
        raise AccountError("Only the IT Administrator can do this")
    if status not in ("approved", "rejected"):
        raise AccountError("Unknown decision")
    if status == "approved":
        if role not in ROLES:
            raise AccountError("Choose a role")
        if user_id == admin["id"] and role != "it_admin":
            raise AccountError("You cannot remove your own IT Administrator role")
        if role == "rm" and branch not in BRANCHES:
            raise AccountError("Choose the branch for this Relationship Manager")
        if role != "rm":
            branch = None
    else:
        role = branch = None
    cur = conn.execute("""UPDATE users SET status=?, role=?, branch=?, decided_at=?, decided_by=?
                          WHERE id=?""", (status, role, branch, _now(), admin["name"], user_id))
    if cur.rowcount == 0:
        raise AccountError("That account no longer exists")
    if status != "approved":
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))


def create_admin(conn, name, username, pw):
    username = username.strip().lower()
    if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        raise AccountError(f"{username} already has an account")
    conn.execute("""INSERT INTO users (name,username,pw_hash,role,status,created_at,decided_at,decided_by)
                    VALUES (?,?,?,?,?,?,?,?)""",
                 (name.strip(), username, hash_pw(pw), "it_admin", "approved", _now(), _now(), "setup"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Create the first IT Administrator account.")
    ap.add_argument("name")
    ap.add_argument("username")
    ap.add_argument("--db", default=str(pathlib.Path(__file__).resolve().parent / "output" / "churn404.db"))
    a = ap.parse_args()
    pw = getpass.getpass("Password (8 or more characters): ")
    if len(pw) < 8:
        raise SystemExit("Password must be at least 8 characters")
    conn = sqlite3.connect(a.db)
    conn.row_factory = sqlite3.Row
    init(conn)
    try:
        create_admin(conn, a.name, a.username, pw)
    except AccountError as e:
        raise SystemExit(str(e))
    conn.commit()
    print(f"IT Administrator created: {a.username}")
