"""
Resolves transfer_height, vgg and vgg_ste of a station. No GUI code here:
g9 is run through the ``run_pass`` callable given by the caller.

See :mod:`g9auto.heights` for the height conventions.
"""

from __future__ import annotations

import os
from typing import Callable

from g9auto.checks import (
    check_same_settings, expected_gravity_values, load_checked,
)
from g9auto.errors import InputError, StationError
from g9auto.gradient import vgg_from_quadratic, vgg_ste_from_quadratic
from g9auto.heights import check_height, h_eff_from_plate, plate_from_h_eff
from g9auto.loader import GRAVITY_KEY
from g9auto.outputs import missing_files
from g9auto.logger import get_logger

log = get_logger()

VGG_REF = -3.086      # µGal/cm — reference gradient for the second pass
VGG_STE_DEFAULT = 0.03  # µGal/cm — used when the uncertainty is not given


def _as_float(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if result != result else result  # NaN check


def default_vgg_ste(config):
    '''Fallback of the gradient uncertainty; None (project value) without an error budget'''
    return VGG_STE_DEFAULT if config.get('uncertainties') else None


def report_txt_path(project_path, report_name=None):
    '''Path of project.txt of the main pass, or of the pass with the given report name'''
    if report_name:
        return os.path.join(os.path.dirname(project_path), f"{report_name}.project.txt")
    return os.path.splitext(project_path)[0] + '.project.txt'


def resolve_g9_params(row, config: dict, two_pass: Callable[[], float]) -> dict:
    """
    Resolve transfer_height, vgg, and vgg_ste for a single station.

    Algorithm (three blocks):

    Block A — h_eff_plate:
        1. row.h_eff_plate provided explicitly          -> use as-is
        2. row.h_eff provided                           -> h_eff_plate = h_eff - setup_height
        3. Neither given, but a and b are available     -> h_eff from ``two_pass()``
        4. Nothing available                            -> A10: default from config;
                                                           FG5, FG5-X: error

    Block B — transfer_height:
        1. row.transfer_height provided explicitly      -> use as-is
        2. Otherwise: transfer_height = h_eff = h_eff_plate + setup_height

    Block C — vgg / vgg_ste:
        1. row.vgg / row.vgg_ste provided explicitly    -> use as-is
        2. Otherwise: compute from a, b between h_eff_plate and transfer_height

    Parameters
    ----------
    row      : mapping with the station fields (see :func:`g9auto.site.prepare_site`)
    config   : configuration dict
    two_pass : returns h_eff (cm) measured with two g9 passes, or raises StationError

    Returns
    -------
    dict with keys 'transfer_height', 'vgg', 'vgg_ste', 'h_eff_plate'.

    Raises
    ------
    StationError
        If the parameters cannot be resolved; the station should be skipped.
    """
    value = {name: _as_float(row.get(name)) for name in (
        'transfer_height', 'setup_height', 'h_eff_plate', 'h_eff', 'vgg', 'vgg_ste',
        'a', 'b', 'ua', 'ub', 'covab', 'grad_h1', 'grad_h2')}
    setup_height, a, b = value['setup_height'], value['a'], value['b']
    has_profile = a is not None and b is not None

    # Checked before any g9 pass is started
    if setup_height is None:
        raise StationError('setup_height is missing')
    if value['vgg'] is None and not has_profile:
        raise StationError('vgg is missing and cannot be computed without a and b')

    try:
        # ── Block A: resolve h_eff_plate ─────────────────────────────────────
        if value['h_eff_plate'] is not None:
            h_eff_plate = check_height('h_eff_plate', value['h_eff_plate'])
            log.info(f"h_eff_plate: provided explicitly = {h_eff_plate:.3f} cm")
        elif value['h_eff'] is not None:
            h_eff_plate = plate_from_h_eff(value['h_eff'], setup_height)
            log.info(f"h_eff_plate: h_eff - setup_height = {value['h_eff']:.3f}"
                     f" - {setup_height:.3f} = {h_eff_plate:.3f} cm")
        elif has_profile:
            h_eff = check_height('h_eff', two_pass())
            h_eff_plate = plate_from_h_eff(h_eff, setup_height)
            log.info(f"h_eff: resolved via two-pass mode = {h_eff:.3f} cm")
            log.info(f"h_eff_plate: resolved via two-pass mode = {h_eff_plate:.3f} cm")
        else:
            instrument = row.get('instrument', 'A10')
            heights = (config.get('gravimeter') or {}).get('effective_height_cm') or {}
            default = _as_float(heights.get('A10')) if instrument == 'A10' else None
            if default is None:
                # The height above the plate differs too much between FG5 instruments
                raise StationError(f'no default effective height for {instrument}:'
                                   ' give h_eff, h_eff_plate, or a and b')
            h_eff_plate = check_height('h_eff_plate', default)
            log.warning(f"h_eff_plate: not provided and a/b missing"
                        f" — using the {instrument} default {h_eff_plate:.3f} cm")

        # ── Block B: resolve transfer_height ─────────────────────────────────
        if value['transfer_height'] is not None:
            transfer_height = check_height('transfer_height', value['transfer_height'])
            log.info(f"transfer_height: provided explicitly = {transfer_height:.3f} cm")
        else:
            transfer_height = h_eff_from_plate(h_eff_plate, setup_height)
            log.info(f"transfer_height: h_eff_plate + setup_height = {h_eff_plate:.3f}"
                     f" + {setup_height:.3f} = {transfer_height:.3f} cm")
    except InputError as error:
        raise StationError(str(error)) from error

    # ── Block C: resolve vgg and vgg_ste ─────────────────────────────────────
    h1, h2 = h_eff_plate, transfer_height
    if value['grad_h2'] is not None:  # segment given in the input
        h1, h2 = value['grad_h1'] or 0.0, value['grad_h2']

    if value['vgg'] is not None:
        vgg = value['vgg']
        log.info(f"vgg: provided explicitly = {vgg:.4f} µGal/cm")
    else:
        vgg = vgg_from_quadratic(a, b, h1=h1 / 100.0, h2=h2 / 100.0) / 100.0
        log.info(f"vgg: a={a}, b={b}, h1={h1:.3f}, h2={h2:.3f} -> {vgg:.4f} µGal/cm")

    ua, ub, covab = value['ua'], value['ub'], value['covab']
    if value['vgg_ste'] is not None:
        vgg_ste = value['vgg_ste']
        log.info(f"vgg_ste: provided explicitly = {vgg_ste:.4f} µGal/cm")
    elif None not in (ua, ub, covab):
        vgg_ste = vgg_ste_from_quadratic(ua, ub, covab, h1=h1 / 100.0, h2=h2 / 100.0) / 100.0
        log.info(f"vgg_ste: ua={ua}, ub={ub}, covab={covab} -> {vgg_ste:.4f} µGal/cm")
    else:
        vgg_ste = default_vgg_ste(config)
        log.info("vgg_ste: not provided — " + (
            "project value is kept" if vgg_ste is None else f"using fallback {vgg_ste:.3f} µGal/cm"))

    log.info(
        f"Resolved: transfer_height={transfer_height:.3f} cm |"
        f" vgg={vgg:.4f} µGal/cm |"
        f" vgg_ste={'project value' if vgg_ste is None else f'{vgg_ste:.4f} µGal/cm'} |"
        f" h_eff_plate={h_eff_plate:.3f} cm"
    )
    return {
        'transfer_height': transfer_height,
        'vgg':             vgg,
        'vgg_ste':         vgg_ste,
        'h_eff_plate':     h_eff_plate,
    }


# ── Two-pass determination of h_eff ──────────────────────────────────────────

def load_pair(row, config: dict, project_path: str):
    """
    Read the reports ``_0`` and ``_vgg`` and check them against the current
    parameters and against each other.

    Returns ``(report_0, report_vgg, problems)``.
    """
    base_name = os.path.splitext(os.path.basename(project_path))[0]
    reports, problems = [], []
    for suffix, vgg in (('_0', 0.0), ('_vgg', VGG_REF)):
        report, found = load_checked(
            report_txt_path(project_path, base_name + suffix),
            expected_gravity_values(row, config, vgg, transfer_height=0.0),
            row.get('instrument', 'A10'), row.get('serial'),
        )
        reports.append(report)
        problems += [f'{suffix}: {problem}' for problem in found]
        problems += [f'{suffix}: {os.path.basename(path)}: no such file' for path in
                     missing_files(report_txt_path(project_path, base_name + suffix), config)]
    if None not in reports:
        problems += [f'_0 and _vgg differ: {problem}' for problem in check_same_settings(*reports)]
    return reports[0], reports[1], problems


def two_pass_h_eff(row, config: dict, project_path: str, run_pass, force: bool = False):
    """
    Determine h_eff from two g9 passes with transfer_height=0:
        _0   : vgg=0       -> g0
        _vgg : vgg=VGG_REF -> g_vgg

    Formula: h_eff = (g0 - g_vgg) / VGG_REF

    Existing reports are reused only if they pass all checks of
    :func:`load_pair`; otherwise both passes are run again.

    Parameters
    ----------
    run_pass : callable(vgg, vgg_ste, transfer_height, report_name)
    force    : run g9 even if the existing reports are valid

    Returns
    -------
    (float, dict)
        h_eff in cm and the report of the pass with zero gradient.
    """
    base_name = os.path.splitext(os.path.basename(project_path))[0]
    report_0, report_vgg, problems = load_pair(row, config, project_path)
    if force or problems:
        if force:
            log.info("Two-pass mode: recalculation forced")
        for problem in problems:
            log.info(f"Two-pass mode: cannot reuse reports — {problem}")
        for suffix, vgg in (('_0', 0.0), ('_vgg', VGG_REF)):
            log.info(f"Two-pass mode: running pass {suffix} (vgg={vgg}, transfer_height=0)")
            run_pass(vgg, default_vgg_ste(config), 0.0, base_name + suffix)
        report_0, report_vgg, problems = load_pair(row, config, project_path)
        if problems:
            raise StationError('two-pass mode failed: ' + '; '.join(problems))
    else:
        log.info("Two-pass mode: existing _0 and _vgg reports match the parameters — reused")

    g0, g_vgg = report_0[GRAVITY_KEY], report_vgg[GRAVITY_KEY]
    h_eff = (g0 - g_vgg) / VGG_REF
    log.info(f"Two-pass mode: g0={g0:.2f}, g_vgg={g_vgg:.2f}, vgg_ref={VGG_REF}"
             f" -> h_eff = {h_eff:.3f} cm")
    return h_eff, report_0
