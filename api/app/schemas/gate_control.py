"""Gate control schemas for manual open/close."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

# Every manual open is audited: a real reason (not blank, not a placeholder) is required.
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class GateControlRequest(BaseModel):
    """Request to manually open a gate."""

    reason: Reason


class GateCloseRequest(BaseModel):
    """Request to close a gate (DUAL relay mode only)."""

    reason: str = Field(default="operator", max_length=200)


# "Buka Palang Tanpa Karcis" reasons (client spec 16-12-2026): fixed list, no free
# text. Lost tickets go through the lost-ticket flow (fine recorded), never here.
ManualOpenReason = Literal[
    "Los Palang (Kondisi Ramai)",
    "Tamu Manajemen / VIP / Dinas",
    "Kendaraan Darurat",
    "Uji Palang (Teknisi)",
]


class ManualOpenRequest(BaseModel):
    """Supervisor-authorised open without a ticket, from the POS."""

    username: str = Field(..., max_length=50)
    password: str = Field(..., max_length=128)
    reason: ManualOpenReason


class GateControlResponse(BaseModel):
    """Response from a gate control operation."""

    success: bool
    message: str
    gate_id: str
    command_id: str | None = None
