"""Errors raised by rust-hotspot."""


class HotspotError(Exception):
    """Base error for anything this package refuses to do."""


class PortError(HotspotError):
    """The transpiler cannot port this code. The message says why."""


class VerifyError(HotspotError):
    """Verification could not run, or a switch-on was refused."""


class RegistryError(HotspotError):
    """The toggle registry file is missing or malformed."""
