import math

import pandas as pd
import pytest
import yaml

from conftest import ROOT
from g9auto import site as site_module
from g9auto.calibration import interpolate
from g9auto.errors import InputError
from g9auto.site import prepare_dataframe, prepare_rows, prepare_site


def test_heights_follow_g9_sign(site, config):
    row = prepare_site({**site, 'h_eff': 67.31}, config)
    assert row['h_eff_plate'] == pytest.approx(68.31)
    row = prepare_site({**site, 'h_eff_plate': 68.31}, config)
    assert row['h_eff'] == pytest.approx(67.31)


@pytest.mark.parametrize('extra, message', [
    ({'h_eff': 0.6731}, 'metres'),
    ({'h_eff_plate': 0.682}, 'metres'),
    ({'transfer_height': 1.25}, 'metres'),
    ({'h_eff': 673.1}, 'plausible'),
    ({'setup_height': 700}, 'plausible'),
    ({'h_eff': 67.31, 'h_eff_plate': 66.31}, 'contradicts'),
    ({'setup_height': math.nan}, 'setup_height'),
    ({'code': ' '}, 'code'),
    ({'latitude': 'north'}, 'not a number'),
    ({'date': '12.08.2023'}, 'YYYY-MM-DD'),
    ({'fg5_file': 'nowhere.fg5'}, 'not found'),
    ({'red': 632990.27}, 'wavelength'),
    ({'frequency': 10.0}, 'Hz'),
])
def test_wrong_input_is_rejected(site, config, extra, message):
    with pytest.raises(InputError, match=message):
        prepare_site({**site, **extra}, config)


@pytest.mark.parametrize('height', [0.0, 21.0, 67.31, 125.0])
def test_transfer_heights_in_cm_are_accepted(site, config, height):
    assert prepare_site({**site, 'transfer_height': height}, config)['transfer_height'] == height


@pytest.mark.parametrize('date, instrument', [('2026-03-01', 'laser'), ('2025-03-01', 'rubidium')])
def test_date_outside_calibration(site, config, date, instrument):
    with pytest.raises(InputError, match=rf'{date} is outside the {instrument}.*\[2022-08-01, '):
        prepare_site({**site, 'date': date}, config)


def test_explicit_clock_needs_only_laser_calibration(site, config):
    row = prepare_site({**site, 'date': '2025-03-01', 'frequency': 9999999.9974}, config)
    assert row['frequency'] == 9999999.9974 and 632.99 < row['red'] < 632.991


def test_missing_calibration_section(site, config):
    del config['calibration']  # the project values are kept
    row = prepare_site(site, config)
    assert not {'red', 'blue', 'frequency'} & set(row)


def test_empty_csv_cells_are_interpolated(site, config):
    row = prepare_site(pd.Series({**site, 'red': math.nan, 'blue': math.nan, 'frequency': math.nan}), config)
    expected = interpolate(config, '2023-07-28')
    assert (row['red'], row['blue']) == (expected['red'], expected['blue'])
    assert row['frequency'] == expected['frequency_hz']


def test_empty_polar_cells_use_iers(site, config, monkeypatch):
    monkeypatch.setattr(site_module, '_polar_motion_for_date', lambda date: (0.1, 0.2))
    row = prepare_site({**site, 'polar_x': math.nan, 'polar_y': None}, config)
    assert (row['polar_x'], row['polar_y']) == (0.1, 0.2)


def test_csv_and_yaml_give_the_same_row(config, monkeypatch):
    monkeypatch.setattr(site_module, '_polar_motion_for_date', lambda date: (0.1, 0.2))
    example = ROOT / 'example'
    raw = yaml.safe_load((example / 'site_akto.yaml').read_text(encoding='utf-8'))
    from_yaml = prepare_site(raw, config, example)
    table = pd.read_csv(example / 'sites_akto_batch.csv', sep=';', dtype={'site': str, 'code': str})
    from_csv = prepare_dataframe(table, config, example).iloc[0].to_dict()
    assert from_yaml == from_csv
    assert (from_yaml['site'], from_yaml['code']) == ('akto', '1303')


def test_old_yaml_names_are_accepted(site, config):
    old = {k: v for k, v in site.items() if k in ('fg5_file', 'date')}
    old['site'] = {k: v for k, v in site.items() if k not in ('fg5_file', 'date', 'site', 'a', 'b')}
    old['site'].update(name='akto', gradient=-3.1, gradient_ste=0.02)
    row = prepare_site(old, config)
    assert (row['site'], row['vgg'], row['vgg_ste']) == ('akto', -3.1, 0.02)


def test_template_is_valid(config, tmp_path, monkeypatch):
    monkeypatch.setattr(site_module, '_polar_motion_for_date', lambda date: (0.1, 0.2))
    raw = yaml.safe_load((ROOT / 'g9auto/data/site_template.yaml').read_text(encoding='utf-8'))
    raw['fg5_file'] = 'x.fg5'
    (tmp_path / 'x.fg5').write_bytes(b'')
    assert prepare_site(raw, config, tmp_path)['site'] == 'Aktobe'


def test_bad_row_does_not_hide_good_ones(site, config):
    good, bad = prepare_rows([site, {**site, 'site': 'late', 'date': '2026-03-01'}], config)
    assert [r['site'] for r in good] == ['akto']
    assert bad[0][0] == 'late 1303' and '2026-03-01' in bad[0][1]
