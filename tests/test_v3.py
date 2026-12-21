"""Offline regression boards, independent of any user projects."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pcb import compare, routes
from copper import connectivity, copper_model
from cam import check_zip, read_layer
from engineering import power, assembly
from planner import channels, plan


def load(name):
    return json.loads((ROOT / "assets" / (name+".json")).read_text())


def fixed():
    board = load("trial4")
    del board["placement"]
    board["grid"] = 0.5
    return board


def via_board():
    b = fixed()
    b["blockers"] = []
    b["ports"]["R1.1"]["at"] = [1,5]
    b["ports"]["U1.1"].update(layer="B",at=[11,5])
    b["requests"][0].update(reference=False,layers=["T","B"])
    b["via"] = dict(diameter=.6,hole=.3,cost=2,windows=[dict(box=[4,3,8,7])])
    return b


class Planning(unittest.TestCase):
    def test_longer_but_reachable(self):
        choices = plan(load("trial4"))["candidates"]
        self.assertEqual([(c["span_mm"],c["status"]) for c in choices],
                         [(2.7,"CANDIDATE"),(1.8,"BLOCKED")])

    def test_owner_and_attached_guard(self):
        b = load("trial4")
        b["placement"]["owners"]["another"] = ["R1"]
        with self.assertRaises(ValueError):
            plan(b)
        del b["placement"]["owners"]["another"]
        b["placement"]["members"]["R1"]["free_smd"] = False
        with self.assertRaises(ValueError):
            plan(b)

    def test_protect(self):
        b = fixed()
        b["protected_nets"].append("S")
        with self.assertRaises(ValueError):
            plan(b)
        b = fixed()
        b["requests"][0]["layers"].append("I1")
        with self.assertRaises(ValueError):
            plan(b)

    def test_reference_gap(self):
        b = fixed()
        b["blockers"] = []
        self.assertEqual(plan(b)["status"],"CANDIDATE")
        b["references"]["T"]["box"] = [0,0,5,10]
        self.assertEqual(plan(b)["status"],"BLOCKED")

    def test_budget(self):
        b = fixed()
        b["budget"] = 1
        r = plan(b)
        self.assertEqual(r["status"], "INCOMPLETE")
        self.assertNotIn("paths",r)

    def test_two_layers(self):
        b = via_board()
        del b["stack"][1:3]
        del b["references"]
        self.assertEqual(plan(b)["status"],"CANDIDATE")

    def test_inner_signal(self):
        b = via_board()
        b["stack"][2]["role"] = "signal"
        b["ports"]["U1.1"]["layer"] = "I2"
        b["requests"][0]["layers"] = ["T","I2"]
        self.assertEqual(plan(b)["paths"][0]["path"][-1][-1],"I2")

    def test_through_hole_all_layers(self):
        b = via_board()
        r = plan(b)["paths"][0]["path"]
        jumps = [(a,c) for a,c in zip(r,r[1:]) if a[2]!=c[2]]
        self.assertEqual(len(jumps),1)
        self.assertEqual(jumps[0][0][:2], jumps[0][1][:2])
        for inner in ("I1","I2"):
            b["blockers"] = [dict(box=[4,3,8,7],layers=[inner])]
            self.assertEqual(plan(b)["status"],"BLOCKED")

    def test_channel_is_split(self):
        s = channels(load("trial4"))["sections"][0]
        self.assertGreater(s["total"],s["required"])
        self.assertLess(s["contiguous"],s["required"])
        self.assertTrue(s["bottleneck"])

    def test_joint_rollback(self):
        b = fixed()
        b.update(grid=1,blockers=[],requests=[
            dict(net=n,a=n+"1",b=n+"2",width=.2,layers=["T"]) for n in ("A","B")])
        xy = [[3,9],[6,1],[5,5],[4,2]]
        b["ports"]={k:dict(at=p,layer="T",net=k[0],radius=.2)
                    for k,p in zip(["A1","A2","B1","B2"],xy)}
        b["attempts"]=1
        self.assertNotIn("paths",plan(b))
        b["attempts"]=2
        result=plan(b)
        self.assertEqual(result["history"][0]["failed"],"B")
        self.assertEqual([p["net"] for p in result["paths"]],["B","A"])


def physical(b):
    return connectivity(b,*copper_model(b))


class Physical(unittest.TestCase):
    def test_through_signal(self):
        self.assertEqual(physical(load("copper4"))["status"],"CHECKED")

    def test_npth_no_connection(self):
        b = load("copper4")
        b["drills"][0]["plated"] = False
        self.assertIn("S",physical(b)["opens"])

    def test_missing_antipad(self):
        b = load("copper4")
        b["copper"][-1]["holes"].pop()
        self.assertEqual(physical(b)["shorts"][0]["nets"],["GND","S"])

    def test_orphan(self):
        b = load("copper4")
        b["copper"].append(dict(layers=["B"],circle=[5,1,.3]))
        r=physical(b)
        self.assertEqual(r["status"],"REVIEW")
        self.assertEqual(len(r["unassigned_copper"]),1)

    def test_missing_pad_and_split(self):
        b = load("copper4")
        b["pads"][1]["circle"]=[13,2,1]
        self.assertTrue(physical(b)["pad_issues"])
        b["pads"].pop()
        with self.assertRaises(ValueError):
            physical(b)

    def test_no_nc_merge(self):
        b = load("copper4")
        b["pads"][0]["net"]=b["pads"][1]["net"]=None
        self.assertTrue(physical(b)["shorts"])

    def test_duplicate_pad_overlap(self):
        b = load("copper4")
        b["pads"].append(dict(b["pads"][0],id="U3.1"))
        b["pad_count"]+=1
        self.assertTrue(physical(b)["pad_overlaps"])

    def test_blind_drill_refused(self):
        b = load("copper4")
        b["drills"][0]["layers"]=["T","I1"]
        with self.assertRaises(ValueError):
            physical(b)

    def test_shifted_line(self):
        def snapshot(x):
            lines = [dict(id=k,net="S",layer_id=1,start_mm=[v,1],end_mm=[v+2,1],width_mm=.2)
                     for k,v in (("1",1),("2",x))]
            b = load("copper4")
            b.update(counts=dict(lines=2,vias=0),lines=lines,vias=[],drills=[],pad_count=2,
                     pads=[dict(id=k,net="S",circle=[v,1,.05],layers=["T"])
                           for k,v in (("a",1.1),("b",4.9))],
                     copper=[dict(layers=["T"],path=[l["start_mm"],l["end_mm"]],width=.2)
                             for l in lines])
            return b
        a,b = snapshot(3),snapshot(3.6)
        delta = compare(routes(a),routes(b))
        self.assertFalse(any(delta["delta"].values()))
        self.assertEqual(delta["changed_line_geometry"],["S"])
        self.assertFalse(physical(a)["opens"])
        self.assertIn("S",physical(b)["opens"])


class Engineering(unittest.TestCase):
    def test_dc(self):
        b = load("checks")
        self.assertEqual(power(b)["status"],"CHECKED")
        b["paths"][0].update(limit_mv=1)
        self.assertEqual(power(b)["status"],"REVIEW")
        b["paths"][0]["return"]=[]
        with self.assertRaises(ValueError):
            power(b)

    def test_3d(self):
        b = load("checks")
        self.assertEqual(assembly(b)["status"],"CHECKED")
        b["bodies"][1]["bounds"]=[2,1,1,4,5,5]
        self.assertEqual(assembly(b)["risks"][0]["overlap_xyz"],[1,2,2])
        b["bodies"][1]["bounds"]=[2,1,4,4,5,5]
        self.assertFalse(assembly(b)["risks"])


HEADER = "%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.600*%\nD10*\n"


def stroke(a,b):
    return HEADER+f"X{a*100000}Y200000D02*\nX{b*100000}Y200000D01*\nM02*\n"


class Gerber(unittest.TestCase):
    def test_clear(self):
        src=HEADER+"X100000Y200000D03*\n%LPC*%\nX100000Y200000D03*\nM02*\n"
        with self.assertRaises(ValueError):
            read_layer(src)
        with self.assertRaises(ValueError):
            read_layer("%IPNEG*%\n"+stroke(1,3))

    def test_archive(self):
        b=load("copper4")
        config=dict(files=dict(T="a.GTL",I1="a.G1",I2="a.G2",B="a.GBL"),pth=["h.DRL"],npth=[])
        b["cam"]=config
        b["pads"][2]["circle"]=[2,2,.25]
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/"archive.zip"
            with ZipFile(file,"w") as z:
                for filename,span in zip(config["files"].values(),[(1,3),(1,2),(3,7),(7,9)]):
                    z.writestr(filename,stroke(*span))
                z.writestr("h.DRL","M48\nMETRIC,LZ,0000.00000\nT01C0.24\n%\nT01\n"
                           "X000300000Y000200000\nX000700000Y000200000\nM30\n")
            config["sha256"]=hashlib.sha256(file.read_bytes()).hexdigest()
            self.assertEqual(check_zip(b,file)["status"],"CHECKED")
            config.update(pth=[],npth=["h.DRL"])
            self.assertTrue(check_zip(b,file)["opens"])
            config["sha256"]="wrong"
            with self.assertRaises(ValueError):
                check_zip(b,file)


class Integration(unittest.TestCase):
    def test_doctor_blocks_early(self):
        from preflight import probe
        from types import SimpleNamespace
        calls=[]
        def run(argv, **kw):
            calls.append(argv[1:])
            return SimpleNamespace(returncode=0,stdout=json.dumps(
                dict(ok=True,value=dict(connected=True,versionMatch=False))))
        with self.assertRaises(ValueError):
            probe("lceda-pro",run)
        self.assertEqual(calls,[["doctor"]])

    def test_cli_only_reads(self):
        from preflight import probe
        from types import SimpleNamespace
        values = iter([dict(connected=True,versionMatch=True,endpoint="mock",bridgeVersion="v"),
                       dict(mode="HALF_OFFLINE"),[dict(origin="user",path="sensitive")]])
        calls=[]
        def run(argv, **kw):
            calls.append(argv[1:])
            return SimpleNamespace(returncode=0,stdout=json.dumps(dict(ok=True,value=next(values))))
        result = probe("lceda-pro",run)
        self.assertEqual(calls,[["doctor"],["mode","query"],["session","list"]])
        self.assertNotIn("sensitive", json.dumps(result))

    def test_probe(self):
        from cam import probe_pads
        row = [1,"J1_1",100,200,"T","DIP","GND","","C",60,60,32,32,0]
        pin = {"fields":"PIN_NO PIN_NAME PIN_X PIN_Y LAYER PIN_TYPE NET_NAME NET_TYPE PAD_SHAPE PAD_SIZEX PAD_SIZEY HOLE_SIZE HOLE_LEN PAD_ANGLE".split(),
               "rows":[row,[2]+row[1:]]}
        doc = {"lengthUnit":"mil","pins":pin}
        pads=probe_pads(doc,["T","I1","I2","B"])
        self.assertEqual(len(pads),1)
        self.assertEqual(pads[0]["layers"],["T","B"])
        self.assertEqual(pads[0]["at"],[2.54,5.08])
        pin["fields"].reverse()
        with self.assertRaises(ValueError):
            probe_pads(doc,["T","B"])

    def test_unmapped_inner_layer(self):
        b = load("copper4")
        b["cam"] = dict(files={"T":"a.GTL","B":"a.GBL","I1":"a.G1"})
        with self.assertRaisesRegex(ValueError,"every copper layer"):
            check_zip(b,Path("unused"))

    def test_repeated_layer(self):
        b = load("copper4")
        b["stack"][2]["id"]="I1"
        with self.assertRaises(ValueError):
            physical(b)
