# TODO

## High Priority

### Update the calibration data

The author will provide the new values. Until then the values of `config.yaml` stay as they are.

Tasks:

* Check the blue wavelength of A10 #063 on 2024-09-01 against the certificate.
* Add the newer rubidium calibration of A10 #063; now later dates are rejected.
* Add calibration, corrections and error budget of the FG5 and FG5-X to `instruments`.

---

### Improve startup logging

Provide more visibility into application startup and configuration.

Tasks:

* Log the configuration file path.
* Log active logging settings.
* Log execution mode (single site or batch processing).
* Log the number of loaded projects.
* Log processing start and completion.

Expected result:

* Easier diagnosis of configuration issues.
* Better reproducibility.

---

## Medium Priority

### Add dry-run mode

Provide a mode that validates input without launching g9.

Example:

```bash
g9auto run --data sites.csv --dry-run
```

Tasks:

* Load configuration.
* Load and validate project list.
* Apply station filtering.
* Display projects that would be processed.
* Exit without starting g9.

Expected result:

* Safer testing and validation of batch jobs.

---

## Low Priority

### Add type hints

Tasks:

* Add missing type annotations.
* Improve IDE support and static analysis.

Expected result:

* Better code navigation.
* Easier maintenance.

---

### Introduce a G9Application class

As the project grows, GUI automation logic should be encapsulated.

Possible structure:

```python
class G9Application:
    def open_project(...)
    def setup(...)
    def process(...)
    def save(...)
    def close(...)
```

Expected result:

* Better separation of concerns.
* Easier future extension.
* Cleaner code organization.

---

## Long-Term Goal

The primary purpose of g9auto is to provide reliable automation of the proprietary Micro-g LaCoste g9 software until full processing functionality becomes available in AGP (Absolute Gravimeter Processing).

Future development effort should therefore focus on:

1. Reliability.
2. Diagnostics and logging.
3. Maintainability.

Avoid large architectural changes unless they directly improve these goals.
