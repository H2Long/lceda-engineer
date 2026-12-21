"""Physical connectivity on 2/4 copper layers. No editor access."""
from collections import defaultdict

import shapely as sh
from shapely import Point, Polygon, LineString, box, affinity
from pcb import require, label, point, rect, positive, number


def stack(data):
    layers = data["stack"]
    require(isinstance(layers, list) and len(layers) in (2, 4), "expected 2 or 4 copper layers")
    roles = {}
    for layer in layers:
        name = label(layer["id"])
        require(name not in roles and layer["role"] in ("signal", "plane"), "bad layer or role")
        roles[name] = layer["role"]
    return roles


def levels(obj, layers):
    ids = obj["layers"]
    require(isinstance(ids, list) and ids and len(set(ids)) == len(ids)
            and set(ids) <= set(layers), "invalid layer set")
    return ids


def shape(spec):
    keys = set(spec) & {"box", "circle", "path", "polygon", "size"}
    require(len(keys) == 1, "specify exactly one geometry")
    if "box" in keys:
        g = box(*rect(spec["box"]))
    elif "circle" in keys:
        x, y, r = spec["circle"]
        g = Point(number(x), number(y)).buffer(positive(r), quad_segs=32)
    elif "polygon" in keys:
        g = Polygon(list(map(point, spec["polygon"])),
                    [list(map(point, ring)) for ring in spec.get("holes", [])])
    elif "path" in keys:
        g = LineString(list(map(point, spec["path"]))).buffer(positive(spec["width"])/2, quad_segs=32)
    else:
        x, y = point(spec["at"])
        w, h = map(positive, spec["size"])
        kind = spec["kind"]
        require(kind in ("rect", "oval", "circle"), "unsupported pad geometry")
        if kind == "rect":
            g = box(x-w/2, y-h/2, x+w/2, y+h/2)
        elif w == h:
            g = Point(x, y).buffer(w/2, quad_segs=32)
        else:
            require(kind == "oval", "unequal circle diameters")
            a, b = max(0, w-h)/2, max(0, h-w)/2
            g = LineString([(x-a, y-b), (x+a, y+b)]).buffer(min(w,h)/2, quad_segs=32)
        g = affinity.rotate(g, number(spec.get("angle", 0)), origin=(x,y))
    require(g.is_valid and g.area > 0, "empty or invalid shape")
    return g


def polygons(g):
    if g.is_empty:
        return
    if g.geom_type == "Polygon":
        yield g
    elif hasattr(g, "geoms"):
        for part in g.geoms:
            yield from polygons(part)


def copper_model(data):
    roles = stack(data)
    copper = {layer: [] for layer in roles}
    require(data["copper"], "empty copper")
    for obj in data["copper"]:
        g = shape(obj)
        for layer in levels(obj, roles):
            copper[layer].append(g)
    drills = []
    for obj in data["drills"]:
        require("layers" not in obj or set(levels(obj, roles)) == set(roles),
                "blind/buried drill unsupported")
        require(type(obj["plated"]) is bool, "missing plating")
        drills.append((shape(obj), obj["plated"]))
    return {k: sh.union_all(v) for k,v in copper.items()}, drills


def connectivity(data, copper, drills):
    roles = stack(data)
    require(set(copper) == set(roles), "stack/copper mismatch")
    require(data["pads"] and type(data["pad_count"]) is int and
            len(data["pads"]) == data["pad_count"], "pad coverage list incomplete")
    fraction = positive(data.get("min_coverage", 0.99))
    require(fraction <= 1, "invalid coverage tolerance")
    holes = [g for g, _ in drills]
    tree = sh.STRtree(holes)
    for i, g in enumerate(holes):
        for j in tree.query(g, predicate="intersects"):
            require(j == i, f"overlapping drills {i},{j}")
    drilled = sh.union_all(holes)
    regions, layer_of = [], []
    for k, g in copper.items():
        for poly in polygons(g.difference(drilled)):
            regions.append(poly)
            layer_of.append(k)
    require(regions, "no remaining copper")
    index = sh.STRtree(regions)
    parent = list(range(len(regions)))

    def root(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return int(i)

    weak_holes = []
    for i, (hole, plated) in enumerate(drills):
        if not plated:
            continue
        # Only actual barrel contact connects planes. Never infer from bounding boxes.
        touching = [int(j) for j in index.query(hole)
                    if regions[j].intersection(hole.boundary).length > 1e-7]
        for j in touching[1:]:
            parent[root(j)] = root(touching[0])
        if len({layer_of[j] for j in touching}) < 2:
            weak_holes.append(dict(drill=i, at=list(hole.centroid.coords[0])))
    names, contacts, groups = set(), defaultdict(set), defaultdict(set)
    problems, collisions, pad_geoms, pad_info = [], [], [], []
    for pad in data["pads"]:
        name = label(pad["id"])
        require(name not in names, f"duplicate physical pad: {name}")
        names.add(name)
        net = pad["net"]
        if net is not None:
            label(net)
        g = shape(pad)
        targets = levels(pad, roles)
        remain = g.difference(drilled)
        if pad.get("pth", False):
            require(type(pad["pth"]) is bool, "pth must be boolean")
            if not any(drills[i][1] and g.covers(holes[i].centroid) for i in tree.query(g)):
                problems.append(dict(pad=name, issue="missing_plated_hole"))
        for k in targets:
            pad_info.append((k, name, net))
            pad_geoms.append(g)
            hits = [int(j) for j in index.query(g) if layer_of[j] == k and
                    regions[j].intersection(g).area > 1e-10]
            area = sum(regions[j].intersection(g).area for j in hits)
            ratio = area / remain.area if remain.area else 0
            if ratio+1e-9 < fraction or len({root(j) for j in hits}) != 1:
                problems.append(dict(pad=name, layer=k, issue="coverage_or_split",
                                     fraction=round(ratio, 6)))
            for j in hits:
                contacts[root(j)].add((net, name))
                groups[net if net is not None else (name,)].add(root(j))
    pad_tree = sh.STRtree(pad_geoms)
    for i, g in enumerate(pad_geoms):
        for j in pad_tree.query(g, predicate="intersects"):
            if i < j and pad_info[i][0] == pad_info[j][0] and g.intersection(pad_geoms[j]).area > 1e-8:
                overlap = g.intersection(pad_geoms[j])
                x0,y0,x1,y1 = overlap.bounds
                collisions.append(dict(pads=[pad_info[i][1], pad_info[j][1]], layer=pad_info[i][0],
                                       nets=[pad_info[i][2],pad_info[j][2]],
                                       area_mm2=overlap.area, extent_mm=[x1-x0,y1-y0]))
    shorts = []
    for region, entries in contacts.items():
        if len({net if net is not None else (name,) for net,name in entries}) > 1:
            shorts.append(dict(region=region, nets=sorted({n for n,_ in entries if n is not None}),
                               pads=sorted(p for _,p in entries)))
    opens = {str(n): sorted(ids) for n,ids in groups.items() if len(ids) > 1}
    floating = {root(i) for i in parent} - contacts.keys()
    islands = [dict(layer=layer_of[i], bounds=list(g.bounds), area_mm2=round(g.area, 6))
               for i,g in enumerate(regions) if root(i) in floating]
    issues = bool(shorts or opens or problems or collisions or weak_holes)
    return dict(status="REVIEW" if issues or floating else "CHECKED",
                pad_count=len(names), copper_layers=list(roles), region_count=len(regions),
                plated=sum(int(p) for _,p in drills), non_plated=sum(int(not p) for _,p in drills),
                opens=opens, shorts=shorts, pad_issues=problems, pad_overlaps=collisions,
                weak_barrels=weak_holes, unassigned_copper=islands,
                coverage="Declared pads, filled copper and through drills only. Review unassigned "
                         "islands, NC intent, mask, thermal relief, board edges and native DRC separately.")
