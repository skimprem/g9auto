"""
Working copy of a g9 project.

g9auto changes and saves the project, so it never opens the original: the
``.fg5`` file and its ``.gsf`` sets are copied to the subfolder ``g9auto``.
"""

import re
import shutil
from pathlib import Path

from g9auto.errors import StationError
from g9auto.logger import get_logger

log = get_logger()

FOLDER = 'g9auto'


def project_sets(project):
    """``.gsf`` files of a project: named after it or mentioned in the ``.fg5``."""
    project = Path(project)
    settings = project.read_bytes()
    numbered = re.compile(re.escape(project.stem) + r'\d{3,}\.gsf', re.I)
    return [
        path for path in sorted(project.parent.glob('*.gsf'))
        if numbered.fullmatch(path.name)
        or path.name.encode('cp1251', errors='replace') in settings
    ]


def _is_same(source, copy):
    if not copy.exists():
        return False
    a, b = source.stat(), copy.stat()
    return a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) < 2


def prepare_workspace(project):
    """
    Copy the project next to the original and return the path of the copy.

    The ``.fg5`` file is always taken from the original again; unchanged sets
    and the reports of earlier runs stay in the folder.
    """
    project = Path(project)
    try:
        sets = project_sets(project)
        if not sets:
            raise StationError(f'no .gsf files next to {project}')
        folder = project.parent / FOLDER
        folder.mkdir(exist_ok=True)
        copied = 0
        for path in sets:
            if not _is_same(path, folder / path.name):
                shutil.copy2(path, folder)
                copied += 1
        shutil.copy2(project, folder)
    except OSError as error:
        raise StationError(f'cannot make a working copy of {project}: {error}') from error
    log.info(f'Working copy: {folder} ({len(sets)} sets, {copied} copied)')
    return str(folder / project.name)
