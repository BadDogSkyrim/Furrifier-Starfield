"""Paths of game files as records and nifs name them."""


def mesh_rel(mesh_name: str) -> str:
    """A nif's meshName -> its Data-relative path. Names come with or without the geometries
    prefix and with or without the .mesh extension."""
    n = mesh_name.replace('/', '\\')
    if not n.lower().startswith('geometries\\'):
        n = 'geometries\\' + n
    if not n.lower().endswith('.mesh'):
        n += '.mesh'
    return n
