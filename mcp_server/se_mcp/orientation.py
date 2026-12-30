"""Space Engineers 3D grid coordinate, Base6Directions orientation, footprint, and mirroring math.

In Space Engineers (right-handed grid coordinate system):
  Right    = (+1,  0,  0)
  Left     = (-1,  0,  0)
  Up       = ( 0, +1,  0)
  Down     = ( 0, -1,  0)
  Backward = ( 0,  0, +1)
  Forward  = ( 0,  0, -1)
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Set, Tuple

Vec3i = Tuple[int, int, int]
Vec3f = Tuple[float, float, float]

DIRECTION_VECTORS: Dict[str, Vec3i] = {
    "Forward": (0, 0, -1),
    "Backward": (0, 0, 1),
    "Left": (-1, 0, 0),
    "Right": (1, 0, 0),
    "Up": (0, 1, 0),
    "Down": (0, -1, 0),
}

VECTOR_TO_DIRECTION: Dict[Vec3i, str] = {v: k for k, v in DIRECTION_VECTORS.items()}

OPPOSITE_DIRECTION: Dict[str, str] = {
    "Forward": "Backward",
    "Backward": "Forward",
    "Left": "Right",
    "Right": "Left",
    "Up": "Down",
    "Down": "Up",
}

# Block mount-point side names in CubeBlocks/*.sbc -> local block direction vector
SIDE_TO_LOCAL_DIR: Dict[str, str] = {
    "Front": "Forward",
    "Back": "Backward",
    "Left": "Left",
    "Right": "Right",
    "Top": "Up",
    "Bottom": "Down",
}


def cross(a: Vec3i, b: Vec3i) -> Vec3i:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def dot(a: Vec3i, b: Vec3i) -> int:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def validate_orientation(forward: str = "Forward", up: str = "Up") -> Tuple[str, str]:
    """Validate that forward and up are orthogonal Base6Directions names."""
    if forward not in DIRECTION_VECTORS:
        raise ValueError(f"Invalid Forward direction '{forward}'. Valid: {list(DIRECTION_VECTORS)}")
    if up not in DIRECTION_VECTORS:
        raise ValueError(f"Invalid Up direction '{up}'. Valid: {list(DIRECTION_VECTORS)}")
    f_vec = DIRECTION_VECTORS[forward]
    u_vec = DIRECTION_VECTORS[up]
    if dot(f_vec, u_vec) != 0:
        raise ValueError(f"Invalid BlockOrientation: Forward='{forward}' and Up='{up}' are collinear, must be orthogonal.")
    return forward, up


def orientation_matrix(forward: str = "Forward", up: str = "Up") -> Tuple[Vec3i, Vec3i, Vec3i]:
    """Return 3x3 integer rotation matrix columns (Right_world, Up_world, Backward_world)
    mapping local block vector (lx, ly, lz) -> world grid vector.

    In local space:
      +X = Right = Forward x Up
      +Y = Up
      +Z = Backward = -Forward
    """
    validate_orientation(forward, up)
    f = DIRECTION_VECTORS[forward]
    u = DIRECTION_VECTORS[up]
    r = cross(f, u)  # Right = Forward x Up because Forward=(0,0,-1), Up=(0,1,0) => (-1)*0 - (-1)*1 = (+1,0,0)
    b = (-f[0], -f[1], -f[2])
    return (r, u, b)


def rotate_local_vector(v: Vec3i, forward: str = "Forward", up: str = "Up") -> Vec3i:
    """Transform a local block integer vector into grid space."""
    r, u, b = orientation_matrix(forward, up)
    return (
        v[0] * r[0] + v[1] * u[0] + v[2] * b[0],
        v[0] * r[1] + v[1] * u[1] + v[2] * b[1],
        v[0] * r[2] + v[1] * u[2] + v[2] * b[2],
    )


def rotate_local_direction(local_dir: str, forward: str = "Forward", up: str = "Up") -> str:
    """Transform a local direction name (or mount Side name) into grid direction."""
    canon = SIDE_TO_LOCAL_DIR.get(local_dir, local_dir)
    v = DIRECTION_VECTORS[canon]
    rv = rotate_local_vector(v, forward, up)
    return VECTOR_TO_DIRECTION[rv]


def rotated_size(size: Vec3i, forward: str = "Forward", up: str = "Up") -> Vec3i:
    """Compute the axis-aligned dimensions (dx, dy, dz) of a block of local `size` when oriented."""
    r, u, b = orientation_matrix(forward, up)
    sx, sy, sz = size
    dx = abs(sx * r[0]) + abs(sy * u[0]) + abs(sz * b[0])
    dy = abs(sx * r[1]) + abs(sy * u[1]) + abs(sz * b[1])
    dz = abs(sx * r[2]) + abs(sy * u[2]) + abs(sz * b[2])
    return (dx, dy, dz)


def occupied_cells(min_pos: Vec3i, size: Vec3i, forward: str = "Forward", up: str = "Up") -> List[Vec3i]:
    """Return all integer grid cells occupied by a block with given `Min`, `Size`, and `BlockOrientation`.

    In Space Engineers blueprints, `<Min>` is always the minimum corner (min_x, min_y, min_z) of the
    rotated block's axis-aligned bounding box in grid space!
    """
    dx, dy, dz = rotated_size(size, forward, up)
    mx, my, mz = min_pos
    cells: List[Vec3i] = []
    for x in range(mx, mx + dx):
        for y in range(my, my + dy):
            for z in range(mz, mz + dz):
                cells.append((x, y, z))
    return cells


def block_max_pos(min_pos: Vec3i, size: Vec3i, forward: str = "Forward", up: str = "Up") -> Vec3i:
    """Return inclusive `<Max>` grid cell of a block."""
    dx, dy, dz = rotated_size(size, forward, up)
    return (min_pos[0] + dx - 1, min_pos[1] + dy - 1, min_pos[2] + dz - 1)


# All 24 valid orthogonal (Forward, Up) pairs
ALL_ORIENTATIONS: List[Tuple[str, str]] = [
    (f, u)
    for f in DIRECTION_VECTORS
    for u in DIRECTION_VECTORS
    if dot(DIRECTION_VECTORS[f], DIRECTION_VECTORS[u]) == 0
]


def _apply_local_symmetry_mode(
    forward: str,
    up: str,
    mode: Optional[str],
    world_axis: str,
) -> Tuple[str, str]:
    """Apply Space Engineers MySymmetryAxisEnum transform for mirroring across `world_axis` ('X', 'Y', or 'Z').

    First reflects the world Forward and Up vectors across `world_axis` (note that a pure reflection flips
    handedness, so we resolve back to a valid right-handed orientation using the block's MirroringX/Y/Z axis hint).
    """
    axis_idx = {"X": 0, "Y": 1, "Z": 2}[world_axis.upper()]

    def reflect_vec(v: Vec3i) -> Vec3i:
        lst = [v[0], v[1], v[2]]
        lst[axis_idx] = -lst[axis_idx]
        return (lst[0], lst[1], lst[2])

    r_orig, u_orig, b_orig = orientation_matrix(forward, up)
    f_orig = (-b_orig[0], -b_orig[1], -b_orig[2])

    # Determine which local axis of the block serves as its internal symmetry plane
    # Common SE values in SBC: X, Y, Z, XHalfY, YHalfY, ZHalfY, MinusHalfZ, HalfX, HalfY, HalfZ, None
    mode_upper = (mode or "").upper()

    f_ref = reflect_vec(f_orig)
    u_ref = reflect_vec(u_orig)
    r_ref = reflect_vec(r_orig)

    # For a symmetric block, reflecting the world frame flips one local axis to restore right-handedness:
    # - If block is locally symmetric across its local X (Left/Right, default for most cockpits/thrusters/slopes):
    #   f_new = f_ref, u_new = u_ref (since r_new = -r_ref restores right-handedness!)
    # - If Mirroring mode specifies Y (local Up/Down symmetry): f_new = f_ref, u_new = -u_ref
    # - If Mirroring mode specifies Z (local Forward/Back symmetry): f_new = -f_ref, u_new = u_ref
    if mode_upper in ("Y", "YHALFY", "MINUSHALFY", "HALFY"):
        f_new, u_new = f_ref, (-u_ref[0], -u_ref[1], -u_ref[2])
    elif mode_upper in ("Z", "ZHALFZ", "MINUSHALFZ", "HALFZ"):
        f_new, u_new = (-f_ref[0], -f_ref[1], -f_ref[2]), u_ref
    elif mode_upper == "XHALFY":
        # Flip local X + 180 deg around Y -> f_new = -f_ref, u_new = u_ref
        f_new, u_new = (-f_ref[0], -f_ref[1], -f_ref[2]), u_ref
    elif mode_upper == "ZHALFY":
        f_new, u_new = f_ref, u_ref
    else:
        # Default local X symmetry (Left/Right symmetric block)
        f_new, u_new = f_ref, u_ref

    new_f_name = VECTOR_TO_DIRECTION[f_new]
    new_u_name = VECTOR_TO_DIRECTION[u_new]
    return validate_orientation(new_f_name, new_u_name)


def mirror_block_transform(
    min_pos: Vec3i,
    size: Vec3i,
    forward: str,
    up: str,
    plane_axis: str,
    plane_coord: float,
    mirror_mode: Optional[str] = None,
) -> Tuple[Vec3i, str, str]:
    """Mirror a block across `plane_axis` ('X', 'Y', or 'Z') at coordinate `plane_coord`.

    - Integer `plane_coord` (e.g. `0.0`) mirrors onto an odd symmetry plane passing through cell `0`
      (cell `x` maps to `2*plane_coord - x`).
    - Half-integer `plane_coord` (e.g. `0.5`) mirrors across an even boundary between cells `0` and `1`
      (cell `0` maps to `1`, because `2*0.5 - 0 = 1`).
    """
    axis_upper = plane_axis.upper()
    if axis_upper not in ("X", "Y", "Z"):
        raise ValueError(f"plane_axis must be 'X', 'Y', or 'Z', got '{plane_axis}'")
    idx = {"X": 0, "Y": 1, "Z": 2}[axis_upper]

    max_pos = block_max_pos(min_pos, size, forward, up)
    new_f, new_u = _apply_local_symmetry_mode(forward, up, mirror_mode, axis_upper)

    # Reflecting AABB [min_i, max_i] across plane_coord maps max_i -> new_min_i = round(2*plane_coord - max_i)
    new_min = [min_pos[0], min_pos[1], min_pos[2]]
    new_min[idx] = int(round(2.0 * plane_coord - max_pos[idx]))
    return (new_min[0], new_min[1], new_min[2]), new_f, new_u
