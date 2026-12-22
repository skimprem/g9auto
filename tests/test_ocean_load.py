from pathlib import Path

import pytest

from g9auto import ocean_load as ol
from g9auto.errors import InputError, StationError

WAVES = ''.join(f's{name} : 1.5000e-009  -65.414\n' for name in ('M2', 'K1', 'O1', 'N2', 'P1', 'K2', 'Q1', 'Mf'))
OLF = 'OceanLoad-x\nComponent \tAmplitude\t Phase\t\n' + WAVES + 'sS2 : 1.3821e-009 -9.825e+001 \n'


@pytest.fixture
def project(tmp_path):
    return str(tmp_path / 'my project.fg5')


def write(project, model='Schwiderski', olf=OLF):
    paths = ol.output_files(project, model)
    paths[0].write_text('TIDALPARAM=')
    paths[1].write_text(olf)
    return paths


def test_settings(config):
    assert ol.get_settings(config) == ol.get_settings({}) == ('always', 'FES2004')
    assert ol.get_settings({'ocean_load': {'model': 'CSR', 'compute': 'missing'}}) == ('missing', 'CSR')


@pytest.mark.parametrize('section', [{'compute': 'yes'}, {'model': 'FES'}, {'modell': 'CSR'}])
def test_wrong_settings(section):
    with pytest.raises(InputError, match='ocean_load'):
        ol.get_settings({'ocean_load': section})


@pytest.mark.parametrize('mode, exist, result', [
    ('missing', True, False), ('missing', False, True), ('always', True, True), ('never', True, False)])
def test_when_to_compute(project, tmp_path, mode, exist, result):
    files = [tmp_path / 'common.dff', tmp_path / 'common.olf']
    if exist:
        [path.write_text('x') for path in files]
    assert ol.must_compute(ol.Settings(mode, 'CSR'), project, *files, True) is result


def test_one_missing_file_is_enough(project, tmp_path):
    (tmp_path / 'a.dff').write_text('x')
    assert ol.must_compute(ol.Settings('missing', 'CSR'), project, tmp_path / 'a.dff', tmp_path / 'a.olf', True)


def test_never(project, tmp_path):
    with pytest.raises(StationError, match='a.dff.*a.olf.*never'):
        ol.must_compute(ol.Settings('never', 'CSR'), project, tmp_path / 'a.dff', tmp_path / 'a.olf', True)


def test_files_of_the_previous_pass_are_kept(project):
    files = write(project)
    assert not ol.must_compute(ol.Settings('always', 'Schwiderski'), project, *files, True)
    assert ol.must_compute(ol.Settings('always', 'CSR'), project, *files, True)


def test_load_that_is_off_stays_off(project, tmp_path):
    settings = ol.Settings('always', 'CSR')
    with pytest.raises(StationError, match='ocean load is off'):
        ol.must_compute(settings, project, tmp_path / 'a.dff', '', False)
    (tmp_path / 'a.dff').write_text('x')
    assert not ol.must_compute(settings, project, tmp_path / 'a.dff', '', False)


def test_waves_are_checked(project):
    files = write(project)
    assert files[1].name == 'OceanLoad-my project_Schwiderski.olf'
    waves = ol.check_files(project, 'Schwiderski')
    assert waves['sM2'] == (1.5e-9, -65.414) and waves['sS2'] == (1.3821e-9, -98.25)
    write(project, olf=OLF.replace('sK1 : 1.5000e-009', 'sK1 : 0.0000'))
    with pytest.raises(StationError, match='no Schwiderski waves K1'):
        ol.check_files(project, 'Schwiderski')
    write(project, olf='')
    with pytest.raises(StationError, match='did not write'):
        ol.check_files(project, 'Schwiderski')
