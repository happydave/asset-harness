"""Whether a voxel remesh changed its input, without Blender: `blender_rebuild.py` imports it, and the tests run it
in the venv."""


def passed_through(before, after):
    """True when the remesh's flat vertex coordinates are its input's, in order and exactly. Blender 5.2.3's voxel
    remesh returned its input unchanged wherever 4.2.22's came out empty, in every case measured."""
    return len(before) == len(after) and all(x == y for x, y in zip(before, after))
