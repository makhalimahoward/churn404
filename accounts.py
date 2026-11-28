"""Churn404 accounts: sign-up requests, IT Administrator approval, roles and sessions.
Standard library only. Passwords are stored as scrypt hashes, never as plain text.

First IT Administrator (run once, on the bank laptop):
    python accounts.py "Farai Sibanda" farai@bancabc.example
"""
import argparse, getpass, hashlib, pathlib, re, secrets, sqlite3, time

ROLES = {"rm": "Account Relationship Manager", "marketing": "Marketing Head of Department",
         "it_admin": "IT Administrator"}
REQUESTABLE = ["rm", "marketing"]          # the public form cannot ask for IT Administrator
BRANCHES = ["Bulawayo Main", "Harare Main", "Borrowdale", "Gweru", "Mutare", "Samora Machel"]
SESSION_HOURS = 12
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(Exception):
    """A message that can be shown to the person as it is."""


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
        pw_hash TEXT NOT NULL, role TEXT, branch TEXT, status TEXT NOT NULL,
        requested_role TEXT, requested_branch TEXT, created_at TEXT NOT NULL,
        decided_at TEXT, decided_by TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at REAL NOT NULL)""")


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
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"],
            "role_label": ROLES.get(row["role"] or "", ""), "branch": row["branch"],
            "status": row["status"]}


def signup(conn, name, email, pw, requested_role, requested_branch):
    name = (name or "").strip()[:80]
    email = (email or "").strip().lower()[:120]
    if len(name) < 2:
        raise AccountError("Enter your full name")
    if not EMAIL.match(email):
        raise AccountError("Enter a valid email address")
    if len(pw or "") < 8:
        raise AccountError("Use a password of at least 8 characters")
    if requested_role not in REQUESTABLE:
        raise AccountError("Choose Relationship Manager or Marketing Head")
    if requested_branch not in BRANCHES:
        raise AccountError("Choose your branch")
    if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
        raise AccountError("An account with this email already exists. Log in instead")
    conn.execute("""INSERT INTO users (name,email,pw_hash,status,requested_role,requested_branch,created_at)
                    VALUES (?,?,?,?,?,?,?)""",
                 (name, email, hash_pw(pw), "pending", requested_role, requested_branch, _now()))
    return "Request sent. Your IT Administrator will approve it and set your role."


def login(conn, email, pw):
    row = conn.execute("SELECT * FROM users WHERE email=?",
                       ((email or "").strip().lower(),)).fetchone()
    if not row or not check_pw(pw or "", row["pw_hash"]):
        raise AccountError("Email or password is wrong")
    if row["status"] == "pending":
        raise AccountError("Your request is waiting for IT Administrator approval")
    if row["status"] == "rejected":
        raise AccountError("This account is not allowed to use Churn404")
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token,user_id,expires_at) VALUES (?,?,?)",
                 (token, row["id"], time.time() + SESSION_HOURS * 3600))
    return token, public(row)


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


def create_admin(conn, name, email, pw):
    email = email.strip().lower()
    if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
        raise AccountError(f"{email} already has an account")
    conn.execute("""INSERT INTO users (name,email,pw_hash,role,status,created_at,decided_at,decided_by)
                    VALUES (?,?,?,?,?,?,?,?)""",
                 (name.strip(), email, hash_pw(pw), "it_admin", "approved", _now(), _now(), "setup"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Create the first IT Administrator account.")
    ap.add_argument("name")
    ap.add_argument("email")
    ap.add_argument("--db", default=str(pathlib.Path(__file__).resolve().parent / "output" / "churn404.db"))
    a = ap.parse_args()
    pw = getpass.getpass("Password (8 or more characters): ")
    if len(pw) < 8:
        raise SystemExit("Password must be at least 8 characters")
    conn = sqlite3.connect(a.db)
    conn.row_factory = sqlite3.Row
    init(conn)
    try:
        create_admin(conn, a.name, a.email, pw)
    except AccountError as e:
        raise SystemExit(str(e))
    conn.commit()
    print(f"IT Administrator created: {a.email}")
