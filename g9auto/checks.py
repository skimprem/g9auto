"""
Checks of g9 reports against the requested parameters. No GUI code here.

Every function returns a list of human-readable problems; an empty list means
that the check passed.
"""

import os
from typing import NamedTuple

from g9auto.errors import ReportError
from g9auto.instruments import check_report_instrument
from g9auto.loader import (
    COMMENTS, CORRECTIONS, INSTRUMENT, PROJECT_TITLE, RESULTS, STATION, UGAL, UNCERTAINTIES,
    read_project, read_set,
)

# set.txt column -> correction in project.txt. Earth tide is not compared: in some
# valid g9 reports its project value is not the mean over the sets.
_SET_CORRECTIONS = {
    'Load': 'Ocean Load',
    'Baro': 'Barometric Pressure',
    'Polar': 'Polar Motion',
    'Transfer': 'Transfer Height',
    'Refxo': 'Reference Xo',
    'Diffraction': 'Diffraction',
    'SelfAttract': 'Self Attraction',
}
# project.txt gives the mean over the sets rounded to 0.01 µGal
_CORRECTION_TOLERANCE = 0.0061

# Label in config['uncertainties'] -> (name in project.txt, unit, printed decimals)
_UNCERTAINTIES = {
    'Earth Tides Factor:': ('Earth Tide Factor', '', 3),
    'Ocean Load Factor:': ('Ocean Load Factor', '', 2),
    'Barometric (µGal):': ('Barometric', UGAL, 2),
    'Polar Motion (µGal):': ('Polar Motion', UGAL, 2),
    'Laser (µGal):': ('Laser', UGAL, 2),
    'Clock (µGal):': ('Clock', UGAL, 2),
    'System Model (µGal):': ('System Type', UGAL, 2),
    'Tide Swell (µGal):': ('Tidal Swell', UGAL, 2),
    'Water Table (µGal):': ('Water Table', UGAL, 2),
    'Unmodeled (µGal):': ('Unmodeled', UGAL, 2),
    'System (µGal):': ('System Setup', UGAL, 2),
}

# Data and settings that must be equal in all passes of one station
_SHARED_RESULTS = (
    'Date Time', 'Set #s Processed', 'Total Drops Accepted', 'Total Drops Rejected',
    'Total Fringes Acquired', 'Fringe Start', 'Processed Fringes',
)
_NOT_SHARED = {
    (STATION, 'Name'), (STATION, 'Gradient'), (STATION, 'Transfer Height'),
    (CORRECTIONS, 'Transfer Height'),
}


class Expected(NamedTuple):
    """A value that must appear in project.txt; ``value=None``: must be absent."""

    key: tuple
    value: object
    tolerance: float = 0.0


def _printed(decimals):
    """Tolerance for a value printed with the given number of decimals."""
    return 0.51 * 10 ** -decimals


def expected_gravity_values(row, config, vgg, transfer_height):
    """Report values that affect gravity, for the given pass."""
    corrections = config.get('corrections') or {}
    expected = [
        Expected((STATION, 'Latitude', 'deg'), float(row['latitude']), _printed(5)),
        Expected((STATION, 'Longitude', 'deg'), float(row['longitude']), _printed(5)),
        Expected((STATION, 'Elevation', 'm'), float(row['elevation']), _printed(2)),
        # g9auto does not write the setup height, so this catches a wrong input value
        Expected((STATION, 'Setup Height', 'cm'), float(row['setup_height']), _printed(2)),
        Expected((STATION, 'Transfer Height', 'cm'), float(transfer_height), _printed(2)),
        Expected((STATION, 'Gradient', 'µGal/cm'), float(vgg), _printed(3)),
        # the IERS table may be updated in the last printed digit
        Expected((STATION, 'Polar Motion Coord x', '"'), float(row['polar_x']), 1.01e-4),
        Expected((STATION, 'Polar Motion Coord y', '"'), float(row['polar_y']), 1.01e-4),
    ]
    laser = config.get('laser') or {}
    for name, unit, value, decimals in (  # absent values are kept from the project
        ('Red Lock', 'nm', row.get('red'), 8),
        ('Blue Lock', 'nm', row.get('blue'), 8),
        ('Rubidium Frequency', 'Hz', row.get('frequency'), 5),
        ('Modulation Frequency', 'Hz', laser.get('modulation_frequency'), 3),
        *((peak, 'nm', value, 8) for peak, value in (laser.get('peaks') or {}).items()),
    ):
        if value is not None and float(value) == float(value):  # not NaN
            expected.append(Expected((INSTRUMENT, name, unit), float(value), _printed(decimals)))
    if not corrections:
        # Without this correction the two passes do not give the effective height
        expected.append(Expected((CORRECTIONS, 'Transfer Height', UGAL), ...))
    values = corrections.get('values') or {}
    if values.get('Baro. Fact'):
        expected.append(Expected((STATION, 'Barometric Admittance Factor', ''),
                                 float(values['Baro. Fact']), _printed(2)))
    for name, enabled in (corrections.get('checkboxes') or {}).items():
        key = (CORRECTIONS, name, UGAL)
        value = values.get(f'{name} Correction')
        if not enabled:
            expected.append(Expected(key, None))
        elif value:
            expected.append(Expected(key, float(value), _printed(2)))
        else:
            expected.append(Expected(key, ...))  # present, value computed by g9
    return expected


def expected_uncertainties(config, vgg_ste):
    """Report values of the error budget (they do not affect gravity)."""
    expected = []
    if vgg_ste is not None:
        expected.append(
            Expected((UNCERTAINTIES, 'Gradient', 'µGal/cm'), float(vgg_ste), _printed(3)))
    for label, value in (config.get('uncertainties') or {}).items():
        if label in _UNCERTAINTIES:
            name, unit, decimals = _UNCERTAINTIES[label]
            expected.append(Expected((UNCERTAINTIES, name, unit), float(value), _printed(decimals)))
    return expected


def check_expected(report, expected):
    """Compare a project report with the requested parameters."""
    problems = []
    for key, value, tolerance in expected:
        name = f'{key[0]} / {key[1]}'
        actual = report.get(key)
        if value is None:
            if actual is not None:
                problems.append(f'{name}: must be off, report has {actual}')
        elif actual is None:
            problems.append(f'{name}: absent from the report')
        elif value is not ... and abs(actual - value) > tolerance:
            problems.append(f'{name}: report has {actual}, requested {value:.10g}')
    return problems


def check_labels(report, row, config, comments):
    """Compare texts of the report with the requested ones (white space is ignored)."""
    problems = []
    texts = [
        ('station name', (STATION, 'Name', ''), row['site']),
        ('station code', (STATION, 'Site Code', ''), row['code']),
    ]
    if tab := config.get('comments_tab'):
        texts += [
            ('operator', (PROJECT_TITLE, 'Operator', ''), tab['operator']),
            ('institution', (PROJECT_TITLE, 'Company/Institution', ''), tab['institution']),
            ('comments', (COMMENTS, COMMENTS, ''), comments),
        ]
    for name, key, text in texts:
        actual, expected = str(report.get(key, '')).split(), str(text or '').split()
        if actual != expected:
            problems.append(f'{name}: report has "{" ".join(actual)[:60]}",'
                            f' requested "{" ".join(expected)[:60]}"')
    return problems


def check_same_run(report, sets):
    """Check that project.txt and set.txt come from one processing run."""
    problems = []

    def compare(name, in_project, in_sets):
        if in_project is not None and in_project != in_sets:
            problems.append(f'{name}: project.txt has {in_project}, set.txt has {in_sets}')

    compare('project name', report.get((PROJECT_TITLE, 'Project Name', '')), sets.project_name)
    compare('g9 version', report.get((PROJECT_TITLE, 'g Processing Version', '')),
            sets.processing_version)
    processed = report.get((RESULTS, 'Set #s Processed', ''))
    compare('processed sets', processed and [n for [n] in processed], sets.values('Set'))
    compare('number of processed sets',
            report.get((RESULTS, 'Number of Sets Processed', '')), len(sets.rows))
    compare('accepted drops', report.get((RESULTS, 'Total Drops Accepted', '')),
            sum(sets.values('Accept')))
    compare('rejected drops', report.get((RESULTS, 'Total Drops Rejected', '')),
            sum(sets.values('Reject')))
    for column, name in _SET_CORRECTIONS.items():
        values = sets.values(column)
        if not values:
            continue
        mean = sum(values) / len(values)
        in_project = report.get((CORRECTIONS, name, UGAL), 0.0)  # off: zeros in set.txt
        if abs(mean - in_project) > _CORRECTION_TOLERANCE:
            problems.append(f'{name}: project.txt has {in_project:.2f} µGal,'
                            f' mean of set.txt is {mean:.2f} µGal')
    return problems


def _shared_values(report):
    # Reference Xo is proportional to the gradient: only on/off is compared
    return {
        key: 'on' if key[:2] == (CORRECTIONS, 'Reference Xo') else value for key, value in report.items()
        if key[:2] not in _NOT_SHARED and (
            key[0] in (STATION, INSTRUMENT, CORRECTIONS)
            or key[0].startswith(('Earth Tide', 'Frequency Response'))
            or key[0] == RESULTS and key[1] in _SHARED_RESULTS)
    }


def check_same_settings(first, second):
    """Check that two passes differ only in the gradient and the transfer height."""
    a, b = _shared_values(first), _shared_values(second)
    return [f'{key[0]} / {key[1]}: {a.get(key)} and {b.get(key)}'
            for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)]


def set_report_path(project_report_path):
    return project_report_path.removesuffix('.project.txt') + '.set.txt'


def load_checked(project_report_path, expected, instrument='A10', serial=None):
    """
    Read project.txt with its set.txt and check both.

    Returns
    -------
    (dict or None, list of str)
        The project report (None if unreadable) and the problems found.
    """
    for path in (project_report_path, set_report_path(project_report_path)):
        if not os.path.exists(path):
            return None, [f'{os.path.basename(path)}: no such file']
    try:
        report, _ = read_project(project_report_path)
        sets = read_set(set_report_path(project_report_path))
    except (ReportError, OSError) as error:
        return None, [str(error)]
    return report, (check_report_instrument(report, instrument, serial)
                    + check_same_run(report, sets) + check_expected(report, expected))
