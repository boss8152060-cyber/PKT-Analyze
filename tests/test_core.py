"""Unit tests for the pure-logic CORE region of PKStudio.py.

Run from the Run folder:   python -m unittest discover -s tests -v
(or: python -m pytest tests)

PKStudio.py starts a GUI/CUDA bootstrap when imported, so the tests exec only
the region between the CORE-BEGIN / CORE-END markers.
"""
import math
import numpy as np
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "PKStudio.py")


def load_core():
    with open(SRC, encoding="utf-8") as f:
        text = f.read()
    begin = text.index("# ==== CORE-BEGIN")
    end = text.index("# ==== CORE-END ====")
    ns = {"os": os}
    exec(compile(text[begin:end], "PKStudio.py[CORE]", "exec"), ns)
    return ns


CORE = load_core()
import random
clean = CORE["clean_zone_visits"]
seq_from = CORE["zone_sequence_from_samples"]
classify = CORE["classify_movement"]
PATTERNS = CORE["MOVEMENT_PATTERNS"]


class CleanZoneVisits(unittest.TestCase):
    def test_aba_flicker_removed(self):
        self.assertEqual(clean([("A", 0, 1), ("B", 1.02, 1.05), ("A", 1.07, 2)]), [("A", 0, 2)])

    def test_brief_exit_merged(self):
        self.assertEqual(clean([("A", 0, 1), ("A", 1.05, 2)]), [("A", 0, 2)])

    def test_real_reentry_kept(self):
        v = [("A", 0, 1), ("A", 1.5, 2)]
        self.assertEqual(clean(v), v)

    def test_real_transit_kept(self):
        v = [("1", 0, 1), ("6", 1.02, 1.04), ("5", 1.06, 2)]
        self.assertEqual(clean(v), v)

    def test_long_middle_kept(self):
        v = [("A", 0, 1), ("B", 1.02, 3), ("A", 3.02, 4)]
        self.assertEqual(clean(v), v)


class Patterns(unittest.TestCase):
    def test_six_movements(self):
        # the 3-leg junction (the default site type) has the six Movements it always had; the 4-leg junction has five more
        self.assertEqual(set(CORE["site_patterns"]("t_full")), {"1-3-4", "2-3-1", "1-3-6-7", "5-6-3-1", "2-3-4", "5-6-7"})
        self.assertEqual(set(PATTERNS), set(CORE["site_patterns"]("t_full")) | {"8-6-7", "5-6-8", "8-6-3-4", "1-3-6-8", "8-6-3-1"})

    def test_id_matches_sequence(self):
        for mid, info in PATTERNS.items():
            self.assertEqual(mid, "-".join(str(z) for z in info["sequence"]))

    def test_no_pattern_inside_another(self):
        # otherwise an Exact match could also be read as a Partial of another pattern
        for a, ia in PATTERNS.items():
            for b, ib in PATTERNS.items():
                if a == b:
                    continue
                n = len(ia["sequence"])
                frags = [ib["sequence"][i:i + n] for i in range(len(ib["sequence"]) - n + 1)]
                self.assertNotIn(ia["sequence"], frags, (a, b))

    def test_main_road_flags(self):
        self.assertEqual({m for m, i in PATTERNS.items() if i["main_road"]}, {"2-3-4", "5-6-7"})
        self.assertEqual(PATTERNS["2-3-4"]["side"], "entry")
        self.assertEqual(PATTERNS["5-6-7"]["side"], "opposite")


class Classify(unittest.TestCase):
    def test_exact(self):
        for site in CORE["SITE_TYPES"]:
            for mid, info in CORE["site_patterns"](site).items():
                self.assertEqual(classify(info["sequence"], site), (mid, "Exact"), (site, mid))

    def test_consecutive_duplicates_ignored(self):
        self.assertEqual(classify([2, 2, 3, 3, 4]), ("2-3-4", "Exact"))

    def test_partial_unique(self):
        self.assertEqual(classify([1, 3, 6]), ("1-3-6-7", "Partial"))
        self.assertEqual(classify([6, 3, 1]), ("5-6-3-1", "Partial"))
        self.assertEqual(classify([3, 6, 7]), ("1-3-6-7", "Partial"))

    def test_partial_ambiguous_never_guessed(self):
        for frag in ([3, 4], [2, 3], [1, 3], [6, 7], [5, 6], [3, 1]):
            self.assertEqual(classify(frag), ("", "Ambiguous"), frag)

    def test_unclassified(self):
        self.assertEqual(classify([4, 3]), ("", "Unclassified"))
        self.assertEqual(classify([2, 3, 6, 7]), ("", "Unclassified"))

    def test_insufficient(self):
        self.assertEqual(classify([3]), ("", "Insufficient"))
        self.assertEqual(classify([]), ("", "Insufficient"))


class SequenceFromSamples(unittest.TestCase):
    @staticmethod
    def run_samples(zones, dt=1 / 60):
        return [(i * dt, z) for i, z in enumerate(zones)]

    def test_simple_through(self):
        z = [2] * 30 + [3] * 30 + [4] * 30
        self.assertEqual(seq_from(self.run_samples(z)), [2, 3, 4])

    def test_boundary_flicker_removed(self):
        # 3 -> 2 -> 3 for one frame at the 2/3 border
        z = [2] * 30 + [3] * 5 + [2] + [3] * 30 + [4] * 30
        self.assertEqual(seq_from(self.run_samples(z)), [2, 3, 4])

    def test_brief_gap_outside_zones_merged(self):
        z = [1] * 20 + [None] * 2 + [1] * 20 + [3] * 20 + [4] * 20
        self.assertEqual(seq_from(self.run_samples(z)), [1, 3, 4])

    def test_long_gap_outside_zones_kept_as_reentry_then_deduped(self):
        z = [3] * 20 + [None] * 30 + [3] * 20
        self.assertEqual(seq_from(self.run_samples(z)), [3])

    def test_right_turn_through_conflict_zones(self):
        z = [1] * 40 + [3] * 20 + [6] * 20 + [7] * 40
        self.assertEqual(classify(seq_from(self.run_samples(z))), ("1-3-6-7", "Exact"))


def make_rows(zone_plan, speed_ms=10.0, dt=1 / 60, jitter=0.0, seed=1):
    """One vehicle moving along +x at speed_ms; zone_plan = [(zone, n_samples), ...]."""
    rnd = random.Random(seed)
    rows, i = [], 0
    for zone, n in zone_plan:
        for _ in range(n):
            t = i * dt
            x = speed_ms * t + rnd.uniform(-jitter, jitter)
            y = rnd.uniform(-jitter, jitter)
            rows.append({"_timestamp": t, "_m": (x, y), "_zone_num": zone, "frame": str(i + 1)})
            i += 1
    return rows


class SpeedTests(unittest.TestCase):
    def test_rolling_median(self):
        out = CORE["rolling_median"]([0, 0, 100, 0, 0], 3)
        self.assertEqual(list(out), [0, 0, 0, 0, 0])


class LdpTests(unittest.TestCase):
    ldp = staticmethod(lambda pts, w, k=1: CORE["ldp_for_zone"](pts, w, k))

    def test_straight_line_has_zero_deviation(self):
        pts = [(x * 0.1, 0.0) for x in range(101)]
        r = self.ldp(pts, 3.5)
        self.assertAlmostEqual(r["Delta_Y_m"], 0.0, places=9)
        self.assertAlmostEqual(r["LDP_percent"], 0.0, places=9)

    def test_known_bump(self):
        # enters and leaves at y = 0, peak 0.35 m in the middle; W = 3.5 -> dY / (W/2) = 0.35 / 1.75 = 20 %
        pts = [(x * 0.1, 0.35 * math.sin(math.pi * x / 100)) for x in range(101)]
        r = self.ldp(pts, 3.5)
        self.assertAlmostEqual(r["Delta_Y_m"], 0.35, places=6)
        self.assertAlmostEqual(r["LDP_percent"], 20.0, places=4)
        self.assertEqual(r["P_in"], (0.0, 0.0))

    def test_offset_but_straight_is_zero(self):
        # drives straight but hugs the kerb (y = 1.2 m): LDP is about weaving, not offset
        pts = [(x * 0.1, 1.2) for x in range(101)]
        self.assertAlmostEqual(self.ldp(pts, 3.5)["LDP_percent"], 0.0, places=9)

    def test_diagonal_path_measured_perpendicular_to_chord(self):
        # straight diagonal path (45 deg) must give 0; a 0.2 m perpendicular bump gives 0.2
        pts = [(i * 0.1, i * 0.1) for i in range(101)]
        self.assertAlmostEqual(self.ldp(pts, 3.5)["Delta_Y_m"], 0.0, places=9)
        bump = [(x + 0.2 * math.sin(math.pi * i / 100) * -math.sqrt(0.5),
                 y + 0.2 * math.sin(math.pi * i / 100) * math.sqrt(0.5))
                for i, (x, y) in enumerate(pts)]
        self.assertAlmostEqual(self.ldp(bump, 3.5)["Delta_Y_m"], 0.2, places=6)

    def test_denominator_is_half_the_width(self):
        pts = [(x * 0.1, 0.35 * math.sin(math.pi * x / 100)) for x in range(101)]
        self.assertAlmostEqual(self.ldp(pts, 7.0)["LDP_percent"], 10.0, places=4)    # 0.35 / 3.5
        self.assertAlmostEqual(self.ldp(pts, 1.4)["LDP_percent"], 50.0, places=4)    # 0.35 / 0.7

    def test_too_few_samples_or_zero_chord(self):
        self.assertIsNone(self.ldp([(0, 0), (1, 0)], 3.5))
        self.assertIsNone(self.ldp([(0, 0), (1, 1), (0, 0)], 3.5))

    def test_short_chord_flag(self):
        pts = [(x * 0.01, 0.0) for x in range(51)]          # 0.5 m chord
        self.assertTrue(self.ldp(pts, 3.5)["Short_Chord"])

    def test_smoothing_ignores_single_spike(self):
        pts = [(x * 0.1, 0.0) for x in range(101)]
        pts[50] = (5.0, 0.8)                                  # one bbox glitch
        raw = self.ldp(pts, 3.5, 1)["Delta_Y_m"]
        smooth = self.ldp(pts, 3.5, 5)["Delta_Y_m"]
        self.assertAlmostEqual(raw, 0.8, places=6)
        self.assertLess(smooth, 0.05)


class LateralClearanceTests(unittest.TestCase):
    lc = staticmethod(lambda a, h, b, la=2.0, lb=4.5, wa=0.8, wb=1.8:
                      CORE["lateral_clearance"](a, h, b, la, lb, wa, wb))

    def test_simple_side_by_side(self):
        r = self.lc((0, 0), (1, 0), (1, 2))
        self.assertAlmostEqual(r["Lateral_m"], 2.0)
        self.assertAlmostEqual(r["Along_m"], 1.0)
        self.assertAlmostEqual(r["Clearance_m"], 2.0 - 1.3)
        self.assertTrue(r["Overlap"])

    def test_perpendicular_not_point_to_point(self):
        # B is 2 m to the side and 3 m ahead: point-to-point would give 3.6 m
        r = self.lc((0, 0), (1, 0), (3, 2), la=2.0, lb=4.5)
        self.assertAlmostEqual(r["Lateral_m"], 2.0)
        self.assertGreater(math.hypot(3, 2), 3.6)
        self.assertTrue(r["Overlap"])                 # |along| = 3 <= (2 + 4.5) / 2

    def test_axis_follows_vehicle_heading(self):
        u = (math.sqrt(0.5), math.sqrt(0.5))          # A drives diagonally
        perp = (-u[1], u[0])
        b = (2 * perp[0] + 1 * u[0], 2 * perp[1] + 1 * u[1])
        r = self.lc((0, 0), u, b)
        self.assertAlmostEqual(r["Lateral_m"], 2.0, places=9)
        self.assertAlmostEqual(r["Along_m"], 1.0, places=9)

    def test_no_overlap_when_far_apart_along_heading(self):
        r = self.lc((0, 0), (1, 0), (8, 2))            # 8 m ahead > (2 + 4.5) / 2
        self.assertFalse(r["Overlap"])

    def test_fixed_along_limit_replaces_the_automatic_one(self):
        f = CORE["lateral_clearance"]
        near = f((0, 0), (1, 0), (5, 2), 2.0, 4.5, 0.8, 1.8)                     # 5 m ahead > (2 + 4.5) / 2
        wide = f((0, 0), (1, 0), (5, 2), 2.0, 4.5, 0.8, 1.8, along_limit=6.0)
        self.assertFalse(near["Overlap"])
        self.assertTrue(wide["Overlap"])

    def test_max_lateral_drops_unrelated_pairs(self):
        f = CORE["lateral_clearance"]
        far = f((0, 0), (1, 0), (0.5, 8.0), 2.0, 4.5, 0.8, 1.8, max_lateral=3.5)  # 8 m sideways
        near = f((0, 0), (1, 0), (0.5, 3.0), 2.0, 4.5, 0.8, 1.8, max_lateral=3.5)
        off = f((0, 0), (1, 0), (0.5, 8.0), 2.0, 4.5, 0.8, 1.8, max_lateral=0)    # 0 = no limit
        self.assertTrue(far["Too_Far"])
        self.assertFalse(near["Too_Far"])
        self.assertFalse(off["Too_Far"])

    def test_negative_when_boxes_overlap_sideways(self):
        r = self.lc((0, 0), (1, 0), (0, 0.9))          # 0.9 < (0.8 + 1.8) / 2
        self.assertLess(r["Clearance_m"], 0)

    def test_exclusions_same_vehicle_in_line_and_counted(self):
        f = CORE["lc_exclusions"]
        sidecar = [("1_2", "Zone 1", 0.3, 0.4, -0.6)] * 3
        follower = [("3_4", "Zone 1", 2.6, 0.8, -0.5)] * 3 + [("3_4", "Zone 1", 2.6, 1.4, 0.1)]
        passing = [("5_6", "Zone 1", 0.5, 2.0, 0.7)] * 3 + [("5_6", "Zone 1", 0.5, 1.2, -0.1)]
        self.assertEqual(f(sidecar), ["Same_Vehicle"] * 3)
        self.assertEqual(f(follower), ["In_Line"] * 4)              # mostly negative: the positive one too
        self.assertEqual(f(passing), ["", "", "", "In_Line"])

    def test_same_direction_examples_from_the_user(self):
        sd = CORE["same_direction_in_zone"]
        a, b, c_ = (2, 3, 4), (2, 3, 1), (2, 3, 4)
        self.assertTrue(sd(a, b, 3))                   # A-B share 2-3
        self.assertTrue(sd(a, b, 2))
        self.assertFalse(sd(a, b, 4))                  # B never reaches zone 4 (seq stops before)
        self.assertTrue(sd(a, c_, 2) and sd(a, c_, 3) and sd(a, c_, 4))   # A-C share 2-3-4
        self.assertTrue(sd(b, c_, 3))                  # B-C share 2-3

    def test_crossing_or_opposite_flows_are_not_same_direction(self):
        sd = CORE["same_direction_in_zone"]
        self.assertFalse(sd((2, 3, 4), (1, 3, 6, 7), 3))   # crossing
        self.assertFalse(sd((2, 3, 4), (5, 6, 7), 3))
        self.assertFalse(sd((2, 3, 4), (5, 6, 3, 1), 3))   # 3 is shared but not a common transition
        self.assertFalse(sd((2, 3, 4), (1, 3, 4), 2))      # shared edge 3-4 does not touch zone 2
        self.assertTrue(sd((2, 3, 4), (1, 3, 4), 4))       # merging flows share 3-4

    def test_need_two_zones_observed(self):
        self.assertFalse(CORE["same_direction_in_zone"]((3,), (2, 3, 4), 3))

    def test_track_headings(self):
        ts = [i / 60 for i in range(60)]
        straight = CORE["track_headings"](ts, [(10 * t, 0.0) for t in ts], 0.5, 0.5)
        self.assertTrue(all(h is not None and abs(h[0] - 1) < 1e-9 for h in straight))
        still = CORE["track_headings"](ts, [(1.0, 1.0)] * 60, 0.5, 0.5)
        self.assertTrue(all(h is None for h in still))
        diag = CORE["track_headings"](ts, [(6 * t, -6 * t) for t in ts], 0.5, 0.5)
        self.assertAlmostEqual(diag[30][0], math.sqrt(0.5))
        self.assertAlmostEqual(diag[30][1], -math.sqrt(0.5))


class RiskLevels(unittest.TestCase):
    """Risk levels of the seminar slides (CROW 2009): index level, speed level, overall = the less severe of the two."""

    def test_ttc_levels(self):
        f, lim = CORE["risk_level_low_is_risky"], CORE["RISK_DEFAULT_LIMITS"]["ttc_s"]
        self.assertEqual([f(v, lim) for v in (0.5, 0.99, 1.0, 1.5, 1.51, 2.0, 2.01, 9.0)],
                         ["High", "High", "Moderate", "Moderate", "Low", "Low", "Interaction", "Interaction"])

    def test_pet_levels(self):
        f, lim = CORE["risk_level_low_is_risky"], CORE["RISK_DEFAULT_LIMITS"]["pet_s"]
        self.assertEqual([f(v, lim) for v in (0.9, 1.0, 2.0, 2.1, 3.0, 3.1)], ["High", "Moderate", "Moderate", "Low", "Low", "Interaction"])

    def test_speed_and_ldp_levels(self):
        f = CORE["risk_level_high_is_risky"]
        sp = CORE["RISK_DEFAULT_LIMITS"]["speed_kmh"]
        self.assertEqual([f(v, sp) for v in (60, 50, 49.9, 30, 29.9, 15, 14.9, 0)], ["High", "High", "Moderate", "Moderate", "Low", "Low", "Interaction", "Interaction"])
        ldp = CORE["RISK_DEFAULT_LIMITS"]["ldp_pct"]
        self.assertEqual([f(v, ldp) for v in (95, 80, 79, 50, 49, 30, 29)], ["High", "High", "Moderate", "Moderate", "Low", "Low", "Interaction"])

    def test_values_are_judged_at_the_exported_precision(self):
        self.assertEqual(CORE["risk_level_low_is_risky"](0.99999999999, (1.0, 1.5, 2.0)), "Moderate")     # = 1.000000 s in the file
        self.assertEqual(CORE["risk_level_high_is_risky"](49.9999999999, (50.0, 30.0, 15.0)), "High")

    def test_overall_is_the_less_severe_level(self):
        c = CORE["combine_risk"]
        self.assertEqual(c("High", "Moderate"), "Moderate")        # TTC 0.5 s with 40 km/h (the orange block of the slide)
        self.assertEqual(c("Moderate", "High"), "Moderate")        # TTC 1.2 s with 60 km/h
        self.assertEqual(c("Low", "High"), "Low")                  # TTC 1.8 s with 60 km/h
        self.assertEqual(c("High", "Low"), "Low")
        self.assertEqual(c("High", "Interaction"), "Interaction")  # TTC 0.5 s with 10 km/h (the green floor)
        self.assertEqual(c("High", "High"), "High")
        self.assertEqual(c("High", ""), "")                        # speed unknown
        self.assertEqual(c("High", None), "")

    def test_the_colour_map_of_the_ttc_chart(self):
        # every block of the chart: (TTC, speed) -> colour
        ttc, spd = CORE["RISK_DEFAULT_LIMITS"]["ttc_s"], CORE["RISK_DEFAULT_LIMITS"]["speed_kmh"]
        lv = lambda t, v: CORE["combine_risk"](CORE["risk_level_low_is_risky"](t, ttc), CORE["risk_level_high_is_risky"](v, spd))
        self.assertEqual(lv(0.5, 70), "High")
        self.assertEqual(lv(0.5, 40), "Moderate")
        self.assertEqual(lv(1.2, 80), "Moderate")
        self.assertEqual(lv(0.5, 20), "Low")
        self.assertEqual(lv(1.8, 80), "Low")
        self.assertEqual(lv(2.5, 80), "Interaction")
        self.assertEqual(lv(0.5, 10), "Interaction")

    def test_parse_limits(self):
        p = CORE["parse_risk_limits"]
        self.assertEqual(p("1.0, 1.5, 2.0", True), (1.0, 1.5, 2.0))
        self.assertEqual(p("50 30 15", False), (50.0, 30.0, 15.0))
        for bad, asc in (("1, 2", True), ("2, 1, 3", True), ("1, 2, 3", False), ("a, b, c", True), ("1, 1, 2", True)):
            with self.assertRaises(ValueError):
                p(bad, asc)


class InvertMap(unittest.TestCase):
    def test_invert_map_round_trip(self):
        h = CORE["homography_from_points"]([(0, 0), (60, 0), (60, 20), (0, 20)], [(150, 500), (1800, 420), (1900, 900), (60, 950)])
        to_plane = lambda px: CORE["apply_homography"](np.linalg.inv(h), np.asarray(px, float).reshape(-1, 2))
        px = np.array([[500.0, 700.0], [1200.0, 650.0]])
        back = CORE["invert_map"](to_plane, to_plane(px), px + 40)
        self.assertLess(np.abs(back - px).max(), 1e-2)


class ZoneVisits(unittest.TestCase):
    def test_visits_and_on_path(self):
        samples = [(0.0, 2), (0.5, 2), (1.0, 3), (2.0, 3), (2.5, None), (3.0, 4), (3.5, 4)]
        v = CORE["zone_visits_from_samples"](samples)
        self.assertEqual([(z, a, b) for z, a, b in v], [(2, 0.0, 0.5), (3, 1.0, 2.0), (4, 3.0, 3.5)])
        f = CORE["zone_on_path"]
        self.assertTrue(f(v, 3, 1.5))            # inside Zone 3 now
        self.assertTrue(f(v, 4, 1.5))            # Zone 4 is still ahead
        self.assertFalse(f(v, 2, 1.5))           # Zone 2 is behind
        self.assertFalse(f(v, 7, 1.5))           # never goes to Zone 7
        self.assertTrue(f(v, 2, 0.55, tol=0.1))  # a small tolerance at the end of a visit
        self.assertEqual(CORE["zone_sequence_from_samples"](samples), [2, 3, 4])


class ConflictAngle(unittest.TestCase):
    def test_angle_between_velocities(self):
        ang = CORE["conflict_angle_deg"]
        self.assertAlmostEqual(ang((10, 0), (10, 0)), 0.0, places=6)
        self.assertAlmostEqual(ang((10, 0), (0, 10)), 90.0, places=6)
        self.assertAlmostEqual(ang((10, 0), (-10, 0)), 180.0, places=6)
        self.assertAlmostEqual(ang((10, 0), (5, 5)), 45.0, places=6)

    def test_a_vehicle_without_heading_has_no_angle(self):
        ang = CORE["conflict_angle_deg"]
        self.assertIsNone(ang((10, 0), (0, 0)))
        self.assertIsNone(ang((10, 0), (0.1, 0), min_speed=0.5))

    def test_types_follow_the_30_and_85_degree_limits(self):
        t = CORE["ttc_conflict_type"]
        self.assertEqual(t(0.0), "Rear-end")
        self.assertEqual(t(29.9), "Rear-end")
        self.assertEqual(t(30.0), "Lane change")
        self.assertEqual(t(85.0), "Lane change")
        self.assertEqual(t(85.1), "Crossing")
        self.assertEqual(t(180.0), "Crossing")
        self.assertEqual(t(None), "Unclassified")
        self.assertEqual(t(40.0, 45.0, 90.0), "Rear-end")                   # the limits are adjustable


class ConflictType(unittest.TestCase):
    def test_types(self):
        ct = CORE["conflict_type_from_sequences"]
        self.assertEqual(ct((1, 3, 4), (2, 3, 4), True), "Crossing")
        self.assertEqual(ct((1, 3, 4), (2, 3, 4)), "Merging")
        self.assertEqual(ct((1, 3, 4), (1, 3, 6, 7)), "Diverging")
        self.assertEqual(ct((2, 3, 4), (5, 6, 7)), "Merging/Diverging")
        self.assertEqual(ct([], [1, 2]), "Merging/Diverging")


class LineEditorHelpers(unittest.TestCase):
    def test_canvas_to_video(self):
        f = CORE["canvas_to_video"]
        self.assertEqual(f(100, 50, 0.5, 1920, 1080), (200, 100))
        self.assertEqual(f(-10, 99999, 0.5, 1920, 1080), (0, 1079))
        self.assertEqual(f(0, 0, 1.0, 640, 360), (0, 0))

    def test_scale_points(self):
        f = CORE["scale_points"]
        self.assertEqual(f([(100, 50), (200, 150)], 320, 180, 640, 360), [(200, 100), (400, 300)])
        self.assertEqual(f([(100, 50)], 640, 360, 640, 360), [(100, 50)])
        self.assertEqual(f([(100, 50)], None, None, 640, 360), [(100, 50)])      # unknown size: unchanged

    def test_mapping_text_fills_and_keeps_other_rows(self):
        f = CORE["update_reference_mapping_text"]
        old = ("# Site_ID|Movement|Line N\n# 8|2-3-4|Line N\n# 8|5-6-7|Line N\n9|2-3-4|Line 6\n8|2-3-1|Line 5")
        new = f(old, "8", {"2-3-4": "Line 1", "5-6-7": "Line 2"})
        rows = new.splitlines()
        self.assertIn("# Site_ID|Movement|Line N", rows)         # header comment kept
        self.assertNotIn("# 8|2-3-4|Line N", rows)              # template rows replaced
        self.assertIn("9|2-3-4|Line 6", rows)                   # other site kept
        self.assertIn("8|2-3-1|Line 5", rows)                   # other movement kept
        self.assertEqual(rows[-2:], ["8|2-3-4|Line 1", "8|5-6-7|Line 2"])

    def test_mapping_text_replaces_an_existing_active_row(self):
        f = CORE["update_reference_mapping_text"]
        new = f("8|2-3-4|Line 3", "8", {"2-3-4": "Line 1"})
        self.assertEqual(new, "8|2-3-4|Line 1")

    def test_mapping_text_from_empty(self):
        f = CORE["update_reference_mapping_text"]
        self.assertEqual(f("", "8", {"5-6-7": "Line 2"}), "8|5-6-7|Line 2")


class DuplicateTracks(unittest.TestCase):
    def boxes(self, spec):
        """spec = {track_id: {frame: (x1, y1, x2, y2)}} -> frame_boxes"""
        fb = {}
        for tid, frames in spec.items():
            for fr, box in frames.items():
                fb.setdefault(fr, []).append((tid, box))
        return fb

    def test_iou(self):
        f = CORE["bbox_iou"]
        self.assertAlmostEqual(f((0, 0, 10, 10), (0, 0, 10, 10)), 1.0)
        self.assertAlmostEqual(f((0, 0, 10, 10), (5, 0, 15, 10)), 1.0 / 3.0)
        self.assertEqual(f((0, 0, 10, 10), (20, 20, 30, 30)), 0.0)

    def test_same_car_under_two_ids_is_found(self):
        a = {fr: (100 + fr, 50, 130 + fr, 70) for fr in range(1, 101)}        # long track
        b = {fr: (101 + fr, 51, 131 + fr, 71) for fr in range(40, 70)}        # 30 frames, same car
        dup = CORE["find_duplicate_tracks"](self.boxes({"6": a, "22": b}), {"6": 100, "22": 30})
        self.assertEqual(set(dup), {"22"})
        self.assertEqual(dup["22"]["keep"], "6")
        self.assertEqual(dup["22"]["frames"], set(range(40, 70)))

    def test_two_cars_side_by_side_are_not_duplicates(self):
        a = {fr: (100 + fr, 50, 130 + fr, 70) for fr in range(1, 60)}
        b = {fr: (100 + fr, 75, 130 + fr, 95) for fr in range(1, 60)}
        self.assertEqual(CORE["find_duplicate_tracks"](self.boxes({"1": a, "2": b}), {"1": 59, "2": 59}), {})

    def test_short_overlap_is_not_enough(self):
        # a 40-frame track that lies on top of the other vehicle for only 5 of its frames is another vehicle that crossed
        a = {fr: (100, 50, 130, 70) for fr in range(1, 50)}
        b = {fr: (100, 50, 130, 70) for fr in range(1, 6)}
        b.update({fr: (400, 50, 430, 70) for fr in range(6, 41)})
        self.assertEqual(CORE["find_duplicate_tracks"](self.boxes({"1": a, "2": b}), {"1": 49, "2": 40}), {})

    def test_partial_overlap_removes_only_the_overlapping_frames(self):
        a = {fr: (100, 50, 130, 70) for fr in range(1, 101)}
        b = {fr: (100, 50, 130, 70) for fr in range(1, 21)}
        b.update({fr: (300, 200, 330, 220) for fr in range(21, 61)})           # later it is a different car
        dup = CORE["find_duplicate_tracks"](self.boxes({"1": a, "2": b}), {"1": 100, "2": 60})
        self.assertEqual(dup["2"]["frames"], set(range(1, 21)))

    def test_equal_length_keeps_the_earlier_id(self):
        a = {fr: (100, 50, 130, 70) for fr in range(1, 31)}
        dup = CORE["find_duplicate_tracks"](self.boxes({"3": a, "9": dict(a)}), {"3": 30, "9": 30})
        self.assertEqual(list(dup), ["9"])


class RobustMovement(unittest.TestCase):
    f = staticmethod(lambda seq: CORE["classify_movement_robust"](seq))

    def test_wobble_across_a_boundary_is_recovered(self):
        self.assertEqual(self.f([2, 3, 2, 3, 4]), ("2-3-4", "Exact_AfterDedupe"))
        self.assertEqual(self.f([1, 3, 6, 3, 6, 7]), ("1-3-6-7", "Exact_AfterDedupe"))
        self.assertEqual(self.f([5, 6, 5, 6, 7]), ("5-6-7", "Exact_AfterDedupe"))

    def test_plain_answers_are_never_changed(self):
        self.assertEqual(self.f([2, 3, 4]), ("2-3-4", "Exact"))
        self.assertEqual(self.f([1, 3, 6]), ("1-3-6-7", "Partial"))
        self.assertEqual(self.f([2, 3]), ("", "Ambiguous"))
        self.assertEqual(self.f([3, 4]), ("2-3-4", "Alias"))          # 1.61.7: the team counts this half path as 2-3-4
        self.assertEqual(self.f([3]), ("", "Insufficient"))

    def test_partial_after_dedupe(self):
        self.assertEqual(self.f([1, 3, 1, 3, 6]), ("1-3-6-7", "Partial_AfterDedupe"))

    def test_real_world_oscillation_that_still_fits_nothing(self):
        # from the old run: 4-3-4-3-4-3-6-1 -> first visits 4,3,6,1 is not a defined movement
        self.assertEqual(self.f([4, 3, 4, 3, 4, 3, 6, 1]), ("", "Unclassified"))

    def test_first_visit_order(self):
        self.assertEqual(CORE["first_visit_order"]([4, 7, 6, 7, 6, 7, 1]), [4, 7, 6, 1])


class MovementAliases(unittest.TestCase):
    """PKT 1.61.0: zone sequences the team assigns to a Movement (SPEC section 3 rule 6)."""
    f = staticmethod(lambda seq, site="t_full": CORE["classify_movement_robust"](seq, site))

    def test_every_alias_of_a_3_leg_junction(self):
        self.assertEqual(self.f([2, 1]), ("2-3-1", "Alias"))
        self.assertEqual(self.f([1, 4]), ("1-3-4", "Alias"))
        self.assertEqual(self.f([1, 3, 2, 7]), ("1-3-6-7", "Alias"))
        self.assertEqual(self.f([5, 4, 3, 1]), ("5-6-3-1", "Alias"))
        self.assertEqual(self.f([2, 3, 1, 3, 4]), ("2-3-4", "Alias"))
        self.assertEqual(self.f([2, 7, 2, 3, 4]), ("2-3-4", "Alias"))

    def test_aliases_added_in_1_61_3(self):
        self.assertEqual(self.f([4, 5, 6, 7]), ("5-6-7", "Alias"))
        self.assertEqual(self.f([5, 4, 5, 6, 7]), ("5-6-7", "Alias"))
        self.assertEqual(self.f([7, 2, 3, 4]), ("2-3-4", "Alias"))
        self.assertEqual(self.f([7, 7, 2, 3, 3, 4]), ("2-3-4", "Alias"))
        self.assertEqual(self.f([4, 5, 6, 7], "t_median"), ("5-6-7", "Alias"))    # 5-6-7 exists with a median island too

    def test_aliases_added_in_1_61_4(self):
        self.assertEqual(self.f([4, 3, 1]), ("5-6-3-1", "Alias"))
        self.assertEqual(self.f([1, 3, 2]), ("1-3-6-7", "Alias"))
        self.assertEqual(self.f([4, 3, 6, 7]), ("5-6-7", "Alias"))
        self.assertEqual(self.f([4, 3, 1], "t_median"), ("", "Unclassified"))      # no 5-6-3-1 across a median island

    def test_aliases_added_in_1_61_5(self):
        self.assertEqual(self.f([4, 1]), ("5-6-3-1", "Alias"))
        self.assertEqual(self.f([5, 6, 7, 2]), ("5-6-7", "Alias"))
        self.assertEqual(self.f([7, 6, 3, 4]), ("2-3-4", "Alias"))
        self.assertEqual(self.f([4, 5, 4, 3, 1]), ("5-6-3-1", "Alias"))
        self.assertEqual(self.f([4, 5, 6, 3, 1]), ("5-6-3-1", "Alias"))

    def test_aliases_added_in_1_61_6(self):
        self.assertEqual(self.f([6, 7]), ("5-6-7", "Alias"))
        self.assertEqual(self.f([5, 6]), ("5-6-7", "Alias"))
        self.assertEqual(self.f([3, 4]), ("2-3-4", "Alias"))
        self.assertEqual(self.f([2, 3]), ("", "Ambiguous"))          # other half paths are not counted

    def test_aliases_added_in_1_61_11(self):
        self.assertEqual(self.f([6, 7, 2]), ("5-6-7", "Alias"))
        self.assertEqual(self.f([2, 1, 3, 4]), ("2-3-4", "Alias"))
        self.assertEqual(self.f([6, 7, 2], "t_median"), ("5-6-7", "Alias"))     # ENG has a median island

    def test_alias_into_zone_8_only_where_the_site_has_it(self):
        self.assertEqual(self.f([5, 8], "x_median"), ("5-6-8", "Alias"))
        self.assertEqual(self.f([5, 8], "t_full"), ("", "Unclassified"))      # no Zone 8 / 5-6-8 at a 3-leg junction

    def test_repeated_zones_are_dropped_before_the_lookup(self):
        self.assertEqual(self.f([2, 2, 1, 1]), ("2-3-1", "Alias"))

    def test_real_movements_are_never_replaced(self):
        self.assertEqual(self.f([2, 3, 1]), ("2-3-1", "Exact"))
        self.assertEqual(self.f([2, 3, 2, 3, 4]), ("2-3-4", "Exact_AfterDedupe"))
        self.assertEqual(self.f([1, 3, 6]), ("1-3-6-7", "Partial"))

    def test_sequences_not_in_the_table_stay_unclassified(self):
        self.assertEqual(self.f([6, 5, 4]), ("", "Unclassified"))
        self.assertEqual(self.f([1, 3, 7]), ("1-3-6-7", "Ends"))       # 1.72.0: first + last zone give the Movement

    def test_the_alias_status_is_not_exact(self):
        # LDP keeps only Movements whose status starts with "Exact": an alias path is not the lane path of its Movement
        self.assertFalse(self.f([2, 3, 1, 3, 4])[1].startswith("Exact"))


class RezoneFromRaw(unittest.TestCase):
    """PKT 1.61.8: zones given again from the trajectory points of Detection_Records (no detection)."""
    zones = {"Zone 1": [(0, 0), (10, 0), (10, 10), (0, 10)], "Zone 3": [(10, 0), (20, 0), (20, 10), (10, 10)],
             "Zone 4": [(20, 0), (30, 0), (30, 10), (20, 10)]}

    def rows(self, track, xs, cls="Car", t0=0.0):
        return [{"frame": str(i + 1), "timestamp": f"{t0 + i * 0.5:.6f}", "track_id": str(track), "class_name": cls,
                 "trajectory_x": str(x), "trajectory_y": "5", "zone": "Zone 9"} for i, x in enumerate(xs)]

    def test_point_in_polygon_counts_the_edge(self):
        f = CORE["point_in_polygon"]
        self.assertTrue(f(5, 5, self.zones["Zone 1"]))
        self.assertTrue(f(10, 5, self.zones["Zone 1"]))          # on the edge, as cv2.pointPolygonTest >= 0
        self.assertFalse(f(11, 5, self.zones["Zone 1"]))

    def test_zones_and_route_come_from_the_new_polygons(self):
        rows = self.rows(7, [5, 6, 15, 16, 25, 26, 40])
        new, ids, zones = CORE["rezone_detection_records"](rows, self.zones)
        self.assertEqual([r["zone"] for r in new], ["Zone 1", "Zone 1", "Zone 3", "Zone 3", "Zone 4", "Zone 4", ""])
        self.assertEqual(ids[0]["zone_sequence"], "Zone 1 > Zone 3 > Zone 4")
        self.assertEqual((ids[0]["first_zone"], ids[0]["last_zone"], ids[0]["zone_transition_count"]), ("Zone 1", "Zone 4", 2))
        self.assertEqual([z["zone"] for z in zones], ["Zone 1", "Zone 3", "Zone 4"])
        self.assertEqual(rows[0]["zone"], "Zone 9")                # the input rows are not changed

    def test_untracked_detections_have_no_route(self):
        new, ids, _ = CORE["rezone_detection_records"](self.rows(-1, [5, 15]) + self.rows(2, [15, 25]), self.zones)
        self.assertEqual([r["track_id"] for r in ids], ["2"])
        self.assertEqual(new[0]["zone"], "Zone 1")                 # the detection still gets its zone


class GapHoldAndIntervals(unittest.TestCase):
    def samples(self, plan, dt=1 / 60):
        """plan = [(n_samples, speed_ms, inside_bool), ...] -> [(t, x, y, inside)]"""
        out, x, i = [], 0.0, 0
        for n, v, inside in plan:
            for _ in range(n):
                out.append((i * dt, x, 0.0, inside))
                x += v * dt
                i += 1
        return out

    def test_moving_through_is_not_a_stop(self):
        r = CORE["find_hold"](self.samples([(60, 4.0, True)]))
        self.assertEqual(r["state"], "Continued")

    def test_stop_then_resume(self):
        r = CORE["find_hold"](self.samples([(10, 4.0, True), (60, 0.0, True), (30, 4.0, True)]))
        self.assertEqual(r["state"], "Stopped_then_Resumed")
        self.assertAlmostEqual(r["stop_start"], 10 / 60, places=6)
        self.assertAlmostEqual(r["resume_time"], 71 / 60, places=6)        # first sample whose step is fast

    def test_stop_then_leaves_the_conflict_zones(self):
        r = CORE["find_hold"](self.samples([(10, 4.0, True), (40, 0.0, True), (5, 4.0, False)]))
        self.assertEqual(r["state"], "Stopped_then_Resumed")
        self.assertAlmostEqual(r["resume_time"], 50 / 60, places=6)

    def test_stopped_until_the_end_is_censored(self):
        r = CORE["find_hold"](self.samples([(10, 4.0, True), (60, 0.0, True)]))
        self.assertEqual(r["state"], "Stopped_Censored")
        self.assertIsNone(r["resume_time"])

    def test_short_pause_is_not_a_stop(self):
        # 0.2 s at rest < 0.30 s minimum
        r = CORE["find_hold"](self.samples([(10, 4.0, True), (12, 0.0, True), (30, 4.0, True)]))
        self.assertEqual(r["state"], "Continued")

    def test_thresholds_are_adjustable(self):
        plan = [(10, 4.0, True), (60, 0.5, True), (30, 4.0, True)]         # crawling at 1.8 km/h
        self.assertEqual(CORE["find_hold"](self.samples(plan), 5.0, 0.3)["state"], "Stopped_then_Resumed")
        self.assertEqual(CORE["find_hold"](self.samples(plan), 1.0, 0.3)["state"], "Continued")
        self.assertEqual(CORE["find_hold"](self.samples([(10, 4.0, True), (12, 0.0, True), (30, 4.0, True)]), 5.0, 0.1)["state"],
                         "Stopped_then_Resumed")

    def test_leaving_without_a_stop(self):
        r = CORE["find_hold"](self.samples([(10, 4.0, True), (5, 4.0, False)]))
        self.assertEqual(r["state"], "Continued")

    def test_gap_intervals(self):
        ev = [(5.0, "3", "Car", "Line 1", ""), (1.0, "1", "Car", "Line 1", ""), (2.0, "2", "Bus", "Line 1", "")]
        g = CORE["build_gap_intervals"](ev)
        self.assertEqual([(x["gap_start"], x["gap_end"], x["id_a"], x["id_b"]) for x in g], [(1.0, 2.0, "1", "2"), (2.0, 5.0, "2", "3")])

    def test_gap_intervals_one_event_per_vehicle_and_no_empty_gap(self):
        ev = [(1.0, "1", "Car", "L", ""), (1.5, "1", "Car", "L", ""), (1.0, "2", "Car", "L", ""), (4.0, "3", "Car", "L", "")]
        g = CORE["build_gap_intervals"](ev)
        self.assertEqual([(x["gap_start"], x["gap_end"]) for x in g], [(1.0, 4.0)])      # 1 and 2 at the same time: no zero gap
        self.assertEqual(CORE["build_gap_intervals"]([(1.0, "1", "Car", "L", "")]), [])

    def test_gap_paths_follow_the_movement_patterns(self):
        for mv, info in CORE["GAP_PATHS"].items():
            seq = CORE["MOVEMENT_PATTERNS"][mv]["sequence"]
            self.assertEqual(info["wait"], (seq[0],))
            self.assertEqual(info["target"], seq[-1])
            self.assertEqual(set(info["middle"]), set(seq[1:-1]))
        self.assertEqual(set(CORE["GAP_REFERENCE_ZONE"]), set(PATTERNS))      # every Movement (2-3-1 and the Movements that are no subject: Headway only)


def _source_dict(name):
    """A dict that PKStudio.py defines after the CORE part (not loaded here): read from the source and evaluated."""
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "PKStudio.py"), encoding="utf-8").read()
    i = src.index(chr(10) + name + " = {") + 1
    j = src.index(chr(10) + "}", i) + 2
    ns = {}
    exec(src[i:j], ns)
    return ns[name]


def _after_core(line, name):
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "PKStudio.py"), encoding="utf-8").read()
    assert line in src
    ns = {}
    exec(line, ns)
    return ns[name]


class FrameOrTime(unittest.TestCase):
    """A frame box takes a frame number or a time (1.60.13)."""
    f = staticmethod(lambda t, fps=30.0, total=0: CORE["frame_from_text"](t, fps, total))

    def test_a_number_is_the_frame(self):
        self.assertEqual(self.f("45"), 45)
        self.assertEqual(self.f(" 7 "), 7)
        self.assertEqual(self.f("0"), 0)                                       # frames count from 0: frame 0 is at 0:00.0

    def test_a_time_is_the_frame_at_that_time(self):
        self.assertEqual(self.f("0:03"), 90)                                   # 3.0 s at 30 fps: frame 90 (frame N is at N/fps)
        self.assertEqual(self.f("3.0"), 90)
        self.assertEqual(self.f("12.5"), 375)
        self.assertEqual(self.f("12.5s"), 375)
        self.assertEqual(self.f("1:05.5"), 1965)
        self.assertEqual(self.f("1:02:03", 10.0), 37230)
        self.assertEqual(self.f("0:00"), 0)

    def test_kept_inside_the_video(self):
        self.assertEqual(self.f("10:00", 30.0, 150), 149)
        self.assertEqual(self.f("400", 30.0, 150), 149)

    def test_nothing_or_nonsense(self):
        self.assertIsNone(self.f(""))
        self.assertIsNone(self.f(None))
        self.assertIsNone(self.f("abc"))
        self.assertIsNone(self.f("1:75"))
        self.assertIsNone(self.f("0:03", 0))                                   # a time needs the fps


class Paths(unittest.TestCase):
    """Where a dialog opens and where the clips come from (1.59.5)."""

    def test_a_dialog_opens_where_there_is_a_folder(self):
        import tempfile
        d = tempfile.mkdtemp()
        sub = os.path.join(d, "a", "b")
        os.makedirs(sub)
        f = CORE["nearest_existing_dir"]
        self.assertEqual(f(sub), os.path.normpath(sub))
        self.assertEqual(f(os.path.join(sub, "gone", "deeper")), os.path.normpath(sub))        # a folder that is not there: the nearest one that is
        self.assertEqual(f(""), "")
        self.assertEqual(f(None), "")
        self.assertEqual(f(os.path.join(sub, "file.json")), os.path.normpath(sub))             # a file that is not there: its folder
        self.assertEqual(f("Q:/no/such/disk/x", reachable=lambda p: False), "")                # nothing can be reached: nothing (the dialog uses its own start)

    def test_the_source_of_the_clips(self):
        t = CORE["clips_source_text"]
        n = os.path.normpath
        self.assertEqual(t([]), "")
        one = t(["F:/Project/2026_08_29/a.mp4", "F:/Project/2026_08_29/b.mp4"])
        self.assertIn(n("F:/Project/2026_08_29"), one)
        self.assertIn("2 clips", one)
        self.assertIn("disk F:", one)
        two = t(["F:/P/day1/a.mp4", "F:/P/day2/b.mp4", "D:/X/c.mp4"])
        self.assertIn(n("F:/P"), two)
        self.assertIn(n("D:/X"), two)
        self.assertIn("|", two)                                                               # one part for each disk


class SiteTypes(unittest.TestCase):
    """1.59.0: the site type says which zones and Movements a site has (3-leg small / 3-leg full / 4-leg / 4-leg with a median island)."""
    sites = CORE["SITE_TYPES"]

    def test_the_four_types(self):
        self.assertEqual(set(self.sites), {"t_small", "t_full", "t_median", "x_open", "x_median"})
        self.assertEqual(CORE["SITE_TYPE_DEFAULT"], "t_full")                   # what every run before 1.59.0 was
        self.assertEqual(self.sites["t_small"]["zones"], (1, 2, 3, 4))
        self.assertEqual(self.sites["t_full"]["zones"], tuple(range(1, 8)))
        self.assertEqual(self.sites["x_open"]["zones"], tuple(range(1, 9)))
        self.assertEqual(self.sites["x_median"]["zones"], tuple(range(1, 9)))
        self.assertEqual(_after_core("ZONE_IDS = list(range(1, 9))", "ZONE_IDS"), list(range(1, 9)))

    def test_choice_to_type(self):
        k = CORE["site_key"]
        self.assertEqual((k("3small"), k("3full"), k("4"), k("4", True), k("")), ("t_small", "t_full", "x_open", "x_median", "t_full"))
        self.assertEqual(k("3full", True), "t_median")                         # a two-way 3-leg junction with a physical median island
        self.assertEqual(k("3small", True), "t_small")                          # (a one-way 3-leg junction has no island to tick)
        self.assertEqual(k("x_median"), "x_median")

    def test_the_movements_of_each_type(self):
        m = CORE["site_movements"]
        self.assertEqual(set(m("t_small")), {"1-3-4", "2-3-1", "2-3-4"})
        self.assertEqual(set(m("x_open")), set(PATTERNS))
        # with a median island: two 3-leg junctions (Zone 1-4 and Zone 5-8, the second the mirror of the first); nothing that crosses the median
        self.assertEqual(set(m("x_median")), {"2-3-4", "2-3-1", "1-3-4", "5-6-7", "5-6-8", "8-6-7"})
        for crossing in ("1-3-6-7", "1-3-6-8", "8-6-3-4", "8-6-3-1", "5-6-3-1"):
            self.assertNotIn(crossing, m("x_median"))

    def test_a_3_leg_junction_with_a_median_island(self):
        # 1.61.2: the traffic of Zone 5-6-7 can only go straight on; no turn crosses the island
        self.assertEqual(self.sites["t_median"]["zones"], tuple(range(1, 8)))
        self.assertEqual(set(CORE["site_movements"]("t_median")), {"1-3-4", "2-3-1", "2-3-4", "5-6-7"})
        for crossing in ("1-3-6-7", "5-6-3-1"):
            self.assertNotIn(crossing, CORE["site_movements"]("t_median"))
        self.assertEqual(CORE["site_gap_conflicts"]("t_median"), {"1-3-4": ["2-3-4"]})
        self.assertEqual(classify((5, 6, 3, 1), "t_median"), ("", "Unclassified"))          # a turn across the island is not one of its Movements
        self.assertEqual(classify((5, 6, 7), "t_median"), ("5-6-7", "Exact"))
        self.assertEqual(classify((6, 3), "t_median")[1], "Unclassified")
        self.assertEqual(classify((1, 3), "t_median"), ("1-3-4", "Partial"))                 # (with no 1-3-6-7 a fragment 1-3 is the left turn only)

    def test_the_second_junction_mirrors_the_first(self):
        mirror = {1: 8, 2: 5, 3: 6, 4: 7, 5: 2, 6: 3, 7: 4, 8: 1}
        for mv in ("2-3-4", "2-3-1", "1-3-4"):
            mirrored = "-".join(str(mirror[int(z)]) for z in mv.split("-"))
            self.assertIn(mirrored, CORE["site_movements"]("x_median"), mv)
        self.assertEqual(CORE["site_gap_conflicts"]("x_median"), {"1-3-4": ["2-3-4"], "8-6-7": ["5-6-7"]})

    def test_the_3_leg_junction_classifies_as_before(self):
        for seq, want in (((1, 3, 4), ("1-3-4", "Exact")), ((5, 6, 3, 1), ("5-6-3-1", "Exact")), ((6, 3), ("5-6-3-1", "Partial")), ((1, 3, 6), ("1-3-6-7", "Partial"))):
            self.assertEqual(classify(seq), want)                               # (the default type: not one Movement of the 4-leg junction is looked at)
        self.assertEqual(classify((8, 6, 7)), ("", "Unclassified"))

    def test_a_fragment_that_fits_one_movement_only_in_a_smaller_site(self):
        self.assertEqual(classify((3, 1), "t_small"), ("2-3-1", "Partial"))     # (in the 3-leg junction with 7 zones 5-6-3-1 fits it too: ambiguous)
        self.assertEqual(classify((3, 1), "t_full")[1], "Ambiguous")

    def test_the_4_leg_junction_recognises_zone_8(self):
        for seq, want in (((8, 6, 7), "8-6-7"), ((5, 6, 8), "5-6-8"), ((8, 6, 3, 4), "8-6-3-4"), ((1, 3, 6, 8), "1-3-6-8"), ((8, 6, 3, 1), "8-6-3-1")):
            self.assertEqual(classify(seq, "x_open"), (want, "Exact"))
        self.assertEqual(classify((8, 6, 3, 4), "x_median"), ("", "Unclassified"))   # it crosses the median: not analysed
        self.assertEqual(classify((8, 6, 7), "x_median"), ("8-6-7", "Exact"))

    def test_who_waits_for_whom_in_the_4_leg_junction(self):
        c = CORE["site_gap_conflicts"]("x_open")
        self.assertEqual(c["8-6-7"], ["5-6-7"])
        self.assertEqual(set(c["8-6-3-4"]), {"5-6-7", "2-3-4", "2-3-1"})
        self.assertEqual(set(c["1-3-6-8"]), {"2-3-4", "5-6-7", "8-6-3-1"})
        self.assertEqual(set(c["8-6-3-1"]), {"2-3-4", "5-6-7", "1-3-6-8"})
        old = CORE["site_gap_conflicts"]("t_full")
        self.assertEqual(old, {"1-3-4": ["2-3-4"], "1-3-6-7": ["2-3-4", "5-6-7", "5-6-3-1"], "5-6-3-1": ["2-3-4", "1-3-6-7"]})
        self.assertEqual(CORE["site_gap_conflicts"]("t_small"), {"1-3-4": ["2-3-4"]})

    def test_every_stream_a_subject_waits_for_is_a_movement_of_the_site_and_has_an_edge(self):
        for site in self.sites:
            ids = set(CORE["site_movements"](site))
            for subject, streams in CORE["site_gap_conflicts"](site).items():
                self.assertIn(subject, ids)
                self.assertIn(subject, CORE["GAP_PATHS"])
                for st in streams:
                    self.assertIn(st, ids, (site, subject, st))
                    self.assertIn(st, CORE["ZONE_EDGE_DEFAULT"])
                    self.assertIn(st, CORE["GAP_REFERENCE_ZONE"])

    def test_the_stage_conflicts_of_a_subject_are_streams_it_waits_for(self):
        stage_conflicts = _source_dict("GAP_STAGE_CONFLICTS")
        for subject, stages in stage_conflicts.items():
            waits = set(CORE["site_gap_conflicts"]("x_open")[subject])
            for zone, streams in stages.items():
                self.assertIn(zone, CORE["GAP_PATHS"][subject]["middle"], (subject, zone))
                self.assertTrue(set(streams) <= waits, (subject, zone, streams))


class ExcelSafe(unittest.TestCase):
    f = staticmethod(lambda v: CORE["excel_safe_value"](v))

    def test_movements_and_sequences_get_arrows(self):
        self.assertEqual(self.f("2-3-4"), "2\u21923\u21924")
        self.assertEqual(self.f("1-3-6-7"), "1\u21923\u21926\u21927")
        self.assertEqual(self.f("5-6"), "5\u21926")

    def test_other_values_are_untouched(self):
        for v in ("Zone 3", "Movement 2-3-4", "-1.5", "0.016666", "", "8", "Line 1", "2024-01-05", 7, None, 3.5):
            self.assertEqual(self.f(v), v)


class SpeedOutlier(unittest.TestCase):
    f = staticmethod(lambda v, m: CORE["is_speed_outlier"](v, m))

    def test_flagging(self):
        self.assertTrue(self.f(99.2, 80))
        self.assertFalse(self.f(80, 80))
        self.assertFalse(self.f(22, 80))

    def test_zero_or_none_turns_check_off(self):
        self.assertFalse(self.f(300, 0))
        self.assertFalse(self.f(300, None))


class TimeWindow(unittest.TestCase):
    P = staticmethod(lambda s: CORE["parse_clock_time"](s))
    W = staticmethod(lambda a, b, fps, n: CORE["window_frames"](a, b, fps, n))
    F = staticmethod(lambda s: CORE["format_clock_time"](s))

    def test_parse_accepts_seconds_and_clock_forms(self):
        self.assertIsNone(self.P(""))
        self.assertIsNone(self.P("  "))
        self.assertEqual(self.P("75"), 75.0)
        self.assertEqual(self.P("75.5"), 75.5)
        self.assertEqual(self.P("1:15"), 75.0)
        self.assertEqual(self.P("01:15.5"), 75.5)
        self.assertEqual(self.P("1:02:03"), 3723.0)

    def test_parse_rejects_bad_input(self):
        for bad in ("abc", "-5", "1:75", "1:2:3:4", "nan", "inf", "1::2"):
            with self.assertRaises(ValueError, msg=bad):
                self.P(bad)

    def test_format_round_trips(self):
        for s in (0.0, 5.5, 75.0, 75.5, 3723.0):
            self.assertAlmostEqual(self.P(self.F(s)), s, places=1)
        self.assertEqual(self.F(75.5), "1:15.5")
        self.assertEqual(self.F(3723.0), "1:02:03.0")

    def test_window_frames_use_time_zero_for_frame_1(self):
        # 60 fps: frame N is at (N-1)/60 s. From 1.0 s = frame 61; to 2.0 s = frame 121 (inclusive)
        self.assertEqual(self.W(1.0, 2.0, 60.0, 3600), (61, 121))
        self.assertEqual(self.W(None, None, 60.0, 3600), (1, 3600))
        self.assertEqual(self.W(0.0, 0.0, 30.0, 100), (1, 1))

    def test_window_between_frames_rounds_inwards(self):
        # 30 fps frame times 0, 0.0333, 0.0667...; start 0.04 -> next frame (3), end 0.05 -> last frame at or before (2)
        self.assertEqual(self.W(0.04, 0.2, 30.0, 100), (3, 7))

    def test_window_end_clipped_to_video(self):
        self.assertEqual(self.W(1.0, 999.0, 60.0, 600), (61, 600))

    def test_window_errors(self):
        with self.assertRaises(ValueError):
            self.W(5.0, 3.0, 30.0, 1000)           # end before start
        with self.assertRaises(ValueError):
            self.W(100.0, None, 30.0, 300)         # starts after the video ends

    def test_unknown_length(self):
        self.assertEqual(self.W(1.0, None, 30.0, 0), (31, None))
        self.assertEqual(self.W(None, 2.0, 30.0, 0), (1, 61))


class ZoneCalibration(unittest.TestCase):
    H = staticmethod(lambda s, d: CORE["homography_from_points"](s, d))
    A = staticmethod(lambda h, p: CORE["apply_homography"](h, p))
    Z = staticmethod(lambda s, l, b: CORE["zone_metric_transform"](s, l, b))
    P = staticmethod(lambda t, p: CORE["zone_metric_points"](t, p))

    def test_homography_maps_the_four_points_exactly(self):
        src = [(10, 10), (410, 30), (380, 250), (0, 220)]
        dst = [(0, 0), (8, 0), (8, 4), (0, 4)]
        out = self.A(self.H(src, dst), src)
        for o, d in zip(out, dst):
            self.assertAlmostEqual(o[0], d[0], places=6)
            self.assertAlmostEqual(o[1], d[1], places=6)

    def test_zone_transform_gives_true_scale_and_keeps_the_common_frame(self):
        import math as _m
        quad = [(0, 0), (200, 0), (200, 100), (0, 100)]          # 200 x 100 px = 4 m x 2 m  ->  50 px/m
        ang = _m.radians(30)
        rot = lambda x, y: (x * _m.cos(ang) - y * _m.sin(ang) + 7.0, x * _m.sin(ang) + y * _m.cos(ang) - 3.0)
        base = [rot(0, 0), rot(4, 0), rot(4, 2), rot(0, 2)]       # where the base calibration puts the same corners
        t = self.Z(quad, [4, 2, 4, 2], base)
        self.assertLess(t["rms"], 1e-9)
        m = self.P(t, [(0, 0), (100, 50), (200, 100)])
        for got, want in zip(m, (rot(0, 0), rot(2, 1), rot(4, 2))):
            self.assertAlmostEqual(got[0], want[0], places=6)
            self.assertAlmostEqual(got[1], want[1], places=6)
        # 100 px along the long side = 2 m, in the common frame
        d = float(((m[1] - m[0]) ** 2).sum() ** 0.5)
        self.assertAlmostEqual(d, ((2 * 1) ** 2 + (1 * 1) ** 2) ** 0.5, places=6)

    def test_zone_scale_replaces_a_wrong_base_scale(self):
        quad = [(0, 0), (200, 0), (200, 100), (0, 100)]
        wrong_base = [(0, 0), (2, 0), (2, 1), (0, 1)]             # base thinks the quad is only 2 m x 1 m (100 px/m)
        t = self.Z(quad, [4, 2, 4, 2], wrong_base)               # but its sides were measured: 4 m x 2 m
        self.assertGreater(t["rms"], 0.3)                         # the disagreement is reported
        m = self.P(t, [(0, 50), (200, 50)])
        self.assertAlmostEqual(float(((m[1] - m[0]) ** 2).sum() ** 0.5), 4.0, places=6)    # speed uses the measured scale


class ShortDuplicateTracks(unittest.TestCase):
    F = staticmethod(lambda fb, ln: CORE["find_duplicate_tracks"](fb, ln))
    BOX = (100, 100, 200, 300)

    def test_a_short_blip_on_the_same_vehicle_is_a_duplicate(self):
        # real vehicle 1 for 60 frames; a 3-frame "Van" box (ID 9) sits on top of it in all 3 of its frames
        fb = {f: [(1, self.BOX)] for f in range(60)}
        for f in (20, 21, 22):
            fb[f].append((9, (101, 101, 201, 301)))
        out = self.F(fb, {1: 60, 9: 3})
        self.assertEqual(set(out), {9})
        self.assertEqual(out[9]["keep"], 1)
        self.assertEqual(out[9]["frames"], {20, 21, 22})

    def test_a_one_frame_blip_is_a_duplicate_too(self):
        fb = {f: [(1, self.BOX)] for f in range(30)}
        fb[5].append((7, self.BOX))
        self.assertEqual(set(self.F(fb, {1: 30, 7: 1})), {7})

    def test_a_short_track_that_only_partly_overlaps_is_kept(self):
        # 5 frames long, only 2 of them on top of vehicle 1 (40 %): another vehicle that happens to cross -> not a duplicate
        fb = {f: [(1, self.BOX)] for f in range(40)}
        for f in (10, 11):
            fb[f].append((8, self.BOX))
        for f in (12, 13, 14):
            fb[f].append((8, (300, 100, 400, 300)))
        self.assertEqual(self.F(fb, {1: 40, 8: 5}), {})

    def test_a_short_track_beside_another_vehicle_is_kept(self):
        fb = {f: [(1, self.BOX), (6, (210, 100, 310, 300))] for f in range(4)}      # side by side, no overlap
        self.assertEqual(self.F(fb, {1: 4, 6: 4}), {})

    def test_the_original_rule_for_long_tracks_is_unchanged(self):
        fb = {f: [(1, self.BOX), (2, self.BOX)] for f in range(12)}
        out = self.F(fb, {1: 50, 2: 12})
        self.assertEqual(set(out), {2})
        fb = {f: [(1, self.BOX), (2, self.BOX)] for f in range(9)}                   # 9 shared frames of a long track ...
        fb.update({f: [(1, self.BOX), (2, (400, 100, 500, 300))] for f in range(9, 40)})   # ... while both are seen apart in 31 more: kept
        self.assertEqual(self.F(fb, {1: 50, 2: 40}), {})
        # (1.69: when the two boxes overlap in most frames where BOTH are seen they are one vehicle - see DuplicateSameVehicle)


class TopviewTests(unittest.TestCase):
    def test_canvas_covers_the_points_and_is_even(self):
        cv = CORE["topview_canvas"]([(0, 0), (40, 0), (40, 20), (0, 20)] * 30, max_px=1000, margin_m=2.0)
        self.assertEqual(cv["w"] % 2, 0)
        self.assertEqual(cv["h"] % 2, 0)
        px = CORE["topview_px"](cv, [(0, 0), (40, 20)])
        self.assertTrue((px >= 0).all())
        self.assertLessEqual(px[:, 0].max(), cv["w"])
        self.assertLessEqual(px[:, 1].max(), cv["h"])
        self.assertAlmostEqual(cv["scale"] * (40 + 4), 1000, delta=2)       # the long side fills max_px

    def test_canvas_takes_the_shape_of_the_video(self):
        pts = [(0, 0), (20, 0), (20, 40), (0, 40)] * 30                    # a tall area
        cv = CORE["topview_canvas"](pts, max_px=1280, margin_m=2.0, aspect=16 / 9)
        self.assertAlmostEqual(cv["w"] / cv["h"], 16 / 9, delta=0.02)      # but a landscape picture, like the video
        px = CORE["topview_px"](cv, [(0, 0), (20, 40)])
        self.assertTrue((px >= 0).all() and px[:, 0].max() <= cv["w"] and px[:, 1].max() <= cv["h"])

    def test_canvas_ignores_a_far_outlier(self):
        pts = [(x * 0.1, 0.0) for x in range(400)] + [(5000.0, 0.0)]
        cv = CORE["topview_canvas"](pts, max_px=1000)
        self.assertGreater(cv["scale"], 10)                                 # not squeezed to fit the outlier

    def test_rect_follows_the_heading(self):
        r = CORE["oriented_rect"]((10, 5), (1.0, 0.0), 4.0, 2.0)
        self.assertAlmostEqual(r[:, 0].max() - r[:, 0].min(), 4.0)
        self.assertAlmostEqual(r[:, 1].max() - r[:, 1].min(), 2.0)
        u = (math.sqrt(0.5), math.sqrt(0.5))
        d = CORE["oriented_rect"]((0, 0), u, 4.0, 2.0)
        side = np_dist = ((d[0] - d[1]) ** 2).sum() ** 0.5
        self.assertAlmostEqual(side, 2.0)                                   # first edge = the width
        self.assertAlmostEqual(((d[1] - d[2]) ** 2).sum() ** 0.5, 4.0)      # second edge = the length
        self.assertTrue(CORE["oriented_rect"]((0, 0), None, 3.0, 1.0).shape == (4, 2))


class OutsideZonePlanTests(unittest.TestCase):
    P = staticmethod(lambda mode, inside, avail=True: CORE["outside_zone_plan"](mode, inside, avail))

    def test_inside_a_zone_is_always_drawn_in_full(self):
        for mode in ("dot", "hide", "show", "anything"):
            self.assertEqual(self.P(mode, True), {"point": True, "object": True})

    def test_no_zone_drawn_means_everything_is_drawn(self):
        for mode in ("dot", "hide", "show"):
            self.assertEqual(self.P(mode, False, False), {"point": True, "object": True})

    def test_outside_every_zone(self):
        self.assertEqual(self.P("dot", False), {"point": True, "object": False})           # the old behaviour: only the point
        self.assertEqual(self.P("hide", False), {"point": False, "object": False})
        self.assertEqual(self.P("show", False), {"point": True, "object": True})
        self.assertEqual(self.P("unknown", False), {"point": True, "object": False})        # an unreadable setting = the old behaviour


class AlignTests(unittest.TestCase):
    """Align: pairs of points (video pixels -> drone pixels), kinds as in a GIS georeferencer."""
    SIZE = (1920, 1080)

    @staticmethod
    def grid(n_x=4, n_y=3):
        xs, ys = np.linspace(200, 1700, n_x), np.linspace(250, 900, n_y)
        return np.array([(a, b) for a in xs for b in ys], dtype=float)

    def project(self, pts):
        h = CORE["homography_from_points"]([(0, 0), (1920, 0), (1920, 1080), (0, 1080)], [(300, 200), (1500, 260), (1700, 900), (150, 800)])
        return CORE["apply_homography"](h, pts)

    def distort(self, pts, k1):
        """Straightened -> as a lens with the radial trend k1 records them (Newton on the radius)."""
        c = np.array([960.0, 540.0])
        x = (np.asarray(pts, float) - c) / 960.0
        ru = np.sqrt((x ** 2).sum(1))
        rd = ru.copy()
        for _ in range(60):
            rd = np.maximum(rd - (rd * (1 + k1 * rd ** 2) - ru) / (1 + 3 * k1 * rd ** 2), 0)
        sc = np.where(ru > 1e-12, rd / np.where(ru > 1e-12, ru, 1.0), 1.0)
        return x * sc[:, None] * 960.0 + c

    def test_helmert_affine_projective_are_exact_on_their_own_kind(self):
        src = self.grid()
        th = 0.3
        sim = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]]) * 0.8
        for kind, dst in (("helmert", src @ sim.T + [40, -25]),
                          ("affine", src @ np.array([[0.9, 0.2], [-0.1, 1.1]]).T + [5, 9]),
                          ("projective", self.project(src))):
            rep = CORE["transform_report"](kind, src, dst, self.SIZE)
            self.assertNotIn("error", rep, kind)
            self.assertLess(rep["rms"], 1e-3, kind)
            self.assertLess(rep["loo_rms"], 1e-2, kind)

    def test_a_projective_cannot_follow_a_bent_picture_but_poly_tps_and_lens_can(self):
        src = self.grid(5, 4)
        dst = self.project(self.distort(src, 0.25))                       # camera tilt AND a barrel lens
        rms = {k: CORE["transform_report"](k, src, dst, self.SIZE) for k in ("projective", "lens", "poly3", "tps")}
        self.assertGreater(rms["projective"]["rms"], 2.0)
        self.assertLess(rms["lens"]["rms"], 0.5 * rms["projective"]["rms"])
        self.assertLess(rms["tps"]["rms"], 0.5)                           # exact at the pairs (rubber sheet)
        self.assertGreater(rms["tps"]["loo_rms"], rms["tps"]["rms"])      # but the honest accuracy (leave one out) is worse
        self.assertLess(rms["lens"]["loo_rms"], rms["projective"]["loo_rms"])

    def test_too_few_pairs_say_so(self):
        src = self.grid(2, 2)
        self.assertIn("error", CORE["fit_transform"]("poly2", src, src, self.SIZE))
        self.assertIn("error", CORE["fit_transform"]("projective", src[:3], src[:3], self.SIZE))
        rep = CORE["transform_report"]("projective", src, self.project(src), self.SIZE)
        self.assertIsNone(rep["loo_rms"])                                  # 4 pairs for 4 needed: no leave-one-out

    def test_align_to_metres_scale_rotation_origin(self):
        src = self.grid()
        dst = src * 0.5 + [100, 50]                                       # a scaled copy
        data = {"pairs": [{"s": list(s_), "d": list(d_)} for s_, d_ in zip(src, dst)], "kind": "affine", "scale": 0.1, "rot_deg": 0.0,
                "origin": list(dst[0]), "video_size": list(self.SIZE)}
        cfg = CORE["align_build"](data)
        self.assertNotIn("error", cfg)
        m = CORE["align_apply"](cfg, src)
        self.assertAlmostEqual(m[0, 0], 0.0, delta=1e-6)                                   # the origin is the first pair
        self.assertAlmostEqual(float(np.hypot(*(m[1] - m[0]))), float(np.hypot(*((src[1] - src[0]) * 0.5))) * 0.1, delta=1e-6)
        data["rot_deg"] = 90.0                                                              # the road runs down the drone picture: turn it horizontal
        m90 = CORE["align_apply"](CORE["align_build"](data), src)
        self.assertAlmostEqual(float(np.hypot(*(m90[1] - m90[0]))), float(np.hypot(*(m[1] - m[0]))), delta=1e-6)
        self.assertAlmostEqual(m90[1, 0], m[1, 1], delta=1e-6)
        self.assertIn("error", CORE["align_build"](dict(data, scale=0)))


class ZoneEditCoreTests(unittest.TestCase):
    SIZE = (1920, 1080)

    def cfg(self, kind="lens"):
        rng = np.random.default_rng(2)
        gx, gy = np.linspace(2, 50, 5), np.linspace(2, 16, 4)
        ground = np.array([(a, b) for a in gx for b in gy])
        h = CORE["homography_from_points"]([(0, 0), (60, 0), (60, 20), (0, 20)], [(150, 500), (1800, 420), (1900, 900), (60, 950)])
        video = CORE["apply_homography"](h, ground)
        data = {"pairs": [{"s": list(v), "d": list(g * 20.0 + [100, 60])} for v, g in zip(video, ground)], "kind": kind, "scale": 0.05, "rot_deg": 0.0,
                "video_size": list(self.SIZE), "origin": [100.0, 60.0]}
        return CORE["align_build"](data), h

    def test_a_transformation_can_be_inverted(self):
        cfg, h = self.cfg("lens")
        video = CORE["apply_homography"](h, np.array([[12.0, 5.0], [33.0, 9.0], [47.0, 15.0]]))
        plane = CORE["align_apply"](cfg, video)
        back = CORE["align_plane_to_video"](cfg, plane, video + [25.0, -18.0])               # start the iteration away from the answer
        self.assertLess(np.abs(back - video).max(), 0.02)
        cfg90, _ = self.cfg("projective")
        cfg90["rot_deg"] = 90.0
        pl = CORE["align_apply"](cfg90, video)
        self.assertLess(np.abs(CORE["align_plane_to_video"](cfg90, pl, video) - video).max(), 0.02)

    def test_cross_road_edges_become_vertical_and_shared_corners_stay_shared(self):
        # two neighbouring zones, their cross edges lean; the corner chamfer (45 degrees) is left alone
        z2 = np.array([[0.0, 0.0], [5.0, 0.0], [5.6, 4.0], [0.4, 4.0]])
        z3 = np.array([[5.0, 0.0], [10.0, 0.0], [10.5, 4.0], [5.6, 4.0]])               # shares the edge (5,0)-(5.6,4) with zone 2
        chamfer = np.array([[10.0, 0.0], [12.0, 2.0], [10.5, 4.0]])
        out, rep = CORE["perpendicularize_zones"]({"Zone 2": z2, "Zone 3": z3, "Zone 4": chamfer})
        a = out["Zone 2"]
        self.assertAlmostEqual(a[1][0], a[2][0], places=9)                                    # the shared cross edge is vertical
        self.assertAlmostEqual(a[0][0], a[3][0], places=9)
        b = out["Zone 3"]
        self.assertTrue(np.allclose(a[1], b[0]) and np.allclose(a[2], b[3]))                  # still the same corners
        self.assertAlmostEqual(b[1][0], b[2][0], places=9)
        self.assertTrue(np.allclose(out["Zone 4"][1], [12.0, 2.0]))                           # the 45-degree chamfer end is not forced
        self.assertGreater(rep["moved_max_m"], 0.0)
        out2, _ = CORE["perpendicularize_zones"](out)
        self.assertTrue(all(np.allclose(out[k], out2[k]) for k in out))                       # doing it twice changes nothing

    def test_along_road_edges_can_be_levelled_too(self):
        z = np.array([[0.0, 0.0], [10.0, 0.3], [10.0, 4.0], [0.0, 4.2]])
        out, _ = CORE["perpendicularize_zones"]({"Zone 1": z}, horizontal_too=True)
        a = out["Zone 1"]
        self.assertAlmostEqual(a[0][1], a[1][1], places=9)
        self.assertAlmostEqual(a[2][1], a[3][1], places=9)

    def test_cross_edges_square_to_the_median_keep_the_picked_pins(self):
        # a road along x; median y = 0 (rotated a little); the side 2-3-4 above (edge y = 3.5 + 0.1 x), 7-6-5 below (y = -3.5)
        # median pins m0..m3 at x = 0, 5, 12, 17; the outer corners lean (cross edges not square)
        th = math.radians(20.0)
        R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
        up = lambda x: 3.5 + 0.1 * x
        raw = {"m0": (0, 0), "m1": (5, 0), "m2": (12, 0), "m3": (17, 0),
               "a0": (-1.0, up(-1.0)), "a1": (6.2, up(6.2)), "a2": (11.0, up(11.0)), "a3": (18.5, up(18.5)),
               "b0": (0.8, -3.5), "b1": (4.0, -3.5), "b2": (13.1, -3.5), "b3": (16.2, -3.5)}
        pos = {k: R @ np.array(v, dtype=float) for k, v in raw.items()}
        zones = {"Zone 2": ["m0", "m1", "a1", "a0"], "Zone 3": ["m1", "m2", "a2", "a1"], "Zone 4": ["m2", "m3", "a3", "a2"],
                 "Zone 7": ["m0", "b0", "b1", "m1"], "Zone 6": ["m1", "b1", "b2", "m2"], "Zone 5": ["m2", "b2", "b3", "m3"]}
        new, rep = CORE["square_to_median"](pos, zones, None)
        self.assertEqual(rep["anchors"], 4)
        self.assertEqual(rep["moved"], 8)
        self.assertFalse(any(k.startswith("m") for k in new))                                  # the median pins stay
        back = {k: R.T @ np.asarray(v) for k, v in new.items()}
        for i in range(4):
            self.assertAlmostEqual(back[f"a{i}"][0], raw[f"m{i}"][0], places=6)               # one straight line across both directions,
            self.assertAlmostEqual(back[f"b{i}"][0], raw[f"m{i}"][0], places=6)               # square to the median
            self.assertAlmostEqual(back[f"a{i}"][1], up(raw[f"m{i}"][0]), places=6)           # the outer corner stays on its road edge
            self.assertAlmostEqual(back[f"b{i}"][1], -3.5, places=6)
        only, rep1 = CORE["square_to_median"](pos, zones, {"m1"})                               # one picked median pin: only its cross edges
        self.assertEqual(set(only), {"a1", "b1"})
        _, rep1b = CORE["square_to_median"](pos, zones, {"a0"})                                 # one pin that is not on the median: nothing to square
        self.assertEqual(rep1b["not_on_median"], ["a0"])
        # two pins or more picked: the line through them is the reference, whatever its shape (a bent line is not straightened)
        bent = dict(pos)
        bent["m1"] = R @ np.array([5.0, 1.0])                                                    # the median bends at m1
        new_b, rep_b = CORE["square_to_median"](bent, zones, {"m0", "m1", "m2"})
        self.assertEqual(rep_b["anchors"], 3)
        self.assertFalse(any(k in new_b for k in ("m0", "m1", "m2")))
        tb = bent["m2"] - bent["m0"]; tb = tb / np.hypot(*tb)                                    # the tangent at m1 = the chord m0 -> m2
        self.assertAlmostEqual(float((np.asarray(new_b["a1"]) - bent["m1"]) @ tb), 0.0, places=6)
        self.assertAlmostEqual(float((np.asarray(new_b["b1"]) - bent["m1"]) @ tb), 0.0, places=6)
        _, rep2 = CORE["square_to_median"](pos, {"Zone 2": zones["Zone 2"]}, None)             # no facing zones: no median
        self.assertEqual(rep2["error"], "median")


class PathCrossingTimes(unittest.TestCase):
    """PET uses the crossing of two paths and the time each vehicle is at it (point only, no radius)."""

    def test_perpendicular_crossing_point_and_pass_times(self):
        # A along +x at y = 0, 10 m/s, samples every 0.1 s, passes (15, 0) at t = 1.5 s
        ta = np.arange(0.0, 3.0001, 0.1)
        A = np.stack([10.0 * ta, np.zeros_like(ta)], axis=1)
        # B along +y at x = 15, 5 m/s, passes (15, 0) at t = 3.1 s; samples every 0.1 s from t = 2.0 (y = -5.5) to 4.0
        tb = np.arange(2.0, 4.0001, 0.1)
        B = np.stack([np.full_like(tb, 15.0), 5.0 * (tb - 3.1)], axis=1)
        cr = CORE["path_crossing"](A, B)
        self.assertIsNotNone(cr)
        self.assertAlmostEqual(cr["ip"][0], 15.0, places=6)
        self.assertAlmostEqual(cr["ip"][1], 0.0, places=6)
        t_a = CORE["path_pass_time"](ta, cr["seg_a"])
        t_b = CORE["path_pass_time"](tb, cr["seg_b"])
        self.assertAlmostEqual(t_a, 1.5, places=6)
        self.assertAlmostEqual(t_b, 3.1, places=6)
        self.assertAlmostEqual(t_b - t_a, 1.6, places=6)                                   # PET of the pair

    def test_time_is_interpolated_between_samples(self):
        # crossing at (5, 0) lies between the samples at x = 4 (t = 0.4) and x = 6 (t = 0.6) of A -> exactly 0.5 s
        ta = np.array([0.0, 0.2, 0.4, 0.6, 0.8])
        A = np.stack([ta * 10.0, np.zeros(5)], axis=1)
        tb = np.array([1.0, 2.0])
        B = np.array([[5.0, -3.0], [5.0, 3.0]])
        cr = CORE["path_crossing"](A, B)
        self.assertAlmostEqual(CORE["path_pass_time"](ta, cr["seg_a"]), 0.5, places=6)
        self.assertAlmostEqual(CORE["path_pass_time"](tb, cr["seg_b"]), 1.5, places=6)

    def test_paths_that_do_not_cross(self):
        A = np.array([[0.0, 0.0], [10.0, 0.0]])
        parallel = np.array([[0.0, 1.0], [10.0, 1.0]])                                     # a vehicle following in the next lane
        self.assertIsNone(CORE["path_crossing"](A, parallel))
        short = np.array([[5.0, 1.0], [5.0, 3.0]])                                          # ends before reaching A
        self.assertIsNone(CORE["path_crossing"](A, short))
        self.assertIsNone(CORE["path_crossing"](A[:1], parallel))                           # one sample is not a path


class FrameSpeeds(unittest.TestCase):
    """The speed written for every frame of every vehicle."""

    def test_constant_speed_gives_the_same_value_at_every_frame(self):
        tt = np.arange(0.0, 3.0001, 0.1)
        P = np.stack([10.0 * tt, np.zeros_like(tt)], axis=1)                              # 10 m/s = 36 km/h
        for k in (1, 5):                                                                  # also with smoothing (the ends must not be biased by it)
            v = CORE["frame_speeds_kmh"](tt, P, 0.5, k)
            self.assertEqual(len(v), len(tt))
            for x in v:
                self.assertAlmostEqual(x, 36.0, places=6)                                  # also at both ends (one-sided window)

    def test_a_stopped_vehicle_has_speed_zero_and_a_single_sample_has_none(self):
        tt = np.arange(0.0, 1.0001, 0.1)
        P = np.tile([5.0, 5.0], (len(tt), 1))
        self.assertTrue(all(abs(x) < 1e-9 for x in CORE["frame_speeds_kmh"](tt, P, 0.5)))
        self.assertEqual(CORE["frame_speeds_kmh"]([0.0], [(0.0, 0.0)], 0.5), [None])

    def test_speed_follows_a_change_of_speed(self):
        tt = np.arange(0.0, 4.0001, 0.1)
        x = np.where(tt < 2.0, 5.0 * tt, 10.0 + 15.0 * (tt - 2.0))                          # 5 m/s then 15 m/s
        P = np.stack([x, np.zeros_like(tt)], axis=1)
        v = CORE["frame_speeds_kmh"](tt, P, 0.5)
        self.assertAlmostEqual(v[5], 18.0, places=6)                                       # t = 0.5: well inside the slow part
        self.assertAlmostEqual(v[35], 54.0, places=6)                                      # t = 3.5: well inside the fast part

    def test_smoothing_removes_a_single_position_spike(self):
        tt = np.arange(0.0, 2.0001, 0.1)
        P = np.stack([10.0 * tt, np.zeros_like(tt)], axis=1)
        P[10, 1] = 3.0                                                                      # one jumped sample
        # the window of sample 9 (+-0.125 s) ends on the spiked sample 10: without smoothing the speed is wrong, with smoothing it is 36 km/h
        raw = CORE["frame_speeds_kmh"](tt, P, 0.25, 1)[9]
        smooth = CORE["frame_speeds_kmh"](tt, P, 0.25, 5)[9]
        self.assertGreater(abs(raw - 36.0), 1.0)
        self.assertAlmostEqual(smooth, 36.0, places=6)


class CsvColumnNames(unittest.TestCase):
    def test_columns_and_rows_are_renamed_together(self):
        fields, rows = CORE["apply_csv_renames"]("PET.csv", ["Vehicle_ID_A", "Speed_A_kmh", "PET_s"],
                                                 [{"Vehicle_ID_A": 1, "Speed_A_kmh": 36.0, "PET_s": 1.2}])
        self.assertEqual(fields, ["Vehicle_A_ID", "Speed_A_At_Crossing_kmh", "PET_s"])
        self.assertEqual(rows, [{"Vehicle_A_ID": 1, "Speed_A_At_Crossing_kmh": 36.0, "PET_s": 1.2}])

    def test_other_files_pass_through(self):
        fields, rows = CORE["apply_csv_renames"]("Zone_Summary.csv", ["a", "b"], [{"a": 1, "b": 2}])
        self.assertEqual((fields, rows), (["a", "b"], [{"a": 1, "b": 2}]))

    def test_columns_that_repeat_information_are_dropped(self):
        f = CORE["apply_csv_renames"]
        fields, rows = f("Gap_Acceptance.csv", ["Site_ID", "Gap_Role", "Gap_Acceptance", "Gap_Evaluation_Time", "Decision_Time"],
                         [{"Site_ID": 8, "Gap_Role": "Accepted", "Gap_Acceptance": 1, "Gap_Evaluation_Time": "2.0", "Decision_Time": "2.0"}])
        self.assertEqual(fields, ["Gap_Role", "Decision_Time_s"])
        self.assertEqual(rows, [{"Gap_Role": "Accepted", "Decision_Time_s": "2.0"}])
        fields, _ = f("PET.csv", ["Interaction_ID", "Conflict_Type", "Interaction_Start", "T1_Exit_Time", "Calibration_Mode", "QC_Flag"], [])
        self.assertEqual(fields, ["Interaction_ID", "Conflict_Type", "T1_Exit_Time_s", "QC_Flag"])
        fields, _ = f("Detection_Records_Topview.csv", ["frame", "calibration_mode", "x_m"], [])
        self.assertEqual(fields, ["frame", "x_m"])

    def test_dropped_columns_are_never_also_renamed_or_needed_by_a_rename(self):
        for fname, ren in CORE["CSV_COLUMN_RENAMES"].items():
            drop = set(CORE["CSV_COLUMN_DROPS"].get("*", ())) | set(CORE["CSV_COLUMN_DROPS"].get(fname, ()))
            self.assertFalse(drop & set(ren), (fname, drop & set(ren)))

    def test_the_same_internal_name_gets_a_name_that_says_when_the_speed_is_taken(self):
        names = {f: CORE["CSV_COLUMN_RENAMES"][f]["Speed_A_kmh"] for f in ("TTC.csv", "PET.csv")}
        self.assertEqual(names, {"TTC.csv": "Speed_A_At_TTCmin_kmh", "PET.csv": "Speed_A_At_Crossing_kmh"})

    def test_every_renamed_time_column_ends_in_s(self):
        for f, ren in CORE["CSV_COLUMN_RENAMES"].items():
            for old, new in ren.items():
                if "Time" in old or old in ("Event_Start", "Event_End", "Interaction_Start", "Interaction_End", "Timestamp"):
                    self.assertTrue(new.endswith("_s"), (f, old, new))


class PathVelocity(unittest.TestCase):
    """PET conflict type = the TTC rule on the velocities where the two vehicles pass the crossing."""

    def test_velocity_is_the_displacement_in_the_window(self):
        tt = np.arange(0.0, 3.0001, 0.1)
        P = np.stack([10.0 * tt, 5.0 * tt], axis=1)
        vx, vy = CORE["path_velocity_at"](P, tt, 1.5, 0.5)
        self.assertAlmostEqual(vx, 10.0, places=6)
        self.assertAlmostEqual(vy, 5.0, places=6)

    def test_falls_back_to_the_segment_and_to_zero(self):
        P = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]])
        tt = np.array([0.0, 1.0, 2.0])
        self.assertEqual(CORE["path_velocity_at"](P, tt, 0.5, 0.1, (0, 0.5)), (10.0, 0.0))       # no sample in the window: the segment direction
        self.assertEqual(CORE["path_velocity_at"](P, tt, 0.5, 0.1, None), (0.0, 0.0))

    def test_pet_conflict_type_follows_the_ttc_angle_rule(self):
        ang, typ = CORE["conflict_angle_deg"], CORE["ttc_conflict_type"]
        east = (10.0, 0.0)
        cases = [((10.0, 0.0), "Rear-end"),          # same direction
                 ((10.0, 6.0), "Lane change"),        # 31 deg
                 ((0.0, 10.0), "Crossing"),           # 90 deg: perpendicular
                 ((-10.0, 0.0), "Crossing")]          # head-on 180 deg
        for v, expected in cases:
            self.assertEqual(typ(ang(east, v, 1.0)), expected, v)
        self.assertEqual(typ(ang(east, (0.0, 0.0), 1.0)), "Unclassified")                       # a vehicle standing still at the crossing


class LdpSectionTests(unittest.TestCase):
    """LDP with 1 m cross-sections and the motorcycle lane check (2026-12-11)."""

    def setUp(self):
        th = [math.pi / 2 * i / 19 for i in range(20)]
        self.inner = [(10 * math.cos(t), 10 * math.sin(t)) for t in th]
        outer = [(16 * math.cos(t), 16 * math.sin(t)) for t in reversed(th)]
        self.ring = self.inner + outer
        self.secs = CORE["zone_cross_sections"](self.ring, (self.inner[0], outer[-1]), (self.inner[-1], outer[0]))

    def arc(self, r):
        return [(r * math.cos(t), r * math.sin(t)) for t in [-0.05 + (math.pi / 2 + 0.1) * i / 199 for i in range(200)]]

    def test_rectangle_sections(self):
        secs = CORE["zone_cross_sections"]([(0, 0), (10.5, 0), (10.5, 6), (0, 6)], ((0, 0), (0, 6)), ((10.5, 0), (10.5, 6)))
        self.assertEqual(len(secs), 12)                                     # 0, 1, ..., 10 m and the exit edge at 10.5 m
        self.assertAlmostEqual(secs[1][0][0], 1.0)
        self.assertAlmostEqual(secs[-1][0][0], 10.5)

    def test_curved_road_following_the_lane_is_zero(self):
        res = CORE["ldp_by_sections"](self.arc(12.0), self.secs, 6.0)
        self.assertLess(res["Delta_Y_m"], 0.05)                              # the chord would give > 3 m on this curve
        self.assertGreater(CORE["ldp_for_zone"]([p for p in self.arc(12.0) if p[0] >= 0 and p[1] >= 0], 6.0)["Delta_Y_m"], 3.0)

    def test_drift_from_first_section(self):
        pts = [(x, 1.0 + 0.2 * x) for x in [i * 0.25 - 0.5 for i in range(46)]]
        secs = CORE["zone_cross_sections"]([(0, 0), (10, 0), (10, 6), (0, 6)], ((0, 0), (0, 6)), ((10, 0), (10, 6)))
        res = CORE["ldp_by_sections"](pts, secs, 6.0)
        self.assertAlmostEqual(res["Delta_Y_m"], 2.0, places=3)                 # the largest change (kept for comparison)
        # 1.71.0: the zone value = the mean over the sections after the first one; moving away from the reference side is negative
        self.assertAlmostEqual(res["Mean_Abs_m"], 1.1, places=3)                # 0.2, 0.4, ... 2.0
        self.assertAlmostEqual(res["Mean_Signed_m"], -1.1, places=3)
        self.assertAlmostEqual(res["LDP_percent"], 1.1 / 3.0 * 100.0, places=2)
        self.assertEqual(len(res["Dev_By_Section"]), len(secs))
        self.assertEqual(res["Dev_By_Section"][0], 0.0)
        self.assertAlmostEqual(res["Dev_By_Section"][5], -1.0, places=3)

    def test_weaving_cancels_in_the_signed_mean_only(self):
        secs = CORE["zone_cross_sections"]([(0, 0), (10, 0), (10, 6), (0, 6)], ((0, 0), (0, 6)), ((10, 0), (10, 6)))
        pts = [(x, 3.0 + (0.5 if int(x + 0.5) % 2 else -0.5) * (x > 0.6)) for x in [i * 0.25 - 0.5 for i in range(46)]]
        res = CORE["ldp_by_sections"](pts, secs, 6.0)
        self.assertLess(abs(res["Mean_Signed_m"]), 0.15)
        self.assertGreater(res["Mean_Abs_m"], 0.35)

    def test_fan_zone_uses_distance_from_edge(self):
        # a zone that widens from 4 m to 12 m: the sections slant, the distance along them would grow; the distance from side A does not
        poly = [(0, 0), (10, 0), (10, 12), (0, 4)]
        secs = CORE["zone_cross_sections"](poly, ((0, 0), (0, 4)), ((10, 0), (10, 12)))
        sides = CORE["zone_side_polylines"](poly, ((0, 0), (0, 4)), ((10, 0), (10, 12)))
        pts = [(x, 1.0) for x in [i * 0.25 - 0.5 for i in range(46)]]
        res = CORE["ldp_by_sections"](pts, secs, 6.0, 1, sides[0])
        self.assertLess(res["Delta_Y_m"], 1e-6)

    def test_sections_square_to_the_road(self):
        # a straight road (y 0..6) cut at slanting ends: the inner sections stay square to the road (vertical), parallel, not fanned
        poly = [(0, 0), (12, 0), (14, 6), (-2, 6)]
        secs = CORE["zone_cross_sections"](poly, ((0, 0), (-2, 6)), ((12, 0), (14, 6)))
        self.assertGreater(len(secs), 10)
        for a, b in secs[1:-1]:
            self.assertLess(abs(a[0] - b[0]), 1e-6)
            self.assertAlmostEqual(abs(a[1] - b[1]), 6.0, places=6)

    def test_sections_ignore_a_side_road_mouth(self):
        # a straight road zone whose lower side bends down into a side-road mouth (like NR zone 3): the sections stay vertical
        poly = [(0, 4), (0, 0), (2, -2), (8, -2), (10, 0), (10, 4)]
        secs = CORE["zone_cross_sections"](poly, ((0, 4), (0, 0)), ((10, 0), (10, 4)))
        for a, b in secs[1:-1]:
            self.assertLess(abs(a[0] - b[0]), 1e-6)

    def test_road_stations_continuous_over_zones(self):
        # two roadways (y 0..4 and -4..0), zones 2|7 at x 20..30, 3|6 at 10..20, 4|5 at 0..10: one station every 1 m from x=30 to x=0,
        # square to the line between the directions (y = 0), the same stations in every zone
        rect = lambda x0, x1, y0, y1: [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        z = {2: rect(20, 30, 0, 4), 3: rect(10, 20, 0, 4), 4: rect(0, 10, 0, 4), 7: rect(20, 30, -4, 0), 6: rect(10, 20, -4, 0), 5: rect(0, 10, -4, 0)}
        shared = [(x, 0.0) for x in (0, 10, 20, 30)]
        ref = CORE["road_reference_line"](shared, [z[2], z[7]], [z[4], z[5]])
        self.assertAlmostEqual(ref[0][0], 30.0)
        st = CORE["road_stations"](ref, [z[2], z[7]], [z[4], z[5]])
        self.assertEqual(len(st), 31)
        for pt, n in st:
            self.assertAlmostEqual(abs(n[1]), 1.0)
        s3 = CORE["zone_station_sections"](st, z[3], ref)
        self.assertEqual(len(s3), 11)                    # x = 20, 19, ..., 10 (borders shared with the next zone)
        for a, b in s3:
            self.assertAlmostEqual(a[1], 0.0)            # side A = the line between the directions
            self.assertAlmostEqual(b[1], 4.0)
        # a zone with no shared edge to its neighbour (PUM zone 5) still gets the stations that cross it
        self.assertEqual(len(CORE["zone_station_sections"](st, rect(0.5, 9.5, -4, 0), ref)), 9)
        # the vehicle keeping 1 m from the line between the directions: dY = 0
        pts = [(x, 1.0) for x in [30 - i * 0.25 for i in range(121)]]
        self.assertLess(CORE["ldp_by_sections"](pts, s3, 6.0, 1, ref)["Delta_Y_m"], 1e-6)
        # the spacing can be set (ldp_section_step_m): every 2 m -> 16 stations, zone 3 gets x = 20, 18, ..., 10
        st2 = CORE["road_stations"](ref, [z[2], z[7]], [z[4], z[5]], 2.0)
        self.assertEqual(len(st2), 16)
        self.assertEqual(len(CORE["zone_station_sections"](st2, z[3], ref)), 6)

    def test_far_edge_of_a_bent_zone(self):
        # a six-cornered zone (the long side split in two by a slight bend, the other end short): the far end is the short end side,
        # not a short piece next to the known end
        poly = [(0, 0), (0, 6), (10, 6.3), (20, 6), (20, 0), (10, -0.2)]
        self.assertEqual(len(CORE["polygon_runs"](poly)), 4)
        e = CORE["far_edge"](poly, ((0, 0), (0, 6)))
        self.assertEqual({tuple(e[0]), tuple(e[1])}, {(20.0, 6.0), (20.0, 0.0)})

    def test_lane_keeping(self):
        lane = [(11.5 * math.cos(t), 11.5 * math.sin(t)) for t in [math.pi / 2 * i / 29 for i in range(30)]]
        inside = CORE["ldp_by_sections"](self.arc(11.0), self.secs, 6.0)
        outside = CORE["ldp_by_sections"](self.arc(13.0), self.secs, 6.0)
        n, k = CORE["lane_keeping"](inside["Hits"], self.secs, lane)
        self.assertEqual((n, k), (len(self.secs), len(self.secs)))
        n, k = CORE["lane_keeping"](outside["Hits"], self.secs, lane)
        self.assertEqual((n, k), (len(self.secs), 0))
        # the opposite roadway beyond the outer edge (a ring 16-22 m): the curb is the inner edge, the lane the inner part, as above
        ring2 = [np.array([(16 * math.cos(t), 16 * math.sin(t)) for t in [math.pi / 2 * i / 19 for i in range(20)]] +
                          [(22 * math.cos(t), 22 * math.sin(t)) for t in [math.pi / 2 * (19 - i) / 19 for i in range(20)]])]
        self.assertEqual(CORE["lane_keeping"](inside["Hits"], self.secs, lane, ring2), (len(self.secs), len(self.secs)))
        # the opposite roadway inside the inner edge (a ring 4-10 m): the curb is the outer edge, so the lane is the wide outer part
        ring0 = [np.array([(4 * math.cos(t), 4 * math.sin(t)) for t in [math.pi / 2 * i / 19 for i in range(20)]] +
                          [(10 * math.cos(t), 10 * math.sin(t)) for t in [math.pi / 2 * (19 - i) / 19 for i in range(20)]])]
        self.assertEqual(CORE["lane_keeping"](outside["Hits"], self.secs, lane, ring0), (len(self.secs), len(self.secs)))

    def test_parse_lane_lines_and_plane(self):
        lines = CORE["parse_lane_lines"]("# comment\n2-3-4|0,0;100,0\nbroken\n5-6-7|1,1")
        self.assertEqual(list(lines), ["2-3-4"])
        cfg = {"origin": (0.0, 0.0), "scale": 0.01, "rot_deg": 90.0}
        m = CORE["drone_to_plane"](cfg, lines["2-3-4"])
        back = CORE["align_plane_to_drone"](cfg, m)
        self.assertTrue(np.allclose(back, [[0, 0], [100, 0]]))


class ContactTTC(unittest.TestCase):
    """PKT 1.68: TTC = the time until the two vehicle rectangles touch (Hayward 1972); pairs that never touch have none."""
    F = staticmethod(lambda *a, **k: CORE["contact_ttc"](*a, **k))
    CAR, MC = (4.5, 1.8), (2.0, 0.8)

    def test_rear_end_in_one_lane_is_the_bumper_gap_over_the_closing_speed(self):
        # follower at x = 0 (10 m/s), leader at x = 20 (5 m/s): gap 20 - 4.5 = 15.5 m closing at 5 m/s -> 3.1 s
        r = self.F((0, 0), (10, 0), self.CAR, (20, 0), (5, 0), self.CAR)
        self.assertEqual(r["status"], "contact")
        self.assertAlmostEqual(r["TTC"], 3.1, places=2)

    def test_passing_side_by_side_never_touches(self):
        # a motorcycle overtakes a car 1.6 m to the side (centre to centre): the point TTC runs to 0, the rectangles never touch
        self.assertIsNone(self.F((0, 1.6), (12, 0), self.MC, (8, 0), (8, 0), self.CAR))
        self.assertIsNotNone(CORE["vector_ttc"]((0, 1.6), (12, 0), (8, 0), (8, 0)))

    def test_crossing_at_different_times_never_touches(self):
        # B crosses A's path 3 s before A gets there
        self.assertIsNone(self.F((0, 0), (5, 0), self.CAR, (30, -15), (0, 5), self.CAR))

    def test_crossing_together_touches(self):
        r = self.F((0, 0), (5, 0), self.CAR, (20, -20), (0, 5), self.CAR)
        self.assertEqual(r["status"], "contact")
        self.assertTrue(2.5 < r["TTC"] < 4.0, r)

    def test_boxes_already_on_top_of_each_other(self):
        self.assertEqual(self.F((0, 0), (5, 0), self.CAR, (1, 0.2), (5, 0), self.CAR)["status"], "overlap")

    def test_beyond_the_time_limit_is_none(self):
        self.assertIsNone(self.F((0, 0), (1, 0), self.CAR, (100, 0), (0, 0), self.CAR, t_max=10.0))

    def test_a_stopped_vehicle_takes_the_other_direction(self):
        # a car rolls at 4 m/s towards a stopped motorcycle 10 m ahead: gap 10 - (4.5 + 2.0) / 2 = 6.75 m -> 1.69 s
        r = self.F((0, 0), (4, 0), self.CAR, (10, 0), (0, 0), self.MC)
        self.assertAlmostEqual(r["TTC"], 6.75 / 4, places=2)


class DuplicateHandoff(unittest.TestCase):
    """PKT 1.68: one vehicle handed from an old ID to a new one (the boxes overlap only where the old one ends and the new one starts)."""
    def boxes(self, tracks):
        fb = {}
        for tid, d in tracks.items():
            for fr, b in d.items():
                fb.setdefault(fr, []).append((tid, b))
        return fb

    def test_old_id_ends_where_the_new_one_starts(self):
        a = {fr: (100 + fr, 50, 130 + fr, 70) for fr in range(1, 300)}               # old ID, 299 frames
        b = {fr: (100 + fr, 50, 130 + fr, 70) for fr in range(295, 315)}             # new ID: 5 frames together, then alone
        dup = CORE["find_duplicate_tracks"](self.boxes({"7": a, "9": b}), {"7": 299, "9": 20})
        self.assertEqual(set(dup), {"9"})
        self.assertTrue(dup["9"]["merge"])
        self.assertEqual(dup["9"]["frames"], set(range(295, 300)))

    def test_a_vehicle_passing_in_front_is_not_a_handoff(self):
        # both IDs live on after the overlap: two vehicles
        a = {fr: (100 + fr, 50, 130 + fr, 70) for fr in range(1, 300)}
        b = {fr: (100 + fr, 50, 130 + fr, 70) for fr in range(150, 155)}
        b.update({fr: (600, 300, 630, 320) for fr in range(155, 250)})
        self.assertEqual(CORE["find_duplicate_tracks"](self.boxes({"1": a, "2": b}), {"1": 299, "2": 100}), {})


class DuplicateSameVehicle(unittest.TestCase):
    """PKT 1.69: one vehicle boxed twice at the same time (Car + Pickup) is one vehicle for the whole track; a hand-off needs only one frame."""
    boxes = DuplicateHandoff.boxes

    def test_two_boxes_on_one_car_are_merged(self):
        # IoU ~0.6 in every shared frame (below the 0.7 of the frame rule): 1.68 kept both IDs
        a = {fr: (100 + fr, 50, 140 + fr, 80) for fr in range(1, 200)}
        b = {fr: (110 + fr, 50, 150 + fr, 80) for fr in range(20, 150)}
        self.assertGreater(CORE["bbox_iou"](a[50], b[50]), 0.5)
        self.assertLess(CORE["bbox_iou"](a[50], b[50]), 0.7)
        dup = CORE["find_duplicate_tracks"](self.boxes({"4": a, "5": b}), {"4": 199, "5": 130})
        self.assertEqual(set(dup), {"5"})
        self.assertTrue(dup["5"]["merge"])
        self.assertEqual(dup["5"]["why"], "same_vehicle")
        self.assertEqual(dup["5"]["frames"], set(range(20, 150)))

    def test_two_vehicles_that_overlap_briefly_stay_two(self):
        a = {fr: (100 + fr, 50, 140 + fr, 80) for fr in range(1, 200)}
        b = {fr: (110 + fr, 50, 150 + fr, 80) for fr in range(20, 25)}               # 5 frames together ...
        b.update({fr: (400, 300, 440, 330) for fr in range(25, 150)})                 # ... then far apart while both are seen
        self.assertEqual(CORE["find_duplicate_tracks"](self.boxes({"1": a, "2": b}), {"1": 199, "2": 130}), {})

    def test_handoff_with_one_overlapping_frame(self):
        a = {fr: (100 + fr, 50, 130 + fr, 70) for fr in range(1, 34)}                 # ends at frame 33
        b = {fr: (96 + fr, 50, 130 + fr, 70) for fr in range(33, 176)}                # starts at 33, IoU ~0.88 there
        dup = CORE["find_duplicate_tracks"](self.boxes({"10": a, "11": b}), {"10": 33, "11": 143})
        self.assertEqual(set(dup), {"10"})
        self.assertTrue(dup["10"]["merge"])
        self.assertEqual(dup["10"]["keep"], "11")



class ConflictPoints(unittest.TestCase):
    """1.70.0: Conflict_Point_Type from the two Movements (FHWA conflict points, left-hand traffic)."""

    def test_same_origin_destination_and_same_path(self):
        self.assertEqual(CORE['conflict_point_type']("2-3-4", "2-3-4"), "Same_Path")
        self.assertEqual(CORE['conflict_point_type']("2-3-4", "2-3-1"), "Diverging")
        self.assertEqual(CORE['conflict_point_type']("1-3-4", "2-3-4"), "Merging")
        self.assertEqual(CORE['conflict_point_type']("1-3-6-7", "5-6-7"), "Merging")

    def test_three_leg_junction_has_the_three_textbook_crossings(self):
        cross = {frozenset((a, b)) for i, a in enumerate(CORE['site_movements']("t_full"))
                 for b in CORE['site_movements']("t_full")[i + 1:] if CORE['conflict_point_type'](a, b) == "Crossing"}
        self.assertEqual(cross, {frozenset(("5-6-3-1", "2-3-4")), frozenset(("1-3-6-7", "2-3-4")),
                                 frozenset(("1-3-6-7", "5-6-3-1"))})

    def test_paths_that_never_meet_have_no_point(self):
        for a, b in (("2-3-4", "5-6-7"), ("1-3-4", "2-3-1"), ("1-3-6-7", "2-3-1"), ("1-3-4", "5-6-3-1"), ("1-3-6-7", "8-6-3-4")):
            self.assertIsNone(CORE['conflict_point_type'](a, b), (a, b))
        self.assertIsNone(CORE['conflict_point_type']("", "2-3-4"))

    def test_four_leg_right_turns_cross_the_perpendicular_ones_only(self):
        self.assertEqual(CORE['conflict_point_type']("1-3-6-7", "8-6-3-1"), "Crossing")
        self.assertEqual(CORE['conflict_point_type']("5-6-3-1", "8-6-3-4"), "Crossing")

    def test_movement_candidates_fill_a_broken_sequence(self):
        self.assertEqual(CORE['movement_candidates']([1, 3, 2, 7, 2], "t_full"), ["1-3-6-7"])      # user, 2026-12-12
        self.assertEqual(CORE['movement_candidates']([2, 3], "t_full"), ["2-3-1", "2-3-4"])
        self.assertEqual(CORE['movement_candidates']([1, 4], "t_full"), ["1-3-4"])                 # middle zone missed
        self.assertEqual(CORE['movement_candidates']([], "t_full"), [])

    def test_event_type_needs_one_answer_for_every_candidate(self):
        self.assertEqual(CORE['conflict_point_of_candidates'](["2-3-1", "2-3-4"], ["1-3-4"]), None)  # Merging or no point
        self.assertEqual(CORE['conflict_point_of_candidates'](["2-3-1", "2-3-4"], ["5-6-3-1"]), None)  # Merging or Crossing
        self.assertEqual(CORE['conflict_point_of_candidates'](["2-3-4"], ["1-3-4"]), "Merging")

    def test_point_type_falls_back_to_the_extended_sequence(self):
        cands = {"1": (["2-3-1", "2-3-4"], ["2-3-4"]), "2": (["2-3-4"], ["2-3-4"]), "3": ([], []), "4": (["5-6-7"], ["5-6-7"])}
        self.assertEqual(CORE['event_conflict_point'](cands, 1, 2), ("Same_Path", ""))
        self.assertEqual(CORE['event_conflict_point'](cands, 2, 4), (None, "No_Point"))
        self.assertEqual(CORE['event_conflict_point'](cands, 3, 2), (None, "Movement_Unknown"))
        self.assertEqual(CORE['event_conflict_point'](cands, 9, 2), (None, "Movement_Unknown"))



class PathCrossingBlocks(unittest.TestCase):
    """1.70.1: long paths are checked in blocks (PET ran out of memory on a 12,676 x 29,123 pair); the answer must not change."""

    def test_blocks_give_the_same_crossing(self):
        rng = np.random.default_rng(7)
        for _ in range(100):
            A = np.cumsum(rng.normal(size=(int(rng.integers(2, 300)), 2)), 0)
            B = np.cumsum(rng.normal(size=(int(rng.integers(2, 300)), 2)), 0)
            CORE["PATH_CROSSING_BLOCK_CELLS"] = 10 ** 9
            whole = CORE["path_crossing"](A, B)
            CORE["PATH_CROSSING_BLOCK_CELLS"] = int(rng.integers(1, 400))
            self.assertEqual(CORE["path_crossing"](A, B), whole)
        CORE["PATH_CROSSING_BLOCK_CELLS"] = 4_000_000

class AccessEdgeLine(unittest.TestCase):
    """1.70.5: zone 3 / 6 are measured to the straight road edge that closes the alley mouth, not to the polygon's outer side."""

    REF = [(0.0, 0.0), (10.0, 0.0)]

    def test_line_joins_the_outer_ends_of_the_two_shared_edges(self):
        e1 = ((2.0, 0.0), (2.0, 4.0))              # edge shared with the zone before: outer end (2, 4)
        e2 = ((8.0, 4.0), (8.0, 0.0))              # edge shared with the zone after: outer end (8, 4)
        a, b = CORE["access_edge_line"](e1, e2, self.REF)
        self.assertEqual((tuple(a), tuple(b)), ((2.0, 4.0), (8.0, 4.0)))

    def test_missing_input_gives_none(self):
        self.assertIsNone(CORE["access_edge_line"](None, ((0, 0), (0, 1)), self.REF))
        self.assertIsNone(CORE["access_edge_line"](((0, 0), (0, 1)), ((1, 0), (1, 1)), None))

    def test_signed_distance_positive_towards_the_reference_line(self):
        line = ((2.0, 4.0), (8.0, 4.0))
        toward = (5.0, 0.0)
        self.assertAlmostEqual(CORE["signed_line_distance"]((5.0, 3.0), line, toward), 1.0)
        self.assertAlmostEqual(CORE["signed_line_distance"]((5.0, 4.5), line, toward), -0.5)
        self.assertAlmostEqual(CORE["signed_line_distance"](toward, line, toward), 4.0)


if __name__ == "__main__":
    unittest.main()
