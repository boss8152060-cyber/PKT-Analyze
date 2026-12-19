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

    def test_one_headway_file_keeps_both_kinds(self):
        flow = [{"Flow_Direction": "2-3-4", "Reference_Line": "L", "Lead_Vehicle_ID": a, "Lead_Vehicle_Class": "Car", "Lag_Vehicle_ID": b,
                 "Lag_Vehicle_Class": "Car", "Lead_Time_s": t0, "Lag_Time_s": t1, "Time_Headway_s": h, "QC_Flag": ""}
                for a, b, t0, t1, h in (("A", "C", "1.000", "1.500", "0.500"), ("C", "B", "1.500", "4.000", "2.500"))]
        follow = [{"Movement": "2-3-4", "Reference_Line": "L", "Lead_Vehicle_ID": "A", "Lead_Vehicle_Class": "Car", "Lag_Vehicle_ID": "B",
                   "Lag_Vehicle_Class": "Car", "Lead_Time_s": "1.000", "Lag_Time_s": "4.000", "Time_Headway_s": "3.000", "Time_Gap_s": "2.600"}]
        rows = CORE["merge_headway"](flow, follow, lambda v, t: "30.000", lambda v: "2-3-4")
        self.assertEqual([r["Vehicle_ID"] for r in rows], ["A", "C", "B"])
        self.assertEqual((rows[0]["Time_Headway_s"], rows[1]["Time_Headway_s"], rows[2]["Time_Headway_s"]), ("", "0.500", "2.500"))
        self.assertEqual((rows[2]["Lead_Vehicle_ID"], rows[2]["Following_Headway_s"], rows[2]["Speed_kmh"]), ("A", "3.000", "30.000"))
        self.assertEqual(rows[1]["Lead_Vehicle_ID"], "")

    def test_zone_width_is_both_lanes(self):
        w = CORE["zone_widths_m"]({"zone2_moto_m": 1.5, "zone2_car_m": 3.0, "zone3_car_m": 3.2, "zone4_moto_m": None})
        self.assertEqual(w, {2: 4.5, 3: 3.2})


if __name__ == "__main__":
    unittest.main()
