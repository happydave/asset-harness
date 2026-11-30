"""The checks on a procedural walk (fixtures.py) and one negative control per check: a copy of the walk
with one defect injected, refused by the check it targets."""
import math
import tempfile
import unittest
from pathlib import Path

import checks
import fixtures
import gltf
import motion
import target

JERK_LIMIT = 50.0  # the walk's p95 is about 5 m/s³


def _rot(ch, bone, frame, axis, degrees):
    times, values = ch[bone]["rotation"]
    values = list(values)
    values[frame] = gltf.qmul(values[frame], gltf.qaxis(axis, degrees))
    ch[bone]["rotation"] = (times, values)


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def clip(self, name, mutate=None, record_mutate=None):
        path = self.dir / f"{name}.glb"
        fixtures.build_walk(path, mutate, record_mutate)
        return path

    def run_checks(self, path, spec=None, structure=False, kits=None):
        spec = dict(fixtures.WALK_SPEC if spec is None else spec)
        return checks.run(path, spec, target.BONES, JERK_LIMIT, kits=kits, structure=structure)

    def refused_by(self, res, check, alone=True):
        failed = checks.failures(res)
        self.assertIn(check, failed, res[check])
        if alone:
            self.assertEqual(failed, [check], {k: res[k] for k in failed})

    def test_the_walk_passes_every_check(self):
        res = self.run_checks(self.clip("walk"), structure=True)
        self.assertEqual(checks.failures(res), [], res)
        self.assertEqual(res["loop_closure"]["loop_endpoint"], "duplicated")
        # its speed comes from its own feet with no twin, so nothing independent re-measures it
        self.assertEqual(res["move_speed"]["status"], "not_applicable")
        self.assertAlmostEqual(motion.stance_speed(motion.Clip(self.dir / "walk.glb")), fixtures.STRIDE_M / fixtures.STANCE, places=3)

    def test_structure_non_increasing_times(self):
        def m(ch):
            times, values = ch["head"]["rotation"]
            times = list(times)
            times[10], times[11] = times[11], times[10]
            ch["head"]["rotation"] = (times, values)
        res = self.run_checks(self.clip("unordered", m), structure=True)
        self.assertEqual(res["structure"]["status"], "fail")
        self.assertIn("ACCESSOR_ANIMATION_INPUT_NON_INCREASING", res["structure"]["first"])

    def test_hygiene_nan(self):
        def m(ch):
            times, values = ch["hand_r"]["rotation"]
            values = list(values)
            values[7] = (float("nan"), 0.0, 0.0, 1.0)
            ch["hand_r"]["rotation"] = (times, values)
        res = self.run_checks(self.clip("nan", m))
        self.assertEqual(res["hygiene"]["status"], "fail")
        self.assertEqual(res["hygiene"]["faults"][0]["fault"], "not finite")

    def test_hygiene_non_unit_quaternion(self):
        def m(ch):
            times, values = ch["head"]["rotation"]
            values = list(values)
            values[7] = tuple(c * 1.1 for c in values[7])
            ch["head"]["rotation"] = (times, values)
        res = self.run_checks(self.clip("nonunit", m))
        self.refused_by(res, "hygiene")
        self.assertEqual(res["hygiene"]["faults"][0], {"bone": "head", "path": "rotation", "key": 7, "fault": "not a unit quaternion"})

    def test_hygiene_hemisphere_flip(self):
        # one key 120 degrees off its neighbours; on the head, whose own position does not move with it
        res = self.run_checks(self.clip("flip", lambda ch: _rot(ch, "head", 7, (0, 1, 0), 120)))
        self.refused_by(res, "hygiene")
        self.assertEqual(res["hygiene"]["faults"][0]["fault"], "hemisphere flip")

    def test_hygiene_a_sign_flip_alone_is_the_same_rotation(self):
        def m(ch):
            times, values = ch["head"]["rotation"]
            values = list(values)
            values[7] = tuple(-c for c in values[7])
            ch["head"]["rotation"] = (times, values)
        res = self.run_checks(self.clip("signflip", m))
        self.assertEqual(res["hygiene"]["status"], "pass")

    def test_duration_record_two_frames_long(self):
        res = self.run_checks(self.clip("long", record_mutate=lambda r: r.update(frame_end=32)))
        self.refused_by(res, "duration")

    def test_duration_one_frame_off_is_tolerated(self):
        res = self.run_checks(self.clip("onelong", record_mutate=lambda r: r.update(frame_end=31)))
        self.assertEqual(res["duration"]["status"], "pass")

    def test_translation_on_a_calf(self):
        def m(ch):
            h = fixtures.heads()
            off = tuple(a - c for a, c in zip(h["calf_l"], h["thigh_l"]))
            times = ch["calf_l"]["rotation"][0]
            ch["calf_l"]["translation"] = (times, [off] * len(times))
        res = self.run_checks(self.clip("calftrans", m))
        self.refused_by(res, "translation")
        self.assertEqual(res["translation"]["bones"], ["calf_l"])

    def test_bones_missing_hand(self):
        res = self.run_checks(self.clip("nohand", lambda ch: ch.pop("hand_l")))
        self.refused_by(res, "bones")
        self.assertEqual(res["bones"]["missing"], ["hand_l"])

    def test_loop_last_frame_off(self):
        # on the head, which has no children, so the seam's jerk stays out of the 95th percentile
        res = self.run_checks(self.clip("seam", lambda ch: _rot(ch, "head", fixtures.CYCLE_FRAMES, (1, 0, 0), 10)))
        self.refused_by(res, "loop_closure")
        self.assertEqual(res["loop_closure"]["faults"][0]["bone"], "head")

    def test_loop_exclusive_pelvis_pop(self):
        # the last frame turned a degree on one thigh (an exclusive endpoint, a step it allows) and the
        # pelvis 3 cm higher than the first
        def m(ch):
            _rot(ch, "thigh_l", fixtures.CYCLE_FRAMES, (1, 0, 0), 1)
            times, values = ch["pelvis"]["translation"]
            values = list(values)
            v = values[-1]
            values[-1] = (v[0], v[1] + 0.03, v[2])
            ch["pelvis"]["translation"] = (times, values)
        res = self.run_checks(self.clip("pelvispop", m))
        self.assertEqual(res["loop_closure"]["loop_endpoint"], "exclusive")
        self.assertEqual([f["bone"] for f in res["loop_closure"]["faults"]], ["pelvis"])

    def test_hygiene_zero_quaternion_fails_by_name(self):
        def m(ch):
            times, values = ch["head"]["rotation"]
            values = list(values)
            values[6] = (0.0, 0.0, 0.0, 0.0)
            ch["head"]["rotation"] = (times, values)
        path = self.dir / "zero.glb"
        fixtures.build(path, (lambda ch: (m(ch), ch)[1])(fixtures.walk_channels()), extras=fixtures.walk_record(self.clip("zerobase")), name="walk_loop")
        res = checks.check_hygiene(motion.Clip(path))
        self.assertEqual(res["status"], "fail")
        self.assertEqual(res["faults"][0]["fault"], "not a unit quaternion")

    def test_the_hit_is_never_the_last_frame(self):
        clip = motion.Clip(self.clip("lasthit", lambda ch: _rot(ch, "lowerarm_r", fixtures.CYCLE_FRAMES, (1, 0, 0), 90)))
        hit = motion.hit_event(clip)[0]
        self.assertLess(hit["frame"], clip.frames - 1)
        self.assertLess(hit["phase"], 1.0)

    def test_in_place_drift(self):
        def m(ch):
            times, values = ch["pelvis"]["translation"]
            n = len(times) - 1
            ch["pelvis"]["translation"] = (times, [(v[0], v[1], v[2] + 0.2 * math.sin(math.pi * k / n))
                                                   for k, v in enumerate(values)])
        res = self.run_checks(self.clip("drift", m))
        # the feet ride with the pelvis, so their contact measures move too; drift must be among the refusals
        self.refused_by(res, "in_place_drift", alone=False)
        self.assertAlmostEqual(res["in_place_drift"]["max_m"], 0.2, places=2)

    def test_move_speed_disagrees_with_root_travel(self):
        res = self.run_checks(self.clip("twin", record_mutate=lambda r: r.update(root_travel_mps=r["move_speed_mps"] * 1.3)))
        self.refused_by(res, "move_speed")

    def test_move_speed_from_a_twin_disagreeing_with_the_feet(self):
        def m(r):
            r.update(move_speed_mps=r["move_speed_mps"] * 0.8, speed_method="root_travel")
            r["root_travel_mps"] = r["move_speed_mps"]
        res = self.run_checks(self.clip("declared", record_mutate=m))
        self.refused_by(res, "move_speed")

    def test_move_speed_from_a_twin_without_feet_is_not_applicable(self):
        def m(r):
            r.update(speed_method="root_travel", root_travel_mps=r["move_speed_mps"])
        res = self.run_checks(self.clip("swimlike", record_mutate=m), dict(fixtures.WALK_SPEC, grounded=False))
        self.assertEqual(res["move_speed"]["status"], "not_applicable")

    def test_skate_feet_sliding_in_an_idle(self):
        spec = dict(fixtures.WALK_SPEC, locomotion=False, loop=True)
        path = self.clip("slide", record_mutate=lambda r: r.pop("move_speed_mps"))
        res = self.run_checks(path, spec)
        self.refused_by(res, "foot_skate")
        worst = res["foot_skate"]["faults"][0]
        self.assertIn(worst["bone"], ("ball_l", "ball_r"))
        self.assertIsInstance(worst["frame"], int)

    def test_skate_mid_stance_slide_is_not_exempt(self):
        # standing at rest; the left thigh swings 15 degrees over the clip, so the planted left ball slides
        # forward at about 0.22 m/s while rising only a millimetre or two a frame: no pair is toe-off
        def m(ch):
            times = ch["pelvis"]["rotation"][0]
            n = len(times)
            h = fixtures.heads()
            rest = tuple(a - c for a, c in zip(h["pelvis"], h["Root"]))
            ch["pelvis"]["translation"] = (times, [rest] * n)
            for bone in ("calf_l", "foot_l", "thigh_r", "calf_r", "foot_r"):
                ch[bone]["rotation"] = (times, [(0.0, 0.0, 0.0, 1.0)] * n)
            ch["thigh_l"]["rotation"] = (times, [gltf.qaxis((1, 0, 0), -15.0 * k / (n - 1)) for k in range(n)])
        spec = dict(fixtures.WALK_SPEC, locomotion=False, loop=False, events=None)
        path = self.clip("midslide", m, record_mutate=lambda r: (r.pop("move_speed_mps"), r.update(events=[])))
        res = self.run_checks(path, spec)
        self.assertEqual(res["foot_skate"]["status"], "fail", res["foot_skate"])
        self.assertEqual(res["foot_skate"]["edge_pairs_exempt"], 0)

    def test_skate_toe_off_pair_is_exempt(self):
        # standing at rest; from frame 20 the left thigh swings forward and the foot flexes up fast, so the
        # pair (20, 21) is still under the contact height but rising and moving: a toe-off, not a skate
        def m(ch):
            times = ch["pelvis"]["rotation"][0]
            n = len(times)
            h = fixtures.heads()
            rest = tuple(a - c for a, c in zip(h["pelvis"], h["Root"]))
            ch["pelvis"]["translation"] = (times, [rest] * n)
            for bone in ("calf_l", "thigh_r", "calf_r", "foot_r"):
                ch[bone]["rotation"] = (times, [(0.0, 0.0, 0.0, 1.0)] * n)
            ch["thigh_l"]["rotation"] = (times, [gltf.qaxis((1, 0, 0), -3.0 * max(0, k - 20)) for k in range(n)])
            ch["foot_l"]["rotation"] = (times, [gltf.qaxis((1, 0, 0), -12.0 * max(0, k - 20)) for k in range(n)])
        spec = dict(fixtures.WALK_SPEC, locomotion=False, loop=False, events=None)
        path = self.clip("toeoff", m, record_mutate=lambda r: (r.pop("move_speed_mps"), r.update(events=[])))
        res = self.run_checks(path, spec)
        self.assertGreaterEqual(res["foot_skate"]["edge_pairs_exempt"], 1, res["foot_skate"])
        self.assertNotIn(20, [f["frame"] for f in res["foot_skate"]["faults"] if f["bone"] == "ball_l"])

    def test_skate_touch_down_pair_is_exempt(self):
        # the toe-off clip run backwards: the left ball comes down fast and lands at frame 10
        def m(ch):
            times = ch["pelvis"]["rotation"][0]
            n = len(times)
            h = fixtures.heads()
            rest = tuple(a - c for a, c in zip(h["pelvis"], h["Root"]))
            ch["pelvis"]["translation"] = (times, [rest] * n)
            for bone in ("calf_l", "thigh_r", "calf_r", "foot_r"):
                ch[bone]["rotation"] = (times, [(0.0, 0.0, 0.0, 1.0)] * n)
            ch["thigh_l"]["rotation"] = (times, [gltf.qaxis((1, 0, 0), -3.0 * max(0, (n - 1 - k) - 20)) for k in range(n)])
            ch["foot_l"]["rotation"] = (times, [gltf.qaxis((1, 0, 0), -12.0 * max(0, (n - 1 - k) - 20)) for k in range(n)])
        spec = dict(fixtures.WALK_SPEC, locomotion=False, loop=False, events=None)
        path = self.clip("touchdown", m, record_mutate=lambda r: (r.pop("move_speed_mps"), r.update(events=[])))
        res = self.run_checks(path, spec)
        self.assertGreaterEqual(res["foot_skate"]["edge_pairs_exempt"], 1, res["foot_skate"])
        self.assertEqual([f for f in res["foot_skate"]["faults"] if f["bone"] == "ball_l"], [])

    def test_skate_non_vacuous(self):
        def m(ch):
            times, values = ch["pelvis"]["translation"]
            ch["pelvis"]["translation"] = (times, [(v[0], v[1] + 0.3, v[2]) for v in values])
        res = self.run_checks(self.clip("airborne", m))
        self.assertEqual(res["foot_skate"]["status"], "fail")
        self.assertIn("no contact frames", res["foot_skate"]["reason"])

    def test_penetration_lowered_clip(self):
        def m(ch):
            times, values = ch["pelvis"]["translation"]
            ch["pelvis"]["translation"] = (times, [(v[0], v[1] - 0.05, v[2]) for v in values])
        res = self.run_checks(self.clip("sunk", m))
        # 5 cm lower also brings the swing's first and last frames under the contact height, a real skate
        self.refused_by(res, "penetration_float", alone=False)
        self.assertAlmostEqual(res["penetration_float"]["lowest_m"], 0.0095 - 0.05, places=3)

    def test_jerk_spike(self):
        res = self.run_checks(self.clip("spike", lambda ch: _rot(ch, "spine_01", 15, (1, 0, 0), 10)))
        self.refused_by(res, "jerk")

    def test_jerk_is_held_to_its_source(self):
        path = self.clip("sourced")
        own = checks.run(path, dict(fixtures.WALK_SPEC), target.BONES, None, structure=False)["jerk"]["p95"]
        res = checks.run(path, dict(fixtures.WALK_SPEC), target.BONES, None, structure=False, jerk_source=own)
        self.assertEqual(res["jerk"]["status"], "pass")
        res = checks.run(path, dict(fixtures.WALK_SPEC), target.BONES, 1e9, structure=False, jerk_source=own / 2)
        self.assertEqual(res["jerk"]["status"], "fail")

    def test_jerk_without_a_limit_fails(self):
        path = self.clip("nolimit")
        res = checks.run(path, dict(fixtures.WALK_SPEC), target.BONES, None, structure=False)
        self.assertEqual(res["jerk"]["status"], "fail")

    def test_events_phase_out_of_range(self):
        res = self.run_checks(self.clip("phase", record_mutate=lambda r: r["events"][-1].update(phase=1.0)))
        self.refused_by(res, "events")

    def test_events_asked_for_and_absent(self):
        res = self.run_checks(self.clip("noevents", record_mutate=lambda r: r.update(events=[])))
        self.refused_by(res, "events")

    def test_events_of_another_kind_asked_for_and_absent(self):
        spec = dict(fixtures.WALK_SPEC, events="sync")
        res = self.run_checks(self.clip("nosync", record_mutate=lambda r: r.update(events=[])), spec)
        self.refused_by(res, "events")
        self.assertIn("asked for and absent", res["events"]["faults"])

    def test_float_raised_clip(self):
        def m(ch):
            times, values = ch["pelvis"]["translation"]
            ch["pelvis"]["translation"] = (times, [(v[0], v[1] + 0.035, v[2]) for v in values])
        res = self.run_checks(self.clip("raised", m))
        self.refused_by(res, "penetration_float")
        self.assertTrue(res["penetration_float"]["floating_frames"])

    def test_licence_unrecorded_kit(self):
        res = self.run_checks(self.clip("nokit", record_mutate=lambda r: r["source"].update(kit="absent")))
        self.refused_by(res, "licence")

    def test_not_applicable_is_never_a_pass(self):
        spec = {"loop": False, "root_mode": "root_motion", "grounded": False, "locomotion": False}
        res = self.run_checks(self.clip("na", record_mutate=lambda r: r.update(events=[])), spec)
        for name in ("loop_closure", "in_place_drift", "move_speed", "foot_skate", "penetration_float", "events"):
            self.assertEqual(res[name]["status"], "not_applicable", name)


if __name__ == "__main__":
    unittest.main()
