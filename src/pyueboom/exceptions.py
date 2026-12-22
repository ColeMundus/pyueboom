"""Exceptions raised by pyueboom."""

from __future__ import annotations


class UEBoomError(Exception):
    """Base class for all pyueboom errors."""


class UEBoomConnectionError(UEBoomError):
    """The speaker could not be reached over Bluetooth."""


class CharacteristicMissingError(UEBoomError):
    """The speaker does not expose a required GATT characteristic."""


class AttError(UEBoomError):
    """The speaker answered an ATT request with an error response."""

    def __init__(self, request_opcode: int, handle: int, error_code: int) -> None:
        super().__init__(
            f"ATT error 0x{error_code:02x} for request 0x{request_opcode:02x} "
            f"on handle 0x{handle:04x}"
        )
        self.request_opcode = request_opcode
        self.handle = handle
        self.error_code = error_code


class ProtocolError(UEBoomError):
    """The speaker returned an invalid or unexpected message."""


class UnsupportedFeatureError(UEBoomError):
    """This speaker does not advertise the requested operation."""


class CommandError(UEBoomError):
    """The speaker refused a command."""

    def __init__(self, feature: int, function: int, code: int) -> None:
        super().__init__(f"Speaker rejected {feature:#04x}/{function} with error {code:#04x}")
        self.feature = feature
        self.function = function
        self.code = code
