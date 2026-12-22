"""
Site parameter preparation for g9auto.

CSV rows and site YAML files use the same field names. In YAML they may be
placed at the top level or inside ``site:``; the coefficients a, b, ua, ub,
covab may also be grouped in ``gradient_params:``. Old names are accepted as
aliases (see ``ALIASES``).

Everything that can be checked without g9 is checked here, so that wrong input
is reported before the g9 window is opened.

Calibration (red / blue / frequency):
  • given in the row → used as-is;
  • otherwise interpolated for ``date`` from the calibration of the instrument
    of this row (see :mod:`g9auto.instruments`);
  • no calibration of this instrument → absent, the project value is kept.

The gradient itself is resolved in :mod:`g9auto.params`.
"""

import datetime
import math
from functools import lru_cache
from pathlib import Path
from typing import Union

import pandas as pd

from g9auto.calibration import interpolate_laser, interpolate_rubidium
from g9auto.errors import InputError
from g9auto.instruments import default_type, find_profile, normalize_type, station_config
from g9auto.heights import check_height, h_eff_from_plate, plate_from_h_eff

# Field name -> old names. The first name that has a value wins.
ALIASES = {
    "site": ("name", "station_name", "station"),
    "code": ("point",),
    "vgg": ("gradient",),
    "vgg_ste": ("gradient_ste",),
}

_REQUIRED = ("fg5_file", "site", "code", "latitude", "longitude", "elevation", "setup_height")
_NUMBERS = (
    "latitude", "longitude", "elevation", "setup_height", "transfer_height",
    "h_eff", "h_eff_plate", "polar_x", "polar_y", "red", "blue", "frequency",
    "vgg", "vgg_ste", "a", "b", "ua", "ub", "covab", "grad_h1", "grad_h2",
    "laser_modulation_frequency",
)
_HEIGHT_TOLERANCE_CM = 0.01


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def prepare_rows(rows, config: dict, source_base_dir: Union[str, Path, None] = None):
    """
    Prepare several rows without stopping at the first bad one.

    Returns
    -------
    (list of dict, list of (str, str))
        Prepared rows, and ``(station, reason)`` for every rejected row.
    """
    prepared, rejected = [], []
    for row in rows:
        try:
            prepared.append(prepare_site(row, config, source_base_dir=source_base_dir))
        except InputError as error:
            rejected.append((_label(row), str(error)))
    return prepared, rejected


def prepare_dataframe(
    df: pd.DataFrame, config: dict, source_base_dir: Union[str, Path, None] = None
) -> pd.DataFrame:
    """
    Prepare a complete DataFrame of sites for ``run_app``.

    Raises InputError listing every bad row; use :func:`prepare_rows` to
    continue with the good ones.
    """
    rows, rejected = prepare_rows((row for _, row in df.iterrows()), config, source_base_dir)
    if rejected:
        raise InputError("; ".join(f"{station}: {reason}" for station, reason in rejected))
    return pd.DataFrame(rows)


def prepare_site(
    row: Union[dict, pd.Series],
    config: dict,
    source_base_dir: Union[str, Path, None] = None,
) -> dict:
    """
    Resolve all parameters for a single project row.

    Parameters
    ----------
    row : dict or pd.Series
        A CSV row or the contents of a site YAML file
        (see ``data/site_template.yaml``).
    config : dict
        Loaded config.yaml.

    Returns
    -------
    dict
        Flat dict with all keys needed by ``run_app``. Values that were not
        given are absent.

    Raises
    ------
    InputError
        If a value is missing, malformed or implausible.
    """
    flat = _flatten(row)

    missing = [name for name in _REQUIRED if name not in flat]
    if missing:
        raise InputError(f"missing required field(s): {', '.join(missing)}")
    for name in _NUMBERS:
        if name in flat:
            flat[name] = _as_number(name, flat[name])
    flat["site"] = str(flat["site"]).strip()
    flat["code"] = str(flat["code"]).strip()

    flat["fg5_file"] = _resolve_fg5_path(flat["fg5_file"], source_base_dir)
    if not Path(flat["fg5_file"]).is_file():
        raise InputError(f"project file not found: {flat['fg5_file']}")
    if "date" in flat:
        flat["date"] = _normalize_date(flat["date"])

    _link_heights(flat)
    _set_instrument(flat, config)
    profile = find_profile(config, flat["instrument"], flat.get("serial"))
    flat = calibrate(flat, station_config(config, profile))
    _fill_polar_motion(flat)
    return flat


# ---------------------------------------------------------------------------
# Steps of prepare_site
# ---------------------------------------------------------------------------

def _flatten(row) -> dict:
    """Return a flat dict with canonical names and without empty values."""
    data = dict(row)
    flat = {}
    nested = data.pop("site") if isinstance(data.get("site"), dict) else {}
    for source in (nested, data):
        for key, value in source.items():
            if key == "gradient_params":
                for name, number in (value or {}).items():
                    if _notna(number):
                        flat[{"h1": "grad_h1", "h2": "grad_h2"}.get(name, name)] = number
            elif _notna(value):
                flat[key] = value
    for name, aliases in ALIASES.items():
        for alias in aliases:
            value = flat.pop(alias, None)
            if value is not None:
                flat.setdefault(name, value)
    return flat


def _set_instrument(flat: dict, config: dict) -> None:
    """Instrument type of the station, or the default one of the config."""
    flat["instrument"] = (normalize_type(flat["instrument"]) if "instrument" in flat
                          else default_type(config))
    if "serial" in flat:
        flat["serial"] = str(flat["serial"]).strip()


def _link_heights(flat: dict) -> None:
    """Check the heights and derive h_eff from h_eff_plate or vice versa."""
    for name in ("setup_height", "h_eff", "h_eff_plate", "transfer_height"):
        if name in flat:
            check_height(name, flat[name])
    setup = flat["setup_height"]
    if "h_eff" in flat and "h_eff_plate" in flat:
        expected = flat["h_eff_plate"] + setup
        if abs(flat["h_eff"] - expected) > _HEIGHT_TOLERANCE_CM:
            raise InputError(
                f"h_eff = {flat['h_eff']} cm contradicts h_eff_plate + setup_height"
                f" = {expected:.3f} cm"
            )
    elif "h_eff" in flat:
        flat["h_eff_plate"] = round(plate_from_h_eff(flat["h_eff"], setup), 6)
    elif "h_eff_plate" in flat:
        flat["h_eff"] = round(h_eff_from_plate(flat["h_eff_plate"], setup), 6)


def calibrate(row, config: dict):
    """
    Fill the laser and clock values that are not given in the row.

    ``config`` holds the calibration of the instrument of this row (see
    :func:`g9auto.instruments.station_config`). Values without calibration
    stay absent: g9auto then keeps the values of the project. Values filled by
    an earlier call are replaced. Returns a new row.
    """
    row = row.copy()
    given = [name for name in ("red", "blue", "frequency")
             if name in row and _notna(row[name]) and name not in _interpolated(row)]
    for name in _interpolated(row):
        row[name] = math.nan

    calibration = config.get("calibration") or {}
    need_laser = bool(calibration.get("laser")) and not {"red", "blue"} <= set(given)
    need_clock = bool(calibration.get("rubidium")) and "frequency" not in given
    if (need_laser or need_clock) and not ("date" in row and _notna(row["date"])):
        raise InputError("date is required to interpolate the calibration")
    values = {}
    if need_laser:
        laser = interpolate_laser(config, row["date"])
        values.update(red=laser["red"], blue=laser["blue"])
    if need_clock:
        values["frequency"] = interpolate_rubidium(config, row["date"])["frequency_hz"]
    filled = [name for name in values if name not in given]
    for name in filled:
        row[name] = values[name]
    row["interpolated"] = " ".join(filled)

    for name in ("red", "blue"):
        if name in row and _notna(row[name]) and not 632.9 < row[name] < 633.1:
            raise InputError(f"{name} = {row[name]} is not a HeNe wavelength in nm")
    if "frequency" in row and _notna(row["frequency"]) and not 9.99e6 < row["frequency"] < 10.01e6:
        raise InputError(f"frequency = {row['frequency']} is not a 10 MHz clock value in Hz")
    return row


def _interpolated(row) -> list:
    names = row["interpolated"] if "interpolated" in row else ""
    return names.split() if isinstance(names, str) else []


def _fill_polar_motion(flat: dict) -> None:
    """Take missing pole coordinates from the IERS table."""
    if "polar_x" in flat and "polar_y" in flat:
        return
    if "date" not in flat:
        raise InputError("date is required to compute polar_x and polar_y")
    x, y = _polar_motion_for_date(flat["date"])
    flat.setdefault("polar_x", x)
    flat.setdefault("polar_y", y)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _label(row) -> str:
    flat = _flatten(row)
    parts = [str(flat[name]) for name in ("site", "code") if name in flat]
    return " ".join(parts) or str(flat.get("fg5_file", "(unnamed row)"))


def _as_number(name: str, value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise InputError(f"{name} = {value!r} is not a number") from None
    if not math.isfinite(number):
        raise InputError(f"{name} = {value!r} is not a finite number")
    return number


def _normalize_date(value) -> datetime.date:
    """Convert date-like values to ``datetime.date``."""
    if isinstance(value, datetime.datetime):  # pd.Timestamp included
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value).strip())
    except ValueError:
        raise InputError(f"date = {value!r} is not in the form YYYY-MM-DD") from None


@lru_cache(maxsize=1)
def _get_iers_table():
    from astropy.utils import iers
    return iers.IERS_Auto.open()


def _polar_motion_for_date(date: datetime.date) -> tuple[float, float]:
    """Return (polar_x, polar_y) in arcseconds from the IERS table."""
    from astropy.time import Time

    try:
        x, y = _get_iers_table().pm_xy(Time(pd.Timestamp(date).to_datetime64()))
        return float(x.value), float(y.value)
    except (OSError, IndexError, TypeError, ValueError) as error:
        raise InputError(
            f"no IERS polar motion for {date} ({error}); give polar_x and polar_y"
        ) from error


def _notna(value) -> bool:
    """Return True if a cell has a value (not None, NaN, NaT or blank text)."""
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (dict, list)):
        return bool(value)
    return not pd.isna(value)


def _resolve_fg5_path(path_value, source_base_dir: Union[str, Path, None]) -> str:
    """Return absolute path for FG5 project file."""
    p = Path(str(path_value).strip())
    if p.is_absolute():
        return str(p)

    # Try as-is first (relative to current working directory), because inputs
    # may already include a folder prefix like "example/...".
    as_is = p.resolve()
    if as_is.exists():
        return str(as_is)

    # Then try relative to source file directory (site yaml / batch csv location).
    if source_base_dir:
        return str((Path(source_base_dir) / p).resolve())

    return str(as_is)
