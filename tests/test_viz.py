import filecmp
import json
import os
import tempfile
import unittest
from collections import Counter

from mcap.reader import make_reader

from analysis import to_mcap

RUN = os.path.join("results", "loss", "loss=0.8", "seed1")
REF = os.path.join("results", "loss", "_reference_n3")


class TestToMcap(unittest.TestCase):
    def test_topics_scene_and_determinism(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.mcap"), os.path.join(d, "b.mcap")
            to_mcap.convert(RUN, a, REF)
            to_mcap.convert(RUN, b, REF)
            self.assertTrue(filecmp.cmp(a, b, shallow=False))

            count, static, dyn = Counter(), None, []
            with open(a, "rb") as f:
                for _, ch, msg in make_reader(f).iter_messages():
                    count[ch.topic] += 1
                    m = json.loads(msg.data)
                    if ch.topic == "/scene/static":
                        static = m
                    elif ch.topic == "/scene/dynamic":
                        dyn.append(m)
            self.assertEqual(count["/tf"], 3000)                   # 60 s logged every 20 ms
            self.assertEqual(count["/robot/1/metrics"], 3000)
            self.assertEqual(count["/scene/static"], 1)
            ids = {e["id"] for e in static["entities"]}
            self.assertTrue({"floor", "shelves", "waypoints", "r0", "r1", "r2", "g1", "g2"} <= ids)
            self.assertEqual(len(next(e for e in static["entities"] if e["id"] == "shelves")["cubes"]), 6)
            # 80 % loss: some links go red (stale) and drop markers appear.
            links = [e["lines"][0]["color"] for m in dyn for e in m["entities"] if e["id"].startswith("link")]
            self.assertTrue(any(col["r"] == 1.0 and col["g"] < 0.5 for col in links))
            self.assertTrue(any(e["id"].startswith("drop") for m in dyn for e in m["entities"]))

    def test_age_and_colour(self):
        s = ([1.0, 2.0], [0.9, 1.95])
        self.assertAlmostEqual(to_mcap.age_at(s, 0.5), 0.5)        # before the first update
        self.assertAlmostEqual(to_mcap.age_at(s, 1.5), 0.6)
        self.assertAlmostEqual(to_mcap.age_at(s, 2.0), 0.05)       # consumed exactly at t
        self.assertEqual(to_mcap.aoi_color(0.05)["g"], 1.0)
        self.assertEqual(to_mcap.aoi_color(2.0), to_mcap.aoi_color(1.0))


if __name__ == "__main__":
    unittest.main()
