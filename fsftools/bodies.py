"""Body types in nif names: a crowd head or beard is exported once per body type, as <name>,
<name>_Thin and <name>_Overweight."""

BODY_SUFFIXES = {'_thin': '_thin', '_overweight': '_overweight', '_average': ''}
BODY_NAMES = {'': 'average', '_thin': 'thin', '_overweight': 'overweight'}


def split_body(stem):
    """(head name, body suffix) from a nif's name: 'X_Thin' -> ('X', '_thin'), 'X' -> ('X', '')."""
    for suffix, body in BODY_SUFFIXES.items():
        if stem.lower().endswith(suffix):
            return stem[:-len(suffix)], body
    return stem, ''
