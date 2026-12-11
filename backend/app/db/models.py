import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

# Money is stored as integer MICRO-dollars: 1 USD = 1_000_000 micros.
# Integers never have floating-point rounding errors.


# ---------------- Teams & API keys ----------------
class Team(TimestampMixin, Base):
    __tablename__ = "teams"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | suspended
    rpm_limit: Mapped[int] = mapped_column(Integer, default=60)  # requests per minute
    tpm_limit: Mapped[int] = mapped_column(Integer, default=100_000)  # tokens per minute

    api_keys: Mapped[list["ApiKey"]] = relationship(back_populates="team")
    budget: Mapped["TeamBudget | None"] = relationship(back_populates="team")


class ApiKey(TimestampMixin, Base):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    key_prefix: Mapped[str] = mapped_column(String(16))  # e.g. "mf_live_Ab3d" - safe to show
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256, never the raw key
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | revoked
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    team: Mapped[Team] = relationship(back_populates="api_keys")


class TeamBudget(TimestampMixin, Base):
    __tablename__ = "team_budgets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id"), unique=True)
    period: Mapped[str] = mapped_column(String(10), default="monthly")
    limit_micros: Mapped[int] = mapped_column(BigInteger)
    alert_threshold_pct: Mapped[int] = mapped_column(Integer, default=80)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    team: Mapped[Team] = relationship(back_populates="budget")


# ---------------- Providers & models ----------------
class Provider(TimestampMixin, Base):
    __tablename__ = "providers"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(30), unique=True)  # openai | anthropic | ollama | fake
    base_url: Mapped[str] = mapped_column(String(255))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class ProviderCredential(TimestampMixin, Base):
    __tablename__ = "provider_credentials"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    provider_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("providers.id"), index=True)
    encrypted_key: Mapped[str] = mapped_column(Text)  # encrypted at rest, never plain text
    key_hint: Mapped[str] = mapped_column(String(10))  # last 4 chars, e.g. "...a9F2"
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ModelDeployment(TimestampMixin, Base):
    """One concrete model at one provider, e.g. 'ollama-llama3.2'."""

    __tablename__ = "model_deployments"
    __table_args__ = (UniqueConstraint("provider_id", "provider_model"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True)  # our internal name
    provider_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("providers.id"))
    provider_model: Mapped[str] = mapped_column(String(100))  # name the provider's API expects
    max_context_tokens: Mapped[int] = mapped_column(Integer, default=8192)
    timeout_ms: Mapped[int] = mapped_column(Integer, default=30_000)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    provider: Mapped[Provider] = relationship()


class ModelPricing(TimestampMixin, Base):
    """Price history: a new row when prices change, so old requests keep their old cost."""

    __tablename__ = "model_pricing"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    deployment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_deployments.id"), index=True
    )
    input_per_mtok_micros: Mapped[int] = mapped_column(BigInteger)  # cost per 1M input tokens
    output_per_mtok_micros: Mapped[int] = mapped_column(BigInteger)  # cost per 1M output tokens
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------- Routing ----------------
class RoutingPolicy(TimestampMixin, Base):
    """What a client asks for (alias like 'default' or 'smart') and how to route it."""

    __tablename__ = "routing_policies"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    alias: Mapped[str] = mapped_column(String(50), unique=True)
    strategy: Mapped[str] = mapped_column(String(20), default="priority")  # priority | weighted | cost
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    total_deadline_ms: Mapped[int] = mapped_column(Integer, default=60_000)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    targets: Mapped[list["RoutingPolicyTarget"]] = relationship(
        back_populates="policy", order_by="RoutingPolicyTarget.order_index"
    )


class RoutingPolicyTarget(Base):
    """Ordered fallback chain: order_index 0 is tried first, then 1, then 2..."""

    __tablename__ = "routing_policy_targets"
    __table_args__ = (UniqueConstraint("policy_id", "deployment_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("routing_policies.id"))
    deployment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_deployments.id"))
    order_index: Mapped[int] = mapped_column(Integer)
    weight: Mapped[int] = mapped_column(Integer, default=1)

    policy: Mapped[RoutingPolicy] = relationship(back_populates="targets")
    deployment: Mapped[ModelDeployment] = relationship()


# ---------------- Request logging (NO prompt/response text, on purpose) ----------------
class RequestLog(Base):
    __tablename__ = "request_logs"
    __table_args__ = (Index("ix_request_logs_team_created", "team_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id"))
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("api_keys.id"))
    requested_model: Mapped[str] = mapped_column(String(100))
    final_deployment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_deployments.id")
    )
    status: Mapped[str] = mapped_column(String(20))  # success | error | rejected
    http_status: Mapped[int] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(50))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_micros: Mapped[int] = mapped_column(BigInteger, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    attempts: Mapped[list["RequestAttempt"]] = relationship(
        back_populates="request_log", cascade="all, delete-orphan"
    )


class RequestAttempt(Base):
    """One row per provider call - this is how we audit fallbacks and duplicate charges."""

    __tablename__ = "request_attempts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    request_log_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("request_logs.id", ondelete="CASCADE"), index=True
    )
    deployment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_deployments.id"))
    attempt_no: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(20))  # success | error
    error_class: Mapped[str | None] = mapped_column(String(50))
    upstream_status: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    request_log: Mapped[RequestLog] = relationship(back_populates="attempts")


# ---------------- Admin dashboard users + audit trail ----------------
class AdminUser(TimestampMixin, Base):
    __tablename__ = "admin_users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))  # bcrypt, never the password
    role: Mapped[str] = mapped_column(String(20), default="admin")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(TimestampMixin, Base):
    """Who changed what in the admin dashboard (never contains secrets)."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    admin_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("admin_users.id"), index=True)
    action: Mapped[str] = mapped_column(String(50))  # e.g. team.create, key.revoke
    entity: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[str | None] = mapped_column(Text)  # short human-readable summary
