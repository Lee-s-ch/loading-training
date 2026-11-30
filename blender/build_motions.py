"""Append the preview3 work motions and render contact sheets in Blender."""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

import numpy as np

METRES = .0097
SIDES = ("Right", "Left")
DIGITS = ("Thumb", "Index", "Middle", "Ring", "Pinky")
ARMS = ("Shoulder", "Arm", "ForeArm", "Hand")
LEGS = ("UpLeg", "Leg", "Foot", "ToeBase")
TRUNK = ("Hips", "Spine", "Spine1", "Spine2", "Neck", "Head")
FINGERS = tuple(f"{digit}{joint}" for digit in DIGITS for joint in (1, 2, 3))
CHANNELS = TRUNK + tuple(side + bone for side in SIDES for bone in ARMS + LEGS) + tuple(
    side + "Hand" + finger for side in SIDES for finger in FINGERS
)
X, Y, Z = np.eye(3)
IDENTITY = np.array([0., 0., 0., 1.])
ORIGINAL = ("walk", "idle", "climbStart", "climbTop", "kneel", "stand", "climb")


def unit(v):
    return v / np.linalg.norm(v)


def smooth(t):
    return t * t * (3 - 2 * t)


def axis_rotation(axis, angle):
    x, y, z = unit(axis)
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    a = math.radians(angle)
    return np.eye(3) + math.sin(a) * skew + (1 - math.cos(a)) * (skew @ skew)


def angles(pitch=0, yaw=0, roll=0):
    return axis_rotation(Y, yaw) @ axis_rotation(Z, -roll) @ axis_rotation(X, pitch)


def matrix(q):
    xyz, w = q[:3], q[3]
    x, y, z = xyz
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + 2 * (w * skew + skew @ skew) / (q @ q)


def quaternion(m):
    # Use the largest component to avoid division near a 180-degree rotation.
    diagonal = np.diag(m)
    trace = np.trace(m)
    dominant = np.argmax(np.r_[1 + 2 * diagonal - trace, 1 + trace])
    if dominant == 3:
        q = np.r_[m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1], 1 + trace]
    else:
        i = dominant
        j, k = (i + 1) % 3, (i + 2) % 3
        q = np.zeros(4)
        q[i] = 1 + 2 * m[i, i] - trace
        q[j] = m[i, j] + m[j, i]
        q[k] = m[i, k] + m[k, i]
        q[3] = m[k, j] - m[j, k]
    return unit(q)


def slerp(a, b, t):
    if t == 0:
        return a.copy()
    if t == 1:
        return b.copy()
    dot = np.sum(a * b, axis=-1, keepdims=True)
    b = np.where(dot < 0, -b, b)
    angle = np.arccos(np.clip(np.abs(dot), 0, 1))
    return unit_rows((1 - t) * np.sinc((1 - t) * angle / np.pi) * a
                     + t * np.sinc(t * angle / np.pi) * b)


def unit_rows(q):
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def basis(direction, reference):
    d = unit(direction)
    normal = unit(reference - d * (d @ reference))
    return np.column_stack((d, normal, np.cross(d, normal)))


def aim(direction, reference, local_direction, local_reference):
    return basis(direction, reference) @ basis(local_direction, local_reference).T


class GLB:
    def __init__(self, path):
        data = path.read_bytes()
        magic, version, length = struct.unpack_from("<4sII", data)
        assert (magic, version, length) == (b"glTF", 2, len(data))
        size, kind = struct.unpack_from("<I4s", data, 12)
        assert kind == b"JSON"
        self.doc = json.loads(data[20:20 + size])
        count, kind = struct.unpack_from("<I4s", data, 20 + size)
        assert kind == b"BIN\0" and 28 + size + count == len(data)
        self.binary = bytearray(data[28 + size:])
        self.animations = self.doc["animations"]
        self.new_streams = {}
        self.reduction_error = {"rotation": 0., "translation": 0.}

    def stream(self, index):
        acc = self.doc["accessors"][index]
        view = self.doc["bufferViews"][acc["bufferView"]]
        width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc["type"]]
        dtype = {5126: "<f4", 5122: "<i2"}[acc["componentType"]]
        assert view["buffer"] == 0 and "sparse" not in acc
        values = np.ndarray((acc["count"], width), dtype=dtype, buffer=self.binary,
                            offset=view.get("byteOffset", 0) + acc.get("byteOffset", 0),
                            strides=(view.get("byteStride", width * np.dtype(dtype).itemsize), np.dtype(dtype).itemsize))
        if acc.get("normalized"):
            return np.maximum(values.astype(float) / 32767, -1)
        return values.copy()

    def hash_animation(self, animation):
        digest = hashlib.sha256()
        for sampler in animation["samplers"]:
            for field in ("input", "output"):
                digest.update(self.stream(sampler[field]).tobytes())
        return digest.hexdigest()

    def append_stream(self, values, short=False):
        values = np.rint(values * 32767).astype("<i2") if short else np.asarray(values, dtype="<f4")
        key = values.shape, values.tobytes(), short
        if key in self.new_streams:
            return self.new_streams[key]
        views, accessors = self.doc["bufferViews"], self.doc["accessors"]
        self.binary.extend(b"\0" * (-len(self.binary) % 4))
        if not self.new_streams:
            views.append({"buffer": 0, "byteOffset": len(self.binary), "byteLength": 0})
        offset = len(self.binary) - views[-1]["byteOffset"]
        self.binary.extend(key[1])
        views[-1]["byteLength"] = offset + values.nbytes
        width = values.shape[1]
        accessor = {"bufferView": len(views) - 1, "componentType": 5122 if short else 5126,
                    "count": len(values), "type": {1: "SCALAR", 3: "VEC3", 4: "VEC4"}[width]}
        if offset:
            accessor["byteOffset"] = offset
        if short:
            accessor["normalized"] = True
        if width == 1:
            accessor.update(min=[float(str(values.min()))], max=[float(str(values.max()))])
        accessors.append(accessor)
        self.new_streams[key] = len(accessors) - 1
        return len(accessors) - 1

    def write(self, path):
        self.doc["buffers"][0]["byteLength"] = len(self.binary)
        document = json.dumps(self.doc, separators=(",", ":"), ensure_ascii=True).encode()
        document += b" " * (-len(document) % 4)
        path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28 + len(document) + len(self.binary),
                                     len(document), b"JSON") + document
                         + struct.pack("<I4s", len(self.binary), b"BIN\0") + self.binary)


class Skeleton:
    def __init__(self, glb):
        nodes = glb.doc["nodes"]
        self.names = {n["name"].removeprefix("mixamorig"): i for i, n in enumerate(nodes)
                      if n.get("name") and "translation" in n}
        self.parent = np.full(len(nodes), -1, dtype=int)
        for i, n in enumerate(nodes):
            for child in n.get("children", ()):
                self.parent[child] = i
        assert all("matrix" not in n for n in nodes)
        self.local_t = np.array([n.get("translation", [0, 0, 0]) for n in nodes]) * METRES
        self.scale = np.array([n.get("scale", [1, 1, 1]) for n in nodes])
        assert np.allclose(self.scale, 1, atol=1e-8)
        self.rest_q = np.array([n.get("rotation", IDENTITY) for n in nodes])
        self.order = []

        def visit(index):
            self.order.append(index)
            for child in nodes[index].get("children", ()):
                visit(child)

        for index in np.flatnonzero(self.parent == -1):
            visit(index)
        self.hips = self.names["Hips"]
        rest = self.state((self.local_t[self.hips], self.rest_q))
        self.rest_p, self.rest_r = rest.p, rest.r
        self.origin = np.array([self.rest_p[self.hips, 0],
                                np.mean([self.rest_p[self.names[s + "ToeBase"], 1] for s in SIDES]),
                                self.rest_p[self.hips, 2]])
        self.hand_axes = {}
        for side in SIDES:
            wrist = self.names[side + "Hand"]
            middle, index, pinky = (self.names[side + "Hand" + digit + "1"]
                                     for digit in ("Middle", "Index", "Pinky"))
            finger = unit(self.rest_p[middle] - self.rest_p[wrist])
            # The T-pose palms face down. Derive their plane from the knuckles.
            palm = unit(np.cross(finger, self.rest_p[index] - self.rest_p[pinky]))
            if palm @ Y > 0:
                palm = -palm
            self.hand_axes[side] = (self.rest_r[wrist].T @ finger, self.rest_r[wrist].T @ palm)
        idle = next(a for a in glb.animations if a["name"] == "idle")
        self.neutral = self.sample(glb, idle, 0)
        for side in SIDES:
            self.curl(self.neutral[1], side, "relax")
        n = self.state(self.neutral)
        self.neutral_p, self.neutral_r = n.p, n.r
        print("Neutral ankles (m):", {s: np.round(n.p[self.names[s + "Foot"]] - self.origin, 4)
                                     for s in SIDES}, flush=True)

    def state(self, pose):
        return Pose(self, *pose)

    def sample(self, glb, animation, t):
        translation, rotations = self.local_t[self.hips].copy(), self.rest_q.copy()
        for channel in animation["channels"]:
            target = channel["target"]
            sampler = animation["samplers"][channel["sampler"]]
            assert sampler.get("interpolation", "LINEAR") == "LINEAR"
            times = glb.stream(sampler["input"])[:, 0]
            values = glb.stream(sampler["output"])
            end = np.clip(np.searchsorted(times, t, side="right"), 1, len(times) - 1) if len(times) > 1 else 0
            start = max(0, end - 1)
            a, b = values[start], values[end]
            weight = np.clip((t - times[start]) / (times[end] - times[start]), 0, 1) if end != start else 0
            if target["path"] == "translation":
                assert target["node"] == self.hips
                translation = (a + (b - a) * weight).astype(float) * METRES
            else:
                rotations[target["node"]] = slerp(unit(a.astype(float)), unit(b.astype(float)), weight)
        return translation, rotations

    def curl(self, rotations, side, preset):
        curls = {"relax": [.25] * 5, "open": [.08] * 5, "grip": [.7, .85, .85, .85, .85],
                 "point": [.6, 0, .85, .85, .85], "pinch": [.6, .6, .35, .35, .35]}
        values = curls[preset] if isinstance(preset, str) else [preset] * 5
        wrist = self.names[side + "Hand"]
        palm = self.rest_r[wrist] @ self.hand_axes[side][1]
        for digit, curl in zip(DIGITS, values):
            bends = (40, 40, 30) if digit == "Thumb" else (80, 95, 65)
            for joint, bend in enumerate(bends, 1):
                i = self.names[f"{side}Hand{digit}{joint}"]
                child = self.names[f"{side}Hand{digit}{joint + 1}"]
                direction = unit(self.local_t[child])
                inward = self.rest_r[i].T @ palm
                local = axis_rotation(np.cross(direction, inward), bend * curl)
                if digit == "Thumb" and joint == 1:
                    middle = self.names[side + "HandMiddle1"]
                    opposition = self.rest_r[i].T @ (self.rest_p[middle] - self.rest_p[i])
                    local = axis_rotation(np.cross(direction, opposition), 25 * curl) @ local
                rotations[i] = quaternion(matrix(self.rest_q[i]) @ local)


class Pose:
    def __init__(self, rig, translation, rotations):
        self.rig, self.t, self.q = rig, translation.copy(), rotations.copy()
        self.p = np.empty_like(rig.local_t)
        self.r = np.empty((len(rotations), 3, 3))
        self.refresh()

    def refresh(self, names=None):
        rig = self.rig
        indexes = rig.order if names is None else (rig.names[name] for name in names)
        for i in indexes:
            parent = rig.parent[i]
            t = self.t if i == rig.hips else rig.local_t[i]
            r = matrix(self.q[i])
            self.r[i] = r if parent < 0 else self.r[parent] @ r
            self.p[i] = t if parent < 0 else self.p[parent] + self.r[parent] @ t

    def orient(self, name, world):
        i = self.rig.names[name]
        self.q[i] = quaternion(self.r[self.rig.parent[i]].T @ world)
        self.refresh((name,))

    def get(self, name):
        return self.p[self.rig.names[name]]

    def rotation(self, name):
        return self.r[self.rig.names[name]]

    def result(self):
        return self.t, self.q


SWIVELS = np.radians(np.column_stack((np.arange(1, 181), -np.arange(1, 181))).ravel())


def two_bone(pose, upper, lower, end, target, pole, hinge_sign, violations=None):
    rig = pose.rig
    start = pose.get(upper)
    a = np.linalg.norm(rig.local_t[rig.names[lower]])
    b = np.linalg.norm(rig.local_t[rig.names[end]])
    distance = np.linalg.norm(target - start)
    direction = (target - start) / max(distance, 1e-10)
    reach = np.clip(distance, abs(a - b) + 1e-9, a + b - 1e-9)
    out = np.asarray(pole) - direction * (direction @ pole)
    if np.linalg.norm(out) < 1e-8:
        out = np.cross(direction, np.eye(3)[np.argmin(np.abs(direction))])
    out = unit(out)
    along = (a * a - b * b + reach * reach) / (2 * reach)
    centre = along * direction
    radius = math.sqrt(max(0, a * a - along * along))
    if violations is not None and violations((start + centre + radius * out)[None, :]).max() > 0:
        # Swivel about the reach axis by the smallest change that clears the constraints.
        options = np.cos(SWIVELS)[:, None] * out + np.sin(SWIVELS)[:, None] * np.cross(direction, out)
        errors = violations(start + centre + radius * options)
        out = options[np.argmin(errors.max(axis=1))]
    first = unit(centre + radius * out)
    second = unit(reach * direction - first * a)
    hinge = hinge_sign * unit(np.cross(out, direction))
    upper_world = aim(first, hinge, rig.local_t[rig.names[lower]], Z)
    lower_world = aim(second, hinge, rig.local_t[rig.names[end]], Z)
    pose.orient(upper, upper_world)
    pose.refresh((lower,))
    pose.orient(lower, lower_world)
    pose.refresh((end,))
    return second, abs(reach - distance)


def merge(base, changes):
    result = dict(base)
    for key, value in changes.items():
        result[key] = merge(result.get(key, {}), value) if isinstance(value, dict) else value
    return result


def pair(x, y, z, **kwargs):
    return {side: {"wrist": (sign * x, y, z), **kwargs} for side, sign in zip(SIDES, (-1, 1))}


def arm(side, **kwargs):
    return {side: kwargs}


def foot(side, ankle, **kwargs):
    return {side: {"ankle": ankle, **kwargs}}


def pose_sequence(*keys):
    """An empty dict is a neutral-based key. None denotes the exact neutral pose."""
    return dict(keys)


B = (-.10, 1.25, .45)
ROD = (-.30, 1.15, .40)
G = (-.30, 1.00, .24)
HOOK = (-.12, 2.00, .25)
BAND = (.10, 1.20, .40)
BAR = (0, 2.00, .32)
CHOCK = (0, .06, .46)
FORWARD = (0, 1.55, 2.0)
INWARD = {"Right": {"palm": (1, 0, 0)}, "Left": {"palm": (-1, 0, 0)}}
R, L = SIDES
LADDER_WRIST = {R: (-.175, .20), L: (.175, .20)}


# One rung (0.30 m) per 2 s cycle, one limb at a time (three points always on the ladder), "step-to" footwork:
# the lead foot steps one rung, the body rises (or lowers) onto it, the trail foot joins it on the same rung.
# Because the body pauses while the lead foot steps, the rungs do not move past the body at a constant speed:
# rung_offset() is that motion. The page uses the same curve (ladderRise in index.html): change both together.
LADDER = {
    True: dict(rise=(28, 56), lead=(L, 15, .40), trail=(R, 31), hands={R: 0, L: 46}, hand_land=1.62),
    False: dict(rise=(24, 52), lead=(R, 3, .10), trail=(L, 18), hands={L: 33, R: 48}, hand_land=1.30),
}


def ladder_rise(frame, up):
    """Share (0..1, then 1..2, ...) of the rung the body has climbed or descended by `frame`; 5 % spread evenly so
    the curve never stalls (the page maps height back to clip time)."""
    a, b = LADDER[up]["rise"]
    cycles, r = divmod(frame, 60)
    return cycles + .05 * r / 60 + .95 * smooth(min(1., max(0., (r - a) / (b - a))))


def rung_offset(up, frame):
    """How far the rungs have moved past the body (rung space, metres) since frame 0."""
    return (-.30 if up else .30) * ladder_rise(frame, up)


def rung_phase(up):
    """Rung-space ankle height of a rung at frame 0, chosen so the lead foot lands exactly on its target height."""
    _, start, target = LADDER[up]["lead"]
    return (target - rung_offset(up, start + 12)) % .30


def rung_distance(knees, rung_height):
    dy = (knees[:, 1] - rung_height + .15) % .30 - .15
    dx = np.maximum(np.abs(knees[:, 0]) - .175, 0)
    return np.sqrt(dx ** 2 + dy ** 2 + (knees[:, 2] - .25) ** 2)


def elbow_deficits(pose, side, elbows, wrist, overhead=False, gripping=False, margin=0.):
    origin = pose.rig.origin
    shoulder = pose.get(side + "Arm")
    head = pose.get("Head")
    sign = -1 if side == R else 1
    lateral = 0 if abs(wrist[0] - origin[0]) <= .10 else .12
    height = min(shoulder[1], wrist[1]) if gripping else shoulder[1]
    if overhead:
        height = wrist[1] if gripping else np.inf
    # The rear of the head is an exclusion region at head level.
    behind = np.minimum(head[2] - elbows[:, 2], elbows[:, 1] - (head[1] - .15))
    return np.column_stack((lateral + margin - sign * (elbows[:, 0] - origin[0]),
                            elbows[:, 1] - height + margin, behind))


def limit_wrist(world, local_finger, forearm):
    finger = world @ local_finger
    bend = math.degrees(math.acos(np.clip(forearm @ finger, -1, 1)))
    if bend <= 59.8:
        return world
    axis = np.cross(finger, forearm)
    if np.linalg.norm(axis) < 1e-8:
        axis = np.cross(forearm, np.eye(3)[np.argmin(np.abs(forearm))])
    return axis_rotation(axis, bend - 59.8) @ world


def key_data():
    N = None
    press8 = dict(look=B, dy=-.01, arms=arm(R, wrist=(-.20, .95, -.02)))
    press16 = merge(press8, dict(feet=foot(R, (-.09, .085, .16)), dy=-.02, pitch=4, spine=(6, 0, 0),
                                arms=arm(R, wrist=(-.11, 1.22, .24), palm=(.3, -1, 0),
                                         finger=(.1, 0, 1), index_target=B, curl="point", protr=8)))
    press20 = merge(press16, dict(spine=(8, 0, 0), arms=arm(R, wrist=(-.10, 1.25, .28), index_target=B)))
    press36 = dict(feet=press16["feet"], arms=arm(R, wrist=(-.20, 1.02, .08)), look=FORWARD)
    rod8 = dict(look=ROD, yaw=-8, dy=-.01)
    rod18 = merge(rod8, dict(yaw=-10, pitch=3, spine=(5, -8, 0), feet=foot(R, (-.15, .085, .12)),
                             arms=arm(R, wrist=(-.29, 1.12, .30), palm=(0, -.35, .94),
                                      finger=(0, .6, .8), palm_target=ROD, curl="open")))
    rod22 = merge(rod18, dict(arms=arm(R, wrist=(-.29, 1.12, .305))))
    rod42 = dict(yaw=-4, look=FORWARD, feet=rod18["feet"], arms=arm(R, wrist=(-.22, 1, .10)))

    crouch = dict(height=.55, dy=-.46, dz=-.08, pitch=30, spine=(5, 0, 0), heel=.04,
                  leg_pole=(.3, 0, 1), wrist_dz=-.03,
                  look=(0, .45, .45), arms=pair(.12, .50, .38, pole=(.6, -.6, -.3), palm=(0, -1, .2), curl=.4))
    carry = dict(look=(0, .9, .8), arms=merge(pair(.10, .95, .25, curl=.5), INWARD))
    halfway = merge(carry, dict(dy=-.32, pitch=28, spine=(14, 0, 0), arms=pair(.10, .55, .40)))
    place = dict(height=.45, dy=-.56, dz=-.04, pitch=40, spine=(25, 0, 0), heel=.04,
                 leg_pole=(.35, 0, 1), look=CHOCK,
                 arms=merge(pair(.10, .18, .44, protr=20, curl=.5), INWARD))

    valve10 = dict(look=G, yaw=-15, spine=(0, -10, 0), feet=foot(R, (-.11, .085, .03), toe=-25))
    valve20 = merge(valve10, dict(arms={R: dict(wrist=G, palm=(0, -1, 0), twist=-45,
                                                curl="grip", hand_twist=0, pole=(.6, -.6, -.3)),
                                       L: dict(wrist=(.20, .92, .10))}))
    valve28 = merge(valve20, dict(arms=arm(R, wrist=(-.30, .99, .24))))
    valve44 = merge(valve28, dict(spine=(0, -13, 0), arms=arm(R, twist=11, hand_twist=80,
                                                            pole=(.7, -.4, -.3), elev=4, elbow_rise=.03)))
    valve64 = dict(feet=valve10["feet"], yaw=-5, spine=(0, -3, 0), look=FORWARD,
                   arms=arm(R, wrist=(-.22, .95, .08)))

    top = dict(dy=.04, heel=.05, look=BAR,
               arms=pair(.20, 1.92, .27, palm=(0, 0, 1), finger=(0, 1, 0), curl="grip",
                         elev=20, protr=5, pole=(.7, -.3, .2), overhead=True))
    chest = dict(dy=-.06, pitch=-5, spine=(-5, 0, 0), look=(0, 1.6, 1.5),
                 arms=pair(.20, 1.30, .26, palm=(0, -.3, 1), curl="grip", pole=(.4, -.9, -.1)))
    step = foot(R, (-.09, .085, .12))
    pull_top = merge(top, dict(feet=step))
    pull_chest = merge(chest, dict(feet=step))
    pull_mid = merge(pull_top, dict(dy=-.02, heel=0,
                                   arms=pair(.20, 1.62, .29, elev=0, protr=0, finger=None)))
    lever = dict(feet=merge(foot(R, (-.10, .085, .15)), foot(L, (.10, .085, -.08))),
                 dz=-.02, pitch=-3, yaw=-5, look=(-.12, 1, .6),
                 arms={R: dict(wrist=(-.12, 1, .34), palm=(1, 0, 0), curl="grip"),
                       L: dict(wrist=(.20, .88, 0))})

    reach = dict(look=HOOK, heel=.02, dy=.015, spine=(0, 0, 3),
                 arms={R: dict(wrist=(-.12, 1.86, .20), palm=(1, 0, .2), curl="pinch", elev=15, overhead=True),
                       L: dict(wrist=(.25, .90, 0))})
    straps = dict(arms=pair(.12, 1.50, -.02, pole=(1, .2, -.2), elev=10, curl="grip", overhead=True),
                  look=(0, 1.3, .8))
    buckle = dict(arms=pair(.04, 1.28, .15, palm=(0, 0, -1), curl="pinch"), look=(0, 1.25, .3))
    harness10 = dict(spine=(25, 0, 0), dy=-.10, pitch=20,
                     arms=pair(.15, .62, .25, palm=(0, 0, -1), curl="pinch"), look=(0, .6, .6))
    harness22 = merge(harness10, dict(feet=foot(L, (.10, .18, .12)), roll=-3, dx=-.02,
                                     arms=pair(.12, .62, .22)))
    harness40 = merge(harness22, dict(roll=3, dx=.02))
    harness40["feet"] = foot(R, (-.10, .18, .12))
    harness50 = dict(spine=(25, 0, 0), dy=-.10, pitch=20,
                     arms=pair(.15, .68, .18, curl="grip"), look=(0, .4, .4))
    band16 = dict(look=BAND, arms=arm(L, wrist=(.10, 1.18, .33), curl="pinch"))
    band20 = merge(band16, dict(look=(-.05, 1.10, .25),
                                arms=arm(R, wrist=(-.05, 1.10, .25), palm=(0, -1, 0),
                                         pole=(.5, -.7, -.4), forearm_x=.73)))

    def wrap(frame, radial):
        return frame, merge(band20, dict(arms=arm(L, wrap=radial)))

    return {
        "press_chest": pose_sequence(
            (0, N), (8, press8), (12, merge(press8, dict(feet=foot(R, (-.09, .12, .08))))),
            (16, press16), (20, press20), (23, merge(press20, dict(
                arms=arm(R, wrist=(-.10, 1.25, .29), index_target=(-.10, 1.25, .459))))),
            (29, press20), (36, press36),
            (40, merge(press36, dict(feet=foot(R, (-.09, .11, .06))))),
            (44, dict(arms=press36["arms"], look=FORWARD)), (48, N)),
        "touch_rod": pose_sequence(
            (0, N), (8, rod8), (12, merge(rod8, dict(feet=foot(R, (-.13, .11, .06))))),
            (18, rod18), (22, rod22), (33, rod22), (42, rod42),
            (46, merge(rod42, dict(feet=foot(R, (-.12, .11, .05))))),
            (50, dict(arms=rod42["arms"], yaw=-4, look=FORWARD)), (54, N)),
        "crouch_down": pose_sequence(
            (0, N), (6, dict(dy=-.03, look=(0, 1, 1.2))),
            (18, merge(crouch, dict(height=None, dy=-.30, dz=-.04, pitch=15, spine=(8, 0, 0), heel=.02, wrist_dz=0,
                                    arms=pair(.15, .70, .25)))), (30, crouch)),
        "crouch_work": pose_sequence(
            (0, crouch), (15, merge(crouch, dict(spine=(5, -3, -2), look=(-.04, .45, .45),
                                                arms={R: dict(wrist=(-.10, .47, .42), curl=.6),
                                                      L: dict(wrist=(.14, .52, .36), curl=.3)}))),
            (30, crouch), (45, merge(crouch, dict(spine=(5, 3, 2), look=(.04, .45, .45),
                                                arms={R: dict(wrist=(-.14, .52, .36), curl=.3),
                                                      L: dict(wrist=(.10, .47, .42), curl=.6)}))),
            (60, crouch)),
        "crouch_up": pose_sequence(
            (0, crouch), (8, merge(crouch, dict(pitch=32, look=(0, .9, 1.2)))),
            (20, merge(crouch, dict(height=None, dy=-.15, dz=-.04, pitch=10, spine=(4, 0, 0), heel=0, wrist_dz=0,
                                   arms=pair(.18, .80, .12), look=(0, .9, 1.2)))),
            (26, dict(dy=.005, pitch=-1)), (30, N)),
        "bend_place": pose_sequence(
            (0, N), (10, carry), (22, halfway), (33, place),
            (37, merge(place, dict(arms=pair(.10, .18, .44, curl="open")))),
            (48, merge(halfway, dict(arms=pair(.10, .55, .40, curl="relax")))),
            (56, merge(carry, dict(arms=pair(.10, .95, .25, curl="relax")))), (66, N)),
        "turn_valve": pose_sequence(
            (0, N), (10, valve10), (20, valve20), (28, valve28), (44, valve44), (52, valve44),
            (56, merge(valve44, dict(arms=arm(R, twist=0, hand_twist=0, curl="open")))), (64, valve64), (72, N)),
        "pull_down": pose_sequence(
            (0, N), (8, dict(look=BAR, feet=step)),
            (20, merge(pull_top, dict(arms=pair(.20, 1.92, .27, curl=.3)))), (26, pull_top),
            (40, pull_mid), (52, pull_chest), (58, pull_chest),
            (60, merge(pull_chest, dict(arms=pair(.20, 1.30, .26, curl="open")))),
            (66, dict(arms=pair(.22, 1.05, .12), look=FORWARD)), (72, N)),
        "push_up": pose_sequence(
            (0, N), (12, merge(chest, dict(arms=pair(.20, 1.30, .26, curl="open")))),
            (16, chest), (28, merge(chest, dict(dy=-.07, arms=pair(.20, 1.34, .26)))),
            (40, dict(look=BAR, arms=pair(.20, 1.64, .29, palm=(0, 0, 1), curl="grip", overhead=True))),
            (50, top), (54, top), (56, merge(top, dict(arms=pair(.20, 1.92, .27, curl="open")))),
            (64, dict(arms=pair(.22, 1.10, .12))), (72, N)),
        "lever_pull": pose_sequence(
            (0, lever), (22, merge(lever, dict(pitch=-4, arms={R: dict(wrist=(-.12, 1, .325)),
                                                              L: dict(wrist=(.20, .89, .01))}))), (45, lever)),
        "reach_up": pose_sequence(
            (0, N), (8, dict(look=HOOK, arms=arm(R, wrist=(-.20, 1.40, .15)))),
            (20, reach), (24, merge(reach, dict(arms=arm(R, twist=40)))), (30, reach),
            (34, merge(reach, dict(arms=arm(R, curl="open")))),
            (44, dict(look=FORWARD, arms=arm(R, wrist=(-.20, 1.10, .08)))), (54, N)),
        "harness_on": pose_sequence(
            (0, N), (10, harness10), (22, harness22), (30, harness10), (40, harness40), (48, harness10),
            (58, dict(arms=pair(.15, 1.00, .10, curl="grip"), look=(0, 1.2, .6))),
            (68, straps), (78, buckle), (84, merge(buckle, dict(arms=pair(.04, 1.26, .15)))), (90, N)),
        "harness_off": pose_sequence(
            (0, N), (10, buckle), (18, merge(buckle, dict(arms=pair(.10, 1.28, .18, curl="grip")))),
            (30, merge(straps, dict(arms=pair(.18, 1.45, .00)))),
            (42, dict(arms=pair(.18, 1, .10, curl="grip"))), (50, harness50),
            (56, merge(harness50, dict(feet=foot(L, (.10, .14, .08))))), (61, harness50),
            (64, merge(harness50, dict(feet=foot(R, (-.10, .14, .08))))), (69, harness50), (75, N)),
        "band_on": pose_sequence(
            (0, N), (8, dict(look=BAND)), (16, band16), (20, band20),
            (24, merge(band20, dict(arms=arm(L, wrist=(-.02, 1.14, .26))))),
            wrap(30, Y), wrap(33, -X), wrap(36, -Y), wrap(39, X),
            (41, merge(band20, dict(arms=arm(L, wrist=(.02, 1.10, .25))))), (48, N)),
        "band_off": pose_sequence(
            (0, N), wrap(10, X), wrap(16, -Y), wrap(19, -X),
            wrap(22, Y), (25, merge(band20, dict(arms=arm(L, wrist=(0, 1.12, .26))))), (34, band16),
            (36, merge(band16, dict(arms=arm(L, curl="open")))), (48, N)),
    }


class MotionBuilder:
    def __init__(self, rig):
        self.rig = rig
        self.misses = []
        self.palm_errors = []
        self.supports = {}
        self.arm_rules = {}
        self.ladder_hip_lowering = {}
        self.shoulder_adjustments = {}
        self.valve_elbow = None
        self.crouch_z = {}

    def foot_goal(self, side, spec):
        rig = self.rig
        opt = spec.get("feet", {}).get(side, {})
        foot_i, toe_i = (rig.names[side + bone] for bone in ("Foot", "ToeBase"))
        offset = rig.local_t[toe_i]
        heel = spec.get("heel", 0)
        if "ankle" in opt:
            ankle = rig.origin + opt["ankle"]
            level = angles(yaw=opt.get("toe", 0)) @ rig.rest_r[foot_i]
            toe = level @ matrix(rig.rest_q[toe_i])
        else:
            ankle = rig.neutral_p[foot_i]
            level, toe = rig.neutral_r[foot_i], rig.neutral_r[toe_i]
        pivot = ankle + level @ offset
        if heel:
            # Raise the ankle by the stated height while the ball stays at its plant.
            v = level @ offset
            radius = math.hypot(v[1], v[2])
            angle = math.asin(np.clip((heel - v[1]) / radius, -1, 1)) - math.atan2(-v[1], v[2])
            level = axis_rotation(X, math.degrees(angle)) @ level
            ankle = pivot - level @ offset
        return ankle, level, toe, pivot

    def leg(self, pose, side, goal, pole, clip, frame, knee_z=None):
        ankle, level, toe, _ = goal
        foot_name, toe_name = side + "Foot", side + "ToeBase"
        constraints = None
        if knee_z is not None or clip.startswith("ladder"):
            def constraints(points):
                knees = points - pose.rig.origin
                if knee_z is not None:
                    return np.maximum(0, knees[:, 2:3] - (knee_z - .002))
                up = clip == "ladder_up"
                toe_offset = (level @ pose.rig.local_t[pose.rig.names[toe_name]])[1]
                clearance = rung_distance(knees, rung_phase(up) + rung_offset(up, frame) + toe_offset)
                lateral = (-1 if side == R else 1) * knees[:, 0]
                return np.maximum(0, np.column_stack((knees[:, 2] - .298, -knees[:, 2],
                                                       .062 - clearance, .102 - lateral,
                                                       lateral - .148)))
        _, miss = two_bone(pose, side + "UpLeg", side + "Leg", foot_name, ankle, pole, 1, constraints)
        pose.orient(foot_name, level)
        pose.refresh((toe_name,))
        pose.orient(toe_name, toe)
        self.record(clip, frame, foot_name, miss)

    def record(self, clip, frame, limb, miss):
        if miss > .01:
            self.misses.append((clip, frame, limb, miss))

    def solve(self, clip, frame, spec):
        rig = self.rig
        pose = rig.state(rig.neutral)
        if spec is None:
            return pose.result()
        hips = pose.get("Hips").copy()
        hips += [spec.get("dx", 0), spec.get("dy", 0), spec.get("dz", 0)]
        if spec.get("height") is not None:
            hips[1] = rig.origin[1] + spec["height"]
        pose.t[:] += hips - pose.get("Hips")
        pose.orient("Hips", angles(*(spec.get(a, 0) for a in ("pitch", "yaw", "roll"))) @ pose.rotation("Hips"))
        if clip.startswith("ladder"):
            pose.refresh(tuple(side + "UpLeg" for side in SIDES))
            # Reserve knee flexion at the lowest rung to keep the plant and clear the rails.
            correction = 0.
            for side in SIDES:
                delta = pose.get(side + "UpLeg") - self.foot_goal(side, spec)[0]
                reach = sum(np.linalg.norm(rig.local_t[rig.names[side + n]]) for n in ("Leg", "Foot"))
                vertical = math.sqrt((reach - .007) ** 2 - delta[0] ** 2 - delta[2] ** 2)
                correction = max(correction, delta[1] - vertical)
            pose.t[1] -= correction
            self.ladder_hip_lowering[clip, frame] = correction
        for name, weight in zip(TRUNK[1:4], (.30, .35, .35)):
            i = rig.names[name]
            axes = rig.rest_r[rig.parent[i]]
            local = axes.T @ angles(*(v * weight for v in spec.get("spine", (0, 0, 0)))) @ axes
            pose.q[i] = quaternion(local @ matrix(pose.q[i]))
        pose.refresh()
        if "look" in spec or "look_angles" in spec:
            spine = pose.rotation("Spine2") @ rig.rest_r[rig.names["Spine2"]].T
            if "look_angles" in spec:
                pitch, yaw = spec["look_angles"]
            else:
                x, y, z = spine.T @ (rig.origin + spec["look"] - pose.get("Head"))
                yaw = math.degrees(math.atan2(x, z))
                pitch = -math.degrees(math.atan2(y, math.hypot(x, z)))
            pitch, yaw = np.clip((pitch, yaw), (-24.9, -49.9), (29.9, 49.9))
            combined = quaternion(angles(pitch, yaw))
            for name, weight in (("Neck", .4), ("Head", .6)):
                i = rig.names[name]
                axes = rig.rest_r[rig.parent[i]]
                local = axes.T @ matrix(slerp(IDENTITY, combined, weight)) @ axes
                pose.q[i] = quaternion(local @ matrix(pose.q[i]))
            pose.refresh(("Neck", "Head"))
        for side, sign in zip(SIDES, (-1, 1)):
            opt = spec.get("arms", {}).get(side)
            if opt:
                if spec.get("wrist_dz"):
                    wrist = np.array(opt["wrist"], dtype=float)
                    wrist[2] += spec["wrist_dz"]
                    self.crouch_z[clip, frame, side] = wrist[2]
                    opt = merge(opt, dict(wrist=wrist))
                self.arm_pose(pose, side, sign, opt, clip, frame)
            leg_opts = spec.get("feet", {}).get(side, {})
            changed = any(spec.get(k) for k in ("height", "dy", "dx", "dz", "pitch", "yaw", "roll", "heel"))
            if changed or leg_opts:
                pole = np.array(spec.get("leg_pole", (.15, 0, 1))) * [sign, 1, 1]
                knee_z = .26 if clip.startswith("crouch") else None
                self.leg(pose, side, self.foot_goal(side, spec), pole, clip, frame, knee_z)
        return pose.result()

    def arm_pose(self, pose, side, sign, opt, clip, frame):
        rig = self.rig
        shoulder, upper, lower, hand = (side + name for name in ARMS)
        chest = pose.rotation("Spine2") @ rig.rest_r[rig.names["Spine2"]].T
        if opt.get("elev") or opt.get("protr"):
            raise_shoulder = angles(yaw=-sign * opt.get("protr", 0), roll=-sign * opt.get("elev", 0))
            pose.orient(shoulder, chest @ raise_shoulder @ chest.T @ pose.rotation(shoulder))
            pose.refresh((upper,))
        target = rig.origin + opt["wrist"]
        local_finger, local_palm = rig.hand_axes[side]
        palm = unit(np.asarray(opt["palm"])) if "palm" in opt else None
        preferred = unit(np.asarray(opt["finger"])) if opt.get("finger") is not None else None
        authored = aim(preferred, palm, local_finger, local_palm) if preferred is not None else None
        if "wrap" in opt:
            pose.refresh((R + "Hand",))
            centre = pose.get(R + "Hand")
            forward = unit(centre - pose.get(R + "ForeArm"))
            plane = basis(forward, Y)
            radial = opt["wrap"]
            target = centre + .07 * unit(radial[1] * plane[:, 1] - radial[0] * plane[:, 2])
        if "index_target" in opt:
            index, wrist = (rig.names[side + suffix] for suffix in ("HandIndex4", "Hand"))
            local_index = rig.rest_r[wrist].T @ (rig.rest_p[index] - rig.rest_p[wrist])
            target = rig.origin + opt["index_target"] - authored @ local_index
        if "palm_target" in opt:
            palm_offset = .08 * preferred
            delta = rig.origin + opt["palm_target"] - (target + palm_offset)
            target += delta * max(0, 1 - .019 / np.linalg.norm(delta))
        pole = np.asarray(opt.get("pole", (.4, -.6, -.7))) * [sign, 1, 1]

        reach_gap = None
        if clip.startswith("harness") and target[1] - rig.origin[1] < .7:
            reach_gap = -.006 if clip == "harness_on" else .009
        elif opt.get("elbow_rise"):
            reach_gap = -.018
        elif clip in ("bend_place", "lever_pull", "turn_valve", "pull_down", "push_up"):
            reach_gap = .019
        if reach_gap is not None:
            shoulder_point = pose.get(shoulder)
            current = pose.get(upper) - shoulder_point
            toward = target - shoulder_point
            distance = np.linalg.norm(toward)
            clavicle = np.linalg.norm(current)
            reach = sum(np.linalg.norm(rig.local_t[rig.names[n]]) for n in (lower, hand))
            if np.linalg.norm(target - pose.get(upper)) > reach + reach_gap:
                # Use clavicle reach while retaining the torso pose and joint lengths.
                angle = math.acos(np.clip(unit(current) @ unit(toward), -1, 1))
                goal = math.acos(np.clip((distance ** 2 + clavicle ** 2 - (reach + reach_gap) ** 2) /
                                         (2 * distance * clavicle), -1, 1))
                swing = math.degrees(max(0, angle - goal))
                self.shoulder_adjustments[clip, frame, side] = swing
                adjust = axis_rotation(np.cross(current, toward), swing)
                pose.orient(shoulder, adjust @ pose.rotation(shoulder))
                pose.refresh((upper,))

        def constraints(elbows):
            errors = np.maximum(0, elbow_deficits(pose, side, elbows, target,
                                                 opt.get("overhead"), opt.get("gripping"), .001))
            if preferred is not None:
                forearms = unit_rows(target - elbows)
                errors = np.column_stack((errors, np.maximum(0, .5 - forearms @ preferred)))
            if "forearm_x" in opt:
                forearms = unit_rows(target - elbows)
                errors = np.column_stack((errors, np.maximum(0, opt["forearm_x"] - forearms[:, 0])))
            if opt.get("elbow_rise"):
                height = self.valve_elbow + opt["elbow_rise"]
                errors = np.column_stack((errors, np.maximum(0, np.abs(elbows[:, 1] - height) - .0006)))
            return errors

        direction, miss = two_bone(pose, upper, lower, hand, target, pole, sign, constraints)
        if clip == "turn_valve" and frame == 28 and side == R:
            self.valve_elbow = pose.get(lower)[1]
        self.record(clip, frame, hand, miss)
        twist = opt.get("twist", 0)
        if twist:
            pose.orient(lower, axis_rotation(direction, -sign * twist) @ pose.rotation(lower))
            pose.refresh((hand,))
        if palm is not None:
            if authored is not None:
                world = authored
            else:
                tangent = direction - palm * (palm @ direction)
                if np.linalg.norm(tangent) < 1e-6:
                    axis = np.eye(3)[np.argmin(np.abs(palm))]
                    tangent = axis - palm * (palm @ axis)
                world = aim(tangent, palm, local_finger, local_palm)
            world = limit_wrist(world, local_finger, direction)
            hand_twist = opt.get("hand_twist", twist)
            if hand_twist:
                world = axis_rotation(direction, -sign * hand_twist) @ world
            else:
                error = math.degrees(math.acos(np.clip((world @ local_palm) @ palm, -1, 1)))
                if error > .1:
                    self.palm_errors.append((error, clip, frame, side))
        else:
            palm = pose.rotation(hand) @ local_palm
            world = aim(direction, palm, local_finger, local_palm)
        pose.orient(hand, world)
        rig.curl(pose.q, side, opt.get("curl", "relax"))

    def keyed(self, clip, specs):
        rig = self.rig
        keys = {f: self.solve(clip, f, spec) for f, spec in specs.items()}
        frames = [None] * (max(specs) + 1)
        for (start, a), (end, b) in zip(list(keys.items()), list(keys.items())[1:]):
            support = {}
            for side in SIDES:
                a_goal = self.foot_goal(side, specs[start] or {})
                b_goal = self.foot_goal(side, specs[end] or {})
                if np.linalg.norm(a_goal[3] - b_goal[3]) < 1e-9:
                    support[side] = a_goal[3]
                    for frame in range(start, end + 1):
                        self.supports[clip, frame, side] = a_goal[3]
                a_overhead = (specs[start] or {}).get("arms", {}).get(side, {}).get("overhead", False)
                b_overhead = (specs[end] or {}).get("arms", {}).get(side, {}).get("overhead", False)
                for frame in range(start, end):
                    self.arm_rules[clip, frame, side] = (a_overhead if frame == start else a_overhead or b_overhead, False)
            frames[start], frames[end] = a, b
            for frame in range(start + 1, end):
                t = smooth((frame - start) / (end - start))
                pose = rig.state((a[0] + (b[0] - a[0]) * t, slerp(a[1], b[1], t)))
                start_wrap = (specs[start] or {}).get("arms", {}).get(L, {}).get("wrap")
                end_wrap = (specs[end] or {}).get("arms", {}).get(L, {}).get("wrap")
                if start_wrap is not None and end_wrap is not None:
                    theta = 90 * t
                    radial = math.cos(math.radians(theta)) * start_wrap + math.sin(math.radians(theta)) * end_wrap
                    opt = merge(specs[start]["arms"][L], dict(wrap=radial))
                    self.arm_pose(pose, L, 1, opt, clip, frame)
                for side, pivot in support.items():
                    toe_name = side + "ToeBase"
                    knee_z = .26 if clip.startswith("crouch") else None
                    if (np.linalg.norm(pose.get(toe_name) - pivot) > .001 or
                            (knee_z is not None and pose.get(side + "Leg")[2] - rig.origin[2] > knee_z - .002)):
                        foot_name = side + "Foot"
                        offset = rig.local_t[rig.names[toe_name]]
                        foot_r, toe_r = pose.rotation(foot_name).copy(), pose.rotation(toe_name).copy()
                        ankle = pivot - foot_r @ offset
                        sign = -1 if side == R else 1
                        pole0 = (specs[start] or {}).get("leg_pole", (.15, 0, 1))
                        pole1 = (specs[end] or {}).get("leg_pole", (.15, 0, 1))
                        pole = (np.asarray(pole0) * (1 - t) + np.asarray(pole1) * t) * [sign, 1, 1]
                        if knee_z is not None:
                            pole = pose.get(side + "Leg") - pose.get(side + "UpLeg")
                        self.leg(pose, side, (ankle, foot_r, toe_r, pivot), pole, clip, frame, knee_z)
                for side, sign in zip(SIDES, (-1, 1)):
                    upper, elbow, wrist = (side + bone for bone in ("Arm", "ForeArm", "Hand"))
                    target = pose.get(wrist).copy()
                    overhead, gripping = self.arm_rules[clip, frame, side]

                    def constraints(points):
                        return np.maximum(0, elbow_deficits(pose, side, points, target, overhead, gripping, .001))

                    hand_r = pose.rotation(wrist).copy()
                    forearm = unit(target - pose.get(elbow))
                    valve_turn = clip == "turn_valve" and side == R and 28 < frame < 44
                    if valve_turn:
                        target = rig.origin + np.array([G[0], .99, G[2]])
                    if valve_turn or constraints(pose.get(elbow)[None, :]).max() > 0:
                        preferred = pose.get(elbow) - pose.get(upper)
                        forearm, miss = two_bone(pose, upper, elbow, wrist, target, preferred, sign, constraints)
                        self.record(clip, frame, wrist, miss)
                        if valve_turn:
                            twist0 = specs[start]["arms"][R]["twist"]
                            twist1 = specs[end]["arms"][R]["twist"]
                            twist = twist0 + (twist1 - twist0) * t
                            pose.orient(elbow, axis_rotation(forearm, -sign * twist) @ pose.rotation(elbow))
                            pose.refresh((wrist,))
                    pose.orient(wrist, limit_wrist(hand_r, rig.hand_axes[side][0], forearm))
                frames[frame] = pose.result()
        return frames

    def ladder(self, up):
        clip = "ladder_up" if up else "ladder_down"
        cfg = LADDER[up]
        lead_side, lead_start, lead_target = cfg["lead"]
        trail_side, trail_start = cfg["trail"]
        swing = {(lead_side, "foot"): lead_start, (trail_side, "foot"): trail_start,
                 **{(side, "hand"): start for side, start in cfg["hands"].items()}}
        # Keep the forward knee bend when the swing crosses the nearest rung.
        ankle_clearance = {6: (-.018, 0.), 7: (.052, .022)} if up else {
            5: (.055, .027), 6: (-.013, 0.)}
        plant_height = rung_phase(up)
        D = lambda f: rung_offset(up, f)
        on_rung = lambda y, f: plant_height + D(f) + .30 * round((y - plant_height - D(f)) / .30)
        # where each limb lands (rung space, at its landing frame): the lead foot on the rung nearest its target,
        # the trail foot on that same rung, the hands on the stiles at a fixed height
        lands = {(lead_side, "foot"): on_rung(lead_target, lead_start + 12)}
        lands[trail_side, "foot"] = lands[lead_side, "foot"] + D(trail_start + 12) - D(lead_start + 12)
        for side in cfg["hands"]:
            lands[side, "hand"] = cfg["hand_land"]

        def held(key, f):  # height of a planted limb at frame f (it landed at its landing frame, this cycle or the last)
            land = swing[key] + 12
            return lands[key] + D(f) - (D(land) if f >= land else D(land - 60))

        frames = []
        for f in range(60):
            spec = dict(dy=-.02, dz=-.14, pitch=8, leg_pole=(.35, 0, .94), arms={}, feet={},
                        look=(0, 1.9, .25) if up else (0, 1.2, .25), spine=(3, 0, 0))
            plants = {}
            for (side, kind), start in swing.items():
                phase = (f - start) % 60
                sign = -1 if side == R else 1
                landing = lands[side, kind]
                flight = phase < 12
                if flight:
                    t = phase / 12
                    envelope = math.sin(math.pi * t) ** 2
                    departure = held((side, kind), start)
                    y = departure + (landing - departure) * smooth(t)
                    if kind == "foot":
                        y += .06 * envelope
                        if landing < departure and phase >= 9:
                            y = landing + .02 * (1 - smooth((phase - 9) / 3))
                else:
                    y = held((side, kind), f)
                    envelope = 0.
                if kind == "hand":
                    overhead = y >= 1.57
                    rail_x, grip_z = LADDER_WRIST[side]
                    spec["arms"][side] = dict(wrist=(rail_x, y, grip_z - .05 * envelope),
                                              pole=(.8, -.5, -.3), gripping=not flight, overhead=overhead,
                                              palm=(0, 0, 1), curl="open" if phase < 14 else "grip")
                    self.arm_rules[clip, f, side] = (overhead, not flight)
                    if (phase >= 57 or phase <= 12) and up:
                        spec["look"] = (rail_x, landing, .25)
                else:
                    dy, dz = ankle_clearance.get(phase, (0., 0.)) if side == lead_side else (0., 0.)  # the trail foot only moves within one rung
                    spec["feet"][side] = dict(ankle=(sign * .10, y + dy, .16 - (.06 if up else .08) * envelope + dz))
                    if flight:
                        spec.update(dx=-sign * .02 * envelope, roll=-sign * 3 * envelope,
                                    spine=(3, 0, sign * 2 * envelope))
                        if not up:
                            spec["look_angles"] = (35, sign * 15)
                    else:
                        plants[side] = self.foot_goal(side, spec)[3]
                        if phase == 12:
                            rung = round((y - plant_height - D(f)) / .30)
                            assert abs(y - (plant_height + D(f) + .30 * rung)) < 1e-10
                            print(f"{clip} {side} plant f{f}: ankle y={y:.3f} m, "
                                  f"ToeBase y={plants[side][1] - self.rig.origin[1]:.3f} m, rung {rung}")
            result = self.solve(clip, f, spec)
            for side, goal in plants.items():
                self.supports[clip, f, side] = goal
            frames.append(result)
        frames.append(frames[0])
        return frames


def seam(name, a, b, indices=None):
    qa, qb = a[1], b[1]
    if indices is not None:
        qa, qb = qa[indices], qb[indices]
    sine = np.minimum(np.linalg.norm(qa - qb, axis=1), np.linalg.norm(qa + qb, axis=1)) * .5
    angle = 4 * np.degrees(np.arcsin(np.clip(sine, 0, 1))).max()
    travel = np.linalg.norm(a[0] - b[0]) * 100
    print(f"{name}: {angle:.5f} deg / {travel:.5f} cm")
    return angle, travel


def interpolation_error(values, points, rotations):
    a, b = values[0], values[-1]
    t = (points - points[0]) / (points[-1] - points[0])
    if rotations:
        angle = math.acos(np.clip(abs(a @ b), 0, 1))
        end = b if a @ b >= 0 else -b
        expected = unit_rows((1 - t[:, None]) * np.sinc((1 - t[:, None]) * angle / np.pi) * a
                             + t[:, None] * np.sinc(t[:, None] * angle / np.pi) * end)
        distance = np.minimum(np.linalg.norm(values - expected, axis=1),
                              np.linalg.norm(values + expected, axis=1))
        return np.degrees(4 * np.arcsin(np.clip(distance / 2, 0, 1)))
    return np.linalg.norm(values - (a + (b - a) * t[:, None]), axis=1)


def reduce_keys(points, values, tolerance, rotations=False, fixed=()):
    keep = sorted({0, len(points) - 1, *fixed})
    segments = list(zip(keep, keep[1:]))
    while segments:
        start, end = segments.pop()
        if end - start < 2:
            continue
        window = slice(start, end + 1)
        errors = interpolation_error(values[window], points[window], rotations)
        split = start + 1 + int(np.argmax(errors[1:-1]))
        if errors[split - start] > tolerance:
            keep.append(split)
            segments.extend(((start, split), (split, end)))
    return np.array(sorted(keep))


def eased_finger_samples(keys, values):
    times, samples = [keys[0]], [values[0]]
    for start, end, a, b in zip(keys, keys[1:], values, values[1:]):
        for fraction in (.25, .75, 1.):
            times.append(start + (end - start) * fraction)
            samples.append(slerp(a, b, smooth(fraction)))
    return np.array(times), continuous(np.array(samples))


def finger_keys(name, side, end, authored_keys):
    if authored_keys is not None:
        return list(authored_keys)
    start = LADDER[name == "ladder_up"]["hands"][side]
    return sorted({0, end, *((start + offset) % end for offset in (0, 13, 14, 59))})


def append_clip(glb, rig, name, frames, authored_keys):
    animation = {"name": name, "channels": [], "samplers": []}
    frames_t = np.arange(len(frames)) / 30
    translations = np.stack([p[0] for p in frames])
    rotations = np.stack([p[1] for p in frames])
    schedules = {}

    def channel(node, prop, times, values, tolerance, fixed=()):
        rotation = prop == "rotation"
        keep = reduce_keys(times, values, tolerance, rotation, fixed)
        previous = schedules.setdefault(times.tobytes(), [])
        # Reuse a clock from another channel when the small cost of extra values
        # is lower than the cost of a separate timestamp stream and accessor.
        for candidate in sorted(previous, key=len):
            if len(candidate) > len(keep) + 8:
                break
            if not set(fixed).issubset(candidate):
                continue
            if all(end - start < 2 or interpolation_error(
                    values[start:end + 1], times[start:end + 1], rotation).max() <= tolerance
                   for start, end in zip(candidate, candidate[1:])):
                keep = candidate
                break
        if not any(np.array_equal(keep, candidate) for candidate in previous):
            previous.append(keep)
        output = values[keep] if rotation else values[keep] / METRES
        input_index = glb.append_stream(times[keep, None])
        output_index = glb.append_stream(output, short=rotation)
        add_channel(animation, node, prop, input_index, output_index)
        encoded_times = glb.stream(input_index)[:, 0]
        decoded = glb.stream(output_index)
        decoded = unit_rows(decoded) if rotation else decoded.astype(float) * METRES
        for i, (start, end) in enumerate(zip(keep, keep[1:])):
            window = values[start:end + 1]
            t = np.clip((times[start:end + 1] - encoded_times[i]) /
                        (float(encoded_times[i + 1]) - encoded_times[i]), 0, 1)
            a, b = decoded[i:i + 2]
            if rotation:
                expected = np.array([slerp(a, b, weight) for weight in t])
                distance = np.minimum(np.linalg.norm(window - expected, axis=1),
                                      np.linalg.norm(window + expected, axis=1))
                error = np.degrees(4 * np.arcsin(np.clip(distance / 2, 0, 1))).max()
            else:
                error = np.linalg.norm(window - (a + (b - a) * t[:, None]), axis=1).max()
            glb.reduction_error[prop] = max(error, glb.reduction_error[prop])

    fixed = (33, 37) if name == "bend_place" else ()
    channel(rig.hips, "translation", frames_t, translations, .000999, fixed)
    for bone in CHANNELS:
        node = rig.names[bone]
        values = continuous(rotations[:, node])
        times = frames_t
        if bone.endswith(FINGERS):
            side = R if bone.startswith(R) else L
            indexes = finger_keys(name, side, len(frames) - 1, authored_keys)
            times, values = eased_finger_samples(frames_t[indexes], values[indexes])
            channel(node, "rotation", times, values, .146)
        else:
            channel(node, "rotation", times, values, .146, fixed)
    glb.animations.append(animation)


def continuous(values):
    values = values.copy()
    for i in range(1, len(values)):
        if values[i] @ values[i - 1] < 0:
            values[i] *= -1
    return values


def add_channel(animation, node, prop, input_index, output_index):
    sampler = {"input": input_index, "output": output_index}
    samplers = animation["samplers"]
    if sampler not in samplers:
        samplers.append(sampler)
    animation["channels"].append({"sampler": samplers.index(sampler),
                                  "target": {"node": node, "path": prop}})


def symmetric_frames(glb, rig, source_name, half_cycle):
    """Mirror-symmetric version of a source clip, sampled at 30 fps.

    Each left/right pair becomes the average of itself and the other side mirrored (half a cycle later for a gait,
    at the same moment for a standing clip); the trunk becomes the average of itself and its own mirror. The result
    satisfies right(t) = mirror(left(t + shift)) exactly, so neither side keeps the source's lopsidedness."""
    source = next(a for a in glb.animations if a["name"] == source_name)
    duration = max(float(glb.stream(s["input"])[-1, 0]) for s in source["samplers"])
    count = int(round(duration * 30))
    shift = duration / 2 if half_cycle else 0.
    mirror = np.diag([-1., 1., 1.])
    hips_rest = rig.rest_r[rig.hips]
    rest_rel = {s + b: hips_rest.T @ rig.rest_r[rig.names[s + b]] for s in SIDES for b in ARMS + LEGS}
    parent = rig.parent[rig.hips]

    def average(a, b):
        return matrix(slerp(quaternion(a), quaternion(b), .5))

    def delta(state, bone):
        return state.rotation("Hips").T @ state.rotation(bone) @ rest_rel[bone].T

    frames = []
    for k in range(count + 1):
        t = min(k / 30, duration) % duration
        a = rig.state(rig.sample(glb, source, t))
        b = rig.state(rig.sample(glb, source, (t + shift) % duration))
        pose = rig.state(rig.sample(glb, source, t))
        hips_world = (a.get("Hips") + mirror @ b.get("Hips")) / 2
        parent_r = pose.r[parent] if parent >= 0 else np.eye(3)
        parent_p = pose.p[parent] if parent >= 0 else np.zeros(3)
        pose.t = parent_r.T @ (hips_world - parent_p)
        pose.refresh(("Hips",))
        for bone in TRUNK:
            pose.orient(bone, average(a.rotation(bone), mirror @ b.rotation(bone) @ mirror))
        for bone in ARMS + LEGS:
            for side, other in ((L, R), (R, L)):
                d = average(delta(a, side + bone), mirror @ delta(b, other + bone) @ mirror)
                pose.orient(side + bone, pose.rotation("Hips") @ d @ rest_rel[side + bone])
        for side in SIDES:
            rig.curl(pose.q, side, "relax")
        pose.refresh()
        frames.append(pose.result())
    return frames


def side_gap(rig, frames, shift_frames):
    """Worst left/right mismatch of the elbow path in the Spine2 frame, left mirrored (cm)."""
    mirror = np.diag([-1., 1., 1.])
    worst = 0.
    states = [rig.state(f) for f in frames[:-1]]
    n = len(states)
    for i, s in enumerate(states):
        o = states[(i + shift_frames) % n]
        right = s.rotation("Spine2").T @ (s.get(R + "ForeArm") - s.get("Spine2"))
        left = o.rotation("Spine2").T @ (o.get(L + "ForeArm") - o.get("Spine2"))
        worst = max(worst, np.linalg.norm(right - mirror @ left))
    return worst * 100


def walk_sym(glb, rig):
    walk = next(a for a in glb.animations if a["name"] == "walk")
    animation = copy.deepcopy(walk)
    animation["name"] = "walk_sym"
    right = {rig.names[R + bone]: bone for bone in ARMS}
    sampler = walk["samplers"][0]
    times = glb.stream(sampler["input"])[:, 0].astype(float)
    duration = times[-1]
    reflected = np.diag([-1., 1., 1.])
    hips_rest = rig.rest_r[rig.hips]
    # The period can straddle a discontinuity in the source left-arm loop. Use
    # its original and half-period-shifted breakpoints for the replacement tracks.
    shifted = (times - duration / 2) % duration
    dense_times = np.unique(np.round(np.r_[0, times, shifted, duration], 7)).astype("<f4")
    dense_times[0], dense_times[-1] = 0, duration
    input_index = glb.append_stream(dense_times[:, None])
    dense_arms = {bone: [] for bone in ARMS}
    for time in dense_times:
        source = rig.state(rig.sample(glb, walk, (float(time) + duration / 2) % duration))
        pose = rig.state(rig.sample(glb, walk, float(time)))
        for j, bone in enumerate(ARMS):
            l, r = L + bone, R + bone
            rest_left, rest_right = (hips_rest.T @ rig.rest_r[rig.names[s]] for s in (l, r))
            delta = source.rotation("Hips").T @ source.rotation(l) @ rest_left.T
            pose.orient(r, pose.rotation("Hips") @ reflected @ delta @ reflected @ rest_right)
            dense_arms[bone].append(pose.q[rig.names[r]])
            if j + 1 < len(ARMS):
                pose.refresh((R + ARMS[j + 1],))
    for channel in animation["channels"]:
        node = channel["target"]["node"]
        if node in right:
            output = glb.append_stream(continuous(np.stack(dense_arms[right[node]])))
            animation["samplers"][channel["sampler"]] = {
                "input": input_index, "output": output, "interpolation": "LINEAR"}
    endpoints = glb.append_stream(np.array([[0], [duration]]))
    constant = rig.rest_q.copy()
    rig.curl(constant, R, "relax")
    animated = {channel["target"]["node"] for channel in animation["channels"]}
    for name in CHANNELS:
        node = rig.names[name]
        if node not in animated:
            add_channel(animation, node, "rotation", endpoints,
                        glb.append_stream(np.repeat(constant[node][None, :], 2, axis=0)))
    glb.animations.append(animation)
    recorded = [rig.sample(glb, animation, t) for t in times]
    seam("walk_sym whole loop seam", recorded[0], recorded[-1])
    # The replacement has a closed Hips-space seam by construction. Measure
    # its serialized pose separately from the frozen source's global seam.
    states = [rig.state(recorded[i]) for i in (0, -1)]
    relative = [np.array([quaternion(p.rotation("Hips").T @ p.rotation(R + b)) for b in ARMS]) for p in states]
    seam("walk_sym right arm Hips-space seam", (np.zeros(3), relative[0]), (np.zeros(3), relative[1]))

    def swing_axis(curve):
        increments = np.array([quaternion(b @ a.T) for a, b in zip(curve, curve[1:])])
        return np.linalg.svd(increments[:, :3], full_matrices=False)[2][0]

    reference = [rig.state(rig.sample(glb, walk, (t + duration / 2) % duration)) for t in times]
    sampled = [rig.state(pose) for pose in recorded]
    left_axis = swing_axis([p.rotation("Hips").T @ p.rotation(L + "Arm") for p in reference])
    right_axis = swing_axis([p.rotation("Hips").T @ p.rotation(R + "Arm") for p in sampled])
    aligned = -reflected @ right_axis
    if aligned @ left_axis < 0:
        right_axis, aligned = -right_axis, -aligned
    difference = np.degrees(np.arccos(np.clip(aligned @ left_axis, -1, 1)))
    print(f"walk_sym arm swing axes in Hips frame L={left_axis.round(5)} R={right_axis.round(5)}, "
          f"mirrored angle diff {difference:.5f} deg")
    drift = 0.
    # The preview plays its walk at speed / 1.45; compensate that root
    # travel and estimate stance from the lowest toe heights in the cycle.
    for side in SIDES:
        points = np.array([state.get(side + "ToeBase") for state in sampled[:-1]])
        planted = points[:, 1] <= points[:, 1].min() + .02
        indexes = np.flatnonzero(planted & ~np.roll(planted, 1))
        for start in indexes:
            for j in range(len(points)):
                i = (start + j) % len(points)
                if not planted[i]:
                    break
                delta = points[i] - points[start] + Z * 1.45 * j / 30
                drift = max(drift, np.linalg.norm(delta))
    print(f"walk_sym max planted-foot drift (estimated stance, 1.45 m/s): {drift * 100:.3f} cm")
    return recorded, duration


def verify_sides(clip, states):
    # The left wrist approaches, wraps, and releases the right wrist in these spans.
    wraps = {"band_on": (20, 39), "band_off": (10, 25)}
    start, end = wraps.get(clip, (0, -1))
    violations, wrap_crossings = [], 0
    for frame, state in enumerate(states):
        for side, sign in zip(SIDES, (-1, 1)):
            for limb in ("Hand", "ForeArm", "Leg", "Foot"):
                x = state.get(side + limb)[0] - state.rig.origin[0]
                if sign * x < -.02:
                    if side == L and limb == "Hand" and start <= frame <= end:
                        wrap_crossings += 1
                    else:
                        violations.append((frame, side + limb, round(float(x), 4)))
    print(f"{clip} side violations (frame, joint, x m): {violations or 'none'}"
          + (f"; {wrap_crossings} authored left-wrist wrap crossings" if wrap_crossings else ""))
    assert not violations


def verify_details(builder, clips):
    rig = builder.rig
    crouch = clips["crouch_work"][0]
    for name, pose in (("crouch_down last -> crouch_work f0", clips["crouch_down"][-1]),
                       ("crouch_work last -> crouch_work f0", clips["crouch_work"][-1]),
                       ("crouch_up f0 -> crouch_work f0", clips["crouch_up"][0])):
        angle, _ = seam(name, crouch, pose)
        assert angle < .1
    state = rig.state(crouch)
    print("Crouch knee z (m):", {s: round(float(state.get(s + "Leg")[2] - rig.origin[2]), 4) for s in SIDES})
    for name in ("crouch_work", "lever_pull", "ladder_up", "ladder_down"):
        angle, travel = seam(f"{name} loop seam", clips[name][0], clips[name][-1])
        assert angle < .1 and travel < 1e-6
    target_pose = rig.state(clips["bend_place"][33])
    print("bend_place P wrist misses (cm):", {
        s: round(float(100 * np.linalg.norm(target_pose.get(s + "Hand") - rig.origin - [sign * .10, .18, .44])), 4)
        for s, sign in zip(SIDES, (-1, 1))})
    p = np.array([rig.state(fr).get("RightHand") - rig.origin for fr in clips["turn_valve"][28:45]])
    print(f"turn_valve f28-f44 wrist max distance from G: {100 * np.linalg.norm(p - G, axis=1).max():.3f} cm")
    print(f"turn_valve f28->f44 elbow rise: "
          f"{100 * (rig.state(clips['turn_valve'][44]).get('RightForeArm')[1] - rig.state(clips['turn_valve'][28]).get('RightForeArm')[1]):.3f} cm")
    for clip, start, end, target in (("press_chest", 16, 29, B), ("touch_rod", 18, 33, ROD)):
        errors, wrists = [], []
        for frame in range(start, end + 1):
            state = rig.state(clips[clip][frame])
            wrist = state.get("RightHand")
            point = (state.get("RightHandIndex4") if clip == "press_chest" else
                     wrist + .08 * (state.rotation("RightHand") @ rig.hand_axes[R][0]))
            errors.append((100 * np.linalg.norm(point - rig.origin - target), frame))
            wrists.append(wrist - rig.origin)
        error, worst = max(errors)
        print(f"{clip} max contact error: {error:.3f} cm at f{worst}; "
              f"wrist at first and last contact (m): {np.round([wrists[0], wrists[-1]], 4)}")
    for clip, start, end in (("band_on", 30, 39), ("band_off", 10, 22)):
        radii, plane_errors = [], []
        for frame in range(start, end + 1):
            band = rig.state(clips[clip][frame])
            wrist = band.get("RightHand")
            forearm = unit(wrist - band.get("RightForeArm"))
            wrap = band.get("LeftHand") - wrist
            radii.append(np.linalg.norm(wrap))
            plane_errors.append(abs(wrap @ forearm))
        print(f"{clip} wrap radius: {min(radii):.4f}–{max(radii):.4f} m; "
              f"max distance from forearm-normal plane: {100 * max(plane_errors):.3f} cm")
    for (clip, frame, side), z in builder.crouch_z.items():
        print(f"{clip} f{frame} {side} corrected wrist target z: {z:.4f} m")
    for clip, frame, limb, miss in builder.misses:
        print(f"IK miss {clip} f{frame} {limb}: {miss * 100:.3f} cm")
    print(f"IK misses > 1 cm: {len(builder.misses)}")
    if builder.palm_errors:
        print("Max authored palm-normal error (deg, clip, frame, side):", max(builder.palm_errors))
    print(f"Ladder max additional pelvis lowering: {100 * max(builder.ladder_hip_lowering.values()):.3f} cm")
    for clip in sorted({key[0] for key in builder.shoulder_adjustments}):
        print(f"{clip} max clavicle reach adjustment: "
              f"{max(v for key, v in builder.shoulder_adjustments.items() if key[0] == clip):.3f} deg")
    neutral = rig.state(rig.neutral)
    neutral_spine = (rig.rest_r[rig.hips] @ neutral.rotation("Hips").T
                     @ neutral.rotation("Spine2") @ rig.rest_r[rig.names["Spine2"]].T)
    for clip, poses in clips.items():
        pitches, yaws, spine_pitches, elbows, wrist_bends = [], [], [], [], []
        knee_x, knee_z, clearance, drift = [], [], [], []
        grip_errors = {side: [] for side in SIDES}
        states = [rig.state(pose) for pose in poses]
        verify_sides(clip, states)
        for frame, state in enumerate(states):
            spine = state.rotation("Spine2") @ rig.rest_r[rig.names["Spine2"]].T
            head = state.rotation("Head") @ rig.rest_r[rig.names["Head"]].T
            x, y, z = spine.T @ head @ Z
            pitches.append(math.degrees(math.atan2(-y, math.hypot(x, z))))
            yaws.append(math.degrees(math.atan2(x, z)))
            x, y, z = rig.rest_r[rig.hips] @ state.rotation("Hips").T @ spine @ neutral_spine.T @ Z
            spine_pitches.append(math.degrees(math.atan2(-y, math.hypot(x, z))))
            for side in SIDES:
                loop_frame = frame % (len(states) - 1) if clip.startswith("ladder") else frame
                overhead, gripping = builder.arm_rules.get((clip, loop_frame, side), (False, False))
                elbow = state.get(side + "ForeArm")
                wrist = state.get(side + "Hand")
                deficits = elbow_deficits(state, side, elbow[None, :], wrist, overhead, gripping)[0]
                elbows.append((float(100 * max(deficits)), frame, side, (100 * np.maximum(0, deficits)).round(3).tolist()))
                finger = state.rotation(side + "Hand") @ rig.hand_axes[side][0]
                bend = math.degrees(math.acos(np.clip(finger @ unit(wrist - elbow), -1, 1)))
                wrist_bends.append((bend, frame, side))
                goal = builder.supports.get((clip, loop_frame, side))
                if goal is not None:
                    drift.append((float(100 * np.linalg.norm(state.get(side + "ToeBase") - goal)), frame, side))
                if clip.startswith("crouch"):
                    knee_z.append((float(state.get(side + "Leg")[2] - rig.origin[2]), frame, side))
                if clip.startswith("ladder"):
                    knee = state.get(side + "Leg") - rig.origin
                    up = clip == "ladder_up"
                    toe = state.get(side + "ToeBase") - state.get(side + "Foot")
                    knee_x.append((float(abs(knee[0])), frame, side))
                    knee_z.append((float(knee[2]), frame, side))
                    clearance.append((float(rung_distance(knee[None, :], rung_phase(up) + rung_offset(up, frame) + toe[1])[0]), frame, side))
                    if gripping:
                        wrist_xz = (wrist - rig.origin)[[0, 2]]
                        grip_errors[side].append((float(np.linalg.norm(wrist_xz - LADDER_WRIST[side])), frame))
        print(f"{clip} head down/up/yaw max deg: {max(0, max(pitches)):.3f}/"
              f"{max(0, -min(pitches)):.3f}/{max(abs(np.array(yaws))):.3f}; "
              f"max spine flexion vs neutral: {max(0, max(spine_pitches)):.3f} deg")
        error, worst, side, components = max(elbows)
        print(f"{clip} elbow worst: {max(0, error):.4f} cm at f{worst} {side} "
              f"(lateral/height/behind {components} cm)")
        bend, worst, side = max(wrist_bends)
        print(f"{clip} wrist bend max: {bend:.3f} deg at f{worst} {side}")
        if knee_x:
            for side, errors in grip_errors.items():
                error, frame = max(errors)
                print(f"{clip} {side} max wrist-to-own-grip distance: {error * 100:.3f} cm at f{frame}")
                assert error <= .02
            print(f"{clip} knee abs(x) range: {min(knee_x)[0]:.4f}–{max(knee_x)[0]:.4f} m; "
                  f"min rung clearance {min(clearance)[0]:.4f} m at f{min(clearance)[1]} {min(clearance)[2]}; "
                  f"max knee z {max(knee_z)[0]:.4f} m at f{max(knee_z)[1]} {max(knee_z)[2]}")
            assert .10 <= min(knee_x)[0] and max(knee_x)[0] <= .15
            assert min(clearance)[0] >= .06 and max(knee_z)[0] <= .30
        elif knee_z:
            print(f"{clip} worst knee z (m, frame, side): {max(knee_z)}")
        if drift:
            print(f"{clip} exported max planted-foot drift (cm, frame, side): {max(drift)}")


def render_sheets(path, folder, rig, clips):
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 30
    bpy.ops.import_scene.gltf(filepath=str(path))
    objects = {name: bpy.data.objects["mixamorig" + name] for name in rig.names}
    active_animation = []
    for obj in bpy.data.objects:
        obj.hide_render = True
        if obj.animation_data:
            active_animation.append(obj)
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x, scene.render.resolution_y = 2048, 1024
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.display.render_aa = "FXAA"
    shade = scene.display.shading
    shade.light = "STUDIO"
    shade.color_type = "MATERIAL"
    shade.show_shadows = False
    shade.show_cavity = True
    shade.cavity_type = "BOTH"
    scene.world = bpy.data.worlds.new("Contact sheet")
    scene.world.color = (.075, .075, .075)
    scene.view_settings.view_transform = "Standard"
    camera_data = bpy.data.cameras.new("Sheet")
    camera = bpy.data.objects.new("Sheet", camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.location = (0, 0, 14)
    camera_data.type = "ORTHO"
    tile = 2.38
    camera_data.ortho_scale = 4 * tile

    colors = {
        "body": (.17, .24, .34), "right": (.07, .31, .53), "left": (.12, .51, .52),
        "target": (.95, .29, .09), "floor": (.41, .46, .50), "grid": (.14, .17, .21),
        "panel": (.75, .8, .85), "text": (.045, .075, .11),
    }
    materials = {}
    for key, rgb in colors.items():
        material = bpy.data.materials.new(key)
        material.diffuse_color = (*rgb, 1)
        materials[key] = material
    primitives = {}
    for key, operator in (("rod", bpy.ops.mesh.primitive_cylinder_add),
                          ("ball", bpy.ops.mesh.primitive_uv_sphere_add),
                          ("box", bpy.ops.mesh.primitive_cube_add),
                          ("ring", bpy.ops.mesh.primitive_torus_add)):
        if key == "rod":
            operator(vertices=12)
        elif key == "ball":
            operator(segments=16, ring_count=8)
        elif key == "ring":
            operator(major_segments=32, minor_segments=8, major_radius=1, minor_radius=.075)
        else:
            operator()
        obj = bpy.context.object
        primitives[key] = (np.array([v.co[:] for v in obj.data.vertices]),
                           [tuple(p.vertices) for p in obj.data.polygons])
        bpy.data.objects.remove(obj, do_unlink=True)

    folder.mkdir(parents=True, exist_ok=True)
    max_import_error = (0., "", 0, "")
    for clip, frames in clips.items():
        for obj in active_animation:
            data = obj.animation_data
            track = next((track for track in data.nla_tracks if track.name == clip), None)
            if track:
                strip = track.strips[0]
                data.action = strip.action
                data.action_slot = strip.action_slot
            else:
                data.action = None
                name = obj.name.removeprefix("mixamorig")
                if name in rig.names:
                    i = rig.names[name]
                    x, y, z = rig.local_t[i] / METRES
                    qx, qy, qz, qw = rig.rest_q[i]
                    obj.location = (x, -z, y)
                    obj.rotation_quaternion = (qw, qx, -qz, qy)
        vertices, faces, face_colors, labels = [], [], [], []
        end = len(frames) - 1
        for column, frame in enumerate((0, round(end / 3), round(2 * end / 3), end)):
            scene.frame_set(frame)
            state = rig.state(frames[frame])
            positions = {}
            for name, obj in objects.items():
                x, z_back, y = obj.matrix_world.translation
                point = np.array([x, y, -z_back]) * METRES
                expected = state.get(name)
                max_import_error = max(max_import_error, (np.linalg.norm(point - expected), clip, frame, name))
                positions[name] = point - rig.origin
            three_quarter = (.45, .23, 1.) if clip.startswith("ladder") else (.85, .29, 1.)
            for row, view in enumerate(((1., .12, 0.), three_quarter)):
                forward = unit(np.array(view))
                right = unit(np.cross(Y, forward))
                up = np.cross(forward, right)
                projection = np.stack((right, up, forward))
                cell = np.array([(column - 1.5) * tile, (.5 - row) * tile, 0])
                origin = np.array([0, 1.04, .07])

                def mesh(kind, center, scales, color, rotation=None, projected=False):
                    template, polygons = primitives[kind]
                    points = template * scales
                    if rotation is not None:
                        points = points @ rotation.T
                    points += center
                    if not projected:
                        points = (points - origin) @ projection.T
                    offset = len(vertices)
                    vertices.extend(points + cell)
                    faces.extend(tuple(v + offset for v in polygon) for polygon in polygons)
                    face_colors.extend([color] * len(polygons))

                def rod(a, b, radius, color):
                    a, b = np.asarray(a), np.asarray(b)
                    delta = b - a
                    length = np.linalg.norm(delta)
                    if length > 1e-8:
                        axis = delta / length
                        base = basis(axis, np.eye(3)[np.argmin(np.abs(axis))])
                        mesh("rod", (a + b) / 2, (radius, radius, length / 2), color, base[:, [1, 2, 0]])

                def ball(point, radius, color="target"):
                    mesh("ball", point, radius, color)

                mesh("box", (0, 0, -2.2), (tile / 2 - .007, tile / 2 - .007, .009), "panel", projected=True)
                for x in (-.4, 0, .4):
                    rod((x, -.012, -.48), (x, -.012, .62), .003, "floor")
                for z in (-.4, -.2, 0, .2, .4, .6):
                    rod((-.55, -.012, z), (.55, -.012, z), .003, "floor")
                for name, point in positions.items():
                    parent = rig.parent[rig.names[name]]
                    parent_name = next((n for n, node in rig.names.items() if node == parent), None)
                    # The HeadTop_End bone is covered by the head sphere.
                    if parent_name is None or name == "HeadTop_End":
                        continue
                    color = "right" if name.startswith(R) else "left" if name.startswith(L) else "body"
                    small = any(digit in name for digit in DIGITS)
                    rod(positions[parent_name], point, .006 if small else .018, color)
                ball(positions["Head"] + .05 * unit(positions["HeadTop_End"] - positions["Head"]), .078, "body")
                for side, color in ((R, "right"), (L, "left")):
                    ball(positions[side + "Hand"], .033, color)
                    ball(positions[side + "Foot"], .032, color)
                if clip == "press_chest":
                    mesh("box", B, (.039, .039, .012), "target")
                elif clip == "touch_rod":
                    rod((ROD[0], 0, ROD[2]), ROD, .012, "target")
                    ball(ROD, .037)
                elif clip in ("pull_down", "push_up"):
                    rod((-.32, BAR[1], BAR[2]), (.32, BAR[1], BAR[2]), .018, "target")
                elif clip == "lever_pull":
                    rod((-.12, .85, .40), (-.12, 1.10, .40), .018, "target")
                    ball((-.12, 1.0, .40), .026)
                elif clip == "turn_valve":
                    mesh("ring", G, (.07, .07, .07), "target")
                    ball(G, .018)
                elif clip == "reach_up":
                    mesh("ring", HOOK, (.055, .055, .055), "target", axis_rotation(X, 90))
                elif clip == "bend_place":
                    mesh("box", CHOCK, (.075, .06, .05), "target")
                elif clip.startswith("band"):
                    mesh("ring", BAND, (.07, .07, .07), "target")
                elif clip.startswith("ladder"):
                    for x, _ in LADDER_WRIST.values():
                        rod((x, -.10, .25), (x, 2.10, .25), .012, "target")
                    up = clip == "ladder_up"
                    toe_offset = positions[R + "ToeBase"][1] - positions[R + "Foot"][1]
                    for k in range(-3, 9):
                        y = rung_phase(up) + rung_offset(up, frame) + .30 * k + toe_offset
                        if -.04 <= y <= 2.08:
                            rod((-.175, y, .25), (.175, y, .25), .009, "target")
                heading = clip.replace("_", " ").upper() if column == 0 and row == 0 else ""
                angle_name = "SIDE" if row == 0 else "3/4"
                for label, x, y, size in ((heading, -1.09, 1.04, .072),
                                           (f"{angle_name}    F{frame:02d}", -1.09, -1.07, .064)):
                    if label:
                        text_data = bpy.data.curves.new("Panel label", "FONT")
                        text_data.body, text_data.size = label, size
                        text_data.materials.append(materials["text"])
                        obj = bpy.data.objects.new("Panel label", text_data)
                        scene.collection.objects.link(obj)
                        obj.location = cell + (x, y, 3)
                        labels.append(obj)
        data = bpy.data.meshes.new(clip)
        data.from_pydata(vertices, [], faces)
        obj = bpy.data.objects.new(clip, data)
        scene.collection.objects.link(obj)
        for color in colors:
            data.materials.append(materials[color])
        slots = {color: i for i, color in enumerate(colors)}
        data.polygons.foreach_set("material_index", [slots[color] for color in face_colors])
        scene.render.filepath = str(folder / f"{clip}.png")
        bpy.ops.render.render(write_still=True)
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(data)
        for label in labels:
            label_data = label.data
            bpy.data.objects.remove(label, do_unlink=True)
            bpy.data.curves.remove(label_data)
    print(f"Contact sheets: {len(clips)} in {folder}")
    print(f"Imported Blender joint positions vs GLB FK max error: {max_import_error[0] * 100:.5f} cm {max_import_error[1:]}")
    assert max_import_error[0] < .001


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", required=True, type=Path)
    parser.add_argument("--sheet", required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    export = args.export.resolve()
    canonical = Path(__file__).resolve().parent.parent / "preview3" / "tex" / "driver.glb"
    if export != canonical.resolve():
        parser.error("The export path must be preview3/tex/driver.glb")
    glb = GLB(export)
    assert len(glb.doc["nodes"]) == 130 and not glb.doc.get("skins") and not glb.doc.get("meshes")
    clips, durations = {}, {}
    keys = key_data()
    output_names = set(keys) | {"ladder_up", "ladder_down", "walk_sym", "idle_sym"}
    # Keep reruns append-only with respect to the seven source clips. Discard
    # only the suffix written by this builder, using the original view extents.
    if len(glb.animations) > len(ORIGINAL):
        assert {a["name"] for a in glb.animations[len(ORIGINAL):]} <= output_names
        first_input = glb.animations[len(ORIGINAL)]["samplers"][0]["input"]
        first_view = glb.doc["accessors"][first_input]["bufferView"]
        offset = glb.doc["bufferViews"][first_view]["byteOffset"]
        del glb.animations[len(ORIGINAL):]
        del glb.doc["accessors"][first_input:]
        del glb.doc["bufferViews"][first_view:]
        del glb.binary[offset:]
    assert tuple(a["name"] for a in glb.animations) == ORIGINAL
    preserved = {key: copy.deepcopy(glb.doc[key]) for key in ("nodes", "accessors", "bufferViews", "animations")}
    original_bytes = bytes(glb.binary)
    before = [glb.hash_animation(animation) for animation in glb.animations]
    rig = Skeleton(glb)
    builder = MotionBuilder(rig)
    for name, specs in keys.items():
        clips[name] = builder.keyed(name, specs)
    for name, up in (("ladder_up", True), ("ladder_down", False)):
        clips[name] = builder.ladder(up)
    for name, frames in clips.items():
        append_clip(glb, rig, name, frames, keys.get(name))
        durations[name] = (len(frames) - 1) / 30
    # Walk and stand are rebuilt fully mirror-symmetric (the Mixamo sources lean to one side; copying only the left
    # arm onto the right still left the legs, hips and spine lopsided).
    for name, source, half in (("walk_sym", "walk", True), ("idle_sym", "idle", False)):
        frames = symmetric_frames(glb, rig, source, half)
        append_clip(glb, rig, name, frames, [0, len(frames) - 1])
        clips[name], durations[name] = frames, (len(frames) - 1) / 30
        shift = (len(frames) - 1) // 2 if half else 0
        print(f"{name}: elbow path left/right worst gap {side_gap(rig, frames, shift):.3f} cm", flush=True)
    glb.write(export)
    written = GLB(export)
    identical = before == [written.hash_animation(a) for a in written.animations[:len(ORIGINAL)]]
    print(f"existing clips identical: {'yes' if identical else 'no'}")
    assert identical and written.binary[:len(original_bytes)] == original_bytes
    for key, entries in preserved.items():
        assert written.doc[key][:len(entries)] == entries
    for name, duration in durations.items():
        print(f"{name}: {duration:.3f} s")
    print(f"GLB size: {export.stat().st_size / 1024:.2f} KiB ({export.stat().st_size} bytes)", flush=True)
    errors = glb.reduction_error
    print(f"Max channel reduction error: {errors['rotation']:.5f} deg, {errors['translation'] * 1000:.5f} mm")
    assert errors["rotation"] <= .15 and errors["translation"] <= .001
    for animation in written.animations[len(ORIGINAL):]:
        name = animation["name"]
        duration = durations[name]
        clips[name] = [rig.sample(written, animation, min(frame / 30, duration))
                       for frame in range(len(clips[name]))]
    verify_details(builder, clips)
    render_sheets(export, args.sheet.resolve(), rig, clips)


if __name__ == "__main__":
    main()

