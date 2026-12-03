"""Reading AVMD groups (the tint, skin-tone and colour tables chargen and FaceGen use): their
entries, and where a Complex group's entries lead. Shared by sf_racecheck and sf_tintbake."""

from fsftools.records import KIND_COMPLEX, KIND_MODULATION, KIND_SIMPLE

# AVMD MNAM group kinds, per sf1.pas wbIdxAVMByType, and the prefixes a Complex group's VNAM uses.
AVM_SIMPLE, AVM_COMPLEX, AVM_MODULATION = KIND_SIMPLE, KIND_COMPLEX, KIND_MODULATION
AVM_KIND_NAME = {AVM_SIMPLE: 'Simple', AVM_COMPLEX: 'Complex', AVM_MODULATION: 'Modulation'}
AVM_PREFIX = {'SimpleGroup': AVM_SIMPLE, 'ComplexGroup': AVM_COMPLEX, 'Modulation': AVM_MODULATION}

# The game-wide filter of dermaesthetic options per skin tone, and the group it filters. Both
# are looked up by name; no race field points at them.
CHARGEN_DERMAESTHETIC = 'Chargen_Dermaesthetic'
DERMAESTHETIC = 'Dermaesthetic'


def avm_entries(rec):
    """A group's entry names (LNAM), in order."""
    return [sr.get_string() for sr in rec.get_subrecords('LNAM')]


def complex_children(rec, index):
    """A Complex group's entries as {LNAM: the group it resolves to, or None}, by complex_target's
    rule."""
    return {lnam: complex_target(lnam, vnam, index) for lnam, vnam in complex_entries(rec)}


def complex_entries(rec):
    """A Complex group's entries as [(LNAM, VNAM or None)], in order."""
    pairs = []
    for sr in rec.subrecords:
        if sr.signature == 'LNAM':
            pairs.append([sr.get_string(), None])
        elif sr.signature == 'VNAM' and pairs and pairs[-1][1] is None:
            pairs[-1][1] = sr.get_string()
    return [tuple(p) for p in pairs]


def complex_target(lnam, vnam, index):
    """The group a Complex entry resolves to, or None.

    An entry's VNAM is its target's EDITOR ID. Vanilla's EDIDs are always '<Kind>_' + TNAM where
    anything points at them, so it can't tell the two apart; Bad Dog's fox dermaesthetic filter
    named its tone lists by '<Kind>_' + TNAM while their EDIDs were zero-padded, and in game
    every such tone had no options. With no VNAM, the LNAM names the target itself, as whichever
    kind of group has that TNAM. An index without `by_edid` (a plain dict) falls back to
    '<Kind>_' + TNAM."""
    if vnam:
        by_edid = getattr(index, 'by_edid', None)
        if by_edid is not None:
            return by_edid.get(vnam)
        return tnam_target(vnam, index)
    return next((index[(k, lnam)] for k in AVM_KIND_NAME if (k, lnam) in index), None)


def tnam_target(vnam, index):
    """The group whose '<Kind>_' + TNAM is `vnam` -- the rule the game does NOT use, kept to
    explain a broken entry."""
    head, _, name = vnam.partition('_')
    kind = AVM_PREFIX.get(head)
    return index.get((kind, name)) if kind else None


def simple_entries(rec):
    """A Simple group's entries as [(LNAM, VNAM or None)], in order."""
    pairs = []
    for sr in rec.subrecords:
        if sr.signature == 'LNAM':
            pairs.append([sr.get_string(), None])
        elif sr.signature == 'VNAM' and pairs and pairs[-1][1] is None:
            pairs[-1][1] = sr.get_string()
    return [tuple(p) for p in pairs]
