"""Tables. No passwords and no card details are stored. Session tokens are kept only as SHA-256 hashes."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


def aware(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str | None] = mapped_column(String(320), unique=True, index=True)   # only when the provider verified it
    name: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    credits: Mapped[int] = mapped_column(Integer, default=0)
    free_granted: Mapped[bool] = mapped_column(Boolean, default=False)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    paddle_customer_id: Mapped[str | None] = mapped_column(String(64), index=True)
    sub_id: Mapped[str | None] = mapped_column(String(64), index=True)
    sub_status: Mapped[str] = mapped_column(String(20), default="none")
    sub_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sub_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sub_cancel_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))      # cancelled, but running until this day
    # the one checkout that was opened and not finished: it is used again, so that nobody pays twice
    checkout_txn: Mapped[str | None] = mapped_column(String(64))
    checkout_url: Mapped[str | None] = mapped_column(String(1000))
    checkout_plan: Mapped[str | None] = mapped_column(String(10))
    checkout_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleting_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))        # a deletion that has begun: the apps are closed to it


class Identity(Base):
    __tablename__ = "identities"
    __table_args__ = (UniqueConstraint("provider", "subject"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320))
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginRequest(Base):
    """One sign-in attempt in the browser: where to return afterwards, and the provider round trip."""
    __tablename__ = "login_requests"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    next_url: Mapped[str] = mapped_column(String(500))
    lang: Mapped[str | None] = mapped_column(String(5))        # the language of the sign-in page, for what is said when signing in does not work
    provider: Mapped[str | None] = mapped_column(String(20))
    oauth_state_hash: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    provider_verifier: Mapped[str | None] = mapped_column(String(128))
    binding_hash: Mapped[str] = mapped_column(String(64))       # ties the attempt to the browser that started it
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class WebSession(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    user_agent: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FreeGrant(Base):
    __tablename__ = "free_grants"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(32), unique=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PastGrant(Base):
    """After an account is deleted: that this sign-in had its free credits. Only a keyed hash; nobody can read the sign-in from it."""
    __tablename__ = "past_grants"
    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ClosedAccount(Base):
    """After an account is deleted: its number and the numbers at Paddle, so that a payment that comes in late is stopped and not
    booked to somebody else. No name, no address."""
    __tablename__ = "closed_accounts"
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    paddle_customer_id: Mapped[str | None] = mapped_column(String(64), index=True)
    sub_id: Mapped[str | None] = mapped_column(String(64), index=True)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Ledger(Base):
    """Every credit change and every counted action (subscribers' actions are recorded with delta 0)."""
    __tablename__ = "ledger"
    __table_args__ = (UniqueConstraint("user_id", "request_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    delta: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(20))          # free_grant | action | subscription_use | refund | void | admin
    app: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str | None] = mapped_column(String(120))
    request_id: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def make_engine(url: str):
    kw = {"future": True}
    if url.startswith("sqlite"):
        kw["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            from sqlalchemy.pool import StaticPool
            kw["poolclass"] = StaticPool
    engine = create_engine(url, **kw)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk(dbapi, _):  # noqa: ANN001
            dbapi.execute("PRAGMA foreign_keys=ON")
            dbapi.execute("PRAGMA secure_delete=ON")         # what is deleted is overwritten in the file too
    Base.metadata.create_all(engine)
    add_missing_columns(engine)
    return engine


def add_missing_columns(engine) -> list[str]:
    """A database made by an earlier version gets the new columns (all of them may be empty). Nothing is changed or removed."""
    from sqlalchemy import inspect, text
    done, look = [], inspect(engine)
    for table in Base.metadata.sorted_tables:
        have = {c["name"] for c in look.get_columns(table.name)}
        for col in table.columns:
            if col.name not in have:
                if not col.nullable:
                    raise RuntimeError(f"{table.name}.{col.name} cannot be added to an existing database.")
                with engine.begin() as con:
                    con.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col.type.compile(engine.dialect)}'))
                done.append(f"{table.name}.{col.name}")
    return done


def make_sessionmaker(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)
