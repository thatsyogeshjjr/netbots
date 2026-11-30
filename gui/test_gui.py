"""Self-check for the GUI's non-trivial logic:  python -m unittest gui/test_gui.py"""
import glob
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import netbots_gui as g


class TestGui(unittest.TestCase):
    def test_defaults_parsed_from_cosim(self):
        d = g.load_defaults()
        self.assertEqual(d["n"], 3)
        self.assertEqual(d["mode"], "trace")

    def test_total_runs(self):
        self.assertEqual(g.total_runs({"seeds": [1, 2], "sweep": {"param": "loss", "values": [0, 0.1, 0.2]}}), 6)
        self.assertEqual(g.total_runs({"seeds": [1, 2, 3]}, [1]), 1)

    def test_form_round_trips_every_shipped_config(self):
        app = g.App()
        app.withdraw()
        try:
            for p in glob.glob(os.path.join(g.CONFIGS, "*.json")):
                spec = json.load(open(p))
                app.load_spec(spec)
                self.assertEqual(app.form_spec(), spec, p)
            app.name.set("bad name/")
            self.assertRaises(ValueError, app.form_spec)
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
