"""
Readers of the text reports written by g9 (A10, FG5, FG5-X).

``<project>.project.txt`` -> :func:`read_project`
``<project>.set.txt``     -> :func:`read_set`

Reports are read by section and key, never by line count, because the set of
lines depends on the instrument, the laser, the acquisition card and the g9
version. Adapted from the parser of the gravhub project
(``gravhub_io/absolute/g9.py``).
"""

import datetime
import re
from dataclasses import dataclass, field

from g9auto.errors import ReportError
from g9auto.logger import get_logger

log = get_logger()

PROJECT_TITLE = 'Micro-g LaCoste g Processing Report'
STATION = 'Station Data'
INSTRUMENT = 'Instrument Data'
RESULTS = 'Processing Results'
ACQUISITION = 'Acquisition Settings'
CORRECTIONS = 'Gravity Corrections'
UNCERTAINTIES = 'Uncertainties'
COMMENTS = 'Comments'
UGAL = 'µGal'

GRAVITY_KEY = (RESULTS, 'Gravity', UGAL)

_SECTIONS = (STATION, INSTRUMENT, RESULTS, ACQUISITION, CORRECTIONS, UNCERTAINTIES, COMMENTS)
_TIDE_HEADER = re.compile(r'^Earth Tide \([^)]*\) Selected$')
_FREQUENCY_RESPONSE_HEADER = re.compile(r'^Frequency Response \w+$')
_OCEAN_LOAD = re.compile(r'^Ocean Load (ON|OFF)\b(?:,\s*Filename:\s*(.*))?$', re.I)
# The key may contain parentheses with colons: "Time Offset (D h:m:s): 0 0:0:0"
_FIELD = re.compile(r'^(?P<key>[^:(]*(?:\([^)]*\)[^:(]*)*):\s*(?P<value>.*)$')
_NUMBER = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?'
_VALUE = re.compile(rf'^(?P<number>{_NUMBER})\s*(?P<unit>.*)$')
_PEAK_KEY = re.compile(r'^I[A-Z]$')
_PEAK = re.compile(rf'^(?P<nm>{_NUMBER})\s*nm\s*(?:\(\s*(?P<volt>{_NUMBER})\s*V\s*\))?$')
_LOCATION = re.compile(
    rf'^({_NUMBER})\s+Long:\s*({_NUMBER})\s+Elev:\s*({_NUMBER})\s*(\S*)$')
_POLAR = re.compile(rf'^({_NUMBER})\s*"\s*({_NUMBER})\s*"$')
_GRADIENT_UNCERTAINTY = re.compile(
    rf'^(?P<effect>{_NUMBER}[^(]*)\((?P<gradient>[^)]*)\)$')
_TIME_OFFSET = re.compile(r'^(\d+)\s+(\d+):(\d+):(\d+)$')
_CONFLICT = re.compile(r'^(<{7} |={7}$|>{7} )', re.M)

# Units g9 writes. A key that is not listed is kept as text.
_UNITS = {
    STATION: {
        'Setup Height': 'cm',
        'Transfer Height': 'cm',
        'Actual Height': 'cm',
        'Gradient': 'µGal/cm',
        'Nominal Air Pressure': 'mBar',
        'Barometric Admittance Factor': '',
    },
    INSTRUMENT: {
        'Factory Height': 'cm',
        'Rubidium Frequency': 'Hz',
        'Offset': UGAL,
        'Blue Lock': 'nm',
        'Red Lock': 'nm',
        'Modulation Frequency': 'Hz',
    },
    RESULTS: {
        'Gravity': UGAL,
        'Set Scatter': UGAL,
        'Measurement Precision': UGAL,
        'Total Uncertainty': UGAL,
        'Red/Blue Separation': UGAL,
    },
    'Frequency Response': {
        'Minimum Frequency': 'Hz',
        'Significance Threshold': '',
    },
    CORRECTIONS: {
        'Tidal DC Term': '',  # g9 writes no unit here
    },
    UNCERTAINTIES: {
        'Sigma Reject': '',
        'Earth Tide Factor': '',
        'Ocean Load Factor': '',
    },
}
_DEFAULT_UNITS = {CORRECTIONS: UGAL, UNCERTAINTIES: UGAL}

# Whole numbers, with the unit g9 writes after them.
_INTEGERS = {
    RESULTS: {key: '' for key in (
        'DOY', 'Year', 'Number of Sets Collected', 'Number of Sets Processed',
        'Number of Sets NOT Processed', 'Number of Drops/Set', 'Total Drops Accepted',
        'Total Drops Rejected', 'Total Fringes Acquired', 'Fringe Start',
        'Processed Fringes', 'TDC Fringe Divider', 'GuideCard Multiplex',
        'GuideCard Scale Factor', 'Brilliant Instruments Arm Events')},
    ACQUISITION: {
        'Sequence Interval': 'min', 'Set Interval': 'min', 'Red/Blue Interval': 'min',
        'Drop Interval': 'sec', 'Number of Sets': '', 'Number of Drops': ''},
    'Frequency Response': {'Maximum Terms': ''},
}


def _read_text(path):
    """Decode a report: UTF-8 if it was re-saved, cp1251 otherwise."""
    with open(path, 'rb') as report:
        data = report.read()
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('cp1251', errors='replace')
    if _CONFLICT.search(text.replace('\r', '\n')):
        raise ReportError(f'{path}: unresolved merge conflict in the file')
    return text


def _split_lines(text):
    return re.split(r'\r\n|\r|\n', text)


def _number(text, expected_unit, where, damaged):
    """Read ``"<number> <unit>"`` and check the unit.

    Only a damaged micro sign is tolerated: the unit g9 writes is assumed and
    the field is added to ``damaged``. Any other unexpected unit is an error.
    """
    match = _VALUE.match(text)
    if not match:
        raise ReportError(f'{where}: cannot read a number from {text!r}')
    unit = match['unit'].strip().replace('\u03bc', 'µ')  # Greek mu -> micro sign
    if unit.lower() != expected_unit.lower():
        tail = expected_unit[1:] if expected_unit.startswith('µ') else None
        prefix = unit[:-len(tail)] if tail and unit.endswith(tail) else ''
        if prefix and all(ch == '?' or ord(ch) > 127 for ch in prefix):
            damaged.append(where)
        else:
            raise ReportError(f'{where}: unit {unit!r} instead of {expected_unit!r}')
    return float(match['number'])


def _integer(text, unit, where):
    value = _number(text, unit, where, [])
    if value != int(value):
        raise ReportError(f'{where}: {text!r} is not a whole number')
    return int(value)


def _date(text, where):
    try:
        return datetime.datetime.strptime(text, '%m/%d/%y').date()
    except ValueError:
        raise ReportError(f'{where}: cannot read a date from {text!r}') from None


def _read_field(section, title, key, text, damaged):
    """Convert one ``key: text`` line to ``{(section title, name, unit): value}``."""
    where = f'{title} / {key}'

    if section == STATION and key == 'Lat':
        match = _LOCATION.match(text)
        if not match:
            raise ReportError(f'{where}: cannot read coordinates from {text!r}')
        return {
            (title, 'Latitude', 'deg'): float(match[1]),
            (title, 'Longitude', 'deg'): float(match[2]),
            (title, 'Elevation', match[4]): float(match[3]),
        }
    if section == STATION and key == 'Polar Motion Coord':
        match = _POLAR.match(text)
        if not match:
            raise ReportError(f'{where}: cannot read two coordinates from {text!r}')
        return {
            (title, f'{key} x', '"'): float(match[1]),
            (title, f'{key} y', '"'): float(match[2]),
        }
    if section == INSTRUMENT and _PEAK_KEY.match(key):
        match = _PEAK.match(text)
        if not match:
            raise ReportError(f'{where}: cannot read a laser peak from {text!r}')
        values = {(title, key, 'nm'): float(match['nm'])}
        if match['volt']:
            values[(title, key, 'V')] = float(match['volt'])
        return values
    if section == RESULTS and key == 'Date':
        return {(title, key, ''): _date(text, where)}
    if section == RESULTS and key.startswith('Time Offset'):
        match = _TIME_OFFSET.match(text)
        if not match:
            raise ReportError(f'{where}: cannot read a time offset from {text!r}')
        days, hours, minutes, seconds = map(int, match.groups())
        return {(title, key, ''): datetime.timedelta(
            days=days, hours=hours, minutes=minutes, seconds=seconds)}
    if section == RESULTS and key in ('Set #s Processed', 'Set #s NOT Processed'):
        try:
            return {(title, key, ''): [[int(i)] for i in text.split(',') if i.strip()]}
        except ValueError:
            raise ReportError(f'{where}: cannot read set numbers from {text!r}') from None
    if section == UNCERTAINTIES and key == 'Gradient':
        match = _GRADIENT_UNCERTAINTY.match(text)
        if not match:
            raise ReportError(f'{where}: cannot read {text!r}')
        return {
            (title, key, UGAL): _number(match['effect'].strip(), UGAL, where, damaged),
            (title, key, 'µGal/cm'): _number(match['gradient'], 'µGal/cm', where, damaged),
        }

    integers = _INTEGERS.get(section, {})
    if key in integers:
        return {(title, key, integers[key]): _integer(text, integers[key], where)}
    if section == 'Earth Tide' and key.startswith('Amplitude ('):
        return {(title, 'Amplitude', UGAL): text}
    unit = _UNITS.get(section, {}).get(key, _DEFAULT_UNITS.get(section))
    if unit is not None:
        return {(title, key, unit): _number(text, unit, where, damaged)}
    return {(title, key, ''): text}


def read_project(path_to_file):
    """
    Read a g9 processing report (``*.project.txt``).

    Returns
    -------
    (dict, list)
        Values keyed by ``(section, name, unit)`` and the names of the key levels.

    Raises
    ------
    ReportError
        If the file is not a complete g9 report or a value cannot be read.
    """
    lines = _split_lines(_read_text(path_to_file))
    if lines[0].strip() != PROJECT_TITLE:
        raise ReportError(f'{path_to_file}: not a g9 processing report')

    result = {}
    damaged = []
    time_text = None
    section = title = PROJECT_TITLE
    try:
        for number, raw in enumerate(lines[1:], start=1):
            line = raw.strip()
            if line in _SECTIONS:
                section = title = line
                if line == COMMENTS:
                    result[(COMMENTS, COMMENTS, '')] = '\n'.join(lines[number + 1:])
                    break
                continue
            if _TIDE_HEADER.match(line):
                section, title = 'Earth Tide', line
                continue
            if _FREQUENCY_RESPONSE_HEADER.match(line):
                section, title = 'Frequency Response', line
                continue
            if section == 'Earth Tide' and (match := _OCEAN_LOAD.match(line)):
                result[(title, 'Ocean Load', '')] = match[1].upper()
                result[(title, 'Ocean Load Filename', '')] = (match[2] or '').strip()
                continue
            match = _FIELD.match(line)
            if not match:
                continue  # blank lines and the delta factor table
            key, text = match['key'].strip(), match['value'].strip()
            if section == PROJECT_TITLE and key == 'File Created':
                result[(title, key, '')] = datetime.datetime.strptime(text, '%m/%d/%y, %H:%M:%S')
            elif section == RESULTS and key == 'Time':
                time_text = text
            else:
                result.update(_read_field(section, title, key, text, damaged))
        if time_text is not None:
            day = result.get((RESULTS, 'Date', ''))
            if day is None:
                raise ReportError('Processing Results: Time without Date')
            result[(RESULTS, 'Date Time', '')] = datetime.datetime.combine(
                day, datetime.time.fromisoformat(time_text))
    except ValueError as error:  # ReportError included
        raise ReportError(f'{path_to_file}: {error}') from None

    if GRAVITY_KEY not in result:
        raise ReportError(f'{path_to_file}: the report has no project gravity')
    if damaged:
        log.warning(f'{path_to_file}: damaged micro sign, µGal assumed for {len(damaged)} field(s)')
    return result, ['Groups', 'Values', 'Units']


# ── Set report ───────────────────────────────────────────────────────────────

_SET_COLUMNS = ['Set', 'Time', 'DOY', 'Year', 'Gravity']
_SET_INTEGERS = {'Set', 'DOY', 'Year', 'Accept', 'Reject'}


@dataclass
class SetReport:
    """Contents of ``*.set.txt``; values are kept in the units of the file."""

    project_name: str = ''
    processing_version: str = ''
    columns: list = field(default_factory=list)
    rows: list = field(default_factory=list)  # one dict per set, column -> value or None

    def values(self, column):
        """Values of a column; an absent column gives an empty list."""
        return [row[column] for row in self.rows if row.get(column) is not None]


def read_set(path_to_file):
    """Read a g9 set report (``*.set.txt``), separated by tabs or by spaces."""
    lines = _split_lines(_read_text(path_to_file))
    report = SetReport()
    header = None
    for index, line in enumerate(lines):
        if line.split()[:len(_SET_COLUMNS)] == _SET_COLUMNS:
            header = index
            break
        if match := _FIELD.match(line.strip()):
            if match['key'] == 'Source Data Filename':
                report.project_name = match['value'].strip()
            elif match['key'] == 'g Processing Version':
                report.processing_version = match['value'].strip()
    if header is None:
        raise ReportError(f'{path_to_file}: no g9 set table')

    separator = '\t' if '\t' in lines[header] else None
    report.columns = [name for name in lines[header].strip().split(separator) if name]
    for line in lines[header + 1:]:
        if not line.strip():
            continue
        cells = [cell.strip() for cell in line.split(separator)]
        while len(cells) > len(report.columns) and not cells[-1]:
            cells.pop()  # trailing tab
        if len(cells) > len(report.columns):
            raise ReportError(f'{path_to_file}: more values than columns in {line!r}')
        cells += [''] * (len(report.columns) - len(cells))
        row = {}
        for name, cell in zip(report.columns, cells):
            try:
                if name == 'Time':
                    row[name] = cell
                elif not cell:
                    row[name] = None
                else:
                    row[name] = int(cell) if name in _SET_INTEGERS else float(cell)
            except ValueError:
                raise ReportError(
                    f'{path_to_file}: set {cells[0]}: cannot read {name} from {cell!r}') from None
        if any(row[name] is None for name in _SET_COLUMNS):
            raise ReportError(f'{path_to_file}: incomplete row {line!r}')
        report.rows.append(row)
    if not report.rows:
        raise ReportError(f'{path_to_file}: the set table is empty')
    return report
