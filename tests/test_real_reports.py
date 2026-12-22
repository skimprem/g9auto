"""
Checks on real reports.

The reports are not public and are not in the repository: tests/data is
ignored by git. The expected values are kept with them, in tests/data/expected.yaml.
Without the folder these tests are skipped.
"""

import pandas as pd
import pytest
import yaml

from conftest import DATA
from g9auto import checks
from g9auto.errors import ReportError
from g9auto.instruments import check_report_instrument, type_by_height
from g9auto.loader import GRAVITY_KEY, read_project, read_set
from g9auto.site import prepare_site

if not (DATA / 'expected.yaml').exists():
    pytest.skip('no local data in tests/data', allow_module_level=True)

EXPECTED = yaml.safe_load((DATA / 'expected.yaml').read_text(encoding='utf-8'))
RUN = DATA / EXPECTED['run']['folder']
H_EFF = EXPECTED['run']['h_eff']


def ident(path):
    return path.relative_to(DATA).as_posix()


def paths(kind, *excluded):
    return [p for p in sorted(DATA.rglob(f'*.{kind}.txt')) if ident(p) not in excluded]


PAIRS = [p for p in paths('project', EXPECTED['mixed'])
         if (p.parent / p.name.replace('.project.', '.set.')).exists()
         and ident(p).replace('.project.', '.set.') != EXPECTED['merge_conflict']]


@pytest.mark.parametrize('path', paths('project'), ids=ident)
def test_every_project_report_is_read(path):
    report, levels = read_project(path)
    assert levels == ['Groups', 'Values', 'Units']
    assert 9.7e8 < report[GRAVITY_KEY] < 9.9e8
    assert None not in report.values()
    assert report[('Instrument Data', 'Meter Type', '')] in ('A10', 'FG5')
    assert report[('Station Data', 'Actual Height', 'cm')] == pytest.approx(
        report[('Instrument Data', 'Factory Height', 'cm')]
        + report[('Station Data', 'Setup Height', 'cm')], abs=0.011)


@pytest.mark.parametrize('path', paths('set', EXPECTED['merge_conflict']), ids=ident)
def test_every_set_report_is_read(path):
    report = read_set(path)
    assert report.rows and all(9.7e8 < g < 9.9e8 for g in report.values('Gravity'))


@pytest.mark.parametrize('name, gravity', EXPECTED['gravity'].items())
def test_gravity(name, gravity):
    assert read_project(DATA / f'{name}.project.txt')[0][GRAVITY_KEY] == gravity


def test_merge_conflict_is_refused():
    with pytest.raises(ReportError, match='merge conflict'):
        read_set(DATA / EXPECTED['merge_conflict'])


def same_run(path):
    return checks.check_same_run(read_project(path)[0], read_set(checks.set_report_path(str(path))))


@pytest.mark.parametrize('path', PAIRS, ids=ident)
def test_reports_of_one_run(path):
    assert same_run(path) == []


def test_mixed_reports_are_found():
    assert any('Transfer Height: project.txt has' in p for p in same_run(DATA / EXPECTED['mixed']))


@pytest.mark.parametrize('name, instrument, serial', EXPECTED['instruments'])
def test_type_of_real_instruments(name, instrument, serial):
    report, _ = read_project(DATA / f'{name}.project.txt')
    assert type_by_height(report[('Station Data', 'Actual Height', 'cm')]) == instrument
    assert check_report_instrument(report, instrument, serial) == []
    other = {'FG5': 'FG5-X', 'FG5-X': 'FG5'}[instrument]
    assert 'fringes per drop' in check_report_instrument(report, other, serial)[0]
    assert check_report_instrument(report, 'A10', serial)


@pytest.mark.parametrize('station, g0, g_vgg', EXPECTED['run']['stations'])
def test_real_g9auto_run_passes_all_checks(station, g0, g_vgg, tmp_path):
    """Reports made by g9auto on g9 9.21 agree with their sites.csv and config.yaml."""
    config = yaml.safe_load((RUN / 'config.yaml').read_text(encoding='utf-8'))
    table = pd.read_csv(RUN / 'sites.csv', sep=';', dtype={'site': str, 'code': str})
    raw = table[table.site == station].iloc[0].to_dict()
    base = raw['fg5_file'].split('/')[-1].removesuffix('.fg5')
    (tmp_path / f'{base}.fg5').write_bytes(b'')
    zero, _ = read_project(RUN / station / f'{base}_0.project.txt')
    raw.update(fg5_file=str(tmp_path / f'{base}.fg5'),
               polar_x=zero[('Station Data', 'Polar Motion Coord x', '"')],
               polar_y=zero[('Station Data', 'Polar Motion Coord y', '"')])
    row = prepare_site(raw, config)

    reports = {}
    for suffix, vgg, transfer in (('_0', 0, 0), ('_vgg', -3.086, 0), ('', raw['a'] / 100, H_EFF)):
        reports[suffix], problems = checks.load_checked(
            str(RUN / station / f'{base}{suffix}.project.txt'),
            checks.expected_gravity_values(row, config, vgg, transfer))
        assert problems == []
    assert checks.check_expected(reports[''], checks.expected_uncertainties(config, 0.0212)) == []
    assert checks.check_same_settings(reports['_0'], reports['_vgg']) == []
    assert checks.check_same_settings(reports['_0'], reports['']) == []
    assert reports['_0'][GRAVITY_KEY] == reports[''][GRAVITY_KEY] == g0
    assert reports['_vgg'][GRAVITY_KEY] == g_vgg
    assert (g0 - g_vgg) / -3.086 == pytest.approx(H_EFF, abs=0.01)
