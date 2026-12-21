"""Offline positive Gerber / Excellon ZIP reader, explicit layer and drill mapping."""
from hashlib import sha256
from io import BytesIO
from itertools import groupby
import re
import warnings
from zipfile import ZipFile

from gerbonara import ExcellonFile, GerberFile, graphic_primitives as gp
from gerbonara.utils import MM, approximate_arc
import shapely as sh
from shapely import Point, Polygon, LineString, box, affinity

from copper import stack, polygons, connectivity
from pcb import label, require, positive, number, unique_keys
import json


def primitive(p):
    if isinstance(p, gp.Circle):
        return Point(p.x, p.y).buffer(p.r, quad_segs=32)
    if isinstance(p, gp.Rectangle):
        g = box(p.x-p.w/2, p.y-p.h/2, p.x+p.w/2, p.y+p.h/2)
        return affinity.rotate(g, -p.rotation, origin=(p.x,p.y), use_radians=True)
    if isinstance(p, gp.ArcPoly):
        g = Polygon(p.approximate_arcs(max_error=0.001).outline)
        if not g.is_valid:
            warnings.warn("region required polygon repair, inspect source image")
            return sh.union_all(list(polygons(sh.make_valid(g))))
        return g
    if isinstance(p, gp.Arc):
        coords = list(approximate_arc(p.cx,p.cy,p.x1,p.y1,p.x2,p.y2,p.clockwise,max_error=0.001))
    elif isinstance(p, gp.Line):
        coords = [(p.x1,p.y1),(p.x2,p.y2)]
    else:
        raise ValueError(f"unhandled CAM shape {type(p).__name__}")
    return LineString(coords).buffer(p.width/2, quad_segs=32)


def read_layer(src):
    # Ordered dark/clear polarity is distinct from an inverted whole image.
    require(not re.search(r"IPNEG|FilePolarity,Negative", src, re.I),
            "negative image needs explicit normalization with the actual board outline")
    layer = GerberFile.from_string(src)
    primitives = (p for obj in layer.objects for p in obj.to_primitives(unit=MM))
    g = Polygon()
    for dark, batch in groupby(primitives, lambda p:p.polarity_dark):
        masks = sh.union_all([primitive(p) for p in batch])
        g = g.union(masks) if dark else g.difference(masks)
    require(not g.is_empty, "empty Gerber copper layer")
    return g


def probe_pads(doc, layers):
    """Optional same-export smoke test. Never an independent source of net intent."""
    fields = ["PIN_NO","PIN_NAME","PIN_X","PIN_Y","LAYER","PIN_TYPE","NET_NAME",
              "NET_TYPE","PAD_SHAPE","PAD_SIZEX","PAD_SIZEY","HOLE_SIZE","HOLE_LEN","PAD_ANGLE"]
    require(doc["pins"]["fields"] == fields, "unexpected FlyingProbe columns")
    factor = {"mil":0.0254,"mm":1}[doc["lengthUnit"]]
    seen, pads = set(), []
    for row in doc["pins"]["rows"]:
        i,name,x,y,side,kind,net,_,s,w,h,d,length,angle = row
        require(kind in ("SMD","DIP") and side in ("T","B"), "unsupported probe pin type")
        require(angle in (0,90,180,270), "verify arbitrary angle mapping independently")
        key = tuple(row[1:])
        if key in seen and kind == "DIP":
            continue
        seen.add(key)
        targets = [layers[0], layers[-1]] if kind=="DIP" else [layers[0 if side=="T" else -1]]
        pads.append(dict(id=f"{i}-{label(name)}",net=label(net),layers=targets,
                         at=[number(x)*factor,number(y)*factor],pth=kind=="DIP",
                         size=[positive(w)*factor,positive(h)*factor],angle=angle,
                         kind={"C":"circle","R":"rect","O":"oval"}[s]))
    return pads


def check_zip(data, path):
    cfg = data["cam"]
    require(set(cfg["files"]) == set(stack(data)), "require every copper layer file")
    content = path.read_bytes()
    digest = sha256(content).hexdigest()
    require(digest == cfg["sha256"], "CAM SHA256 mismatch")
    mapped = list(cfg["files"].values())
    for k in ("pth", "npth"):
        require(isinstance(cfg[k], list), "declare drill groups, even when empty")
        mapped.extend(cfg[k])
    require(len(mapped) == len(set(mapped)), "duplicate CAM file mapping")
    drills, seen = [], set()
    with warnings.catch_warnings(record=True) as notices, ZipFile(BytesIO(content)) as z:
        warnings.simplefilter("always")
        require(len(z.namelist()) == len(set(z.namelist())), "duplicate ZIP member")
        require(sum(i.file_size for i in z.infolist()) < 256*1024*1024, "oversize CAM archive")
        for member in z.namelist():
            if re.search(r"\.(gtl|gbl|g\d+|g[lp]\d+|drl|xln)$", member, re.I):
                require(member in mapped, f"unmapped copper/drill file: {member}")

        def raw(name):
            return z.read(label(name)).decode("utf-8-sig")

        if "probe" in cfg:
            require("pads" not in data, "choose independent pads or diagnostic probe mode")
            rows = json.loads(raw(cfg["probe"]),object_pairs_hook=unique_keys)
            data = dict(data,pads=probe_pads(rows,list(stack(data))))
        layers = {k:read_layer(raw(n)) for k,n in cfg["files"].items()}
        for kind in ("pth","npth"):
            for member in cfg[kind]:
                src = raw(member)
                plated = kind == "pth"
                wrong = "NON_PLATED" if plated else "PLATED"
                require(not re.search(r";\s*TYPE\s*=\s*"+wrong+r"\s*$",src,re.I|re.M),
                        "plating declaration mismatch")
                drill_file = ExcellonFile.from_string(src)
                require(drill_file.objects, "empty drill file")
                for obj in drill_file.objects:
                    for p in obj.to_primitives(unit=MM):
                        require(isinstance(p,(gp.Circle, gp.Line)), "unsupported routed slot")
                        g = primitive(p)
                        key = (g.normalize().wkb, plated)
                        if key not in seen:
                            drills.append((g,plated))
                            seen.add(key)
    result = connectivity(data, layers, drills)
    result["cam_sha256"] = digest
    result["parser_notes"] = sorted(set(str(w.message) for w in notices))
    result["pad_source"] = "same_zip_probe" if "probe" in cfg else "supplied_manifest"
    if notices or "probe" in cfg:
        result["status"] = "REVIEW"
    return result
