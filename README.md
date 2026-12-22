# g9auto

Automation tool for **Micro-g LaCoste g9** software.  
Drives the g9 GUI to process absolute gravity data from A10, FG5 and FG5-X gravimeters in single-site or batch mode.

## Requirements

- Windows (g9 runs on Windows only)
- Python ≥ 3.10
- g9 software installed

## Installation

```powershell
pip install .
```

## Quick start

Copy default templates to the current directory:

```powershell
g9auto config-init   # config.yaml
g9auto site-init     # site.yaml
```

Edit `config.yaml` for your setup, then run:

```powershell
# Single site
g9auto run --site site.yaml --config config.yaml

# Batch (CSV list of sites)
g9auto run --data sites.csv --config config.yaml

# Batch with station filter
g9auto run --data sites.csv --station 63 --config config.yaml
```

## Input formats

| Mode | File | Key fields |
|------|------|------------|
| Single | `site.yaml` | `fg5_file`, `transfer_height`, `h_eff`, … |
| Batch | `sites.csv` | same fields as columns |

See [`example/`](example/) for ready-to-edit templates.

Both formats use the same field names: `fg5_file`, `site`, `code`, `latitude`, `longitude`,
`elevation`, `setup_height` (all required), `date`, `transfer_height`, `h_eff`, `h_eff_plate`,
`vgg`, `vgg_ste`, `a`, `b`, `ua`, `ub`, `covab`, `polar_x`, `polar_y`, `red`, `blue`, `frequency`,
`instrument`, `serial`, `laser_peak`, `laser_modulation_frequency`.
In YAML they may be placed inside `site:`. The old names `name`, `station`, `point`, `gradient`,
`gradient_ste` and `gradient_params` are still accepted. An empty cell means "not given".

### Heights

All heights are in **centimetres**. `setup_height` has the value and the sign of
"Setup Height" in g9 (`Actual Height = Factory Height + Setup Height`):

```
h_eff = h_eff_plate + setup_height
67.31 =    68.31    +    (-1.00)        # A10 #063, station akto
```

Values that look like metres are rejected.

### Laser, clock and polar motion

`red`, `blue` (nm, L Series laser only) and `frequency` (Hz) are interpolated for `date` from the
calibration of this very instrument unless they are given; without its calibration the project values
are kept. A date outside the calibration range is an error: values are never extrapolated.
`polar_x` and `polar_y` are taken from IERS for `date` unless they are given.

## Instruments

`instrument` is `A10`, `FG5` or `FG5-X`; if it is not given, `gravimeter.type` of the config is used.
Calibration, corrections, error budget and comments belong to one instrument, identified by type and
serial number, and are never applied to another one:

- the top-level sections of `config.yaml` belong to the A10 with the number `gravimeter.serial`
  (an old config without `serial` still works for any A10, with a warning);
- other instruments are described in the list `instruments` (see the comments in `config.yaml`).

What is not given for an instrument is **left as it is in the g9 project**, and the log names it.
In particular, wavelengths, working peak and modulation frequency of WEO100 and the wavelength of
WEO200 change only if they are in the config or in the station row.

Before anything is changed, the model, serial number and Setup Height of the project are compared with
the station. g9 has one model for FG5 and FG5-X, so they are told apart by Actual Height (about 130 and
138 cm) and by the number of fringes (700 and 1150). A contradiction stops the station.

FG5 and FG5-X have no default effective height: give `h_eff` or `h_eff_plate`, or let g9auto find it
with two passes.

## Working copy

g9auto never opens the original project. The `.fg5` file and its `.gsf` sets are copied to the
subfolder `g9auto` next to the project; g9 works there, and the reports are written there:

```
raw/1303_akto.fg5, 1303_akto001.gsf, …          original, not changed
raw/g9auto/1303_akto.fg5, 1303_akto001.gsf, …   working copy
raw/g9auto/1303_akto.project.txt, .set.txt      result
raw/g9auto/1303_akto_0.*, 1303_akto_vgg.*       passes for the effective height
raw/g9auto/OceanLoad-1303_akto_FES2004.olf, .dff   ocean load and delta factors
```

The `.fg5` file is copied again at every run; the reports and unchanged sets are kept.

## Ocean load

A project with the ETGTAB tide refers to a delta factor file (`.dff`) and an ocean load file (`.olf`).
g9auto computes them with g9 for the coordinates of the station and writes them to the working folder
as `OceanLoad-<project>_<model>`. Settings in `config.yaml`:

- `ocean_load.compute`: `always` (default), `missing` (only if the project files do not exist) or `never`;
- `ocean_load.model`: `FES2004` (default; about 20 s per station, without the long-period waves Mf, Mm,
  Ssa), `Schwiderski` (default of g9) or `CSR`. g9 needs their wave files.

A config without this section uses the defaults.

The waves depend on the place, but g9 does not check for which place a file was made. With
`missing` or `never` make sure that the existing `.olf` belongs to the station.
If the ocean load is off in the project, it stays off.

## Optional files

The section `output` of `config.yaml` switches on more files in the working folder:

- `drops`, `raw`, `residuals`: `.drop.txt`, `.raw.txt` and `.res.txt` of every pass (`Output > Text…`);
- `export`: `.fg5.txt` and `.gsf.txt` with the settings of the final pass (`Project > Export`).

If a requested file of `_0` or `_vgg` does not exist, both passes are run again. Old optional files of a
pass are removed before the pass, so they always belong to the last run.

## Effective height

If neither `h_eff` nor `h_eff_plate` is given but `a` and `b` are, g9 is run with zero gradient
(`<project>_0`) and with −3.086 µGal/cm (`<project>_vgg`), and `h_eff` is found from the difference. Existing `_0` and `_vgg`
reports are reused only if their parameters equal the current ones and each other; the reason for a
recalculation is written to the log. `--force` always recalculates them.

## Checks and exit code

All input is checked before g9 is opened. Every field is read back after writing. Processing is
finished when g9 enables `Process->Go` again and both reports are new; `processing.timeout_seconds`
is the longest time without a new processed set. After the passes g9auto checks that `project.txt` and
`set.txt` belong to one run and contain the requested parameters. A failed station does not stop
the list; the summary at the end names the skipped stations and the reasons, and the exit code is 1.

If g9 shows an unexpected dialog, g9auto does not answer it: the text goes to the log, a picture of
the whole screen is saved to `<log_dir>/screenshots`, and g9 is restarted for the next station.
Close g9 before running g9auto. Other programs may be used meanwhile.

## Tests

```powershell
pip install -e .[test]
pytest               # g9 is not needed
```

The tests use the public example station. `tests/test_real_reports.py` checks real reports from
`tests/data`; this folder is not public, is ignored by git, and without it these tests are skipped.

## Dependencies

`pywinauto` · `pandas` · `PyYAML` · `astropy` · `Pillow`

