"""WI 2789 spike: our capture body on MPFB 2's game_engine skeleton, its forward kinematics and its renderer.

The body is rigid capsules, one per body bone (no fingers), so it is our own mesh on our own rig. Rig file
coordinates are Blender's: Z up, the character faces -Y, metres. Rotations are local to a world-aligned rest
frame: a bone's world rotation is its parent's times its own.

The camera is orthographic and looks along -X (from the character's left side), so the character faces
screen-left: screen right is +Y, screen up is +Z, depth is -X (smaller x is nearer).
"""
import json
import math
from pathlib import Path

import torch

try:
    # Loaded before torch first touches the GPU: imported later, the HIP build's kernels fault on launch (ai2, ROCm).
    from pytorch3d import _C  # noqa: F401
except ImportError:
    pass

HERE = Path(__file__).resolve().parent
RIG_FILE = HERE / "rig.game_engine.json"

# Body bones, parents before children, and each one's capsule radius in metres.
BONES = [
    ("pelvis", 0.13), ("spine_01", 0.125), ("spine_02", 0.13), ("spine_03", 0.14), ("neck_01", 0.055),
    ("head", 0.095),
    ("clavicle_l", 0.05), ("upperarm_l", 0.05), ("lowerarm_l", 0.04), ("hand_l", 0.04),
    ("clavicle_r", 0.05), ("upperarm_r", 0.05), ("lowerarm_r", 0.04), ("hand_r", 0.04),
    ("thigh_l", 0.075), ("calf_l", 0.055), ("foot_l", 0.045), ("ball_l", 0.035),
    ("thigh_r", 0.075), ("calf_r", 0.055), ("foot_r", 0.045), ("ball_r", 0.035),
]
NAMES = [b for b, _ in BONES]
INDEX = {b: i for i, b in enumerate(NAMES)}

HAND_LENGTH = 0.17

# Joints that bend one way only: the hinge axis (world, at rest) and the sign of flexion.
HINGES = {"calf_l": +1.0, "calf_r": +1.0, "lowerarm_l": -1.0, "lowerarm_r": -1.0}
HINGE_AXIS = (1.0, 0.0, 0.0)

# Part groups for the coloured suit: each group's bones, and the suit colour that marks it.
GROUPS = {
    "torso": ["pelvis", "spine_01", "spine_02", "spine_03"],
    "head": ["neck_01", "head"],
    "upperarm": ["clavicle_l", "upperarm_l", "clavicle_r", "upperarm_r"],
    "forearm": ["lowerarm_l", "lowerarm_r"],
    "hand": ["hand_l", "hand_r"],
    "thigh": ["thigh_l", "thigh_r"],
    "shin": ["calf_l", "calf_r"],
    "foot": ["foot_l", "ball_l", "foot_r", "ball_r"],
}
GROUP_NAMES = list(GROUPS)
GROUP_OF = {b: g for g, bs in GROUPS.items() for b in bs}

# Chains whose length the A-pose calibration scales together.
CHAINS = {
    "leg": ["thigh_l", "calf_l", "foot_l", "ball_l", "thigh_r", "calf_r", "foot_r", "ball_r"],
    "arm": ["clavicle_l", "upperarm_l", "lowerarm_l", "hand_l", "clavicle_r", "upperarm_r", "lowerarm_r", "hand_r"],
    "torso": ["pelvis", "spine_01", "spine_02", "spine_03"],
    "head": ["neck_01", "head"],
}


def load_rig(path=RIG_FILE, device="cpu"):
    rig = json.loads(Path(path).read_text())
    heads = torch.tensor([rig[b]["head"]["default_position"] for b in NAMES], dtype=torch.float32)
    tails = torch.tensor([rig[b]["tail"]["default_position"] for b in NAMES], dtype=torch.float32)
    parents = [INDEX.get(rig[b]["parent"], -1) for b in NAMES]
    # game_engine's hand bone is a 3 cm wrist stub; the glove covers palm and fingers, so the hand capsule runs
    # 17 cm on along the forearm's direction.
    for side in ("l", "r"):
        fa = tails[INDEX[f"lowerarm_{side}"]] - heads[INDEX[f"lowerarm_{side}"]]
        tails[INDEX[f"hand_{side}"]] = heads[INDEX[f"hand_{side}"]] + fa / fa.norm() * HAND_LENGTH
    ground = rig["Root"]["tail"]["default_position"][2]
    return {"heads": heads.to(device), "tails": tails.to(device), "parents": parents, "ground": ground,
            "radii": torch.tensor([r for _, r in BONES], device=device)}


def axis_angle(v):
    """Rodrigues: [..., 3] axis-angle to [..., 3, 3]."""
    theta = torch.sqrt((v * v).sum(-1, keepdim=True) + 1e-12)
    k = v / theta
    kx, ky, kz = k.unbind(-1)
    zero = torch.zeros_like(kx)
    K = torch.stack([zero, -kz, ky, kz, zero, -kx, -ky, kx, zero], -1).reshape(v.shape[:-1] + (3, 3))
    s = torch.sin(theta)[..., None]
    c = torch.cos(theta)[..., None]
    eye = torch.eye(3, dtype=v.dtype, device=v.device).expand(K.shape)
    return eye + s * K + (1 - c) * (K @ K)


class Pose(torch.nn.Module):
    """Per-frame parameters: root translation, a rotation per ball joint, a flexion angle per hinge."""

    def __init__(self, frames):
        super().__init__()
        n = len(NAMES)
        self.trans = torch.nn.Parameter(torch.zeros(frames, 3))
        self.rot = torch.nn.Parameter(torch.zeros(frames, n, 3))
        self.flex = torch.nn.Parameter(torch.zeros(frames, len(HINGES)))
        self.hinge_index = [INDEX[b] for b in HINGES]
        self.register_buffer("hinge_sign", torch.tensor(list(HINGES.values())))

    def rotations(self):
        rot = self.rot.clone()
        axis = torch.tensor(HINGE_AXIS, device=self.rot.device)
        # Linear in the parameter: a saturating map (softplus) froze straight joints. flex_penalty keeps it >= 0.
        angle = self.flex * self.hinge_sign
        for k, i in enumerate(self.hinge_index):
            rot[:, i] = axis * angle[:, k:k + 1]
        return axis_angle(rot)


def flex_penalty(pose):
    return torch.relu(-pose.flex).pow(2).mean()


def prior_weights(device):
    """Per bone and axis: flexion about X is cheap, abduction and twist (Y, Z) dear, the root free."""
    w = torch.tensor([0.2, 1.0, 1.0], device=device).repeat(len(NAMES), 1)
    w[INDEX["pelvis"]] = 0.0
    return w


def scaled_rest(rig, chain_scale):
    """Rest heads and tails with each chain's bone vectors scaled, keeping every bone attached to its parent."""
    heads, tails, parents = rig["heads"], rig["tails"], rig["parents"]
    scale = torch.ones(len(NAMES), device=heads.device)
    for c, bones in CHAINS.items():
        for b in bones:
            scale = scale.clone()
            scale[INDEX[b]] = chain_scale[c]
    new_heads = [None] * len(NAMES)
    new_tails = [None] * len(NAMES)
    for i in range(len(NAMES)):
        p = parents[i]
        if p < 0:
            new_heads[i] = heads[i]
        else:
            new_heads[i] = new_heads[p] + (heads[i] - heads[p]) * scale[p]
        new_tails[i] = new_heads[i] + (tails[i] - heads[i]) * scale[i]
    return torch.stack(new_heads), torch.stack(new_tails)


def forward_kinematics(rig, R, trans, heads, tails):
    """World rotations, posed heads and tails, for rotations R [T, n, 3, 3] and root translation [T, 3]."""
    T = R.shape[0]
    parents = rig["parents"]
    W = [None] * len(NAMES)
    P = [None] * len(NAMES)
    for i in range(len(NAMES)):
        p = parents[i]
        if p < 0:
            W[i] = R[:, i]
            P[i] = heads[i].expand(T, 3) + trans
        else:
            W[i] = W[p] @ R[:, i]
            P[i] = P[p] + (W[p] @ (heads[i] - heads[p]))
    W = torch.stack(W, 1)
    P = torch.stack(P, 1)
    tails_posed = P + (W @ (tails - heads)[None, :, :, None])[..., 0]
    return W, P, tails_posed


def capsule_template(segments=10, rings=4):
    """A unit capsule along +Z from 0 to 1 with radius 1: vertices [V, 3] (z in [0,1] is the shaft
    parameter; the caps carry their offsets separately) and faces [F, 3]."""
    verts, faces = [], []
    rows = []
    # bottom cap, shaft bottom, shaft top, top cap: each row is (t along the axis, cap offset, radius scale)
    # The cap rings stop short of the pole (no zero-radius ring), since zero-area faces crash the HIP rasteriser.
    for k in range(rings, 0, -1):
        a = (math.pi / 2) * k / (rings + 0.5)
        rows.append((0.0, -math.sin(a), math.cos(a)))
    rows.append((0.0, 0.0, 1.0))
    rows.append((1.0, 0.0, 1.0))
    for k in range(1, rings + 1):
        a = (math.pi / 2) * k / (rings + 0.5)
        rows.append((1.0, math.sin(a), math.cos(a)))
    for t, off, rs in rows:
        for j in range(segments):
            ang = 2 * math.pi * j / segments
            verts.append((rs * math.cos(ang), rs * math.sin(ang), t, off))
    for r in range(len(rows) - 1):
        for j in range(segments):
            a = r * segments + j
            b = r * segments + (j + 1) % segments
            c = (r + 1) * segments + j
            d = (r + 1) * segments + (j + 1) % segments
            faces += [(a, c, b), (b, c, d)]
    return torch.tensor(verts, dtype=torch.float32), torch.tensor(faces, dtype=torch.int64)


CAPSULE_V, CAPSULE_F = capsule_template()


def body_vertices(W, P, tails_posed, radii):
    """Posed capsule vertices [T, n, V, 3] in world space."""
    axis = tails_posed - P
    length = torch.sqrt((axis * axis).sum(-1, keepdim=True) + 1e-12)
    z = axis / length
    # Each capsule's cross-section axes follow the bone's world rotation, so a twist moves the surface.
    xw = W[..., :, 0]
    x = xw - (xw * z).sum(-1, keepdim=True) * z
    x = x / torch.sqrt((x * x).sum(-1, keepdim=True) + 1e-12)
    y = torch.cross(z, x, dim=-1)
    cv = CAPSULE_V.to(W.device)
    r = radii[None, :, None, None]
    along = cv[:, 2][None, None, :, None] * length[:, :, None, :] + cv[:, 3][None, None, :, None] * r
    across = (cv[:, 0][None, None, :, None] * x[:, :, None, :] + cv[:, 1][None, None, :, None] * y[:, :, None, :]) * r
    return P[:, :, None, :] + along * z[:, :, None, :] + across


def to_screen(points, cam):
    """World points [..., 3] to pixel (u right, v down) and depth, for cam = (scale, u0, v0)."""
    s, u0, v0 = cam
    u = u0 + s * points[..., 1]
    v = v0 - s * points[..., 2]
    depth = 10.0 - points[..., 0]
    return u, v, depth


class Renderer:
    """Soft silhouettes per part group through PyTorch3D's rasteriser and sigmoid blend."""

    def __init__(self, height, width, sigma=1e-4, faces_per_pixel=12, device="cpu"):
        self.H, self.W = height, width
        self.K = faces_per_pixel
        self.device = device
        self.set_sigma(sigma)

    def set_sigma(self, sigma):
        """Edge softness in NDC units; a wide edge gives gradient from far away, a narrow one precision."""
        from pytorch3d.renderer.blending import BlendParams
        self.blend = BlendParams(sigma=sigma, gamma=1e-4)
        self.blur = math.log(1.0 / 1e-4 - 1.0) * sigma

    def silhouettes(self, verts_world, cam, bones_mask):
        """verts_world [T, n, V, 3]; bones_mask [G, n] bool. Returns soft silhouettes [T, G, H, W]."""
        from pytorch3d.renderer.blending import sigmoid_alpha_blend
        from pytorch3d.renderer.mesh.rasterize_meshes import rasterize_meshes
        from pytorch3d.renderer.mesh.rasterizer import Fragments
        from pytorch3d.structures import Meshes
        T, n, V, _ = verts_world.shape
        u, v, depth = to_screen(verts_world, cam)
        # PyTorch3D NDC: +x left, +y up; the shorter image side spans [-1, 1].
        short = min(self.H, self.W)
        x = (self.W - 2 * u) / short
        y = (self.H - 2 * v) / short
        ndc = torch.stack([x, y, depth], -1)
        out = []
        F = CAPSULE_F.to(verts_world.device)
        for g in range(bones_mask.shape[0]):
            idx = torch.nonzero(bones_mask[g]).flatten()
            verts = ndc[:, idx].reshape(T, -1, 3)
            faces = torch.cat([F + k * V for k in range(len(idx))], 0)
            meshes = Meshes(verts=list(verts), faces=[faces] * T)
            p2f, zbuf, bary, dists = rasterize_meshes(meshes, image_size=(self.H, self.W), blur_radius=self.blur,
                                                      faces_per_pixel=self.K, perspective_correct=False, bin_size=0)
            frag = Fragments(pix_to_face=p2f, zbuf=zbuf, bary_coords=bary, dists=dists)
            colors = torch.ones(p2f.shape + (3,), device=verts_world.device)
            sil = sigmoid_alpha_blend(colors, frag, self.blend)[..., 3]
            out.append(sil)
        return torch.stack(out, 1)


def group_mask(device="cpu"):
    m = torch.zeros(len(GROUP_NAMES), len(NAMES), dtype=torch.bool, device=device)
    for g, name in enumerate(GROUP_NAMES):
        for b in GROUPS[name]:
            m[g, INDEX[b]] = True
    return m
