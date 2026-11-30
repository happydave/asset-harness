"""The rebuild's foot, without Blender: `blender_rebuild.py` imports it, and the tests run it in the venv."""


def foot(zs, faces):
    """The lowest z among vertices on at least one face. A loose vertex never sets it: the glb export
    drops loose vertices, so a foot taken from one leaves the exported faces off the ground."""
    return min(zs[i] for f in faces for i in f)
