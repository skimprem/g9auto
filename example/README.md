# Example Inputs (AKTO)

This folder contains ready-to-edit templates for both package modes.

## 1) Single project mode (`--site`)

Input file: `example/site_akto.yaml`

Command:

```powershell
g9auto run --site example/site_akto.yaml --config config.yaml
```

Use this mode when you process one project directly.

## 2) Batch mode (`--data`)

Input file: `example/sites_akto_batch.csv`

Command:

```powershell
g9auto run --data example/sites_akto_batch.csv --config config.yaml
```

Optional filter (single row from list):

```powershell
g9auto run --data example/sites_akto_batch.csv --station 1303 --config config.yaml
```

Use this mode to process a list of points. The CSV intentionally contains
only the fields needed for this example (the YAML file uses the same names):

- `fg5_file`
- `site` (station name, g9 "Name")
- `code`
- `latitude`, `longitude`, `elevation`
- `a`, `b`, `ua`, `ub`, `covab` (gradient parameters)
- `setup_height` (required, cm; the value and sign shown by g9)
- `date` (for laser/Rb and polar x/y interpolation)

## 3) FG5 and FG5-X

Add the columns `instrument` (`FG5` or `FG5-X`) and, optionally, `serial`:
[`sites_fg5_batch.csv`](sites_fg5_batch.csv). The A10 data of `config.yaml` are not applied to them;
the calibration of your FG5 goes to the list `instruments` of the config.

Notes:

- `polar_x` and `polar_y` are computed automatically from `date` (IERS).
- If `transfer_height` is omitted, the result refers to the effective height.
- If `h_eff` and `h_eff_plate` are omitted, g9auto makes two extra passes (`vgg = 0` and
  `vgg = -3.086`), finds the effective height from their difference, and then makes the final pass
  with the gradient computed between `h_eff` and `transfer_height`.
- The ocean load files are computed for the coordinates of the station.
- The results are in the subfolder `g9auto` next to the project; the original project is not changed.
