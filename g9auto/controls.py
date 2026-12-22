"""
Window titles and control ids of g9, taken from the running g9 9.21.

An id is unique only inside its dialog, and inside its tab page in Setup.
"""

DIALOG_CLASS = '#32770'

# Common buttons. Their captions follow the language of Windows, the ids do not.
OK = 1
CANCEL = 2


class Menu:
    OPEN = 'Project->&Open Project...'
    SAVE = 'Project->Save'
    CLOSE = 'Project->Close'
    SETUP = 'Process->Setup'
    GO = 'Process->Go'
    TEXT_OUTPUT = 'Output->Text...'
    EXPORT = 'Project->Export'


class Title:
    SETUP = 'Setup'
    LASER_L_SERIES = 'L Series Setup'
    LASER_WEO100 = 'WEO 100 Laser Setup'
    LASER_WEO200 = 'WEO 200 Laser Setup'
    ADVANCED = 'Advanced'
    CORRECTIONS = 'Corrections Setup'
    UNCERTAINTIES = 'Uncertainties'
    ETGTAB = 'ETGTAB Setup'
    OCEAN_LOAD = 'OceanLoad'
    LOAD_TERMS = 'Load Terms'
    TEXT_OUTPUT = 'Output Selection'
    MESSAGE = 'Micro-g'
    OVERRIDE = 'Override Dialog'
    CHANGE_FILE_NAME = 'Change File Name'


class Tab:
    """Index and page title of the Setup tabs."""
    INFORMATION = (0, 'Information')
    SYSTEM = (1, 'System')
    CONTROL = (3, 'Control')
    COMMENTS = (4, 'Comments')


class Information:
    NAME = 1012
    CODE = 1013
    LATITUDE = 1014
    LONGITUDE = 1015
    ELEVATION = 1016
    SET_PRESSURE = 1055  # nominal pressure from the elevation
    GRADIENT = 1018
    TRANSFER_HEIGHT = 1019
    SETUP_HEIGHT = 1021
    POLAR_X = 1023
    POLAR_Y = 1024


class System:
    MODEL = 1022
    SERIAL = 1003
    LASER_TYPE = 1025
    LASER_SETUP = 1029
    ADVANCED = 1216


class LSeries:
    RED_LOCK = 1071
    BLUE_LOCK = 1072


class Weo100:
    PEAKS = {'ID': 1056, 'IE': 1058, 'IF': 1060, 'IG': 1062, 'IH': 1064, 'II': 1066, 'IJ': 1068}
    MODULATION_FREQUENCY = 1070


class Weo200:
    WAVELENGTH = 1003


class Advanced:
    FACTORY_HEIGHT = 1003
    CLOCK_FREQUENCY = 1004


class Control:
    AUTO_PEAK = 1050  # "Auto Peak Detection" with WEO100, "Alternate Red/Blue" with L Series
    PEAK = 1052  # items "WEO100 D" .. "WEO100 J"
    TIDE = 1048  # items "Berger", "ETGTAB", "None"
    TIDE_SETUP = 1049
    CORRECTIONS_SETUP = 1454
    UNCERTAINTIES_SETUP = 1241
    SYSTEM_RESPONSE = 1171  # "Apply" in the group System Response Compensation


class Etgtab:
    POTENTIAL_FILE = 1005
    DELTA_FACTOR_FILE = 1003
    OCEAN_LOAD_FILE = 1004
    LOAD_ON = 1029
    RUN_OCEAN_LOAD = 1377


class OceanLoad:
    LATITUDE = 1005
    LONGITUDE = 1006
    ELEVATION = 1369
    BASE_NAME = 1370
    OUTPUT_FOLDER = 1371
    WAVE_FOLDER = 1372
    TERMS_SETUP = 1287


class LoadTerms:
    """Radio buttons of the model for M2, S2, K1, O1, N2, P1, K2, Q1."""
    MODELS = {
        'Schwiderski': (1288, 1291, 1295, 1299, 1303, 1307, 1311, 1315),
        'FES2004': (1103, 1292, 1296, 1300, 1304, 1308, 1312, 1316),
        'CSR': (1289, 1293, 1297, 1301, 1305, 1309, 1313, 1317),
    }


class Corrections:
    CHECKBOXES = {
        'Barometric Pressure': 1447,
        'Polar Motion': 1448,
        'Reference Xo': 1449,
        'Transfer Height': 1450,
        'Tilt': 1451,
        'Self Attraction': 1170,
        'Diffraction': 1171,
    }
    VALUES = {
        'Baro. Fact': 1453,
        'Self Attraction Correction': 1023,
        'Diffraction Correction': 1024,
    }


class Uncertainties:
    UPDATE = 1382
    VALUES = {
        'Earth Tides Factor:': 1003,
        'Ocean Load Factor:': 1004,
        'Barometric (µGal):': 1005,
        'Polar Motion (µGal):': 1006,
        'Laser (µGal):': 1007,
        'Clock (µGal):': 1008,
        'System Model (µGal):': 1009,
        'Tide Swell (µGal):': 1010,
        'Water Table (µGal):': 1011,
        'Unmodeled (µGal):': 1012,
        'System (µGal):': 1013,
        'Grad. Uncert. (µGal/cm):': 1014,
    }


class TextOutput:
    CHECKBOXES = {'drops': 1173, 'raw': 1174, 'residuals': 1175}


class ExportMessage:
    TEXT = 'Export Complete'
    CLOSE = 2  # the only button of the message has this id


class Comments:
    OPERATOR = 1003
    INSTITUTION = 1004
    TEXT = 1054


class Override:
    YES = 1
    NO = 3
    MESSAGE = 1003


class ChangeFileName:
    NEW_NAME = 1245
