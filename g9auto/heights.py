"""
Height conventions of g9auto. All heights are in centimetres.

    h_eff = h_eff_plate + setup_height

``h_eff``         effective height above the reference surface (the mark);
``h_eff_plate``   effective height above the instrument reference plane;
``setup_height``  "Setup Height" exactly as g9 shows it. It has the sign of
                  g9, whose reports satisfy Actual = Factory + Setup.

Example (A10 #063): setup_height = -1.0, h_eff_plate = 68.31, h_eff = 67.31.
"""

from g9auto.errors import InputError

# Plausible limits, cm. They catch metres and typing errors, not small mistakes.
LIMITS_CM = {
    'h_eff': (20.0, 250.0),
    'h_eff_plate': (20.0, 250.0),
    'setup_height': (-30.0, 150.0),
    'transfer_height': (-30.0, 250.0),
}

# A non-zero transfer height up to this value is taken for metres.
TRANSFER_METRES_MAX = 2.0


def check_height(name, value):
    """Return ``value`` (cm) or raise InputError if it is implausible."""
    low, high = LIMITS_CM[name]
    metres = (0 < value < 2.5 if name in ('h_eff', 'h_eff_plate')
              else name == 'transfer_height' and 0 < value <= TRANSFER_METRES_MAX)
    if metres:
        raise InputError(f'{name} = {value} looks like metres; heights must be in centimetres')
    if not low <= value <= high:
        raise InputError(f'{name} = {value} cm is outside the plausible range {low}..{high} cm')
    return value


def plate_from_h_eff(h_eff, setup_height):
    return check_height('h_eff_plate', h_eff - setup_height)


def h_eff_from_plate(h_eff_plate, setup_height):
    return check_height('h_eff', h_eff_plate + setup_height)
