import pytest

from g9auto.errors import StationError
from g9auto.workspace import prepare_workspace


@pytest.fixture
def project(tmp_path):
    (tmp_path / 'x.fg5').write_bytes(b'settings \x09other.gsf')
    for name in ('x001.gsf', 'x002.gsf', 'other.gsf', 'x_2001.gsf', 'y001.gsf'):
        (tmp_path / name).write_bytes(name.encode())
    return tmp_path / 'x.fg5'


def test_project_and_its_sets_are_copied(project):
    copy = prepare_workspace(project)
    folder = project.parent / 'g9auto'
    assert copy == str(folder / 'x.fg5')
    assert sorted(p.name for p in folder.iterdir()) == ['other.gsf', 'x.fg5', 'x001.gsf', 'x002.gsf']


def test_changes_stay_in_the_copy_and_reports_are_kept(project):
    original = project.read_bytes()
    folder = project.parent / 'g9auto'
    prepare_workspace(project)
    (folder / 'x.fg5').write_bytes(b'changed by g9')
    (folder / 'x_0.project.txt').write_bytes(b'report')
    assert project.read_bytes() == original
    prepare_workspace(project)
    assert (folder / 'x.fg5').read_bytes() == original
    assert (folder / 'x_0.project.txt').exists()


def test_changed_set_is_copied_again(project):
    prepare_workspace(project)
    (project.parent / 'x001.gsf').write_bytes(b'longer contents')
    prepare_workspace(project)
    assert (project.parent / 'g9auto/x001.gsf').read_bytes() == b'longer contents'


def test_project_without_sets(tmp_path):
    (tmp_path / 'x.fg5').write_bytes(b'')
    with pytest.raises(StationError, match='no .gsf files'):
        prepare_workspace(tmp_path / 'x.fg5')
