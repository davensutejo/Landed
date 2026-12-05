"""Accounts for 'sign in to save'. Stdlib only (sqlite3, hashlib.scrypt), no new dependencies.

Guests use the whole product with their settings kept in the browser. An account adds:
settings that follow the seller across devices, and saved products. Personal data is
minimal (email, password hash, the seller's own numbers) and DELETE /api/me erases it all.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from landed.markets import EU_COUNTRIES
from landed import engine, profile as pm
from landed import platforms as platforms_mod

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("LANDED_DB", ROOT / "db" / "landed.sqlite3"))
COOKIE = "landed_session"
SESSION_DAYS = 30
MAX_PRODUCTS = 50
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")

router = APIRouter(prefix="/api")


@contextmanager
def db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout = 10000")
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init() -> None:
    with db() as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = NORMAL")
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
              id INTEGER PRIMARY KEY,
              email TEXT NOT NULL UNIQUE,
              pw_salt BLOB NOT NULL,
              pw_hash BLOB NOT NULL,
              consent_at REAL NOT NULL,
              created_at REAL NOT NULL,
              profile TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS sessions (
              token_hash TEXT PRIMARY KEY,
              user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              expires_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS products (
              id INTEGER PRIMARY KEY,
              user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              name TEXT NOT NULL,
              data TEXT NOT NULL,
              created_at REAL NOT NULL
            );
            """
        )


# ------------------------------------------------------------------ passwords / sessions
def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _start_session(con: sqlite3.Connection, user_id: int, response: Response, request: Request) -> None:
    now = time.time()
    con.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    token = secrets.token_urlsafe(32)
    con.execute(
        "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES (?,?,?)",
        (_token_hash(token), user_id, now + SESSION_DAYS * 86400),
    )
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=secure, path="/")


def current_user(request: Request) -> sqlite3.Row | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with db() as con:
        return con.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
            (_token_hash(token), time.time()),
        ).fetchone()


def require_user(request: Request) -> sqlite3.Row:
    user = current_user(request)
    if user is None:
        raise HTTPException(401, "Sign in required")
    return user


# ------------------------------------------------------------------ models
class Credentials(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=8, max_length=200)
    consent: bool = False

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("invalid email")
        return v


class Profile(BaseModel):
    """What onboarding learned about the seller. Everything optional; ranges are sanity bounds."""

    category: str | None = None
    niche: str | None = None
    market: str | None = Field(default=None, pattern=r"^(" + "|".join([*EU_COUNTRIES, "US"]) + r")$")
    platform: str | None = None
    parcel: str | None = None
    cost_band: str | None = None
    worries: list[str] | None = Field(default=None, max_length=6)
    target_margin: float | None = Field(default=None, ge=0.01, le=0.7)
    fee_rate: float | None = Field(default=None, ge=0, le=0.5)
    freight_cny_per_kg: float | None = Field(default=None, gt=0, le=500)
    return_rate: float | None = Field(default=None, ge=0, le=0.5)
    fx: float | None = Field(default=None, gt=0, le=100)
    ad_rate: float | None = Field(default=None, ge=0, le=0.5)
    payout_rate: float | None = Field(default=None, ge=0, le=0.09)
    fulfilment_fee: float | None = Field(default=None, ge=0, le=100)

    @field_validator("category")
    @classmethod
    def _category(cls, v):
        if v is not None and v not in pm.CATEGORIES:
            raise ValueError("unknown category")
        return v

    @field_validator("niche")
    @classmethod
    def _niche(cls, v):
        if v is not None and v not in pm.NICHES:
            raise ValueError("unknown niche")
        return v

    @field_validator("platform")
    @classmethod
    def _platform(cls, v):
        if v is not None and "platform" not in pm.clean({"platform": v}):
            raise ValueError("unknown platform")
        return v

    @field_validator("parcel")
    @classmethod
    def _parcel(cls, v):
        if v is not None and v not in pm.PARCELS:
            raise ValueError("unknown parcel type")
        return v

    @field_validator("cost_band")
    @classmethod
    def _band(cls, v):
        if v is not None and v not in pm.COST_BANDS:
            raise ValueError("unknown cost band")
        return v

    @field_validator("worries")
    @classmethod
    def _worries(cls, v):
        if v is not None and any(w not in pm.WORRIES for w in v):
            raise ValueError("unknown worry")
        return v

    def clean(self) -> dict:
        return pm.clean({k: v for k, v in self.model_dump().items() if v is not None})


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    data: dict


def _validate_product_data(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False)
    if len(raw) > 20_000:
        raise HTTPException(413, "Product data too large")
    return raw


# ------------------------------------------------------------------ guards
MAX_TRACKED_IPS = 4096
_attempts: dict[str, list[float]] = {}


def client_ip(request: Request) -> str:
    """The caller's IP, for rate limiting.

    X-Forwarded-For is a list the client can pre-fill with anything; each proxy appends the
    address it saw. Only the entries added by our own proxies are trustworthy, so with
    TRUSTED_PROXY_HOPS=n we take the n-th entry from the right. With 0 (no proxy in front)
    the header is ignored and the socket address is used.
    """
    socket_ip = request.client.host if request.client else "?"
    try:
        hops = int(os.environ.get("TRUSTED_PROXY_HOPS", "0"))
    except ValueError:
        hops = 0
    if hops <= 0:
        return socket_ip
    chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    return chain[-hops] if len(chain) >= hops else socket_ip


def _prune_attempts(now: float, window: int) -> None:
    stale = [k for k, ts in _attempts.items() if not ts or now - ts[-1] >= window]
    for k in stale:
        del _attempts[k]
    if len(_attempts) > MAX_TRACKED_IPS:
        for k in sorted(_attempts, key=lambda ip: _attempts[ip][-1])[: len(_attempts) - MAX_TRACKED_IPS]:
            del _attempts[k]


def _throttle(request: Request, limit: int = 30, window: int = 600) -> None:
    ip = client_ip(request)
    now = time.time()
    if len(_attempts) >= MAX_TRACKED_IPS:
        _prune_attempts(now, window)
    hits = [t for t in _attempts.get(ip, []) if now - t < window]
    if len(hits) >= limit:
        _attempts[ip] = hits
        raise HTTPException(429, "Too many attempts. Please wait a few minutes.")
    hits.append(now)
    _attempts[ip] = hits


def _public(user: sqlite3.Row) -> dict:
    return {"email": user["email"], "profile": json.loads(user["profile"] or "{}")}


# ------------------------------------------------------------------ routes
@router.post("/auth/register")
def register(body: Credentials, request: Request, response: Response):
    _throttle(request)
    if not body.consent:
        raise HTTPException(422, "Consent to the privacy notice is required")
    salt = secrets.token_bytes(16)
    now = time.time()
    with db() as con:
        try:
            cur = con.execute(
                "INSERT INTO users(email, pw_salt, pw_hash, consent_at, created_at) VALUES (?,?,?,?,?)",
                (body.email, salt, _hash(body.password, salt), now, now),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "This email is already registered")
        _start_session(con, cur.lastrowid, response, request)
        user = con.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _public(user)


@router.post("/auth/login")
def login(body: Credentials, request: Request, response: Response):
    _throttle(request)
    with db() as con:
        user = con.execute("SELECT * FROM users WHERE email = ?", (body.email,)).fetchone()
        # Always hash, so a wrong email and a wrong password take the same time.
        salt = user["pw_salt"] if user else b"\0" * 16
        ok = hmac.compare_digest(_hash(body.password, salt), user["pw_hash"] if user else b"\0" * 32)
        if not (user and ok):
            raise HTTPException(401, "Wrong email or password")
        _start_session(con, user["id"], response, request)
    return _public(user)


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        with db() as con:
            con.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    user = current_user(request)
    return {"user": _public(user) if user else None}


@router.put("/profile")
def save_profile(body: Profile, request: Request):
    user = require_user(request)
    with db() as con:
        con.execute("UPDATE users SET profile = ? WHERE id = ?", (json.dumps(body.clean(), ensure_ascii=False), user["id"]))
    return {"profile": body.clean()}


@router.get("/products")
def list_products(request: Request):
    user = require_user(request)
    with db() as con:
        rows = con.execute("SELECT * FROM products WHERE user_id = ? ORDER BY created_at DESC", (user["id"],)).fetchall()
    return {"products": [{"id": r["id"], "name": r["name"], "data": json.loads(r["data"]), "created_at": r["created_at"]} for r in rows]}


@router.post("/products")
def add_product(body: ProductIn, request: Request):
    user = require_user(request)
    raw = _validate_product_data(body.data)
    with db() as con:
        n = con.execute("SELECT COUNT(*) FROM products WHERE user_id = ?", (user["id"],)).fetchone()[0]
        if n >= MAX_PRODUCTS:
            raise HTTPException(422, f"You can save up to {MAX_PRODUCTS} products")
        cur = con.execute(
            "INSERT INTO products(user_id, name, data, created_at) VALUES (?,?,?,?)",
            (user["id"], body.name.strip(), raw, time.time()),
        )
    return {"id": cur.lastrowid}


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    data: dict


@router.put("/products/{product_id}")
def update_product(product_id: int, body: ProductUpdate, request: Request):
    """Replace a saved product's data (re-baseline to today's price, or keep a new market price)."""
    user = require_user(request)
    raw = _validate_product_data(body.data)
    with db() as con:
        cur = con.execute(
            "UPDATE products SET data = ?, name = COALESCE(?, name) WHERE id = ? AND user_id = ?",
            (raw, body.name.strip() if body.name else None, product_id, user["id"]),
        )
    if cur.rowcount == 0:
        raise HTTPException(404, "No such product")
    return {"ok": True}


def calc_of(data: dict, profile: dict) -> dict:
    """The /api/calc body a saved product was priced with. Products saved before `calc` was stored
    are rebuilt from their inputs and overrides the way the page builds it (see payload() in main.js)."""
    if isinstance(data.get("calc"), dict):
        return data["calc"]
    p = {**(data.get("inputs") if isinstance(data.get("inputs"), dict) else {}),
         **(data.get("overrides") if isinstance(data.get("overrides"), dict) else {})}
    if p.get("market") == "US":
        p["item_categories"] = 1
        if not p.get("hs_code"):
            p["indicative"] = True
    else:
        p.pop("indicative", None)
        p.pop("hs_assumed", None)
    if not p.get("hs_code"):
        p.pop("hs_code", None)
    plat = profile.get("platform")
    if p.get("fee_rate") is None and plat and p.get("market") in platforms_mod.available_markets(plat):
        p["platform"] = plat
    if profile.get("category"):
        p["fee_category"] = profile["category"]
    return p


@router.get("/products/review")
def review_products(request: Request):
    """Every saved product re-priced against today's rates, with what changed since it was saved."""
    user = require_user(request)
    profile = json.loads(user["profile"] or "{}")
    with db() as con:
        rows = con.execute("SELECT * FROM products WHERE user_id = ? ORDER BY created_at DESC", (user["id"],)).fetchall()
    out = []
    for r in rows:
        try:
            data = json.loads(r["data"])
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        check = data.get("check") if isinstance(data.get("check"), dict) else {}
        try:  # one malformed product must never break the review of the others
            calc = calc_of(data, profile)
            rev = engine.review_saved(calc, data.get("baseline") if isinstance(data.get("baseline"), dict) else None,
                                      check.get("price"))
        except Exception as e:  # noqa: BLE001
            calc, rev = None, {"status": "error", "error": type(e).__name__}
        out.append({"id": r["id"], "name": r["name"], "calc": calc if isinstance(calc, dict) else None, **rev})
    return {"reviews": out}


@router.delete("/products/{product_id}")
def delete_product(product_id: int, request: Request):
    user = require_user(request)
    with db() as con:
        con.execute("DELETE FROM products WHERE id = ? AND user_id = ?", (product_id, user["id"]))
    return {"ok": True}


@router.delete("/me")
def delete_account(request: Request, response: Response):
    """Erase the account, its sessions, profile and saved products (PIPL: right to deletion)."""
    user = require_user(request)
    with db() as con:
        con.execute("DELETE FROM users WHERE id = ?", (user["id"],))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}
