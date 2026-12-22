"""
Calibration interpolation for g9auto.

Provides linear interpolation of laser wavelengths and Rb frequency standard
to any date within the calibration range stored in config.yaml.
"""

import datetime
from typing import Union

import numpy as np

from g9auto.errors import InputError


def interpolate_laser(config: dict, date: Union[datetime.date, str]) -> dict:
    """Interpolate ``red``, ``blue`` (nm) and ``red_ste``, ``blue_ste`` (fm)."""
    return _interpolate(config, date, "laser", ("red", "red_ste", "blue", "blue_ste"))


def interpolate_rubidium(config: dict, date: Union[datetime.date, str]) -> dict:
    """Interpolate ``frequency``, ``frequency_ste`` (MHz) and add ``frequency_hz``."""
    result = _interpolate(config, date, "rubidium", ("frequency", "frequency_ste"))
    # Convenience value in Hz for direct use with g9 app
    result["frequency_hz"] = result["frequency"] * 1e6
    return result


def interpolate(config: dict, date: Union[datetime.date, str]) -> dict:
    """
    Linearly interpolate laser and Rb calibration values for the given date.

    Parameters
    ----------
    config : dict
        Loaded YAML config (must contain a ``calibration`` section with
        ``laser`` and ``rubidium`` sub-sections).
    date : datetime.date or ISO-format string
        Target date for interpolation.

    Returns
    -------
    dict with keys:
        red           – red laser wavelength, nm
        red_ste       – interpolated std. error, fm
        blue          – blue laser wavelength, nm
        blue_ste      – interpolated std. error, fm
        frequency     – Rb frequency standard, MHz
        frequency_ste – interpolated std. error, MHz
        frequency_hz  – Rb frequency converted to Hz (for g9 app)

    Raises
    ------
    InputError (a ValueError)
        If the calibration is absent or ``date`` is outside its range.
    """
    return {**interpolate_laser(config, date), **interpolate_rubidium(config, date)}


def _interpolate(config, date, instrument, fields) -> dict:
    date = _as_date(date)
    records = (config.get("calibration") or {}).get(instrument)
    if not records:
        raise InputError(f"No {instrument} calibration in the config (calibration.{instrument})")
    records = sorted(records, key=lambda r: _as_date(r["date"]))
    dates = [_as_date(r["date"]) for r in records]
    _check_range(date, dates, instrument)

    x = np.array([d.toordinal() for d in dates], dtype=float)
    target = float(date.toordinal())
    return {
        name: float(np.interp(target, x, np.array([r[name] for r in records], dtype=float)))
        for name in fields
    }


def _as_date(value) -> datetime.date:
    return datetime.date.fromisoformat(value) if isinstance(value, str) else value


def _check_range(
    date: datetime.date,
    cal_dates: list,
    instrument: str,
) -> None:
    """Raise InputError if date is outside the calibration range."""
    lo, hi = min(cal_dates), max(cal_dates)
    if not (lo <= date <= hi):
        raise InputError(
            f"Date {date} is outside the {instrument} calibration range "
            f"[{lo}, {hi}]. Extrapolation is not supported."
        )
