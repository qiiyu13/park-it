"""Tariff calculation engine.

This module provides configurable tariff calculation. Rates are not hardcoded;
they are passed as parameters, allowing the system to be configured at setup time
or changed dynamically via the admin settings.

Pricing model (per vehicle type):

* ``grace_period_minutes`` — stays at or under this are free.
* ``base_tariff`` — flat charge for the first hour ("jam pertama").
* ``hourly_rate`` — charge for each *subsequent* started hour.
* ``tariff_mode`` — ``"flat"``: one fixed fee per visit (``base_tariff``, or
  ``hourly_rate`` if that is 0); overnight surcharge and daily cap do not
  apply. ``"progressive"``: ``base_tariff`` covers the first
  ``first_block_hours``, then ``hourly_rate`` per started ``step_hours``
  (e.g. 3,000 up to 6 h, +1,000 per 2 h). ``"hourly"`` is legacy: the same
  rate per started hour (= progressive with both rates equal, 1 h blocks).
* ``grace_period_minutes`` on a rate overrides the config default (0 = no free
  period).
* ``overnight_mode`` / ``overnight_tariff`` — ``"midnight"`` adds the surcharge
  once per calendar-date boundary crossed; ``"24h"`` adds it once per full 24h
  block; ``"none"`` disables it.
* ``daily_cap`` — caps the time-based fee per 24h block (0 = no cap).
* ``lost_ticket_penalty`` — denda when the ticket is lost. With
  ``TariffConfig.lost_ticket_penalty_added`` (default) it is added to the
  time fee (Compass "TARIF + DENDA"); otherwise it is a minimum fee.

Example configuration (stored in Setting model or config file):
    {
        "vehicle_types": {
            "MOTOR": {"hourly_rate": 2000, "daily_cap": 15000},
            "MOBIL": {"hourly_rate": 5000, "daily_cap": 50000}
        },
        "grace_period_minutes": 15
    }
"""

from dataclasses import dataclass
from datetime import datetime
from math import ceil

MINUTES_PER_HOUR = 60
MINUTES_PER_DAY = 60 * 24


@dataclass
class VehicleTypeRate:
    """Rate configuration for a vehicle type."""

    hourly_rate: int  # Rupiah per started hour (subsequent hours if progressive)
    daily_cap: int  # Maximum time-based charge per 24h block (0 = no cap)
    base_tariff: int = 0  # Flat charge for the first hour
    overnight_mode: str = "none"  # "midnight" | "24h" | "none"
    overnight_tariff: int = 0  # Surcharge per night
    lost_ticket_penalty: int = 0  # Denda when the ticket is lost
    tariff_mode: str = "hourly"  # "flat" | "progressive" | legacy "hourly"
    first_block_hours: int = 1  # progressive: hours covered by base_tariff
    step_hours: int = 1  # progressive: hourly_rate charged per started block
    grace_period_minutes: int | None = None  # None = use TariffConfig default


@dataclass
class TariffConfig:
    """Complete tariff configuration."""

    vehicle_types: dict[str, VehicleTypeRate]
    grace_period_minutes: int = 15
    lost_ticket_penalty_added: bool = True  # False = denda is a minimum fee


def calculate_tariff(
    entry_time: datetime,
    exit_time: datetime,
    vehicle_type_code: str,
    config: TariffConfig,
    *,
    is_lost_ticket: bool = False,
) -> int:
    """Total fee in Rupiah (time fee + denda). See ``calculate_tariff_parts``."""
    return sum(
        calculate_tariff_parts(
            entry_time, exit_time, vehicle_type_code, config, is_lost_ticket=is_lost_ticket
        )
    )


def _time_fee(rate: VehicleTypeRate, minutes: float) -> int:
    """Time-based fee before overnight surcharge and daily cap."""
    if rate.tariff_mode == "progressive":
        first = rate.base_tariff or rate.hourly_rate
        extra = minutes - max(1, rate.first_block_hours) * MINUTES_PER_HOUR
        step = max(1, rate.step_hours) * MINUTES_PER_HOUR
        return first + (ceil(extra / step) if extra > 0 else 0) * rate.hourly_rate
    # legacy "hourly": same rate per started hour
    hours = max(1, ceil(minutes / MINUTES_PER_HOUR))
    return hours * (rate.hourly_rate or rate.base_tariff)


def _with_penalty(
    fee: int, rate: VehicleTypeRate, config: TariffConfig, is_lost_ticket: bool
) -> tuple[int, int]:
    """(time fee, denda). Applied after the cap so the denda is never eroded by
    it; minimum-fee mode reports only the top-up as denda."""
    penalty = 0
    if is_lost_ticket and rate.lost_ticket_penalty > 0:
        if config.lost_ticket_penalty_added:
            penalty = rate.lost_ticket_penalty
        else:
            penalty = max(0, rate.lost_ticket_penalty - fee)
    return fee, penalty


def calculate_tariff_parts(
    entry_time: datetime,
    exit_time: datetime,
    vehicle_type_code: str,
    config: TariffConfig,
    *,
    is_lost_ticket: bool = False,
) -> tuple[int, int]:
    """Calculate (time fee, denda) based on entry/exit time and vehicle type.

    Args:
        entry_time: When vehicle entered
        exit_time: When vehicle exited
        vehicle_type_code: Key in config.vehicle_types (e.g. "MOTOR", "MOBIL")
        config: Tariff configuration
        is_lost_ticket: Apply the lost-ticket denda and bypass grace

    Returns:
        (time fee, denda) in Rupiah; denda is 0 unless the ticket is lost

    Raises:
        ValueError: If exit precedes entry or the vehicle type is unknown
    """
    if exit_time < entry_time:
        raise ValueError("exit_time must be after entry_time")

    rate = config.vehicle_types.get(vehicle_type_code)
    if rate is None:
        raise ValueError(f"Unknown vehicle type: {vehicle_type_code}")

    duration_minutes = (exit_time - entry_time).total_seconds() / 60

    # Grace period: no charge (does not apply to lost tickets).
    grace = (
        rate.grace_period_minutes
        if rate.grace_period_minutes is not None
        else config.grace_period_minutes
    )
    if not is_lost_ticket and duration_minutes <= grace:
        return 0, 0

    if rate.tariff_mode == "flat":
        fee = rate.base_tariff or rate.hourly_rate
        # One price per visit: no overnight surcharge, no daily cap.
        return _with_penalty(fee, rate, config, is_lost_ticket)

    if rate.daily_cap > 0:
        # Each full 24 h costs at most the maximum, then the clock restarts and
        # the rest is charged from the first block again: a 30 h motor stay is
        # 7,000 + 3,000, not 2 x 7,000 (client rule, 2026-12-05).
        full_days = int(duration_minutes // MINUTES_PER_DAY)
        rest = duration_minutes - full_days * MINUTES_PER_DAY
        fee = full_days * min(_time_fee(rate, MINUTES_PER_DAY), rate.daily_cap)
        if rest > 0:
            fee += min(_time_fee(rate, rest), rate.daily_cap)
    else:
        fee = _time_fee(rate, duration_minutes)

    # Overnight surcharge.
    if rate.overnight_mode != "none" and rate.overnight_tariff > 0:
        if rate.overnight_mode == "24h":
            nights = int(duration_minutes // MINUTES_PER_DAY)
        else:  # "midnight": count calendar-date boundaries crossed
            nights = max(0, (exit_time.date() - entry_time.date()).days)
        fee += nights * rate.overnight_tariff

    return _with_penalty(fee, rate, config, is_lost_ticket)


# Default configuration for development / first-time setup
DEFAULT_TARIFF_CONFIG = TariffConfig(
    vehicle_types={
        "MOTOR": VehicleTypeRate(hourly_rate=2000, daily_cap=15000),
        "MOBIL": VehicleTypeRate(hourly_rate=5000, daily_cap=50000),
    },
    grace_period_minutes=15,
)
