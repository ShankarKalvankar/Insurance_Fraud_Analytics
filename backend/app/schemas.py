from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str


class SettingsIn(BaseModel):
    hybrid_ml_weight: float | None = Field(None, ge=0, le=1)
    risk_high_hybrid: float | None = Field(None, ge=0, le=100)
    risk_medium_hybrid: float | None = Field(None, ge=0, le=100)


class AckIn(BaseModel):
    comment: str | None = Field(None, max_length=500)


class Page(BaseModel):
    items: list[dict]
    total: int
    page: int
    page_size: int
    pages: int
