import hashlib
from datetime import datetime, timezone

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ROLE_USER = "user"
ROLE_SUPERUSER = "superuser"

SOURCE_SCOPE_GLOBAL = "global"
SOURCE_SCOPE_USER = "user"

STATUS_NONE = "none"
STATUS_APPLIED = "applied"
STATUS_REJECTED = "rejected"
STATUS_OFFER = "offer"
VALID_STATUSES = {STATUS_NONE, STATUS_APPLIED, STATUS_REJECTED, STATUS_OFFER}


def utcnow():
    return datetime.now(timezone.utc)


def url_hash(url: str) -> str:
    """Stable identity derived from URL. Used across scraper, state, and docs."""
    return hashlib.sha256(url.strip().encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    display_name = db.Column(db.String(120), nullable=False, default="")
    role = db.Column(db.String(20), nullable=False, default=ROLE_USER)
    created_at = db.Column(db.DateTime, default=utcnow)

    # relationships
    sources = db.relationship("Source", backref="owner", lazy="dynamic",
                              foreign_keys="Source.user_id")
    states = db.relationship("PositionState", backref="user", lazy="dynamic")

    @property
    def is_superuser(self):
        return self.role == ROLE_SUPERUSER


# ---------------------------------------------------------------------------
# Source  (global sources + per-user custom sources)
# ---------------------------------------------------------------------------


class Source(db.Model):
    __tablename__ = "sources"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    base_url = db.Column(db.String(500), nullable=False)
    adapter = db.Column(db.String(60), nullable=False, default="requests+bs4")
    enabled = db.Column(db.Boolean, default=True)
    note = db.Column(db.Text, default="")
    scope = db.Column(db.String(10), nullable=False, default=SOURCE_SCOPE_GLOBAL)
    # NULL for global sources; set for user-scoped sources
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    commercial_safe = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------------------
# Position  (scraped data, immutable identity via url_hash)
# ---------------------------------------------------------------------------


class Position(db.Model):
    __tablename__ = "positions"

    id = db.Column(db.Integer, primary_key=True)
    uid = db.Column(db.String(16), unique=True, nullable=False, index=True)
    topic = db.Column(db.Text, nullable=False)
    url = db.Column(db.Text, nullable=False)
    source_id = db.Column(db.Integer, db.ForeignKey("sources.id"), nullable=True)
    source_name = db.Column(db.String(120), default="")
    deadline = db.Column(db.Date, nullable=True)
    university = db.Column(db.String(255), default="")
    country = db.Column(db.String(100), default="")
    chance = db.Column(db.Integer, default=0)
    requires = db.Column(db.Text, default="")
    remarks = db.Column(db.Text, default="")
    prof_email = db.Column(db.Text, default="")
    raw_text = db.Column(db.Text, default="")
    last_seen_at = db.Column(db.DateTime, default=utcnow)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    # relationships
    states = db.relationship("PositionState", backref="position", lazy="dynamic")
    documents = db.relationship("Document", backref="position", lazy="dynamic")

    @classmethod
    def from_scraped(cls, data: dict, source_id=None):
        uid = url_hash(data["url"])
        return cls(
            uid=uid,
            topic=data.get("topic", ""),
            url=data["url"],
            source_id=source_id,
            source_name=data.get("source", ""),
            deadline=data.get("deadline"),
            university=data.get("university", ""),
            country=data.get("country", ""),
            chance=data.get("chance", 0),
            requires=data.get("requires", ""),
            remarks=data.get("remarks", ""),
            prof_email=data.get("prof_email", ""),
            raw_text=data.get("raw_text", ""),
        )


# ---------------------------------------------------------------------------
# PositionState  (per-user state on a position: status, notes, docs, flags)
# ---------------------------------------------------------------------------


class PositionState(db.Model):
    """Per-user, per-position mutable state. Completely separate from
    the scraped Position record so re-scraping never disturbs user data."""

    __tablename__ = "position_states"
    __table_args__ = (
        db.UniqueConstraint("user_id", "position_uid", name="uq_user_position"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    position_uid = db.Column(db.String(16), db.ForeignKey("positions.uid"),
                             nullable=False, index=True)
    status = db.Column(db.String(20), default=STATUS_NONE)
    has_issue = db.Column(db.Boolean, default=False)
    is_archived = db.Column(db.Boolean, default=False)
    is_deleted = db.Column(db.Boolean, default=False)
    notes = db.Column(db.Text, default="")
    prof_email_override = db.Column(db.Text, default="")
    docs_done = db.Column(db.JSON, default=dict)
    calendar_event_id = db.Column(db.String(255), default="")
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------------------
# Document  (generated application documents)
# ---------------------------------------------------------------------------


class Document(db.Model):
    __tablename__ = "documents"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    position_uid = db.Column(db.String(16), db.ForeignKey("positions.uid"),
                             nullable=False)
    doc_type = db.Column(db.String(30), nullable=False)  # SOP, LoM, Proposal, CL
    content = db.Column(db.Text, default="")
    score = db.Column(db.Integer, default=0)
    storage_path = db.Column(db.String(500), default="")
    created_at = db.Column(db.DateTime, default=utcnow)
