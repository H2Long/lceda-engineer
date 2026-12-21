"""Black-box checks using synthetic input only. Run python3 -m unittest discover -s tests."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


def line(name, a, b, net="S", layer=1, width=0.2):
    return dict(id=name, net=net, layer_id=layer, start_mm=a, end_mm=b, width_mm=width)


def board(*lines):
    return dict(project_id="demo", board_id="A", pcb_id="A", scope="all",
                frame="top", revision="r1", units="mm", lines=list(lines), vias=[],
                counts=dict(lines=len(lines), vias=0))


class Tests(unittest.TestCase):
    def setUp(self):
        self.group = json.loads((ROOT / "assets/placement.json").read_text())

    def call(self, mode, data, before=None, code=0):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = [sys.executable, str(ROOT / "scripts/pcb.py"), mode, "data.json"]
            (root / "data.json").write_text(json.dumps(data))
            if before is not None:
                (root / "before.json").write_text(json.dumps(before))
                args.extend(["--before", "before.json"])
            run = subprocess.run(args, capture_output=True, text=True, cwd=tmp)
            self.assertEqual(run.returncode, code, run.stdout + run.stderr)
            self.assertEqual(json.loads((root / "data.json").read_text()), data)
            result = json.loads(run.stdout)
            self.assertIs(result["ok"], code == 0)
            return result

    def test_rank(self):
        r = self.call("place", self.group)
        best = r["candidates"][0]
        self.assertEqual(len(r["candidates"]), 12)
        self.assertEqual(best["rotation_delta_deg"], 180)
        self.assertEqual(best["anchors_mm"]["R1"], [7, 6])
        self.assertTrue(next(c for c in r["candidates"] if c["original"])["rejected_by"])

    def test_rigid_group(self):
        self.group["members"]["C1"] = dict(anchor=[8, 8], locked=False,
                                            box=[7.6, 7.6, 8.4, 8.4], pads={})
        self.group["obstacles"] = {}
        r = self.call("place", self.group)
        for c in r["candidates"]:
            a, b = (c["anchors_mm"][k] for k in ("R1", "C1"))
            dx, dy = [(0, 2), (-2, 0), (0, -2), (2, 0)][c["rotation_delta_deg"]//90]
            self.assertEqual([a[0]+dx, a[1]+dy], b)

    def test_crossings(self):
        self.group.update(fixed_pads={"A": [4, 8], "B": [12, 8]},
                          links=[dict(a="R1.1", b="A", net="A"), dict(a="R1.2", b="B", net="B")],
                          angles=[0, 180], shifts=[[0, 0]])
        r = self.call("place", self.group)
        self.assertEqual([c["crossings"] for c in r["candidates"]], [0, 1])

    def test_no_legal_option(self):
        self.group["obstacles"]["block"] = self.group["window"]
        r = self.call("place", self.group, code=1)
        self.assertEqual(r["feasible_count"], 0)

    def test_locked(self):
        self.group["members"]["R1"]["locked"] = True
        self.call("place", self.group, code=2)

    def test_unknown_endpoint_and_ambiguous_net(self):
        self.group["links"][0]["b"] = "unknown"
        self.call("place", self.group, code=2)
        self.group["links"][0]["b"] = "R2.1"
        self.call("place", self.group, code=2)

    def test_geometry(self):
        data = board(line("1", [0, 0], [1, 0]), line("2", [1, 0], [1, 1]),
                     line("3", [1, 1], [0, 0], width=0.15))
        r = self.call("routes", dict(ok=True, value=data))
        self.assertEqual(r["total"]["right_angle"], 1)
        self.assertEqual(r["total"]["acute_or_reversal"], 2)
        self.assertAlmostEqual(r["total"]["length_mm"], 3.414214)
        self.assertEqual(r["by_net"]["S"]["narrowest_line_id"], "3")

    def test_layer_net_isolation(self):
        r = self.call("routes", board(line("1", [0, 0], [1, 0]),
                                       line("2", [1, 0], [1, 1], layer=2),
                                       line("3", [1, 0], [1, 1], net="A")))
        self.assertEqual(r["review"], [])

    def test_missing_net(self):
        after = board(line("1", [0, 0], [1, 0]))
        before = board(*after["lines"], line("2", [2, 0], [2, 1], net="D"))
        before.update(vias=[dict(id="v", net="D")], counts=dict(lines=2, vias=1))
        c = self.call("routes", after, before)["comparison"]
        self.assertEqual(c["missing_nets"], ["D"])
        self.assertEqual(c["delta"]["vias"], -1)

    def test_bad_scope(self):
        data = board(line("1", [0, 0], [1, 0]))
        for key in ("pcb_id", "frame", "scope", "project_id", "board_id"):
            self.call("routes", data, {**data, key: "other"}, code=2)

    def test_incomplete_data(self):
        a = line("1", [0, 0], [1, 0])
        for data in (board(), board(a, a), dict(board(a), units="mil"),
                     dict(board(a), vias=None), dict(board(a), lines=[]),
                     dict(ok=True, value=dict(ok=False, value=board(a))),
                     board(dict(a, width_mm=-1)), board(dict(a, width_mm=True))):
            self.call("routes", data, code=2)
