from conftest import ROOT
from g9auto import checks
from g9auto.loader import read_project, read_set

REFERENCE = ROOT / 'reference/1303_akto.project.txt'


def test_comments_that_g9_did_not_store_are_found(row, config):
    report, _ = read_project(REFERENCE)
    config['comments_tab'].update(
        operator=report[('Micro-g LaCoste g Processing Report', 'Operator', '')],
        institution=report[('Micro-g LaCoste g Processing Report', 'Company/Institution', '')])
    comments = report[('Comments', 'Comments', '')]
    assert checks.check_labels(report, row, config, comments.replace('\n\n', '\n')) == []
    problems = checks.check_labels(report, row, config, 'Date: 2026-12-22')
    assert len(problems) == 1 and problems[0].startswith('comments: report has')


def same_run(path):
    path = str(path)
    return checks.check_same_run(read_project(path)[0], read_set(checks.set_report_path(path)))


def test_reports_of_one_run():
    assert same_run(REFERENCE) == []


def test_mixed_reports_are_found(row, fake_g9, tmp_path):
    fake_g9.run_pass(row, -3.0, 0.03, 0.0)
    (tmp_path / '1303_akto.set.txt').write_bytes(
        (ROOT / 'reference/1303_akto.set.txt').read_bytes())
    problems = same_run(tmp_path / '1303_akto.project.txt')
    assert any('Transfer Height: project.txt has' in p for p in problems)


def test_passes_with_different_blue(row, fake_g9, tmp_path):
    fake_g9.run_pass(row, 0.0, 0.03, 0.0, '1303_akto_0')
    row['blue'] += 1e-7
    fake_g9.run_pass(row, -3.086, 0.03, 0.0, '1303_akto_vgg')
    pair = [read_project(tmp_path / f'1303_akto_{s}.project.txt')[0] for s in ('0', 'vgg')]
    assert [p.split(':')[0] for p in checks.check_same_settings(*pair)] == ['Instrument Data / Blue Lock']


def test_disabled_correction_must_be_absent(row, config):
    report, _ = read_project(REFERENCE)
    config['corrections']['checkboxes']['Diffraction'] = False
    problems = checks.check_expected(report, checks.expected_gravity_values(row, config, 0, 0))
    assert 'Gravity Corrections / Diffraction: must be off, report has 1.2' in problems


def test_reference_xo_depends_on_the_gradient():
    report, _ = read_project(REFERENCE)
    key = ('Gravity Corrections', 'Reference Xo', 'µGal')
    report[key] = -0.01
    assert checks.check_same_settings(report, {**report, key: 0.0}) == []
    without = {k: v for k, v in report.items() if k != key}
    assert checks.check_same_settings(report, without) == ['Gravity Corrections / Reference Xo: on and None']
