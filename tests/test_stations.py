"""process_stations and the command line with a fake g9."""

import sys

import pandas as pd
import pytest
import yaml

from g9auto import cli, core
from g9auto.instruments import ProjectInfo
from g9auto.site import prepare_site


@pytest.fixture
def gui(monkeypatch, fake_g9):
    """Replace every function that touches the g9 window."""
    class Log(list):
        info = ProjectInfo('A10', '063', 'L Series', 71.7, -1.0)

    log = Log()

    class App:
        def kill(self):
            log.append('kill')

    class Main:
        def window_text(self):
            return 'Micro-g - 1303_akto.fg5'

    monkeypatch.setattr(core, 'start_g9', lambda config: log.append('start') or (App(), Main()))
    monkeypatch.setattr(core, 'read_project_info', lambda app, main: log.info)
    monkeypatch.setattr(core, 'prepare_workspace', lambda path: path)
    monkeypatch.setattr(core, 'save_screenshot', lambda config: log.append('screenshot'))
    monkeypatch.setattr(core, 'open_project', lambda app, main, path: log.append('open'))
    monkeypatch.setattr(core, 'close_project', lambda app, main: log.append('close'))
    monkeypatch.setattr(core, 'close_app', lambda app, main: log.append('exit'))
    monkeypatch.setattr(
        core, 'run_single_pass',
        lambda app, main, path, row, config, *args: fake_g9.run_pass(row, *args))
    return log


def test_full_station(row, config, gui, fake_g9):
    results, outcomes = core.process_stations(pd.DataFrame([row]), config)
    assert fake_g9.calls == ['1303_akto_0', '1303_akto_vgg', None]
    assert outcomes == [('akto 1303', True, '980964737.41 µGal')]
    assert len(results) == 2
    assert gui == ['start', 'open', 'close', 'exit']


def test_failed_station_does_not_stop_the_list(site, config, gui, fake_g9):
    bad = prepare_site({**site, 'site': 'bad', 'setup_height': 1.0}, config)
    good = prepare_site(site, config)
    _, outcomes = core.process_stations(pd.DataFrame([bad, good]), config)
    assert [o.ok for o in outcomes] == [False, True]
    assert 'Setup Height' in outcomes[0].detail
    assert fake_g9.calls == ['1303_akto_0', '1303_akto_vgg', None]  # nothing for the bad one
    assert gui == ['start', 'open', 'close', 'open', 'close', 'exit']


def test_g9_is_restarted_after_a_window_failure(row, config, gui, monkeypatch):
    attempts = iter([RuntimeError('ElementNotEnabled'), None])

    def open_project(app, main, path):
        if error := next(attempts):
            raise error

    monkeypatch.setattr(core, 'open_project', open_project)
    _, outcomes = core.process_stations(pd.DataFrame([row, row]), config)
    assert [o.ok for o in outcomes] == [False, True]
    assert gui == ['start', 'screenshot', 'kill', 'start', 'close', 'exit']


def test_final_report_with_other_parameters_is_rejected(row, config, gui, fake_g9, monkeypatch):
    def wrong_gradient(app, main, path, row, config, vgg, vgg_ste, transfer, name=None):
        fake_g9.run_pass(row, vgg if name else 0.0, vgg_ste, transfer, name)

    monkeypatch.setattr(core, 'run_single_pass', wrong_gradient)
    results, outcomes = core.process_stations(pd.DataFrame([row]), config)
    assert results == [] and 'Gradient: report has 0.0, requested -2.7385' in outcomes[0].detail


def test_foreign_a10_never_gets_the_calibration(row, config, gui, monkeypatch):
    gui.info = gui.info._replace(serial='099')
    seen = []
    monkeypatch.setattr(core, 'run_single_pass', lambda app, main, path, row, config, *args: seen.append((row, config)))
    _, outcomes = core.process_stations(pd.DataFrame([row]), config)
    used, used_config = seen[0]
    assert not outcomes[0].ok  # the fake pass writes no reports
    assert pd.isna(used['red']) and pd.isna(used['blue']) and pd.isna(used['frequency'])
    assert used_config['corrections'] is None and used_config['uncertainties'] is None


def test_project_changed_after_reused_passes(row, config, gui, fake_g9, monkeypatch):
    core.process_stations(pd.DataFrame([row]), config)
    fake_g9.calls.clear()
    results = iter([['Fringe Start: 3 and 4'], []])
    monkeypatch.setattr(core, 'check_same_settings', lambda a, b: next(results))
    _, outcomes = core.process_stations(pd.DataFrame([row]), config)
    assert outcomes[0].ok
    assert fake_g9.calls == [None, '1303_akto_0', '1303_akto_vgg', None]


def run_cli(monkeypatch, *args):
    monkeypatch.setattr(sys, 'argv', ['g9auto', 'run', *map(str, args)])
    cli.main()


@pytest.fixture
def config_file(tmp_path, config):
    config['logging'] = {'log_to_file': False}
    path = tmp_path / 'config.yaml'
    path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding='utf-8')
    return path


def test_cli_yaml_mode(tmp_path, site, config_file, gui, fake_g9, monkeypatch, capsys):
    path = tmp_path / 'site.yaml'
    path.write_text(yaml.safe_dump(site), encoding='utf-8')
    run_cli(monkeypatch, '--site', path, '--config', config_file)
    assert 'Summary: 1 of 1' in capsys.readouterr().out
    fake_g9.calls.clear()
    run_cli(monkeypatch, '--site', path, '--config', config_file, '--force')
    assert len(fake_g9.calls) == 3


def test_cli_summary_and_exit_code(tmp_path, site, config_file, gui, monkeypatch, capsys):
    path = tmp_path / 'sites.csv'
    pd.DataFrame([site, {**site, 'site': 'late', 'date': '2026-03-01'}]).to_csv(path, sep=';', index=False)
    with pytest.raises(SystemExit) as stop:
        run_cli(monkeypatch, '--data', path, '--config', config_file)
    out = capsys.readouterr().out
    assert stop.value.code == 1
    assert 'Summary: 1 of 2' in out and 'processed  akto 1303: 980964737.41' in out
    assert 'skipped    late 1303: Date 2026-03-01 is outside' in out


def test_wrong_input_does_not_start_g9(tmp_path, site, config_file, gui, monkeypatch):
    path = tmp_path / 'sites.csv'
    pd.DataFrame([{**site, 'date': '2026-03-01'}]).to_csv(path, sep=';', index=False)
    with pytest.raises(SystemExit):
        run_cli(monkeypatch, '--data', path, '--config', config_file)
    assert gui == []


def test_wrong_ocean_load_section_stops_before_g9(tmp_path, site, config, config_file, gui, monkeypatch, capsys):
    config['ocean_load'] = {'model': 'FES'}
    config_file.write_text(yaml.safe_dump(config, allow_unicode=True), encoding='utf-8')
    path = tmp_path / 'site.yaml'
    path.write_text(yaml.safe_dump(site), encoding='utf-8')
    with pytest.raises(SystemExit) as stop:
        run_cli(monkeypatch, '--site', path, '--config', config_file)
    assert stop.value.code == 1 and gui == []
    assert 'ocean_load.model' in capsys.readouterr().out
