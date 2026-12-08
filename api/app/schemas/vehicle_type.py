"""Vehicle type Pydantic schemas."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def fold_hourly(data: Any) -> Any:
    """Legacy "hourly" (same rate per started hour) -> progressive, same price.

    hours x P equals P for the first hour + P per further hour, so both rates
    become P = hourly_rate (or base_tariff when that is 0) with 1 h blocks.
    """
    if isinstance(data, dict) and data.get("tariff_mode") == "hourly":
        per_hour = data.get("hourly_rate") or data.get("base_tariff") or 0
        data = {
            **data,
            "tariff_mode": "progressive",
            "base_tariff": per_hour,
            "hourly_rate": per_hour,
            "first_block_hours": 1,
            "step_hours": 1,
        }
    return data


class VehicleTypeBase(BaseModel):
    """Base vehicle type fields."""

    name: str = Field(..., min_length=1, max_length=50)
    code: str = Field(..., min_length=1, max_length=10)
    base_tariff: int = Field(default=0, ge=0)
    hourly_rate: int = Field(default=0, ge=0)
    max_daily_cap: int = Field(default=0, ge=0)
    lost_ticket_penalty: int = Field(default=0, ge=0)
    overnight_mode: str = Field(default="none", max_length=20)
    overnight_tariff: int = Field(default=0, ge=0)
    tariff_mode: Literal["flat", "hourly", "progressive"] = "flat"
    first_block_hours: int = Field(default=1, ge=1, le=24)
    step_hours: int = Field(default=1, ge=1, le=24)
    grace_period_minutes: int = Field(default=15, ge=0, le=1440)
    member_monthly_fee: int = Field(default=0, ge=0)


class VehicleTypeCreate(VehicleTypeBase):
    """Create vehicle type request."""

    _fold = model_validator(mode="before")(fold_hourly)


class VehicleTypeUpdate(BaseModel):
    """Update vehicle type request (all fields optional)."""

    name: str | None = Field(None, min_length=1, max_length=50)
    code: str | None = Field(None, min_length=1, max_length=10)
    base_tariff: int | None = Field(None, ge=0)
    hourly_rate: int | None = Field(None, ge=0)
    max_daily_cap: int | None = Field(None, ge=0)
    lost_ticket_penalty: int | None = Field(None, ge=0)
    overnight_mode: str | None = Field(None, max_length=20)
    overnight_tariff: int | None = Field(None, ge=0)
    tariff_mode: Literal["flat", "hourly", "progressive"] | None = None
    first_block_hours: int | None = Field(None, ge=1, le=24)
    step_hours: int | None = Field(None, ge=1, le=24)
    grace_period_minutes: int | None = Field(None, ge=0, le=1440)
    member_monthly_fee: int | None = Field(None, ge=0)

    _fold = model_validator(mode="before")(fold_hourly)


class VehicleTypeResponse(VehicleTypeBase):
    """Vehicle type response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
