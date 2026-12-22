"""
Optional files written by g9: drop, raw and residual data, text export. No GUI code here.

g9auto removes the optional files of a pass before the pass is run again, so a
file that exists always belongs to the last run with this name.
"""

import os
from pathlib import Path

from g9auto.errors import InputError

# Setting in the config -> extension of the file written during processing
PASS_FILES = {'drops': '.drop.txt', 'raw': '.raw.txt', 'residuals': '.res.txt'}
EXPORT = 'export'
EXPORT_FILES = ('.fg5.txt', '.gsf.txt')  # settings and drops, made by Project > Export


def get_settings(config):
    """Section ``output`` of the config: {name: bool}; names that are not given are absent."""
    section = config.get('output') or {}
    unknown = set(section) - {*PASS_FILES, EXPORT}
    if unknown:
        raise InputError(f'config: unknown output setting(s) {", ".join(sorted(unknown))}')
    for name, value in section.items():
        if not isinstance(value, bool):
            raise InputError(f'config: output.{name} = {value!r}, expected true or false')
    return dict(section)


def _base(report_path):
    return report_path.removesuffix('.project.txt')


def requested_files(report_path, config):
    """Optional files that must be written in the pass with this project.txt."""
    settings = get_settings(config)
    return [_base(report_path) + extension
            for name, extension in PASS_FILES.items() if settings.get(name)]


def missing_files(report_path, config):
    return [path for path in requested_files(report_path, config)
            if not os.path.exists(path) or not os.path.getsize(path)]


def export_files(project_path):
    base = os.path.splitext(project_path)[0]
    return [base + extension for extension in EXPORT_FILES]


def remove_old_files(report_path):
    """Remove the optional files of an earlier run of this pass (working folder only)."""
    for extension in (*PASS_FILES.values(), *EXPORT_FILES):
        Path(_base(report_path) + extension).unlink(missing_ok=True)
