"""Window logic with fake windows: no g9 is needed."""

import os

import pytest

from g9auto import controls as ids
from g9auto import core, gui
from g9auto.errors import GuiError


class Control:
    def __init__(self, text='', control_class='Edit', accepts=True, checked=0):
        self.text, self.control_class, self.accepts, self.checked = text, control_class, accepts, checked

    def class_name(self):
        return self.control_class

    def window_text(self):
        return self.text

    def is_visible(self):
        return True

    def set_text(self, text):
        if self.accepts:
            self.text = text

    def get_check_state(self):
        return self.checked

    def click(self):
        if self.accepts:
            self.checked = 1 - self.checked


class Dialog(Control):
    def __init__(self, title, *controls, **by_id):
        super().__init__(title, ids.DIALOG_CLASS)
        self.controls = list(controls)

    def children(self):
        return self.controls

    def child_window(self, control_id=None, class_name=None):
        return self.controls[0]


class App:
    def __init__(self, *dialogs):
        self.dialogs = list(dialogs)

    def windows(self, **kwargs):
        return self.dialogs


class Main:
    enabled = True

    def is_enabled(self):
        return self.enabled


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(gui.time, 'sleep', lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(gui.time, 'monotonic', lambda: clock[0])
    return clock


def test_blocked_main_window_error_names_the_dialog():
    app = App(Dialog('g', Control('Delta factor file entered does not exist.', 'Static')))
    with pytest.raises(GuiError, match='main window is blocked.*Delta factor file'):
        gui.wait_main_ready(app, Main(), timeout=1)


def test_field_that_does_not_accept_text_is_an_error():
    with pytest.raises(GuiError, match="Blue Lock: the field has '1' after writing '632.99'"):
        gui.fill(Dialog('L', Control('1', accepts=False)), 0, 632.99, 'Blue Lock')


def test_number_reformatted_by_the_field_is_accepted():
    edit = Control()
    edit.set_text = lambda text: setattr(edit, 'text', '1.20')
    gui.fill(Dialog('L', edit), 0, '1.2', 'Diffraction')


def test_checkbox():
    box = Control(control_class='Button', checked=1)
    gui.set_checkbox(Dialog('C', box), 0, False, 'Tilt')
    assert box.checked == 0
    box.accepts = False
    with pytest.raises(GuiError, match='Tilt'):
        gui.set_checkbox(Dialog('C', box), 0, True, 'Tilt')


# ── wait_processing ──────────────────────────────────────────────────────────

@pytest.fixture
def processing(tmp_path, monkeypatch, no_sleep):
    """Scripted g9: ``script(second)`` may write files; ``end`` is when Go is enabled."""
    report = str(tmp_path / 'x.project.txt')

    def run(script, end, timeout=60, app=None):
        before = [core._stamp(p) for p in (report, core.set_report_path(report))]
        done = set()

        def can_start(main):
            second = int(no_sleep[0])
            if second not in done:
                done.add(second)
                script(second)
            return no_sleep[0] >= end

        monkeypatch.setattr(core, 'can_start', can_start)
        core.wait_processing(app or App(), None, report, before, timeout)

    run.report = report
    return run


def write(path, size):
    with open(path, 'wb') as file:
        file.write(b'x' * size)


def test_processing_longer_than_the_timeout_is_not_an_error(processing):
    def script(second):
        if second % 30 == 1:
            write(processing.report, 10)
            write(core.set_report_path(processing.report), second)
    processing(script, end=400)


def test_no_progress(processing):
    with pytest.raises(GuiError, match='no progress in 60 s'):
        processing(lambda second: None, end=1000)


def test_old_reports_are_not_taken_for_new(processing):
    write(processing.report, 10)
    write(core.set_report_path(processing.report), 10)
    with pytest.raises(GuiError, match='did not write'):
        processing(lambda second: None, end=5)


def test_dialog_during_processing(processing):
    with pytest.raises(GuiError, match='blocked by "g": No file'):
        processing(lambda second: None, end=5, app=App(Dialog('g', Control('No file', 'Static'))))


# ── start_processing ─────────────────────────────────────────────────────────

class G9Names:
    """Behaviour of Process->Go seen in g9 9.21: only <project>.project.txt is checked."""

    def __init__(self, folder, monkeypatch, offers_name=True):
        self.project = str(folder / 'x.fg5')
        self.folder, self.written, self.dialogs = folder, None, []
        monkeypatch.setattr(core, 'open_dialogs', lambda app: self.dialogs)
        monkeypatch.setattr(core, 'wait_dialog', lambda app, title: self.dialogs[-1])
        monkeypatch.setattr(core, 'can_start', lambda main: self.written is None)
        monkeypatch.setattr(core, 'button', lambda dialog, control_id: self)
        monkeypatch.setattr(core, 'fill', lambda dialog, control_id, value, name: setattr(self, 'name', value))
        monkeypatch.setattr(core, 'close_dialog', self.close)
        monkeypatch.setattr(core, 'wait_until', lambda app, condition, timeout, what: condition())

    def menu_select(self, path):
        self.name = 'x'
        self.check()

    def check(self):
        path = self.folder / f'{self.name}.project.txt'
        if path.exists():
            self.dialogs = [Dialog(ids.Title.OVERRIDE, Control(f'{path} already exits.  Overwrite?'))]
        else:
            self.written = self.name

    def click(self):  # "No" in Override Dialog
        self.dialogs.append(Dialog(ids.Title.CHANGE_FILE_NAME))

    def close(self, app, dialog, title, button_id=ids.OK):
        self.dialogs = []
        if title == ids.Title.CHANGE_FILE_NAME:
            self.check()
        else:
            assert button_id == ids.Override.YES
            self.written = self.name


@pytest.mark.parametrize('existing', [[], ['x'], ['x', 'x_0']])
@pytest.mark.parametrize('name', ['x_0', None])
def test_report_name_is_always_set(tmp_path, monkeypatch, existing, name):
    for stem in existing:
        write(tmp_path / f'{stem}.project.txt', 10)
    g9 = G9Names(tmp_path, monkeypatch)
    core.start_processing(None, g9, g9.project, core.report_txt_path(g9.project, name))
    assert g9.written == (name or 'x')


def test_unexpected_dialog_is_not_answered(tmp_path, monkeypatch):
    g9 = G9Names(tmp_path, monkeypatch)
    g9.menu_select = lambda path: setattr(g9, 'dialogs', [Dialog('g', Control('Build files now?', 'Static'))])
    with pytest.raises(GuiError, match='Build files now'):
        core.start_processing(None, g9, g9.project, core.report_txt_path(g9.project))
    assert g9.written is None


@pytest.mark.parametrize('fails', [False, True])
def test_empty_placeholder_is_removed(tmp_path, monkeypatch, row, config, fails):
    monkeypatch.setattr(core, 'select_outputs', lambda *args: None)
    project = str(tmp_path / 'x.fg5')

    def wait_processing(*args):
        assert os.path.exists(core.report_txt_path(project)) or not args
        if fails:
            raise GuiError('stop')

    def start_processing(app, main, project_path, report_path):
        write(core.report_txt_path(project), 0)

    for name in ('setup_project', 'save_project'):
        monkeypatch.setattr(core, name, lambda *args: None)
    monkeypatch.setattr(core, 'start_processing', start_processing)
    monkeypatch.setattr(core, 'wait_processing', wait_processing)
    run = lambda: core.run_single_pass(None, None, project, row, config, 0.0, 0.03, 0.0, 'x_0')
    if fails:
        with pytest.raises(GuiError):
            run()
    else:
        run()
    assert not os.path.exists(core.report_txt_path(project))


class ClosingDialog(Dialog):
    """Closes at the click number `closes_at`; `enabled` is False under a message."""
    handle = 1

    def __init__(self, closes_at, enabled=True):
        super().__init__('Setup', self)
        self.closes_at, self.enabled, self.clicks = closes_at, enabled, 0
        self.app = App(self)

    def children(self):
        return []

    def wrapper_object(self):
        return self

    def is_enabled(self):
        return self.enabled

    def click(self):
        self.clicks += 1
        if self.clicks == self.closes_at:
            self.app.dialogs.clear()


@pytest.mark.parametrize('closes_at', [1, 2])
def test_lost_click_is_repeated(closes_at):
    dialog = ClosingDialog(closes_at)
    gui.close_dialog(dialog.app, dialog, 'Setup')
    assert dialog.clicks == closes_at


def test_dialog_under_a_message_is_not_clicked_again():
    dialog = ClosingDialog(closes_at=2, enabled=False)
    with pytest.raises(GuiError, match='"Setup" was not closed'):
        gui.close_dialog(dialog.app, dialog, 'Setup')
    assert dialog.clicks == 1
