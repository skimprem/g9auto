import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

DATA = Path(__file__).parent / 'data'  # not in the repository, see test_real_reports.py
ROOT = DATA.parents[1]


@pytest.fixture
def config():
    """Default config of the package: A10 #063."""
    return yaml.safe_load((ROOT / 'g9auto/data/config.yaml').read_text(encoding='utf-8'))


@pytest.fixture
def site(tmp_path):
    """Raw CSV-like row of the public example station akto; the project file is a stub."""
    (tmp_path / '1303_akto.fg5').write_bytes(b'')
    return dict(
        fg5_file=str(tmp_path / '1303_akto.fg5'), site='akto', code='1303',
        latitude=50.2886, longitude=57.1663, elevation=199.0, setup_height=-1.0,
        a=-274.74, b=1.30, ua=3.88, ub=2.7, covab=-10.25, date='2023-07-28',
        polar_x=0.2523, polar_y=0.4808,
    )


@pytest.fixture
def row(site, config):
    from g9auto.site import prepare_site
    return pd.Series(prepare_site(site, config))


class FakeG9:
    """Writes the reports g9 would write, based on the public report of akto."""

    H_EFF = 67.314

    def __init__(self, folder, config, base='1303_akto'):
        self.folder, self.config, self.base = Path(folder), config, base
        self.calls = []

    def run_pass(self, row, vgg, vgg_ste, transfer_height, report_name=None):
        self.calls.append(report_name)
        name = report_name or self.base
        source = ROOT / 'reference/1303_akto'
        # 70.70 cm is Actual Height of the source report
        correction = -vgg * (70.70 - transfer_height)
        gravity = 980964737.41 - vgg * (self.H_EFF - transfer_height)
        text = Path(f'{source}.project.txt').read_bytes().decode('cp1251')
        for pattern, value in (
            ('Project Name: ', name),
            ('Gradient: ', f'{vgg:.3f} µGal/cm'),
            ('Transfer Height: ', f'{transfer_height:.2f} cm'),
            ('Red Lock: ', f"{row['red']:.8f} nm"),
            ('Blue Lock: ', f"{row['blue']:.8f} nm"),
            ('Rubidium Frequency: ', f"{row['frequency']:.5f} Hz"),
            ('Gravity: ', f'{gravity:.2f} µGal'),
        ):
            text, found = re.subn(rf'(?m)^{pattern}[^\r\n]*', pattern + value, text, count=1)
            assert found
        head, tail = text.split('Gravity Corrections')
        tail = re.sub(r'Transfer Height: [^\r\n]*', f'Transfer Height: {correction:.2f} µGal', tail)
        tail = re.sub(r'\([\d.]+ µGal/cm\)', f'({vgg_ste:.3f} µGal/cm)', tail)
        text = head + 'Gravity Corrections' + tail
        (self.folder / f'{name}.project.txt').write_bytes(text.encode('cp1251'))

        lines = Path(f'{source}.set.txt').read_bytes().decode('cp1251').splitlines()
        lines[0] = f'Source Data Filename: {name}'
        column = lines[3].split('\t').index('Transfer')
        for i in range(4, len(lines)):
            cells = lines[i].split('\t')
            if len(cells) > column:
                cells[column] = f'{correction:.3f}'
                lines[i] = '\t'.join(cells)
        (self.folder / f'{name}.set.txt').write_bytes('\r\n'.join(lines).encode('cp1251'))


@pytest.fixture
def fake_g9(tmp_path, config):
    return FakeG9(tmp_path, config)
