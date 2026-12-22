import datetime

import pytest

from conftest import ROOT
from g9auto.errors import ReportError
from g9auto.loader import GRAVITY_KEY, read_project, read_set

REFERENCE = ROOT / 'reference/1303_akto.project.txt'


def test_a10_values():
    report, _ = read_project(ROOT / 'reference/1303_akto.project.txt')
    assert report[('Station Data', 'Polar Motion Coord x', '"')] == 0.2523
    assert report[('Station Data', 'Polar Motion Coord y', '"')] == 0.4808
    assert report[('Instrument Data', 'Blue Lock', 'nm')] == 632.99125578
    assert report[('Processing Results', 'Date Time', '')] == datetime.datetime(2023, 7, 28, 7, 29, 22)
    assert report[('Processing Results', 'Set #s Processed', '')] == [[i] for i in range(1, 13)]
    assert report[('Processing Results', 'Set #s NOT Processed', '')] == []
    assert report[('Gravity Corrections', 'Diffraction', 'µGal')] == 1.2
    assert report[('Uncertainties', 'Gradient', 'µGal/cm')] == 0.057
    assert 'Reprocessing comments' in report[('Comments', 'Comments', '')]


def test_weo_laser_peaks(tmp_path):
    text = REFERENCE.read_bytes()
    start, end = text.index(b'Laser: L-Series'), text.index(b'Processing Results')
    path = tmp_path / 'x.project.txt'
    path.write_bytes(text[:start] + b'Laser: WEO100 (1)\r\nID: 632.99117754 nm (  1.60 V)\r\n'
                     b'IE: 632.99119473 nm ( -0.23 V)\r\nModulation Frequency:  1165.220 Hz\r\n\r\n'
                     + text[end:])
    report, _ = read_project(path)
    assert report[('Instrument Data', 'ID', 'nm')] == 632.99117754
    assert report[('Instrument Data', 'ID', 'V')] == 1.60
    assert report[('Instrument Data', 'IE', 'V')] == -0.23
    assert report[('Instrument Data', 'Modulation Frequency', 'Hz')] == 1165.22


def test_space_separated_sets(tmp_path):
    source = ROOT / 'reference/1303_akto.set.txt'
    path = tmp_path / 'x.set.txt'
    path.write_bytes(source.read_bytes().replace(b'\t', b'   '))
    assert read_set(path).values('Gravity') == read_set(source).values('Gravity')


def test_merge_conflict_is_refused(tmp_path):
    lines = (ROOT / 'reference/1303_akto.set.txt').read_bytes().split(b'\n')
    path = tmp_path / 'x.set.txt'
    path.write_bytes(b'\n'.join([*lines[:6], b'<<<<<<< HEAD', *lines[6:]]))
    with pytest.raises(ReportError, match='merge conflict'):
        read_set(path)


@pytest.mark.parametrize('old, new, message', [
    (b'Gravity:   980964737.41 ', b'Gravity:   ???', 'Gravity'),
    (b'Gravity:   980964737.41 ', b'Gravityy:  980964737.41 ', 'no project gravity'),
    (b'Setup Height: -1.00 cm', b'Setup Height: -0.01 m', "unit 'm' instead of 'cm'"),
    (b'Micro-g LaCoste g Processing', b'Something', 'not a g9'),
])
def test_unreadable_report_is_an_error(tmp_path, old, new, message):
    data = (ROOT / 'reference/1303_akto.project.txt').read_bytes()
    assert old in data
    path = tmp_path / 'x.project.txt'
    path.write_bytes(data.replace(old, new, 1))
    with pytest.raises(ReportError, match=message):
        read_project(path)


def test_truncated_report_is_an_error(tmp_path):
    data = (ROOT / 'reference/1303_akto.project.txt').read_bytes()
    path = tmp_path / 'x.project.txt'
    path.write_bytes(data[:data.index(b'Gravity:')])
    with pytest.raises(ReportError, match='no project gravity'):
        read_project(path)
