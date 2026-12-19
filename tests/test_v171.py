"""1.71.0: front-to-front headway, flow headway over every vehicle, width per zone."""
import unittest

from test_core import CORE


class FrontHeadwayTests(unittest.TestCase):
    def test_front_passed_half_a_length_earlier(self):
        t, ok = CORE["front_time"](10.0, 36.0, 2.0)                 # 10 m/s, 2 m long
        self.assertTrue(ok)
        self.assertAlmostEqual(t, 9.9)
        self.assertEqual(CORE["front_time"](10.0, None, 2.0), (10.0, False))
        self.assertEqual(CORE["front_time"](10.0, 3.0, 2.0, 5.0), (10.0, False))

    def test_every_vehicle_counts_for_flow(self):
        passes = [(4.0, "c", "Car", True), (1.0, "a", "Motorcycle", True), (1.0, "b", "Motorcycle", True)]   # a and b side by side
        rows = CORE["flow_headways"](passes)
        self.assertEqual([r["headway"] for r in rows], [0.0, 3.0])
        self.assertAlmostEqual(3600.0 / (sum(r["headway"] for r in rows) / len(rows)), 2400.0)

    def test_full_pass_alias_counts_for_ldp(self):
        f = CORE["movement_counts_for_ldp"]
        self.assertTrue(f("2-3-4", "Alias", [2, 1, 3, 4, None]))
        self.assertTrue(f("2-3-4", "Exact_AfterDedupe", [2, 3, 4]))
        self.assertFalse(f("2-3-4", "Alias", [3, 4]))
        self.assertFalse(f("2-3-4", "Partial", [2, 3]))
        self.assertFalse(f("", "Unclassified", [2, 3, 4]))

    def test_first_and_last_zone_give_the_movement(self):
        f = CORE["classify_movement_robust"]
        for seq, mv in (([2, 4], "2-3-4"), ([2, 7, 3, 4], "2-3-4"), ([5, 6, 2, 7], "5-6-7"), ([5, 7], "5-6-7")):
            self.assertEqual(f(seq), (mv, "Ends"))
        self.assertEqual(f([2, 1, 3, 4]), ("2-3-4", "Alias"))           # the team table comes first
        self.assertEqual(f([2, 3]), ("", "Ambiguous"))
        self.assertEqual(f([7, 6]), ("", "Unclassified"))

    def test_part_track_completed_by_the_zone_it_ends_next_to(self):
        f = CORE["nearby_movement"]
        self.assertEqual(f([2, 3], [], [4]), "2-3-4")
        self.assertEqual(f([2, 3], [], [1]), "2-3-1")
        self.assertEqual(f([2, 3], [], [4, 6]), "2-3-4")                 # the median zone leads nowhere
        self.assertEqual(f([2, 3], [], [1, 4]), "")                      # two answers: no guess
        self.assertEqual(f([2, 3], [], []), "")
        self.assertEqual(f([6], [], [7]), "")                            # one zone is never enough

    def test_zone_width_is_both_lanes(self):
        w = CORE["zone_widths_m"]({"zone2_moto_m": 1.5, "zone2_car_m": 3.0, "zone3_car_m": 3.2, "zone4_moto_m": None})
        self.assertEqual(w, {2: 4.5, 3: 3.2})


if __name__ == "__main__":
    unittest.main()
