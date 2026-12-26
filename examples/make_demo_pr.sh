#!/usr/bin/env bash
# Builds a tiny git repo with a "login" pull request that has planted bugs,
# then a second push that fixes two of them and adds a new one.
# Writes the three diffs the worked example in the README uses.
set -euo pipefail
OUT="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
cd "$WORK"
git init -q -b main
git config user.email demo@example.com
git config user.name demo
mkdir -p app tests

cat > app/db.py <<'EOF'
import sqlite3


def connect(path="app.db"):
    return sqlite3.connect(path)
EOF
cat > app/users.py <<'EOF'
from app.db import connect


def get_user_by_id(user_id):
    conn = connect()
    cur = conn.execute("SELECT id, name, email FROM users WHERE id = ?", (user_id,))
    return cur.fetchone()
EOF
git add -A && git commit -qm "base: users module"
BASE=$(git rev-parse HEAD)

# ---------------------------------------------------------------- push 1
git checkout -qb feature/login
cat > app/auth.py <<'EOF'
import hashlib
import logging

from app.db import connect

log = logging.getLogger(__name__)

SECRET_KEY = "s3cr3t-signing-key-123"
MAX_ATTEMPTS = 5


def hash_password(password, salt):
    return hashlib.sha256((salt + password).encode()).hexdigest()


def find_user(username):
    conn = connect()
    cur = conn.execute(f"SELECT id, password_hash, salt, attempts FROM users WHERE name = '{username}'")
    return cur.fetchone()


def login(username, password):
    row = find_user(username)
    if row is None:
        return None
    user_id, password_hash, salt, attempts = row
    if attempts > MAX_ATTEMPTS:
        raise PermissionError("account locked")
    if hash_password(password, salt) == password_hash:
        return create_session(user_id)
    record_failed_attempt(user_id)
    return None


def record_failed_attempt(user_id):
    try:
        conn = connect()
        conn.execute("UPDATE users SET attempts = attempts + 1 WHERE id = ?", (user_id,))
        conn.commit()
    except:
        pass


def create_session(user_id):
    # TODO: sign the session token with SECRET_KEY
    return f"session-{user_id}"
EOF
cat > app/validators.py <<'EOF'
"""Input validation for the signup and login forms."""

import re

USERNAME_RE = re.compile(r"^[a-z0-9_]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.IGNORECASE)
MIN_PASSWORD_LENGTH = 12


class ValidationError(ValueError):
    """Raised when a form field is invalid."""


def validate_username(username: str) -> str:
    username = username.strip().lower()
    if not USERNAME_RE.match(username):
        raise ValidationError("Usernames are 3-32 characters: letters, digits and underscores.")
    return username


def validate_email(email: str) -> str:
    email = email.strip()
    if not EMAIL_RE.match(email):
        raise ValidationError("Enter a valid email address.")
    return email


def validate_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Passwords need at least {MIN_PASSWORD_LENGTH} characters.")
    if password.isdigit() or password.isalpha():
        raise ValidationError("Use a mix of letters and numbers or symbols.")
    return password


def validate_signup(form: dict) -> dict:
    return {
        "username": validate_username(form.get("username", "")),
        "email": validate_email(form.get("email", "")),
        "password": validate_password(form.get("password", "")),
    }
EOF
cat > app/rate_limit.py <<'EOF'
"""A small in-memory sliding-window rate limiter for the login endpoint."""

import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, max_requests: int, window_seconds: float, clock=time.monotonic):
        self.max_requests = max_requests
        self.window = window_seconds
        self.clock = clock
        self._hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = self.clock()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.max_requests:
            return False
        hits.append(now)
        return True

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)
EOF
cat > tests/test_validators.py <<'EOF'
import pytest

from app.validators import ValidationError, validate_email, validate_password, validate_username


def test_username_is_normalised():
    assert validate_username("  Fatima_01 ") == "fatima_01"


@pytest.mark.parametrize("bad", ["ab", "has space", "x" * 33, "dash-name"])
def test_bad_usernames(bad):
    with pytest.raises(ValidationError):
        validate_username(bad)


def test_email():
    assert validate_email("a@b.co") == "a@b.co"
    with pytest.raises(ValidationError):
        validate_email("not-an-email")


def test_password_rules():
    assert validate_password("correct-horse-42")
    for bad in ["short1!", "onlyletterslong", "123456789012"]:
        with pytest.raises(ValidationError):
            validate_password(bad)
EOF
cat > tests/test_rate_limit.py <<'EOF'
from app.rate_limit import RateLimiter


def test_blocks_after_limit_and_recovers():
    now = [0.0]
    rl = RateLimiter(max_requests=2, window_seconds=10, clock=lambda: now[0])
    assert rl.allow("ip") and rl.allow("ip")
    assert not rl.allow("ip")
    now[0] = 10.0
    assert rl.allow("ip")


def test_keys_are_independent():
    rl = RateLimiter(max_requests=1, window_seconds=60)
    assert rl.allow("a") and rl.allow("b")
EOF
git add -A && git commit -qm "Add login, validation and rate limiting"
C1=$(git rev-parse HEAD)

# ---------------------------------------------------------------- push 2
python3 - <<'EOF'
p = "app/auth.py"
s = open(p).read()
s = s.replace("import hashlib\nimport logging", "import hashlib\nimport hmac\nimport logging")
s = s.replace(
    """    cur = conn.execute(f"SELECT id, password_hash, salt, attempts FROM users WHERE name = '{username}'")""",
    """    cur = conn.execute(
        "SELECT id, password_hash, salt, attempts FROM users WHERE name = ?", (username,)
    )""",
)
s = s.replace(
    "    if hash_password(password, salt) == password_hash:",
    "    if hmac.compare_digest(hash_password(password, salt), password_hash):",
)
open(p, "w").write(s)
EOF
cat > app/admin.py <<'EOF'
def run_report(session, expression):
    """Evaluate a reporting expression sent by the admin dashboard."""
    if not session:
        raise PermissionError("login required")
    return eval(expression)
EOF
git add -A && git commit -qm "Address review: parameterized query, constant-time compare; add admin report"
C2=$(git rev-parse HEAD)

git diff "$BASE" "$C1" > "$OUT/push1_full.diff"
git diff "$C1" "$C2" > "$OUT/push2_incremental.diff"
git diff "$BASE" "$C2" > "$OUT/push2_full_pr.diff"
echo "Wrote diffs to $OUT"
rm -rf "$WORK"
