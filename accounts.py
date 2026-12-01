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
DORMANT_DAYS = 30                          # approved accounts unused this long are flagged for review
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
    if "last_login" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN last_login TEXT")
    # Audit log: append only. The triggers refuse any edit or delete, so nobody can tidy away a record.
    conn.execute("""CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, actor TEXT NOT NULL,
        action TEXT NOT NULL, target TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '',
        ip TEXT NOT NULL DEFAULT '')""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
                    BEGIN SELECT RAISE(ABORT, 'the audit log cannot be changed'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
                    BEGIN SELECT RAISE(ABORT, 'the audit log cannot be changed'); END""")


# ---- audit log ----
AUDIT_ACTIONS = {
    "login": "Signed in", "login_failed": "Failed sign-in", "logout": "Signed out",
    "signup": "Requested access", "setup": "Created IT Administrator",
    "approved": "Approved access", "rejected": "Rejected access", "role_changed": "Changed role or branch",
    "disabled": "Disabled account", "reinstated": "Reinstated account", "sessions_ended": "Ended sessions",
    "settings": "Changed a setting", "denied": "Access denied", "audit_export": "Exported audit log",
    "reveal": "Revealed name and number", "reveal_denied": "Reveal refused",
    "report_export": "Downloaded a report",
}


def audit(conn, actor, action, target="", detail="", ip=""):
    conn.execute("INSERT INTO audit_log (at,actor,action,target,detail,ip) VALUES (?,?,?,?,?,?)",
                 (_now(), str(actor or "-")[:40], action, str(target or "")[:60], str(detail or "")[:200], ip or ""))


def list_audit(conn, action="", q="", limit=200):
    sql, args = "SELECT * FROM audit_log WHERE 1=1", []
    if action:
        sql += " AND action=?"; args.append(action)
    if q:
        sql += " AND (actor LIKE ? OR target LIKE ? OR detail LIKE ?)"; args += [f"%{q}%"] * 3
    sql += " ORDER BY id DESC LIMIT ?"; args.append(max(1, min(int(limit), 5000)))
    return [dict(r, label=AUDIT_ACTIONS.get(r["action"], r["action"])) for r in conn.execute(sql, args)]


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
            "status": row["status"], "last_login": row["last_login"] if "last_login" in row.keys() else None}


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
            cur = conn.execute("""INSERT INTO users (name,username,pw_hash,role,status,created_at,decided_at,decided_by,last_login)
                                  VALUES (?,?,?,?,?,?,?,?,?)""",
                               (name, username, hash_pw(pw), "it_admin", "approved", _now(), _now(), "setup", _now()))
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
    if row["status"] == "disabled":
        raise AccountError("This account is disabled. Ask your IT Administrator")
    conn.execute("UPDATE users SET last_login=? WHERE id=?", (_now(), row["id"]))
    row = conn.execute("SELECT * FROM users WHERE id=?", (row["id"],)).fetchone()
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
    if status == "team":   # everyone who has been let in, including disabled accounts
        rows = conn.execute("SELECT * FROM users WHERE status IN ('approved','disabled') ORDER BY name").fetchall()
    else:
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
    old = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not old:
        raise AccountError("That account no longer exists")
    if old["status"] == "disabled" and status == "approved":
        status = "disabled"   # saving a new role does not quietly switch a disabled account back on
    conn.execute("""UPDATE users SET status=?, role=?, branch=?, decided_at=?, decided_by=?
                    WHERE id=?""", (status, role, branch, _now(), admin["name"], user_id))
    if status == "rejected" or (old["role"] and old["role"] != role):
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))   # new rights start at the next sign-in
    if old["status"] == "pending":
        action = status
    else:
        action = "role_changed"
    if old["status"] == "pending":
        detail = f"as {ROLES.get(role or '', '-')}" if role else f"asked for {ROLES.get(old['requested_role'] or '', '-')}"
    else:
        detail = f"{ROLES.get(old['role'] or '', '-')} -> {ROLES.get(role or '', '-')}"
    if branch:
        detail += f" ({branch})"
    if action == "role_changed" and old["role"] == role and old["branch"] == branch:
        action = None   # nothing changed, nothing to record
    return old["username"], action, detail


def set_access(conn, admin, user_id, what):
    """Disable, reinstate or end the sessions of one account. Returns the username."""
    if admin["role"] != "it_admin":
        raise AccountError("Only the IT Administrator can do this")
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or row["status"] not in ("approved", "disabled"):
        raise AccountError("That account is not on the team")
    if user_id == admin["id"] and what != "sessions_ended":
        raise AccountError("You cannot disable your own account")
    if what == "disabled":
        conn.execute("UPDATE users SET status='disabled', decided_at=?, decided_by=? WHERE id=?",
                     (_now(), admin["name"], user_id))
    elif what == "reinstated":
        conn.execute("UPDATE users SET status='approved', decided_at=?, decided_by=? WHERE id=?",
                     (_now(), admin["name"], user_id))
    elif what != "sessions_ended":
        raise AccountError("Unknown action")
    if what != "reinstated":
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    return row["username"]


def overview(conn):
    """Counts for the IT Administrator's tiles. No customer data."""
    one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    day_ago = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 86400))
    cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - DORMANT_DAYS * 86400))
    dormant = conn.execute("""SELECT * FROM users WHERE status='approved'
                              AND COALESCE(last_login, created_at) < ? ORDER BY name""", (cutoff,)).fetchall()
    online = {r[0] for r in conn.execute("SELECT DISTINCT user_id FROM sessions WHERE expires_at>?", (time.time(),))}
    return {
        "pending": one("SELECT COUNT(*) FROM users WHERE status='pending'"),
        "active": one("SELECT COUNT(*) FROM users WHERE status='approved'"),
        "disabled": one("SELECT COUNT(*) FROM users WHERE status='disabled'"),
        "admins": one("SELECT COUNT(*) FROM users WHERE status='approved' AND role='it_admin'"),
        "failed_24h": one("SELECT COUNT(*) FROM audit_log WHERE action='login_failed' AND at>=?", day_ago),
        "denied_24h": one("SELECT COUNT(*) FROM audit_log WHERE action='denied' AND at>=?", day_ago),
        "dormant": [public(r) for r in dormant],
        "online": sorted(online),
        "dormant_days": DORMANT_DAYS,
    }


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