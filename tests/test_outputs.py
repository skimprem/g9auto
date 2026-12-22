import pytest

from g9auto import controls as ids
from g9auto import core, outputs
from g9auto.errors import GuiError, InputError


def test_default_config_writes_no_optional_files(config):
    assert set(outputs.get_settings(config).values()) == {False}
    assert outputs.get_settings({}) == {}
    assert outputs.requested_files('x.project.txt', config) == []


@pytest.mark.parametrize('section', [{'drop': True}, {'drops': 'yes'}])
def test_wrong_settings(section):
    with pytest.raises(InputError, match='output'):
        outputs.get_settings({'output': section})


def test_every_setting_has_a_control():
    assert set(ids.TextOutput.CHECKBOXES) == set(outputs.PASS_FILES)


def test_missing_and_old_files(tmp_path):
    report = str(tmp_path / 'a_0.project.txt')
    config = {'output': {'drops': True, 'raw': False}}
    drops = tmp_path / 'a_0.drop.txt'
    assert outputs.missing_files(report, config) == [str(drops)]
    drops.write_text('')
    assert outputs.missing_files(report, config) == [str(drops)]
    drops.write_text('x')
    assert outputs.missing_files(report, config) == []

    keep = [tmp_path / name for name in ('a.drop.txt', 'a_0.set.txt', 'a_0.project.txt', 'a_0001.gsf')]
    for path in [*keep, tmp_path / 'a_0.gsf.txt']:
        path.write_text('x')
    outputs.remove_old_files(report)
    assert sorted(tmp_path.iterdir()) == sorted(keep)


def test_passes_without_drops_are_not_reused(row, config, fake_g9, tmp_path):
    from g9auto.params import load_pair
    fake_g9.run_pass(row, 0.0, 0.03, 0.0, '1303_akto_0')
    fake_g9.run_pass(row, -3.086, 0.03, 0.0, '1303_akto_vgg')
    assert load_pair(row, config, row['fg5_file'])[2] == []
    config['output']['drops'] = True
    assert load_pair(row, config, row['fg5_file'])[2] == [
        '_0: 1303_akto_0.drop.txt: no such file', '_vgg: 1303_akto_vgg.drop.txt: no such file']


@pytest.mark.parametrize('text, writes, error', [
    ('Export Complete.', True, None),
    ('Export Complete.', False, 'did not write'),
    ('Disk is full', True, 'unexpected dialog.*Disk is full')])
def test_export(tmp_path, monkeypatch, text, writes, error):
    class Main:
        def menu_select(self, path):
            assert path == ids.Menu.EXPORT
            for name in ('a.fg5.txt', 'a.gsf.txt') if writes else ():
                (tmp_path / name).write_text('x')

    monkeypatch.setattr(core, 'wait_main_ready', lambda *args: None)
    monkeypatch.setattr(core, 'open_dialogs', lambda app: ['message'])
    monkeypatch.setattr(core, 'describe_dialog', lambda dialog: text)
    monkeypatch.setattr(core, 'wait_dialog', lambda app, title: 'message')
    monkeypatch.setattr(core, 'close_dialog', lambda *args: None)
    if error:
        with pytest.raises(GuiError, match=error):
            core.export_project(None, Main(), str(tmp_path / 'a.fg5'))
    else:
        core.export_project(None, Main(), str(tmp_path / 'a.fg5'))
