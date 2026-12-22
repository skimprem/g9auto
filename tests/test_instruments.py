import pandas as pd
import pytest
import yaml

from conftest import ROOT
from g9auto import checks, core
from g9auto.errors import InputError, StationError
from g9auto.instruments import (
    ProjectInfo, check_report_instrument, find_profile, match_project, normalize_type,
    station_config, type_by_height,
)
from g9auto.loader import read_project
from g9auto.params import resolve_g9_params
from g9auto.site import prepare_site

A10 = ProjectInfo('A10', '063', 'L Series', 71.7, -1.0)
FG5 = ProjectInfo('FG5', '901', 'WEO100', 120.0, 10.0)
FG5X = ProjectInfo('FG5', '903', 'WEO100', 126.0, 12.0)
FG5_902 = """
type: FG5
serial: "902"
calibration:
  rubidium:
    - {date: 2001-01-01, frequency: 10.0, frequency_ste: 1.0e-9}
    - {date: 2003-01-01, frequency: 10.00000001, frequency_ste: 1.0e-9}
laser: {peaks: {IG: 632.99123}, peak: g, modulation_frequency: 1165.0}
"""


@pytest.fixture
def fg5(site, config):
    return pd.Series(prepare_site(
        {**site, 'instrument': 'fg5', 'setup_height': 10.0, 'date': '2002-01-10'}, config))


@pytest.mark.parametrize('text, name', [('a10', 'A10'), ('FG5', 'FG5'), ('fg5x', 'FG5-X'), ('FG5-X', 'FG5-X')])
def test_type_names(text, name):
    assert normalize_type(text) == name


def test_unknown_type(site, config):
    with pytest.raises(InputError, match='expected one of A10, FG5, FG5-X'):
        prepare_site({**site, 'instrument': 'FG6'}, config)


@pytest.mark.parametrize('height, instrument', [
    (130.0, 'FG5'), (138.0, 'FG5-X'), (134.0, None), (70.7, None)])
def test_type_by_height(height, instrument):
    assert type_by_height(height) == instrument


def test_instrument_of_the_report():
    a10, _ = read_project(ROOT / 'reference/1303_akto.project.txt')
    assert check_report_instrument(a10, 'A10', '63') == []
    assert check_report_instrument(a10, 'A10', '64') == ['report of instrument #063, expected #64']
    fg5 = {('Instrument Data', 'Meter Type', ''): 'FG5', ('Instrument Data', 'Meter S/N', ''): '901',
           ('Processing Results', 'Total Fringes Acquired', ''): 700}
    assert check_report_instrument(fg5, 'FG5', '901') == []
    assert 'fringes per drop' in check_report_instrument(fg5, 'FG5-X', '901')[0]


def test_a10_data_are_not_applied_to_fg5(fg5, config):
    assert 'red' not in fg5 and 'frequency' not in fg5  # and no calibration range error
    row, used = match_project(fg5, config, FG5)
    assert not any(used[name] for name in ('calibration', 'corrections', 'uncertainties', 'comments_tab', 'laser'))
    assert core._laser_fields('WEO100', row, used)[1] == []
    keys = [e.key[1] for e in checks.expected_gravity_values(row, used, 0, 0)]
    assert not {'Red Lock', 'Rubidium Frequency', 'Diffraction', 'IG'} & set(keys)
    assert 'Transfer Height' in keys


@pytest.mark.parametrize('declared, project, message', [
    ('A10', FG5, 'instrument model FG5'),
    ('FG5', A10, 'instrument model A10'),
    ('FG5-X', FG5, '130.00 cm is typical of FG5,'),
    ('FG5', FG5X, '138.00 cm is typical of FG5-X,'),
])
def test_contradiction_stops_the_station(site, config, declared, project, message):
    row = pd.Series(prepare_site(
        {**site, 'instrument': declared, 'setup_height': project.setup_height}, config))
    with pytest.raises(StationError, match=message):
        match_project(row, config, project)


def test_other_serial_and_setup_height(fg5, config):
    fg5['serial'] = '902'
    with pytest.raises(StationError, match='instrument #901'):
        match_project(fg5, config, FG5)
    with pytest.raises(StationError, match='Setup Height = 14.5'):
        match_project(fg5.drop('serial'), config, FG5._replace(setup_height=14.5))


def test_profile_of_fg5(fg5, config):
    config['instruments'] = [yaml.safe_load(FG5_902)]
    presumed = pd.Series(prepare_site({**fg5.dropna().to_dict(), 'interpolated': ''}, config))
    assert presumed['frequency'] == pytest.approx(10000000.005, abs=1e-3)

    row, used = match_project(presumed, config, FG5._replace(serial='902'))
    fields = core._laser_fields('WEO100', row, used)[1]
    assert [(value, name) for _, value, name in fields] == [(632.99123, 'IG'), (1165.0, 'Modulation Frequency')]
    assert used['laser']['peak'] == 'IG'

    row, used = match_project(presumed, config, FG5)  # the project is of another FG5
    assert pd.isna(row['frequency']) and used['laser'] == {}


def test_explicit_values_win(fg5, config):
    config['instruments'] = [yaml.safe_load(FG5_902)]
    fg5['frequency'], fg5['laser_modulation_frequency'] = 9999999.9, 1170.0
    row, used = match_project(fg5, config, FG5._replace(serial='902'))
    assert row['frequency'] == 9999999.9 and used['laser']['modulation_frequency'] == 1170.0


def test_red_and_blue_do_not_fit_weo(fg5, config):
    fg5['red'] = fg5['blue'] = 632.99
    with pytest.raises(StationError, match='WEO100'):
        match_project(fg5, config, FG5)


def test_old_config_without_serial(row, config):
    del config['gravimeter']['serial']
    matched, used = match_project(row, config, A10)
    assert matched['blue'] == row['blue'] and used['corrections'] == config['corrections']


def test_changing_the_default_type_does_not_move_a10_data(config):
    config['gravimeter']['type'] = 'FG5'
    assert find_profile(config, 'FG5', '901') is None
    assert find_profile(config, 'A10', '63')['calibration']


def test_no_default_height_for_fg5(fg5, config):
    config['gravimeter']['effective_height_cm']['FG5'] = 122.0  # old config
    fg5 = fg5.drop(['a', 'b'])
    fg5['vgg'] = -3.02
    with pytest.raises(StationError, match='no default effective height for FG5'):
        resolve_g9_params(fg5, config, None)


def test_gradient_uncertainty_of_the_project_is_kept(fg5, config):
    row = fg5.drop(['ua', 'ub', 'covab'])
    assert resolve_g9_params(row, station_config(config, None), lambda: 121.89)['vgg_ste'] is None
    assert resolve_g9_params(row, config, lambda: 121.89)['vgg_ste'] == 0.03


@pytest.mark.parametrize('item, message', [
    ({'type': 'FG5'}, 'needs type and serial'),
    ({'type': 'FG5', 'serial': 1, 'lazer': {}}, 'lazer'),
])
def test_wrong_instrument_section(site, config, item, message):
    config['instruments'] = [item]
    with pytest.raises(InputError, match=message):
        prepare_site(site, config)


def test_templates_and_examples_are_valid(site, config):
    root = ROOT
    for name in ('g9auto/data/site_template.yaml', 'example/site_akto.yaml'):
        raw = yaml.safe_load((root / name).read_text(encoding='utf-8'))
        assert prepare_site({**raw, 'fg5_file': site['fg5_file']}, config)['instrument'] == 'A10'
    for name, instrument in (('sites_akto_batch', 'A10'), ('sites_fg5_batch', 'FG5')):
        table = pd.read_csv(root / f'example/{name}.csv', sep=';', dtype={'code': str, 'serial': str})
        for _, line in table.iterrows():
            assert prepare_site({**line.dropna().to_dict(), 'fg5_file': site['fg5_file']}, config)['instrument'] == instrument


def test_commented_instruments_example_is_valid_yaml():
    text = (ROOT / 'g9auto/data/config.yaml').read_text(encoding='utf-8')
    block = text[text.index('# instruments:'):text.index('\ninstruments: []')]
    example = yaml.safe_load('\n'.join(line[2:] for line in block.splitlines()))
    for item in example['instruments']:
        assert find_profile({'instruments': [item]}, item['type'], item['serial'])


def test_list_without_any_calibrated_instrument(fg5, config):
    # The table then has no columns red, blue and frequency at all
    assert not {'red', 'blue', 'frequency'} & set(fg5.index)
    row, _ = match_project(fg5, config, FG5)
    assert row[['red', 'blue', 'frequency']].isna().all()


def test_system_tab_changes_nothing_for_an_unknown_fg5(fg5, config, monkeypatch):
    class Page:
        def selected_text(self):
            return 'WEO100'
    monkeypatch.setattr(core, 'select_tab', lambda *args: Page())
    monkeypatch.setattr(core, '_combo', lambda page, control: page)
    monkeypatch.setattr(core, 'button', lambda *args: pytest.fail('a dialog was opened'))
    row, used = match_project(fg5, config, FG5)
    core.system_tab(None, None, row, used)
