"""Typed records. Extra fields are rejected and instances are frozen, as in quant-mind."""

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Status(StrEnum):
    PROPOSED = "PROPOSED"
    RESEARCH_QUEUED = "RESEARCH_QUEUED"
    RESEARCHED = "RESEARCHED"
    EXECUTION_QUEUED = "EXECUTION_QUEUED"
    EXECUTION_REVIEWED = "EXECUTION_REVIEWED"
    APPROVED = "APPROVED"
    LIVE = "LIVE"
    REJECTED = "REJECTED"
    RETIRED = "RETIRED"


AssetClass = Literal["equity", "etf", "rates", "credit", "fx", "commodity", "volatility", "multi_asset"]
Family = Literal[
    "momentum", "mean_reversion", "carry", "value", "quality_growth", "seasonality", "volatility",
    "event", "macro_regime", "relative_value", "positioning_flow", "other",
]


class Fingerprint(Record):
    """What makes one idea the same as another."""

    asset_class: AssetClass
    signal_family: Family
    driver: str = Field(min_length=10, max_length=300, description="Economic reason the return exists")
    instruments: list[str] = Field(min_length=1, max_length=40)
    horizon: Literal["days", "weeks", "months", "quarters"]
    direction: Literal["long", "short", "long_short"]

    @field_validator("instruments")
    @classmethod
    def _upper(cls, v: list[str]) -> list[str]:
        return sorted({t.strip().upper() for t in v})


class Trigger(Record):
    """Condition on a macro series under which an assumption still HOLDS."""

    series: str = Field(description="id from config/macro_series.yaml")
    measure: Literal["level", "chg_1d", "chg_1w", "chg_1m"] = "level"
    op: Literal[">", "<"]
    value: float
    watch: float | None = Field(default=None, description="Warn once this nearer level is crossed")

    @model_validator(mode="after")
    def _check(self):
        from pmdesk.settings import macro_series

        if self.series not in macro_series():
            raise ValueError(f"unknown macro series '{self.series}'; see config/macro_series.yaml")
        if self.watch is not None and (self.watch < self.value if self.op == ">" else self.watch > self.value):
            raise ValueError("watch must sit on the safe side of value")
        return self


class Assumption(Record):
    text: str = Field(min_length=10)
    evidence: str = Field(min_length=5)
    trigger: Trigger | None = None


class Source(Record):
    title: str
    url: str
    available_at: date = Field(description="When the source was published")


class Proposal(Record):
    title: str = Field(min_length=8, max_length=120)
    thesis: str = Field(min_length=80)
    why_now: str = Field(min_length=40)
    signal_rules: str = Field(min_length=40, description="Plain-language entry, exit and sizing rules")
    fingerprint: Fingerprint
    risks: list[str] = Field(min_length=2)
    falsifier: str = Field(min_length=20, description="What would prove the idea wrong")
    difference_from_nearest: str = Field(min_length=20)
    assumptions: list[Assumption] = Field(min_length=1)
    sources: list[Source] = Field(min_length=1)

    @model_validator(mode="after")
    def _measurable(self):
        if not any(a.trigger for a in self.assumptions):
            raise ValueError("at least one assumption needs a measurable trigger")
        return self


class Spec(Record):
    """The frozen description of a backtest. Any change produces a new hash and a new trial."""

    strategy_id: int
    hypothesis: str = Field(min_length=30)
    instruments: list[str] = Field(min_length=1, max_length=60)
    macro: list[str] = []
    benchmark: str = "SPY"
    start: date
    end: date
    params: dict[str, float | int | str | bool] = {}
    neighbours: list[dict[str, float | int | str | bool]] = []
    rebalance: Literal["on_change", "weekly", "monthly"] = "on_change"
    uses_quantmind: bool = False
    quantmind_reason: str = Field(min_length=10)

    @model_validator(mode="after")
    def _check(self):
        if self.end <= self.start:
            raise ValueError("end must be after start")
        if self.end >= date.today():
            raise ValueError("end must be before today")
        for n in self.neighbours:
            if set(n) - set(self.params):
                raise ValueError(f"neighbour {n} uses a parameter that is not in params")
        return self
