"""Exceptions raised by g9auto."""


class G9AutoError(Exception):
    """Base class of g9auto errors."""


class InputError(G9AutoError, ValueError):
    """Input data (site YAML/CSV, config) is missing, malformed or implausible."""


class ReportError(G9AutoError, ValueError):
    """A g9 report cannot be read reliably."""


class StationError(G9AutoError):
    """A station cannot be processed; the remaining stations still can."""


class GuiError(G9AutoError):
    """The g9 window is not in the expected state."""
