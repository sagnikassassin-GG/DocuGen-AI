"""Session credentials and transaction-local ownership."""

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from backend.config import settings
from backend.db import engine

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
hasher = PasswordHasher()
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(32))
COOKIE = "nexus_refresh"
CSRF = "nexus_csrf"
PATH = "/api/v1/auth"
ISSUER = "nexus-local"
AUDIENCE = "nexus-workspace"
MAX_AGE = 7 * 86400
bearer = HTTPBearer(auto_error=False)
_attempts: dict[str, deque] = {}
_lock = threading.Lock()


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    email: EmailStr
    password: SecretStr = Field(min_length=8, max_length=256)


class Access(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 900
    email: str


@dataclass
class Principal:
    owner: UUID
    session: UUID
    conn: Connection


def denied():
    return HTTPException(
        401, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"}
    )


def throttle(request):
    now = time.monotonic()
    key = request.client.host if request.client else "local"
    with _lock:
        bucket = _attempts.setdefault(key, deque())
        while bucket and bucket[0] <= now - 60:
            bucket.popleft()
        if len(bucket) >= 20:
            raise HTTPException(
                429, "Try again in one minute", headers={"Retry-After": "60"}
            )
        bucket.append(now)


def scope(conn, owner):
    conn.execute(
        text("SELECT set_config('nexus.owner', :owner, true)"), {"owner": str(owner)}
    )


def claims(token):
    try:
        data = jwt.decode(
            token,
            settings().jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["exp", "iat", "sub", "sid"]},
        )
        return UUID(data["sub"]), UUID(data["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
        raise denied() from None


def private(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if credentials is None:
        raise denied()
    owner, sid = claims(credentials.credentials)
    with engine().begin() as conn:
        scope(conn, owner)
        if not conn.scalar(
            text("""SELECT 1 FROM sessions WHERE id=:sid AND owner_id=:owner
                AND revoked_at IS NULL AND expires_at > now() FOR SHARE"""),
            {"sid": sid, "owner": owner},
        ):
            raise denied()
        yield Principal(owner, sid, conn)


def origin(request, required=False):
    supplied = request.headers.get("origin")
    if (required or supplied is not None) and supplied != settings().app_origin:
        raise HTTPException(403, "Unrecognized browser origin")


def csrf_value(raw):
    return hmac.digest(
        settings().jwt_secret.get_secret_value().encode(), raw.encode(), "sha256"
    ).hex()


def issue(conn, owner, sid, email, response):
    now = datetime.now(UTC)
    raw = f"{owner}.{sid}.{secrets.token_urlsafe(32)}"
    conn.execute(
        text(
            "INSERT INTO refresh_tokens(owner_id,session_id,digest) VALUES (:owner,:sid,:digest)"
        ),
        {
            "owner": owner,
            "sid": sid,
            "digest": hashlib.sha256(raw.encode()).hexdigest(),
        },
    )
    response.set_cookie(
        COOKIE, raw, max_age=MAX_AGE, httponly=True, samesite="strict", path=PATH
    )
    response.set_cookie(
        CSRF, csrf_value(raw), max_age=MAX_AGE, samesite="strict", path="/"
    )
    response.headers["Cache-Control"] = "no-store"
    access = jwt.encode(
        {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": str(owner),
            "sid": str(sid),
            "iat": now,
            "exp": now + timedelta(minutes=15),
        },
        settings().jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    return Access(access_token=access, email=email)


def new_session(conn, owner, email, response):
    sid = uuid4()
    conn.execute(
        text("""INSERT INTO sessions(owner_id,id,expires_at)
        VALUES (:owner,:sid,now() + interval '7 days')"""),
        {"sid": sid, "owner": owner},
    )
    return issue(conn, owner, sid, email, response)


@router.post("/register", status_code=201)
def register(body: Credentials, request: Request, response: Response) -> Access:
    origin(request)
    throttle(request)
    email = str(body.email).casefold()
    owner = uuid4()
    encoded = hasher.hash(body.password.get_secret_value())
    try:
        with engine().begin() as conn:
            scope(conn, owner)
            conn.execute(
                text(
                    "INSERT INTO users(id,normalized_email,password_hash) VALUES (:owner,:email,:encoded)"
                ),
                {"owner": owner, "email": email, "encoded": encoded},
            )
            return new_session(conn, owner, email, response)
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise HTTPException(409, "Account already registered") from None
        raise


@router.post("/login")
def login(body: Credentials, request: Request, response: Response) -> Access:
    origin(request)
    throttle(request)
    email = str(body.email).casefold()
    with engine().begin() as conn:
        row = conn.execute(
            text("SELECT * FROM public.login_record(:email)"), {"email": email}
        ).one_or_none()
        try:
            hasher.verify(
                row.password_hash if row else DUMMY_HASH,
                body.password.get_secret_value(),
            )
        except VerifyMismatchError:
            raise denied() from None
        if row is None:
            raise denied()
        scope(conn, row.id)
        return new_session(conn, row.id, email, response)


def cookie_session(request, response, logout=False):
    origin(request, required=True)
    raw = request.cookies.get(COOKIE, "")
    if not raw or len(raw) > 180 or not raw.isascii():
        raise denied()
    supplied = request.headers.get("X-CSRF-Token", "")
    if not supplied.isascii() or not hmac.compare_digest(supplied, csrf_value(raw)):
        raise HTTPException(403, "Invalid CSRF token")
    try:
        owner, sid, _ = raw.split(".")
        owner, sid = UUID(owner), UUID(sid)
    except ValueError:
        raise denied() from None
    params = {
        "owner": owner,
        "sid": sid,
        "digest": hashlib.sha256(raw.encode()).hexdigest(),
    }
    with engine().begin() as conn:
        scope(conn, owner)
        # Serialize a whole family, including simultaneous use of two token generations.
        active = conn.scalar(
            text("""SELECT 1 FROM sessions WHERE owner_id=:owner AND id=:sid
            AND revoked_at IS NULL AND expires_at > now() FOR UPDATE"""),
            params,
        )
        if not active:
            raise denied()
        token = conn.execute(
            text("""SELECT used_at FROM refresh_tokens WHERE
            owner_id=:owner AND session_id=:sid AND digest=:digest"""),
            params,
        ).one_or_none()
        if token is None:
            raise denied()
        replay = token.used_at is not None
        if logout or replay:
            conn.execute(
                text(
                    "UPDATE sessions SET revoked_at=now() WHERE id=:sid AND owner_id=:owner"
                ),
                params,
            )
        else:
            conn.execute(
                text("UPDATE refresh_tokens SET used_at=now() WHERE digest=:digest"),
                params,
            )
            email = conn.scalar(
                text("SELECT normalized_email FROM users WHERE id=:owner"), params
            )
            return issue(conn, owner, sid, email, response)
    # Commit revocation before returning an error on replay.
    if replay:
        raise denied()
    response.delete_cookie(COOKIE, path=PATH, samesite="strict", httponly=True)
    response.delete_cookie(CSRF, path="/", samesite="strict")
    response.headers["Cache-Control"] = "no-store"


@router.post("/refresh")
def refresh(request: Request, response: Response) -> Access:
    return cookie_session(request, response)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response):
    cookie_session(request, response, logout=True)
