"""Control Ultimate Ears BOOM speakers over Bluetooth LE."""

from __future__ import annotations

from .const import AUDIO_CONNECTED_FLAG, MANUFACTURER_ID, PowerCommand, PowerState
from .device import UEBoom
from .exceptions import (
    AttError,
    CharacteristicMissingError,
    ProtocolError,
    UEBoomConnectionError,
    UEBoomError,
)
from .models import SpeakerModel, UEBoomAdvertisement, UEBoomState

__version__ = "0.2.0"

__all__ = [
    "AUDIO_CONNECTED_FLAG",
    "MANUFACTURER_ID",
    "AttError",
    "CharacteristicMissingError",
    "PowerCommand",
    "PowerState",
    "ProtocolError",
    "SpeakerModel",
    "UEBoom",
    "UEBoomAdvertisement",
    "UEBoomConnectionError",
    "UEBoomError",
    "UEBoomState",
    "__version__",
]
