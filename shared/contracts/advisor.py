"""Advisor API contract (Step 1.4).

Imported by the advisor service AND the backend, so both sides agree on shapes.
Money convention: every rupee field ends with `_inr` (Decimal -> JSON string).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

# ---------- public: frontend -> advisor /chat ----------


class HistoryItem(BaseModel):
    role: Literal["user", "assistant"] = Field(description="Who wrote the turn. Only 'user' and 'assistant' are accepted.")
    content: str = Field(max_length=1500, description="Text of the turn, at most 1500 characters.")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500, description="The user's question, 1 to 500 characters.")
    history: list[HistoryItem] = Field(
        default_factory=list,
        max_length=6,
        description="OPTIONAL previous turns, oldest first, for follow-up questions. Defaults to an empty list; "
                    "at most 6 items; each item's content is at most 1500 characters. Treated as untrusted user text.",
    )
    stream: bool = Field(default=True, description="true (default): reply as server-sent events. false: reply as one JSON body (ChatResponse).")


class Source(BaseModel):
    index: int  # matches the [1], [2] markers in the answer
    title: str
    source_url: str
    section: str = ""
    as_of: str  # YYYY-MM-DD, shown to the user
    snippet: str


class ChatResponse(BaseModel):  # used when stream=false
    answer: str = Field(description="The full answer text. May contain [1], [2] markers that refer to `sources[].index`.")
    sources: list[Source] = Field(description="Knowledge passages the answer may cite. Empty for refusals and for answers based only on the user's own numbers.")
    used_tools: list[str] = Field(description="Names of the verified backend tools whose results were given to the model (for example check_affordability).")
    refused: bool = Field(default=False, description="true when the question was refused or answered with a fixed message.")


class ChatError(BaseModel):
    detail: str = Field(description="Human-readable reason, for example 'Advisor LLM is not configured'.")


class Health(BaseModel):
    status: str = Field(description="'ok' when the process is up.")
    provider: str = Field(description="Selected LLM provider: gemini, ollama or claude.")
    llm_configured: bool = Field(description="false when the selected provider needs an API key that is not set; /chat then returns 503.")


# ---------- payloads of the server-sent events sent by POST /chat when stream=true ----------
# Wire format of every event:   event: <name>\ndata: <one-line JSON>\n\n
# Order: zero or more `token`, then `sources`, then `done`. A failure mid-stream sends a single `error` instead.
class TokenEvent(BaseModel):
    text: str = Field(description="Next piece of the answer. Append the pieces in order to build the answer.")


class SourcesEvent(BaseModel):
    sources: list[Source] = Field(description="Passages the answer may cite; same shape as ChatResponse.sources.")


class DoneEvent(BaseModel):
    refused: bool = Field(description="true when the question was refused or answered with a fixed message.")
    used_tools: list[str] = Field(description="Verified backend tools used for this answer.")
    reason: str | None = Field(default=None, description="Only when refused by the input guard: empty, too_long, injection, other_user or stock_tip.")


class ErrorEvent(BaseModel):
    message: str = Field(description="Safe, generic message (no internal details). The stream ends after this event.")


# ---------- internal: advisor -> backend tool endpoints ----------
Period = Literal["this_month", "last_month", "last_30_days", "last_90_days"]


class CategorySpend(BaseModel):
    category: str
    total_inr: Decimal
    share_pct: float


class SpendingSummary(BaseModel):
    period: Period
    start: date
    end: date
    total_spend_inr: Decimal
    total_income_inr: Decimal
    by_category: list[CategorySpend]


class ForecastSummary(BaseModel):
    horizon_days: int = 30
    predicted_spend_inr: Decimal
    predicted_income_inr: Decimal
    predicted_surplus_inr: Decimal
    low_confidence: bool  # True when < 60 days of history (Step 4.2)


class AffordabilityRequest(BaseModel):
    amount_inr: Decimal = Field(gt=0, lt=Decimal("1000000000"))


class AffordabilityResult(BaseModel):
    amount_inr: Decimal
    verdict: Literal["comfortable", "tight", "not_recommended"]
    free_cash_inr: Decimal  # forecast surplus minus goal commitments
    goal_commitments_inr: Decimal
    remaining_after_purchase_inr: Decimal
    low_confidence: bool


class GoalItem(BaseModel):
    name: str
    target_inr: Decimal
    saved_inr: Decimal
    target_date: date
    required_monthly_inr: Decimal
    progress_pct: float
    on_track: bool


class GoalStatus(BaseModel):
    goals: list[GoalItem]


class ChatLogRequest(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=6000)
    sources: list[Source] = Field(default_factory=list)