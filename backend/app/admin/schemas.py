from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)


class TeamCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _.-]*$")
    rpm_limit: int = Field(default=60, ge=1, le=100_000)
    tpm_limit: int = Field(default=100_000, ge=100, le=100_000_000)
    monthly_budget_usd: float | None = Field(default=10.0, ge=0, le=1_000_000)


class TeamUpdate(BaseModel):
    rpm_limit: int | None = Field(default=None, ge=1, le=100_000)
    tpm_limit: int | None = Field(default=None, ge=100, le=100_000_000)
    status: str | None = Field(default=None, pattern=r"^(active|suspended)$")
    monthly_budget_usd: float | None = Field(default=None, ge=0, le=1_000_000)


class KeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ProviderKeyUpdate(BaseModel):
    api_key: str = Field(min_length=20, max_length=500)
