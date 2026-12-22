"""
Instrument profiles: A10, FG5 and FG5-X. No GUI code here.

Calibration, corrections, error budget and comments belong to one instrument,
identified by type and serial number, and are never applied to another one:

* the top-level sections of the config belong to A10 with the serial number
  ``gravimeter.serial`` (any A10, with a warning, if it is not given);
* other instruments are listed in ``instruments``.

What is not given for an instrument is left as it is in the g9 project.
"""

import re
from typing import NamedTuple

import pandas as pd

from g9auto.errors import InputError, StationError
from g9auto.logger import get_logger

log = get_logger()

TYPES = ('A10', 'FG5', 'FG5-X')
SECTIONS = ('calibration', 'corrections', 'uncertainties', 'laser', 'comments_tab')

L_SERIES, WEO100, WEO200 = 'L Series', 'WEO100', 'WEO200'
PEAKS = ('ID', 'IE', 'IF', 'IG', 'IH', 'II', 'IJ')

# g9 has one model "FG5" for FG5 and FG5-X. They are told apart by the height
# of the drop (Actual Height = Factory Height + Setup Height, cm) and by the
# number of fringes per drop. The ranges enclose the known reports: about 130 cm
# and 700 fringes for FG5, about 138 cm and 1150 fringes for FG5-X. Other
# values say nothing about the type.
_ACTUAL_HEIGHT_CM = {'FG5': (128.0, 133.0), 'FG5-X': (135.5, 141.0)}
_FRINGES = {700: 'FG5', 1150: 'FG5-X'}


class ProjectInfo(NamedTuple):
    """Instrument settings read from the opened g9 project."""
    model: str
    serial: str
    laser: str
    factory_height: float
    setup_height: float


def normalize_type(value):
    key = re.sub(r'[^A-Z0-9]', '', str(value).upper())
    for name in TYPES:
        if key == name.replace('-', ''):
            return name
    raise InputError(f'instrument = {value!r}, expected one of {", ".join(TYPES)}')


def default_type(config):
    return normalize_type((config.get('gravimeter') or {}).get('type') or 'A10')


def same_serial(a, b):
    """Compare serial numbers; leading zeros are often lost in tables."""
    def key(value):
        return str(value).strip().lstrip('0').upper()
    return key(a) == key(b)


def _profiles(config):
    profiles = []
    if any(config.get(section) for section in SECTIONS):
        profiles.append({
            'type': 'A10', 'serial': (config.get('gravimeter') or {}).get('serial'),
            **{section: config.get(section) for section in SECTIONS}})
    for item in config.get('instruments') or []:
        if not item.get('type') or not item.get('serial'):
            raise InputError('config: every item of "instruments" needs type and serial')
        unknown = set(item) - {'type', 'serial', *SECTIONS}
        if unknown:
            raise InputError(f'config: unknown instrument section(s) {", ".join(sorted(unknown))}')
        profiles.append({**item, 'type': normalize_type(item['type'])})
    return profiles


def find_profile(config, instrument, serial=None):
    """
    Data of the instrument from the config, or None.

    Without a serial number the only profile of this type is taken; the caller
    must check it against the project later (see :func:`match_project`).
    """
    profiles = [p for p in _profiles(config) if p['type'] == instrument]
    if serial is None:
        return profiles[0] if len(profiles) == 1 else None
    exact = [p for p in profiles if p['serial'] and same_serial(p['serial'], serial)]
    if len(exact) > 1:
        raise InputError(f'config: {instrument} #{serial} is described more than once')
    return (exact or [p for p in profiles if not p['serial']] or [None])[0]


def station_config(config, profile):
    """Config with the sections of the given instrument (None where not given)."""
    return {**config, **{section: (profile or {}).get(section) for section in SECTIONS}}


def type_by_height(actual_height):
    for name, (low, high) in _ACTUAL_HEIGHT_CM.items():
        if low <= actual_height <= high:
            return name
    return None


def check_report_instrument(report, instrument, serial):
    """Check the instrument named in a project report; returns a list of problems."""
    model = report.get(('Instrument Data', 'Meter Type', ''))
    number = report.get(('Instrument Data', 'Meter S/N', ''))
    fringes = report.get(('Processing Results', 'Total Fringes Acquired', ''))
    problems = []
    if model != instrument.removesuffix('-X'):
        problems.append(f'report of {model}, expected {instrument}')
    if serial is not None and not same_serial(number, serial):
        problems.append(f'report of instrument #{number}, expected #{serial}')
    if instrument != 'A10' and _FRINGES.get(fringes, instrument) != instrument:
        problems.append(f'{fringes} fringes per drop are typical of {_FRINGES[fringes]},'
                        f' but the station has instrument = {instrument}')
    return problems


def _given(row, name):
    value = row.get(name)
    return value is not None and not pd.isna(value)


def _laser_settings(row, config):
    """Laser settings of the instrument with the values given for the station."""
    settings = dict(config.get('laser') or {})
    for name in ('peak', 'modulation_frequency'):
        if _given(row, f'laser_{name}'):
            settings[name] = row[f'laser_{name}']
    unknown = set(settings) - {'peaks', 'peak', 'modulation_frequency', 'wavelength'}
    if unknown:
        raise InputError(f'config: unknown laser setting(s) {", ".join(sorted(unknown))}')
    peaks = settings.get('peaks') or {}
    if set(peaks) - set(PEAKS):
        raise InputError(f'config: laser peaks must be among {", ".join(PEAKS)}')
    for value in [*peaks.values(), settings.get('wavelength')]:
        if value is not None and not 632.9 < float(value) < 633.1:
            raise InputError(f'laser wavelength {value} is not a HeNe wavelength in nm')
    if settings.get('peak') is not None:
        peak = str(settings['peak']).strip().upper()
        settings['peak'] = peak if len(peak) == 2 else 'I' + peak
        if settings['peak'] not in PEAKS:
            raise InputError(f'laser peak {peak} must be one of {", ".join(PEAKS)}')
    return settings


def _check_laser(row, laser, settings):
    if laser not in (L_SERIES, WEO100, WEO200):
        raise StationError(f'laser type {laser} is not supported')
    if laser != L_SERIES and (_given(row, 'red') or _given(row, 'blue')):
        raise StationError(f'red and blue are given, but the project has a {laser} laser')
    allowed = {L_SERIES: (), WEO100: ('peaks', 'peak', 'modulation_frequency'),
               WEO200: ('wavelength',)}[laser]
    wrong = [name for name, value in settings.items() if value and name not in allowed]
    if wrong:
        raise StationError(f'laser setting(s) {", ".join(wrong)} do not fit a {laser} laser')


def match_project(row, config, project):
    """
    Check the station against the opened project and choose the data of its
    instrument.

    Returns
    -------
    (row, config)
        The row with the values calibrated for this very instrument, and the
        config with the sections of this instrument.

    Raises
    ------
    StationError
        If the instrument of the project contradicts the station.
    """
    from g9auto.site import calibrate

    instrument = row['instrument']
    label = f'{instrument} #{project.serial}'
    if project.model != instrument.removesuffix('-X'):
        raise StationError(f'the project has instrument model {project.model}, but the station has'
                           f' instrument = {instrument}; set the column "instrument"')
    if _given(row, 'serial') and not same_serial(row['serial'], project.serial):
        raise StationError(f"the project has instrument #{project.serial},"
                           f" but the station has serial = {row['serial']}")
    if abs(project.setup_height - row['setup_height']) > 0.0051:
        raise StationError(f"setup_height = {row['setup_height']} cm, but the project has"
                           f" Setup Height = {project.setup_height} cm")
    if instrument != 'A10':
        actual = project.factory_height + project.setup_height
        by_height = type_by_height(actual)
        if by_height is None:
            log.warning(f'{label}: Actual Height {actual:.2f} cm is typical neither of FG5'
                        f' nor of FG5-X, the type is taken from the input')
        elif by_height != instrument:
            raise StationError(f'Actual Height {actual:.2f} cm is typical of {by_height},'
                               f' but the station has instrument = {instrument}')

    try:
        profile = find_profile(config, instrument, project.serial)
        config = station_config(config, profile)
        row = calibrate(row, config)
        config['laser'] = _laser_settings(row, config)
    except InputError as error:
        raise StationError(str(error)) from error
    _check_laser(row, project.laser, config['laser'])
    row['serial'] = project.serial
    for name in ('red', 'blue', 'frequency'):  # the table has no such columns
        if name not in row:                    # if no station has a calibration
            row[name] = float('nan')

    log.info(f'Instrument: {label}, laser {project.laser}')
    if profile and not profile['serial']:
        log.warning('config: gravimeter.serial is not given, the A10 data are applied'
                    f' to #{project.serial} without a check')
    kept = [text for text, missing in (
        ('laser wavelengths', project.laser == L_SERIES and not (_given(row, 'red') and _given(row, 'blue'))),
        ('laser wavelengths', project.laser == WEO100 and not config['laser'].get('peaks')),
        ('laser wavelengths', project.laser == WEO200 and not config['laser'].get('wavelength')),
        ('clock frequency', not _given(row, 'frequency')),
        ('corrections', not config['corrections']),
        ('uncertainties', not config['uncertainties']),
    ) if missing]
    if kept:
        log.warning(f'{label}: no data in the config for {", ".join(kept)};'
                    f' the values of the project are kept')
    return row, config
