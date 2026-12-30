import unittest
from app.services.ambulance_progress import calculate_progress
from app.services.navigation_guidance import valid_steps, next_instruction
from app.services.ors_routing import parse_ors
from app.services.road_routing import Point

G = [[79.0, 21.0], [79.001, 21.0], [79.001, 21.001]]
STEPS = [
    {"type": 11, "instruction": "Head east", "name": "A", "way_points": [0, 1]},
    {"type": 0, "instruction": "Turn left", "name": "B", "way_points": [1, 2]},
    {"type": 10, "instruction": "Arrive", "name": "", "way_points": [2, 2]},
]

class NavigationDisplayTests(unittest.TestCase):
    def test_turn_at_step_start(self):
        step = next_instruction(G, STEPS, 0, 215)
        self.assertEqual(step["instruction"], "Turn left")
        self.assertTrue(90 < step["distance_m"] < 120)
        self.assertEqual(next_instruction(G, STEPS, 150, 215)["type"], 10)

    def test_invalid_steps_ignored(self):
        self.assertIsNone(valid_steps([{"steps": [{**STEPS[0], "way_points": [0, 99]}]}], 3))
        self.assertIsNone(valid_steps([{"steps": [{**STEPS[0], "type": True}]}], 3))
        self.assertIsNone(valid_steps(None, 3))

    def test_optional_instructions(self):
        payload = {"type": "FeatureCollection", "features": [{"type": "Feature",
            "geometry": {"type": "LineString", "coordinates": G},
            "properties": {"summary": {"distance": 215, "duration": 60}, "segments": [{"steps": STEPS}]}}]}
        plan = parse_ors(payload, Point(21,79), Point(21.001,79.001))
        self.assertEqual(len(plan["navigation_steps"]), 3)
        del payload["features"][0]["properties"]["segments"]
        self.assertIsNone(parse_ors(payload, Point(21,79), Point(21.001,79.001))["navigation_steps"])

    def test_moderate_is_never_reliable(self):
        line = [[79,21], [79.002,21]]
        p = calculate_progress(line,21,79.0005,45,208,60,previous_travelled_m=45)
        self.assertTrue(p.approximate)
        self.assertFalse(p.reliable)
        self.assertIsNone(p.remaining_eta_seconds)
        self.assertFalse(calculate_progress(line,21,79.0005,45,208,60).approximate)
        self.assertFalse(calculate_progress(line,21,79.0005,80,208,60,previous_travelled_m=45).approximate)
        self.assertTrue(calculate_progress(line,21,79.0005,15,208,60).reliable)

    def test_weak_accuracy_never_enables_offroute(self):
        line = [[79,21], [79.002,21]]
        p = calculate_progress(line,21.002,79.0005,45,208,60,previous_travelled_m=45)
        self.assertFalse(p.approximate)
        self.assertFalse(p.off_route)
        self.assertFalse(p.reliable)

if __name__ == "__main__": unittest.main()
