"""Control Ultimate Ears speakers over Bluetooth LE and paired Bluetooth Classic."""

from __future__ import annotations

from .const import AUDIO_CONNECTED_FLAG, MANUFACTURER_ID, PowerCommand, PowerState
from .controls import Battery, Equalizer, Feature, Preset, Source, SpeakerControls, SpeakerSettings
from .device import UEBoom
from .exceptions import (
    AttError,
    CharacteristicMissingError,
    CommandError,
    ProtocolError,
    UEBoomConnectionError,
    UEBoomError,
    UnsupportedFeatureError,
)
from .legacy import LegacyControls, LegacyPreset
from .models import SpeakerModel, UEBoomAdvertisement, UEBoomState

__version__ = "0.3.0.dev1"

__all__ = [
    "AUDIO_CONNECTED_FLAG",
    "MANUFACTURER_ID",
    "AttError",
    "Battery",
    "CharacteristicMissingError",
    "CommandError",
    "Equalizer",
    "Feature",
    "LegacyControls",
    "LegacyPreset",
    "PowerCommand",
    "PowerState",
    "Preset",
    "ProtocolError",
    "Source",
    "SpeakerControls",
    "SpeakerModel",
    "SpeakerSettings",
    "UEBoom",
    "UEBoomAdvertisement",
    "UEBoomConnectionError",
    "UEBoomError",
    "UEBoomState",
    "UnsupportedFeatureError",
    "__version__",
]
