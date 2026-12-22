"""
Ocean load and delta factor files of g9. No GUI code here.

A project refers to two files: ``.dff`` (delta factors) and ``.olf`` (ocean
load waves). The waves depend on the station, so g9auto keeps the files it
makes in the working folder of the station, not in a common folder.
"""

import re
from pathlib import Path
from typing import NamedTuple

from g9auto.errors import InputError, StationError

MODELS = ('FES2004', 'Schwiderski', 'CSR')
MODES = ('always', 'missing', 'never')
DEFAULT_MODEL, DEFAULT_MODE = MODELS[0], MODES[0]

# Prefix of a wave in .olf; the long-period waves exist only in Schwiderski
_PREFIX = {'Schwiderski': 's', 'FES2004': 'f', 'CSR': 'c'}
_WAVES = ('M2', 'S2', 'K1', 'O1', 'N2', 'P1', 'K2', 'Q1')


class Settings(NamedTuple):
    mode: str
    model: str


def get_settings(config):
    """Section ``ocean_load`` of the config; by default the files are always computed, with FES2004."""
    section = config.get('ocean_load') or {}
    unknown = set(section) - {'compute', 'model'}
    if unknown:
        raise InputError(f'config: unknown ocean_load setting(s) {", ".join(sorted(unknown))}')
    result = Settings(section.get('compute', DEFAULT_MODE), section.get('model', DEFAULT_MODEL))
    if result.mode not in MODES:
        raise InputError(f'config: ocean_load.compute = {result.mode!r}, expected one of {", ".join(MODES)}')
    if result.model not in MODELS:
        raise InputError(f'config: ocean_load.model = {result.model!r}, expected one of {", ".join(MODELS)}')
    return result


def base_name(project_path, model):
    return f'OceanLoad-{Path(project_path).stem}_{model}'


def output_files(project_path, model):
    """Paths (dff, olf) of the files computed for this project."""
    base = Path(project_path).parent / base_name(project_path, model)
    return Path(f'{base}.dff'), Path(f'{base}.olf')


def must_compute(settings, project_path, dff, olf, load_on):
    """
    Decide whether the files named in the project must be computed.

    ``dff`` and ``olf`` are the paths in the project, ``load_on`` tells
    whether the ocean load correction is on.
    """
    if not load_on:
        if not Path(dff).is_file():
            raise StationError(f'delta factor file {dff} not found (the ocean load is off)')
        return False
    ours = output_files(project_path, settings.model)
    if (Path(dff), Path(olf)) == ours and all(path.is_file() for path in ours):
        return False  # made by an earlier pass
    missing = [str(path) for path in (dff, olf) if not Path(path).is_file()]
    if missing and settings.mode == 'never':
        raise StationError(f'file(s) {", ".join(missing)} not found, ocean_load.compute is "never"')
    return bool(missing) or settings.mode == 'always'


def read_waves(path):
    """Waves of an ``.olf`` file: {name with prefix: (amplitude, phase)}, amplitude in m/s²."""
    number = r'(-?\d[\d.]*(?:e[-+]?\d+)?)'
    text = Path(path).read_text(encoding='cp1251', errors='replace')
    return {name: (float(amplitude), float(phase)) for name, amplitude, phase in
            re.findall(rf'(?m)^\s*(\w+)\s*:\s*{number}\s+{number}', text)}


def check_files(project_path, model):
    """Check the files written by g9; returns the waves."""
    dff, olf = output_files(project_path, model)
    for path in (dff, olf):
        if not path.is_file() or not path.stat().st_size:
            raise StationError(f'g9 did not write {path}')
    waves = read_waves(olf)
    missing = [name for name in _WAVES if not waves.get(_PREFIX[model] + name, (0,))[0]]
    if missing:
        raise StationError(f'{olf.name}: no {model} waves {", ".join(missing)}')
    return waves
