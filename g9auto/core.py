import os
import time
import traceback
from datetime import datetime
from typing import NamedTuple

import pandas as pd
from pywinauto.application import Application, ProcessNotFoundError

from g9auto import controls as ids, ocean_load, outputs
from g9auto.checks import (
    check_labels, check_same_settings, expected_gravity_values, expected_uncertainties, load_checked,
    set_report_path,
)
from g9auto.errors import GuiError, StationError
from g9auto.gui import (
    POLL, button, close_dialog, describe_dialog, dialog_opened_by, file_version, fill,
    notify_focus_lost, open_dialogs, save_screenshot, select_tab, set_checkbox, wait_dialog, wait_main_ready,
    wait_until,
)
from g9auto.instruments import L_SERIES, WEO100, WEO200, ProjectInfo, match_project
from g9auto.loader import GRAVITY_KEY
from g9auto.logger import get_logger
from g9auto.params import report_txt_path, resolve_g9_params, two_pass_h_eff
from g9auto.workspace import prepare_workspace

log = get_logger()

DEFAULT_TIMEOUT = 60  # s without progress
EXPORT_TIMEOUT = 300  # s, the text of the drops may be more than 100 MB
OCEAN_LOAD_TIMEOUT = 900  # s, FES2004 reads more than 1 GB of wave files


# ── Project ──────────────────────────────────────────────────────────────────

def open_project(app, main, project_path):
    '''Open a project and check that g9 has opened exactly this one'''
    wait_main_ready(app, main)
    main.menu_select(ids.Menu.OPEN)
    # The title of the standard dialog follows the language of Windows
    dialog = app.window(class_name=ids.DIALOG_CLASS)
    wait_until(app, lambda: dialog.exists() and dialog.is_enabled(), 10, 'file dialog')
    fill(dialog, dialog.child_window(class_name='Edit').control_id(), project_path, 'Project path')
    close_dialog(app, dialog, 'Open Project')

    title = f'Micro-g - {os.path.basename(project_path)}'
    wait_until(app, lambda: main.window_text().lower() == title.lower(), 30,
               f'project {project_path} was not opened')
    wait_main_ready(app, main)
    log.debug("Project opened")


def save_project(app, main):
    '''Save project using the main window's menu'''
    wait_main_ready(app, main)
    main.menu_select(ids.Menu.SAVE)
    wait_main_ready(app, main)
    log.info("Project Saved")


def close_project(app, main):
    '''Close project using the main window's menu'''
    wait_main_ready(app, main)
    main.menu_select(ids.Menu.CLOSE)
    wait_until(app, lambda: '.fg5' not in main.window_text().lower(), 10,
               'project was not closed')
    log.info("Project Closed")


# ── Setup dialog ─────────────────────────────────────────────────────────────

def information_tab(app, setup, row):
    '''Fill Information tab with data from DataFrame row'''
    page = select_tab(app, setup, ids.Tab.INFORMATION)
    field = ids.Information
    fill(page, field.NAME, row['site'], 'Name')
    fill(page, field.CODE, row['code'], 'Code')
    fill(page, field.LATITUDE, row['latitude'], 'Latitude')
    fill(page, field.LONGITUDE, row['longitude'], 'Longitude')
    fill(page, field.ELEVATION, row['elevation'], 'Elevation')
    fill(page, field.GRADIENT, row['vgg'], 'Gradient')
    fill(page, field.TRANSFER_HEIGHT, row['transfer_height'], 'Transfer Height')
    fill(page, field.POLAR_X, row['polar_x'], 'Polar X')
    fill(page, field.POLAR_Y, row['polar_y'], 'Polar Y')
    button(page, field.SET_PRESSURE).click()
    log.ok('Nominal pressure set from the elevation')


def system_tab(app, setup, row, config):
    '''Fill System tab with data from DataFrame row'''
    page = select_tab(app, setup, ids.Tab.SYSTEM)

    laser = _combo(page, ids.System.LASER_TYPE).selected_text()
    title, fields = _laser_fields(laser, row, config)
    if fields:
        with dialog_opened_by(app, button(page, ids.System.LASER_SETUP).click, title) as dialog:
            for control_id, value, name in fields:
                fill(dialog, control_id, value, name)
    else:
        log.ok(f'{laser}: project settings kept')

    if _given(row['frequency']):
        with dialog_opened_by(app, button(page, ids.System.ADVANCED).click,
                              ids.Title.ADVANCED) as dialog:
            fill(dialog, ids.Advanced.CLOCK_FREQUENCY, row['frequency'], 'Clock Frequency')


def _given(value):
    return value is not None and not pd.isna(value)


def _combo(page, control_id):
    return page.child_window(control_id=control_id, class_name='ComboBox')


def _laser_fields(laser, row, config):
    '''Title of the laser dialog and its fields to fill: only the values that are given'''
    settings = config.get('laser') or {}
    if laser == L_SERIES:
        title = ids.Title.LASER_L_SERIES
        fields = [(ids.LSeries.RED_LOCK, row['red'], 'Red Lock'),
                  (ids.LSeries.BLUE_LOCK, row['blue'], 'Blue Lock')]
    elif laser == WEO100:
        title = ids.Title.LASER_WEO100
        fields = [(ids.Weo100.PEAKS[peak], value, peak)
                  for peak, value in (settings.get('peaks') or {}).items()]
        fields.append((ids.Weo100.MODULATION_FREQUENCY, settings.get('modulation_frequency'),
                       'Modulation Frequency'))
    elif laser == WEO200:
        title = ids.Title.LASER_WEO200
        fields = [(ids.Weo200.WAVELENGTH, settings.get('wavelength'), 'Wavelength')]
    else:
        raise GuiError(f'laser type {laser} is not supported')
    return title, [field for field in fields if _given(field[1])]


def read_project_info(app, main):
    '''Read the instrument settings of the opened project without changing them'''
    wait_main_ready(app, main)
    with dialog_opened_by(app, lambda: main.menu_select(ids.Menu.SETUP), ids.Title.SETUP,
                          close_with=ids.CANCEL) as setup:
        page = select_tab(app, setup, ids.Tab.INFORMATION)
        setup_height = _read(page, ids.Information.SETUP_HEIGHT)
        page = select_tab(app, setup, ids.Tab.SYSTEM)
        model = _combo(page, ids.System.MODEL).selected_text()
        laser = _combo(page, ids.System.LASER_TYPE).selected_text()
        serial = _read(page, ids.System.SERIAL)
        with dialog_opened_by(app, button(page, ids.System.ADVANCED).click, ids.Title.ADVANCED,
                              close_with=ids.CANCEL) as dialog:
            factory_height = _read(dialog, ids.Advanced.FACTORY_HEIGHT)
    wait_main_ready(app, main)
    return ProjectInfo(model, serial.strip(), laser, float(factory_height), float(setup_height))


def _read(page, control_id):
    return page.child_window(control_id=control_id, class_name='Edit').window_text()


def ocean_load_files(app, page, project_path, row, config):
    '''Compute the ocean load and delta factor files with g9 if they are needed'''
    settings = ocean_load.get_settings(config)
    if _combo(page, ids.Control.TIDE).selected_text() != 'ETGTAB':
        return  # the other tide models use no files
    action = button(page, ids.Control.TIDE_SETUP).click
    with dialog_opened_by(app, action, ids.Title.ETGTAB, close_with=ids.CANCEL) as dialog:
        files = [_read(dialog, i) for i in (ids.Etgtab.DELTA_FACTOR_FILE, ids.Etgtab.OCEAN_LOAD_FILE)]
        load_on = bool(button(dialog, ids.Etgtab.LOAD_ON).get_check_state())
        potential = _read(dialog, ids.Etgtab.POTENTIAL_FILE)
        if not os.path.isfile(potential):
            raise StationError(f'tidal potential file {potential} not found')
        needed = ocean_load.must_compute(settings, project_path, *files, load_on)
    if not needed:
        return
    log.info(f'Ocean load: computing for {row["latitude"]}, {row["longitude"]}, model {settings.model}'
             f' (the project has {files[1]})')
    with dialog_opened_by(app, action, ids.Title.ETGTAB) as dialog:
        _run_ocean_load(app, dialog, project_path, row, settings.model)


def _run_ocean_load(app, etgtab, project_path, row, model):
    field = ids.OceanLoad
    targets = ocean_load.output_files(project_path, model)
    for path in targets:
        path.unlink(missing_ok=True)  # files of an earlier run in the working folder
    known = {dialog.handle for dialog in open_dialogs(app)}
    with dialog_opened_by(app, button(etgtab, ids.Etgtab.RUN_OCEAN_LOAD).click,
                          ids.Title.OCEAN_LOAD) as dialog:
        for control_id, name in ((field.LATITUDE, 'latitude'), (field.LONGITUDE, 'longitude'),
                                 (field.ELEVATION, 'elevation')):
            shown = float(_read(dialog, control_id))
            if abs(shown - float(row[name])) > 1e-6 * max(1, abs(shown)):
                raise GuiError(f'ocean load: {name} is {shown}, requested {row[name]}')
        with dialog_opened_by(app, button(dialog, field.TERMS_SETUP).click,
                              ids.Title.LOAD_TERMS) as terms:
            for control_id in ids.LoadTerms.MODELS[model]:
                set_checkbox(terms, control_id, True, model)
        fill(dialog, field.BASE_NAME, ocean_load.base_name(project_path, model), 'Base Name')
        fill(dialog, field.OUTPUT_FOLDER, str(targets[0].parent) + os.sep, 'Output Directory')
    # g9 does not answer while it reads the wave files, only its windows are watched
    wait_until(app, lambda: {d.handle for d in open_dialogs(app)} <= known,
               OCEAN_LOAD_TIMEOUT, 'ocean load was not computed')
    waves = ocean_load.check_files(project_path, model)
    for control_id, path in zip((ids.Etgtab.DELTA_FACTOR_FILE, ids.Etgtab.OCEAN_LOAD_FILE), targets):
        actual = _read(etgtab, control_id)
        if os.path.normcase(os.path.normpath(actual)) != os.path.normcase(str(path)):
            raise GuiError(f'ocean load: the project has {actual} instead of {path}')
    if not button(etgtab, ids.Etgtab.LOAD_ON).get_check_state():
        raise GuiError('ocean load: the correction was switched off')
    log.info(f'Ocean load: {targets[1].name}, ' + ', '.join(
        f'{name[1:]} {amplitude * 1e8:.3f}' for name, (amplitude, _) in list(waves.items())[:4]) + ' µGal')


def control_tab(app, setup, project_path, row, config):
    '''Fill Control tab with data from config'''
    page = select_tab(app, setup, ids.Tab.CONTROL)
    ocean_load_files(app, page, project_path, row, config)

    peak = (config.get('laser') or {}).get('peak')
    if peak:  # WEO100 only, see match_project
        set_checkbox(page, ids.Control.AUTO_PEAK, False, 'Auto Peak Detection')
        item = f'WEO100 {peak[1]}'
        _combo(page, ids.Control.PEAK).select(item)
        if _combo(page, ids.Control.PEAK).selected_text() != item:
            raise GuiError(f'laser peak {item} cannot be selected')
        log.ok(f'Peak: {item}')

    if corrections := config.get('corrections'):
        with dialog_opened_by(app, button(page, ids.Control.CORRECTIONS_SETUP).click,
                              ids.Title.CORRECTIONS) as dialog:
            # First the check boxes: they enable the value fields
            for name, state in (corrections.get('checkboxes') or {}).items():
                set_checkbox(dialog, _control(ids.Corrections.CHECKBOXES, name), state, name)
            for name, value in (corrections.get('values') or {}).items():
                control_id = _control(ids.Corrections.VALUES, name)
                if not value:
                    continue
                if dialog.child_window(control_id=control_id, class_name='Edit').is_enabled():
                    fill(dialog, control_id, value, name)
                else:
                    log.ok(f'{name}: correction is off')

    if row['instrument'] == 'A10':
        set_checkbox(page, ids.Control.SYSTEM_RESPONSE, False, 'System Response Compensation')

    values = dict(config.get('uncertainties') or {})
    if row['vgg_ste'] is not None:
        values['Grad. Uncert. (µGal/cm):'] = row['vgg_ste']
    if values:
        with dialog_opened_by(app, button(page, ids.Control.UNCERTAINTIES_SETUP).click,
                              ids.Title.UNCERTAINTIES) as dialog:
            for name, value in values.items():
                fill(dialog, _control(ids.Uncertainties.VALUES, name), value, name)
            button(dialog, ids.Uncertainties.UPDATE).click()


def _control(controls, name):
    if name not in controls:
        raise GuiError(f'config: unknown field {name!r}, expected one of {", ".join(controls)}')
    return controls[name]


def comments_text(config):
    if not config.get('comments_tab'):
        return None
    return (f"\n\n=== Reprocessing comments === \n\nDate: {datetime.now():%Y-%m-%d}"
            f"\n\n{config['comments_tab']['comments']}")


def comments_tab(app, setup, config):
    '''Fill Comments tab with data from config'''
    page = select_tab(app, setup, ids.Tab.COMMENTS)
    values = config['comments_tab']
    fill(page, ids.Comments.OPERATOR, values['operator'], 'Operator')
    fill(page, ids.Comments.INSTITUTION, values['institution'], 'Institution')
    fill(page, ids.Comments.TEXT, comments_text(config).replace('\n', '\r\n'), 'Comments')
    notify_focus_lost(page, ids.Comments.TEXT)


def setup_project(app, main, project_path, row, config):
    '''Fill the Setup dialog with data from DataFrame row and config'''
    wait_main_ready(app, main)
    with dialog_opened_by(app, lambda: main.menu_select(ids.Menu.SETUP), ids.Title.SETUP) as setup:
        information_tab(app, setup, row)
        system_tab(app, setup, row, config)
        control_tab(app, setup, project_path, row, config)
        if config.get('comments_tab'):
            comments_tab(app, setup, config)
    wait_main_ready(app, main)


# ── Processing ───────────────────────────────────────────────────────────────

def _stamp(path):
    '''Identity of the file contents, None if there is no file'''
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return None
    return info.st_mtime_ns, info.st_size


def can_start(main):
    '''Process->Go is disabled while g9 is processing'''
    return main.menu_item(ids.Menu.GO).is_enabled()


def start_processing(app, main, project_path, report_path):
    '''
    Start Process->Go so that the reports get the requested name.

    g9 offers another name only if <project>.project.txt already exists, so an
    empty file is put there when a name different from the project is needed.
    '''
    main_report = report_txt_path(project_path)
    if report_path != main_report and not os.path.exists(main_report):
        with open(main_report, 'wb'):
            pass

    main.menu_select(ids.Menu.GO)
    renamed = False
    while True:
        wait_until(app, lambda: open_dialogs(app) or not can_start(main), 15,
                   'processing did not start')
        dialogs = open_dialogs(app)
        if not dialogs:
            break
        if dialogs[0].window_text() != ids.Title.OVERRIDE:
            raise GuiError(f'unexpected dialog {describe_dialog(dialogs[0])}')
        override = wait_dialog(app, ids.Title.OVERRIDE)
        message = override.child_window(control_id=ids.Override.MESSAGE, class_name='Edit').window_text()
        if os.path.basename(report_path).lower() in message.lower():
            close_dialog(app, override, ids.Title.OVERRIDE, ids.Override.YES)
        elif not renamed and report_path != main_report:
            button(override, ids.Override.NO).click()
            rename = wait_dialog(app, ids.Title.CHANGE_FILE_NAME)
            name = os.path.basename(report_path).removesuffix('.project.txt')
            fill(rename, ids.ChangeFileName.NEW_NAME, name, 'Report name')
            close_dialog(app, rename, ids.Title.CHANGE_FILE_NAME)
            renamed = True
        else:
            raise GuiError(f'g9 is going to overwrite another file: {message}')
    if report_path != main_report and not renamed:
        raise GuiError(f'g9 did not ask for the report name {os.path.basename(report_path)}')
    log.info(f'Processing started, reports: {os.path.basename(report_path)}')


def wait_processing(app, main, report_path, before, timeout):
    '''
    Wait until g9 finishes: Process->Go is enabled again and both reports are new.

    ``timeout`` is the longest time without progress (g9 adds a line to
    set.txt after every set), so it does not depend on the project size.
    '''
    paths = (report_path, set_report_path(report_path))
    started = progress = time.monotonic()
    last = None
    while True:
        if dialogs := open_dialogs(app):
            raise GuiError(f'processing is blocked by {describe_dialog(dialogs[0])}')
        finished = can_start(main)
        stamps = [_stamp(path) for path in paths]
        if finished:
            break
        if stamps != last:
            last, progress = stamps, time.monotonic()
        elif time.monotonic() - progress > timeout:
            raise GuiError(f'processing: no progress in {timeout:g} s')
        time.sleep(POLL)
    for path, old, new in zip(paths, before, stamps):
        if new is None or new == old:
            raise GuiError(f'processing finished, but g9 did not write {path}')
    log.info(f'Processing finished in {time.monotonic() - started:.0f} s')


def select_outputs(app, main, config):
    '''Switch the optional text files on or off; the settings that are not given are kept'''
    settings = outputs.get_settings(config)
    states = {name: settings[name] for name in outputs.PASS_FILES if name in settings}
    if not states:
        return
    wait_main_ready(app, main)
    with dialog_opened_by(app, lambda: main.menu_select(ids.Menu.TEXT_OUTPUT),
                          ids.Title.TEXT_OUTPUT) as dialog:
        for name, state in states.items():
            set_checkbox(dialog, ids.TextOutput.CHECKBOXES[name], state, f'Output {name}')
    wait_main_ready(app, main)


def export_project(app, main, project_path):
    '''Project->Export: settings and drops of the project as text'''
    wait_main_ready(app, main)
    main.menu_select(ids.Menu.EXPORT)
    wait_until(app, lambda: open_dialogs(app), EXPORT_TIMEOUT, 'the project was not exported')
    text = describe_dialog(open_dialogs(app)[0])
    if ids.ExportMessage.TEXT not in text:
        raise GuiError(f'unexpected dialog {text}')
    message = wait_dialog(app, ids.Title.MESSAGE)
    close_dialog(app, message, ids.Title.MESSAGE, ids.ExportMessage.CLOSE)
    for path in outputs.export_files(project_path):
        if not os.path.exists(path) or not os.path.getsize(path):
            raise GuiError(f'g9 did not write {path}')
    log.info('Project exported: ' + ', '.join(
        os.path.basename(path) for path in outputs.export_files(project_path)))


def run_single_pass(app, main, project_path, row, config, vgg, vgg_ste, transfer_height, report_name=None):
    '''Run a single processing pass with the given parameters'''
    row = row.copy()
    row['vgg'], row['vgg_ste'], row['transfer_height'] = vgg, vgg_ste, transfer_height
    setup_project(app, main, project_path, row, config)

    timeout = float((config.get('processing') or {}).get('timeout_seconds') or DEFAULT_TIMEOUT)
    report_path = report_txt_path(project_path, report_name)
    outputs.remove_old_files(report_path)
    select_outputs(app, main, config)
    before = [_stamp(path) for path in (report_path, set_report_path(report_path))]
    main_report = report_txt_path(project_path)
    try:
        start_processing(app, main, project_path, report_path)
        wait_processing(app, main, report_path, before, timeout)
    finally:
        if os.path.exists(main_report) and os.path.getsize(main_report) == 0:
            os.remove(main_report)  # the empty file made by start_processing
    if missing := outputs.missing_files(report_path, config):
        raise GuiError(f'g9 did not write {", ".join(missing)}')
    save_project(app, main)


# ── Application ──────────────────────────────────────────────────────────────

def start_g9(config):
    '''Start g9 and return the application and its main window'''
    path = config['paths']['g9_exe']
    try:
        Application(backend='win32').connect(path=path)
    except ProcessNotFoundError:
        pass
    else:
        raise GuiError('g9 is already running; close it first')
    app = Application(backend='win32').start(path)
    main = app.window(title_re='.*Micro-g.*')
    main.wait('visible enabled', timeout=30)
    return app, main


def close_app(app, main):
    '''Close the application'''
    main.close()
    wait_until(app, lambda: not app.is_process_running(), 15, 'g9 was not closed')
    log.info("Application closed")


# ── Stations ─────────────────────────────────────────────────────────────────

class Outcome(NamedTuple):
    '''Result of one station for the final summary'''
    station: str
    ok: bool
    detail: str


def _process_station(app, main, row, config, force):
    '''Process one station and return its reports: the zero-gradient pass (if any) and the final one'''
    project_path = prepare_workspace(row['fg5_file'])
    open_project(app, main, project_path)
    row, config = match_project(row, config, read_project_info(app, main))
    try:
        return _process_opened(app, main, project_path, row, config, force)
    except SettingsChanged as error:
        log.info(f'The project was changed after the reused passes, recalculating: {error}')
        return _process_opened(app, main, project_path, row, config, force=True)


class SettingsChanged(StationError):
    '''The final report does not match the reused _0 and _vgg reports'''


def _process_opened(app, main, project_path, row, config, force):
    reports = []
    reused = True

    def run_pass(vgg, vgg_ste, transfer_height, report_name=None):
        nonlocal reused
        reused = reused and report_name is None
        run_single_pass(app, main, project_path, row, config,
                        vgg, vgg_ste, transfer_height, report_name)

    def two_pass():
        h_eff, report_0 = two_pass_h_eff(row, config, project_path, run_pass, force)
        reports.append(report_0)
        return h_eff

    params = resolve_g9_params(row, config, two_pass)
    run_pass(params['vgg'], params['vgg_ste'], params['transfer_height'])

    expected = expected_gravity_values(row, config, params['vgg'], params['transfer_height'])
    expected += expected_uncertainties(config, params['vgg_ste'])
    report, problems = load_checked(
        report_txt_path(project_path), expected, row['instrument'], row['serial'])
    if report is not None and reports:
        changed = check_same_settings(reports[0], report)
        if changed and reused and not problems:
            raise SettingsChanged('; '.join(changed))
        problems += [f'differs from pass _0: {problem}' for problem in changed]
    if problems:
        raise StationError('final report rejected: ' + '; '.join(problems))
    for problem in check_labels(report, row, config, comments_text(config)):
        log.warning(f'Final report: {problem}')
    if outputs.get_settings(config).get(outputs.EXPORT):
        export_project(app, main, project_path)
    return reports + [report]


def process_stations(df, config, force=False):
    '''
    Process all stations; a failed station does not stop the others.

    Returns
    -------
    (list of dict, list of Outcome)
        Reports of the successful stations and the outcome of every station.
    '''
    ocean_load.get_settings(config)  # InputError before g9 is started
    outputs.get_settings(config)
    results, outcomes = [], []
    app = main = None
    exe = config['paths']['g9_exe']
    log.info(f'g9 version {file_version(exe)} ({exe})')

    for _, row in df.iterrows():
        station = f"{row['site']} {row['code']}"
        log.project_info(row['fg5_file'], station)
        if app is None:
            app, main = start_g9(config)

        outcome = None
        try:
            try:
                reports = _process_station(app, main, row, config, force)
                results += reports
                gravity = reports[-1][GRAVITY_KEY]
                outcome = Outcome(station, True, f'{gravity:.2f} µGal')
            except StationError as error:
                log.error(f"Station {station} skipped: {error}")
                outcome = Outcome(station, False, str(error))
            if '.fg5' in main.window_text().lower():
                close_project(app, main)
        except Exception as error:  # GUI failure: the state of g9 is unknown
            reason = f'{type(error).__name__}: {error}'
            log.error(f"Station {station}: g9 control failed, g9 will be restarted: {reason}")
            log.error(f"Screenshot: {save_screenshot(config)}")
            log.debug(traceback.format_exc())
            outcome = outcome or Outcome(station, False, reason)
            app.kill()
            app = main = None
        outcomes.append(outcome)

    if app is not None:
        try:
            close_app(app, main)
        except Exception as error:
            log.error(f'g9 was not closed properly and will be stopped: {error}')
            app.kill()
    return results, outcomes


def run_app(df, config, force=False):
    '''Process all stations and return their reports as a DataFrame'''
    return pd.DataFrame(process_stations(df, config, force)[0])
