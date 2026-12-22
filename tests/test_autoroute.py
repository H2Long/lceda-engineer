"""End-to-end tests with the real C++ kernel and synthetic geometry."""

import copy
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from shapely import LineString, box

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from autoroute import Router, autoroute, compile_kernel  # noqa: E402


def pad(x, y, net="A", layer="T"):
    return dict(at=[x, y], radius=0.2, net=net, layer=layer)


def board():
    return dict(
        stack=[dict(id=k, role="signal") for k in ["T", "B"]],
        window=[0, 0, 10, 10],
        grid=0.5,
        clearance=0.15,
        protected_nets=["return"],
        blockers=[],
        ports={"left": pad(1, 5), "right": pad(9, 5)},
        requests=[dict(net="A", a="left", b="right", layers=["T", "B"], width=0.2)],
        via=dict(diameter=0.6, hole=0.3, cost=3, windows=[dict(box=[0, 0, 10, 10])]),
    )


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "C++17 compiler missing")
class NativeRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = compile_kernel(tmp.name)

    def route(self, b):
        return autoroute(b, self.exe)

    def test_example_and_determinism(self):
        b = json.loads((ROOT / "assets/autoroute.json").read_text())
        orig = copy.deepcopy(b)
        r = self.route(b)
        self.assertEqual(r, self.route(b))
        self.assertEqual(b, orig)
        self.assertEqual(r["trial_copper"]["status"], "CHECKED")
        self.assertEqual(len(r["paths"]), 3)
        self.assertTrue(r["vias"])
        for v in r["vias"]:
            self.assertEqual(v["layers"], ["top", "L2", "L3", "bottom"])
            self.assertGreaterEqual(math.dist(v["at"], [8, 4]), 0.6 + 0.325 + 0.15)
        for p in r["paths"]:
            for a, z in zip(p["path"], p["path"][1:]):
                dx, dy = abs(a[0] - z[0]), abs(a[1] - z[1])
                if a[2] != z[2]:
                    self.assertEqual(dx + dy, 0)
                else:
                    self.assertTrue(dx == 0 or dy == 0 or abs(dx - dy) < 1e-9)
                    self.assertGreaterEqual(
                        LineString([a[:2], z[:2]]).distance(box(5, 3, 6, 6)), 0.15 + p["width"] / 2
                    )

    def test_branch_starts_inside_tree(self):
        b = board()
        b["ports"]["middle"] = pad(5, 9)
        b["requests"] = [dict(net="A", terminals=list(b["ports"]), layers=["T"], width=0.2)]
        b["ports"]["middle"]["at"] = [5, 9.5]
        b["ports"]["right"]["at"] = [6, 5]
        r = self.route(b)
        self.assertEqual(r["paths"][1]["path"][0], [5, 5, "T"])
        self.assertEqual(r["length_mm"], 9.5)
        self.assertFalse(r["trial_copper"]["opens"])

    def test_subgrid_wall(self):
        b = board()
        b.pop("via")
        b["grid"] = 1
        b["blockers"] = [dict(box=[4.45, 0, 4.55, 10], layers=["T"])]
        r = self.route(b)
        self.assertEqual(r["status"], "BLOCKED")
        self.assertGreater(r["refinements"], 0)
        self.assertNotIn("paths", r)
        b["blockers"][0]["box"][3] = 6
        r = self.route(b)
        self.assertEqual(r["status"], "CANDIDATE")
        self.assertGreater(r["length_mm"], 8)

    def test_plane_blocks_through_via(self):
        b = board()
        b["stack"][1:1] = [dict(id=k, role="plane") for k in ["a", "z"]]
        b["via"]["windows"] = [dict(box=[4, 4, 6, 6])]
        b["ports"]["right"]["layer"] = "B"
        self.assertEqual(len(self.route(b)["vias"]), 1)
        b["blockers"] = [dict(box=[4, 4, 6, 6], layers=["z"])]
        self.assertEqual(self.route(b)["status"], "BLOCKED")

    def test_reference_no_fallback(self):
        b = board()
        b["stack"][1:1] = [dict(id=k, role="plane") for k in ["a", "z"]]
        b["requests"][0]["reference"] = True
        b["references"] = {
            "T": dict(layer="a", box=[0, 0, 10, 10]),
            "B": dict(layer="z", box=[0, 0, 10, 10]),
        }
        b["ports"]["right"]["layer"] = "B"
        self.assertEqual(self.route(b)["status"], "BLOCKED")
        b["ports"]["right"]["layer"] = "T"
        b["references"]["T"]["box"][2] = 7
        self.assertEqual(self.route(b)["status"], "BLOCKED")

    def test_atomic_retry(self):
        b = board()
        b["ports"].update(low=pad(5, 0.4, "X"), high=pad(5, 9.6, "X"))
        b["ports"]["left"]["at"][0] = 0.4
        b["ports"]["right"]["at"][0] = 9.6
        b["requests"].append(dict(net="X", a="low", b="high", layers=["T"], width=0.2))
        r = self.route(dict(b, attempts=1))
        self.assertEqual(r["status"], "BLOCKED")
        self.assertNotIn("paths", r)
        r = self.route(b)
        self.assertEqual(r["order"], ["X", "A"])
        self.assertEqual(r["history"][0]["failed"], "X")
        self.assertEqual(len(r["vias"]), 2)
        self.assertEqual(r["trial_copper"]["shorts"], [])

    def test_no_narrowing_or_partial_budget(self):
        b = board()
        r = self.route(dict(b, budget=1))
        self.assertEqual((r["status"], r["expanded"]), ("INCOMPLETE", 1))
        self.assertNotIn("paths", r)
        b["blockers"] = [dict(layers=["T", "B"], box=[4, y, 6, z]) for y, z in [(0, 4.7), (5.3, 10)]]
        self.assertEqual(self.route(b)["status"], "CANDIDATE")
        b["requests"][0]["width"] = 0.4
        self.assertEqual(self.route(b)["status"], "BLOCKED")

    def test_exact_and_interior(self):
        b = board()
        b["ports"]["left"] = pad(1.055, 5)
        self.assertEqual(self.route(b)["access"]["left"], (1.055, 5, "T"))
        b["pad_access"] = "interior"
        self.assertEqual(self.route(b)["access"]["left"], (1, 5, "T"))
        b["ports"]["left"]["radius"] = 0.12
        self.assertEqual(self.route(b)["access"]["left"], (1.055, 5, "T"))

    def test_bad_requests(self):
        for edit in [
            dict(protected_nets=["A"]),
            dict(placement={}),
            dict(grid=0),
            dict(via=dict(hole=0.6, diameter=0.5)),
            dict(pad_access="unchecked"),
        ]:
            with self.assertRaises(ValueError):
                self.route(dict(board(), **edit))
        b = board()
        b["ports"]["extra"] = pad(2, 2)
        with self.assertRaises(ValueError):
            self.route(b)
        b = board()
        b["stack"][1]["role"] = "plane"
        with self.assertRaises(ValueError):
            self.route(b)

    def test_physical_check_detects_broken_path(self):
        b = board()
        r = self.route(b)
        r["paths"][0]["path"][-1][0] = 8
        self.assertIn("A", Router(b).verify(r["paths"], [])["opens"])

    def test_clearance_and_per_net_via_policy(self):
        b = board()
        b["ports"]["right"]["layer"] = "B"
        b["requests"][0]["allow_vias"] = False
        self.assertEqual(self.route(b)["status"], "BLOCKED")
        b["requests"][0]["clearance"] = 0.05
        with self.assertRaises(ValueError):
            self.route(b)
        b = board()
        b["ports"].update(p=pad(1, 5.6, "B"), q=pad(9, 5.6, "B"))
        b["requests"].append(dict(net="B", a="p", b="q", layers=["T"], width=0.2, clearance=0.5))
        # Port ordering must not weaken the stricter net's rule.
        for _ in range(2):
            self.assertEqual(self.route(b)["status"], "BLOCKED")
            b["ports"] = dict(reversed(b["ports"].items()))
        b = board()
        b["edge_clearance"] = 0.9
        self.assertEqual(self.route(b)["status"], "BLOCKED")

    def test_thin_cutout_and_rotated_pad(self):
        b = board()
        b["ports"]["left"] = dict(at=[1, 5], kind="oval", size=[1.3, 0.4], angle=45, layer="T", net="A")
        b["outline"] = dict(
            polygon=[[0, 0], [10, 0], [10, 10], [0, 10]], holes=[[[4, 4], [5, 4], [5, 6], [4, 6]]]
        )
        r = self.route(b)
        self.assertEqual(r["trial_copper"]["status"], "CHECKED")
        self.assertGreater(r["length_mm"], 8)

    def test_fixed_copper_and_plane_reservation(self):
        b = board()
        b["blockers"] = [dict(path=[[5, 0], [5, 10]], width=0.2, layers=["T"])]
        self.assertEqual(len(self.route(b)["vias"]), 2)
        b["blockers"].append(dict(box=[0, 0, 10, 10], layers=["B"]))
        self.assertEqual(self.route(b)["status"], "BLOCKED")

    def test_multi_layer_constraints_on_same_net_vias(self):
        b = board()
        b["blockers"] = [dict(path=[[5, 0], [5, 10]], width=0.2, layers=["T"])]
        b["ports"]["third"] = pad(8, 8, "A", "B")
        b["requests"] = [dict(net="A", terminals=list(b["ports"]), layers=["T", "B"], width=0.2)]
        r = self.route(b)
        from itertools import combinations

        for a, z in combinations(r["vias"], 2):
            self.assertGreaterEqual(math.dist(a["at"], z["at"]), 0.75)
        self.assertEqual(r["trial_copper"]["status"], "CHECKED")

    def test_unsupported_constraints_not_silently_ignored(self):
        b = board()
        b["ports"]["left"]["pth"] = True
        with self.assertRaises(ValueError):
            self.route(b)
        b = board()
        b["via"]["type"] = "blind"
        with self.assertRaises(ValueError):
            self.route(b)
        b = board()
        b["requests"][0]["max_length"] = 1
        with self.assertRaises(ValueError):
            self.route(b)

    def test_cli_and_snapshot_identity(self):
        import hashlib
        import subprocess

        source = ROOT / "assets" / "autoroute.json"
        run = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / "pcb.py"), "autoroute", str(source)],
            cwd=self.exe.parent,
            capture_output=True,
            check=True,
        )
        result = json.loads(run.stdout)
        self.assertTrue(result["ok"])
        self.assertEqual(result["snapshot"]["sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertEqual(result["status"], "CANDIDATE")
