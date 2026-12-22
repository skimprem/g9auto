"""
Reliable access to g9 windows: explicit waits, verified input, clear errors.

Everything is done with messages to the controls. Nothing is typed into the
active window, so another window may have the focus.
"""

import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from pywinauto import timings
from pywinauto.findwindows import ElementNotFoundError

from g9auto.controls import DIALOG_CLASS, OK
from g9auto.errors import GuiError
from g9auto.logger import get_logger

log = get_logger()

POLL = 0.1
CLICK_RETRY = 2.0
WM_COMMAND = 0x0111
EN_KILLFOCUS = 0x0200


def open_dialogs(app):
    '''Visible dialogs of g9'''
    return app.windows(class_name=DIALOG_CLASS, visible_only=True)


def describe_dialog(dialog):
    '''Title, messages and buttons of a dialog in one line'''
    texts = []
    for control in dialog.children():
        if control.class_name() in ('Static', 'Edit', 'Button') and control.is_visible():
            text = ' '.join((control.window_text() or '').split())
            if text:
                texts.append(text)
    return f'"{dialog.window_text()}": ' + ' | '.join(texts)[:500]


def describe_state(app):
    dialogs = open_dialogs(app)
    if not dialogs:
        return 'no dialog is open'
    return 'open dialog ' + '; '.join(describe_dialog(dialog) for dialog in dialogs)


def wait_until(app, condition, timeout, what):
    '''Wait until condition() is true; GuiError tells which dialog is open.'''
    deadline = time.monotonic() + timeout
    while True:
        result = condition()
        if result:
            return result
        if time.monotonic() > deadline:
            raise GuiError(f'{what}: no result in {timeout:g} s, {describe_state(app)}')
        time.sleep(POLL)


def wait_main_ready(app, main, timeout=30.0):
    '''Wait until the main window accepts menu commands.'''
    wait_until(app, lambda: main.is_enabled() and not open_dialogs(app), timeout,
               'g9 main window is blocked')


def wait_dialog(app, title, timeout=10.0):
    '''Wait for a dialog with the exact title and return it.'''
    dialog = app.window(title=title, class_name=DIALOG_CLASS)
    try:
        dialog.wait('visible enabled', timeout=timeout)
    except (timings.TimeoutError, ElementNotFoundError) as error:
        raise GuiError(f'dialog "{title}" did not open, {describe_state(app)}') from error
    return dialog


def button(dialog, control_id):
    return dialog.child_window(control_id=control_id, class_name='Button')


def close_dialog(app, dialog, title, button_id=OK, timeout=10.0):
    '''
    Press the button and wait until the dialog is closed.

    g9 sometimes loses a click. The button is pressed again if the dialog is
    still open and enabled; it is disabled while g9 shows a message above it.
    '''
    window = dialog.wrapper_object()
    pressed = time.monotonic()
    button(dialog, button_id).click()

    def closed():
        nonlocal pressed
        if window.handle not in [d.handle for d in open_dialogs(app)]:
            return True
        if time.monotonic() - pressed > CLICK_RETRY and window.is_enabled():
            log.warning(f'"{title}" is still open, the button is pressed again')
            pressed = time.monotonic()
            button(dialog, button_id).click()
        return False

    wait_until(app, closed, timeout, f'dialog "{title}" was not closed')


@contextmanager
def dialog_opened_by(app, action, title, close_with=OK):
    '''Open a dialog with action() and close it after the block.'''
    action()
    dialog = wait_dialog(app, title)
    log.ok(f'"{title}" opened')
    yield dialog
    close_dialog(app, dialog, title, close_with)
    log.ok(f'"{title}" closed')


def _same(actual, expected):
    if actual == expected:
        return True
    try:
        a, b = float(actual), float(expected)
    except ValueError:
        return False
    return abs(a - b) <= 1e-12 * max(abs(a), abs(b))


def fill(dialog, control_id, value, name):
    '''Set the text of an edit field and check it by reading the field back.'''
    text = str(value)
    edit = dialog.child_window(control_id=control_id, class_name='Edit')
    edit.set_text(text)
    actual = edit.window_text()
    if not _same(actual, text):
        raise GuiError(f'{name}: the field has {actual!r} after writing {text!r}')
    log.ok(f'{name}: {text}')


def notify_focus_lost(page, control_id):
    '''
    Tell the page that the edit field has lost the focus.

    g9 stores the comments only on this notification; without it the text is
    visible in the field but is not saved.
    '''
    edit = page.child_window(control_id=control_id, class_name='Edit').wrapper_object()
    page.wrapper_object().send_message(WM_COMMAND, (EN_KILLFOCUS << 16) | control_id, edit.handle)


def set_checkbox(dialog, control_id, state, name):
    '''Set a check box and check the result.'''
    box = button(dialog, control_id)
    if bool(box.get_check_state()) != bool(state):
        box.click()
        deadline = time.monotonic() + 2
        while bool(box.get_check_state()) != bool(state):
            if time.monotonic() > deadline:
                raise GuiError(f'{name}: the check box cannot be set to {state}')
            time.sleep(POLL)
    log.ok(f'{name}: {state}')


def select_tab(app, dialog, tab):
    '''Select a tab of the Setup dialog and return its page.'''
    index, title = tab
    dialog.child_window(class_name='SysTabControl32').select(index)
    page = dialog.child_window(title=title, class_name=DIALOG_CLASS)
    wait_until(app, lambda: page.exists() and page.is_visible(), 10, f'tab {title}')
    log.section(f'{title} Tab')
    return page


def save_screenshot(config):
    '''Save the screen to <log_dir>/screenshots and return the path (None if it fails).'''
    try:
        from PIL import ImageGrab
        folder = Path((config.get('logging') or {}).get('log_dir') or 'logs') / 'screenshots'
        folder.mkdir(parents=True, exist_ok=True)
        path = (folder / f'g9auto_{datetime.now():%Y%m%d_%H%M%S_%f}.png').resolve()
        ImageGrab.grab(all_screens=True).save(path)
        return path
    except Exception as error:  # must not hide the original failure
        log.warning(f'Screenshot failed: {error}')
        return None


def file_version(path):
    '''Version of an exe file, e.g. "9.21.1.14"'''
    try:
        import win32api
        info = win32api.GetFileVersionInfo(str(path), '\\')
        high, low = info['FileVersionMS'], info['FileVersionLS']
        return f'{high >> 16}.{high & 0xffff}.{low >> 16}.{low & 0xffff}'
    except Exception as error:
        return f'unknown ({error})'
