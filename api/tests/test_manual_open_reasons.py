"""Buka Palang Tanpa Karcis: only the four agreed reasons (no free text, no lost ticket)."""

import pytest
from pydantic import ValidationError

from api.app.schemas.gate_control import ManualOpenRequest

OK = ["Los Palang (Kondisi Ramai)", "Tamu Manajemen / VIP / Dinas", "Kendaraan Darurat",
      "Uji Palang (Teknisi)"]


@pytest.mark.parametrize("reason", OK)
def test_agreed_reasons_accepted(reason):
    assert ManualOpenRequest(username="sup", password="x", reason=reason).reason == reason


@pytest.mark.parametrize("reason", ["Tiket hilang", "uji", "", "Los palang"])
def test_other_reasons_rejected(reason):
    with pytest.raises(ValidationError):
        ManualOpenRequest(username="sup", password="x", reason=reason)
