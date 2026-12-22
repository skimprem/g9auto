import pandas as pd
import pytest

from g9auto.errors import StationError
from g9auto.params import resolve_g9_params, two_pass_h_eff
from g9auto.site import prepare_site


def no_pass(*args):
    raise AssertionError('g9 must not be started')


def test_explicit_h_eff_is_the_transfer_height(site, config):
    row = pd.Series(prepare_site({**site, 'h_eff': 67.31}, config))
    params = resolve_g9_params(row, config, no_pass)
    assert params['h_eff_plate'] == pytest.approx(68.31)
    assert params['transfer_height'] == pytest.approx(67.31)
    assert params['vgg'] == pytest.approx(-2.7385847)


def test_two_pass_result(row, config):
    params = resolve_g9_params(row, config, lambda: 67.314)
    assert params['h_eff_plate'] == pytest.approx(68.314)
    assert params['transfer_height'] == pytest.approx(67.314)
    assert params['vgg_ste'] == pytest.approx(0.0212, abs=5e-5)  # as in run2.log


def test_implausible_two_pass_result(row, config):
    with pytest.raises(StationError, match='plausible'):
        resolve_g9_params(row, config, lambda: 3.0)


def test_missing_gradient_is_found_before_g9(row, config):
    with pytest.raises(StationError, match='vgg is missing'):
        resolve_g9_params(row.drop(['a', 'b']), config, no_pass)


def test_failed_passes_give_a_station_error(row, config):
    with pytest.raises(StationError, match='_0.project.txt: no such file'):
        two_pass_h_eff(row, config, row['fg5_file'], lambda *args: None)


def run(row, config, fake, **kwargs):
    fake.calls.clear()
    h_eff, _ = two_pass_h_eff(
        row, config, row['fg5_file'], lambda *args: fake.run_pass(row, *args), **kwargs)
    return h_eff, fake.calls


BOTH = ['1303_akto_0', '1303_akto_vgg']


def test_reports_are_reused_only_when_valid(row, config, fake_g9):
    h_eff, calls = run(row, config, fake_g9)
    assert calls == BOTH and h_eff == pytest.approx(67.314, abs=0.01)
    assert run(row, config, fake_g9)[1] == []
    assert run(row, config, fake_g9, force=True)[1] == BOTH


@pytest.mark.parametrize('name, delta', [
    ('blue', 1e-7), ('red', 1e-7), ('frequency', 1e-3), ('polar_x', 0.01), ('elevation', 1.0)])
def test_changed_parameter_forces_recalculation(row, config, fake_g9, name, delta):
    run(row, config, fake_g9)
    row[name] += delta
    if name in ('polar_x', 'elevation'):  # the fake g9 does not write these
        with pytest.raises(StationError):
            run(row, config, fake_g9)
    else:
        run(row, config, fake_g9)
    assert fake_g9.calls == BOTH


def test_changed_correction_forces_recalculation(row, config, fake_g9):
    run(row, config, fake_g9)
    config['corrections']['values']['Diffraction Correction'] = '1.5'
    with pytest.raises(StationError, match='Diffraction: report has 1.2, requested 1.5'):
        run(row, config, fake_g9)
    assert fake_g9.calls == BOTH


def test_pair_with_different_blue_is_not_reused(row, config, fake_g9):
    fake_g9.run_pass(row, 0.0, 0.03, 0.0, BOTH[0])
    fake_g9.run_pass({**row, 'blue': row['blue'] + 1e-7}, -3.086, 0.03, 0.0, BOTH[1])
    calls = []
    with pytest.raises(StationError, match='Blue Lock'):
        two_pass_h_eff(row, config, row['fg5_file'], lambda *args: calls.append(args[-1]))
    assert calls == BOTH


def test_wrong_setup_height_sign_is_found(row, config, fake_g9):
    row['setup_height'] = 1.0
    with pytest.raises(StationError, match='Setup Height: report has -1.0, requested 1'):
        run(row, config, fake_g9)
