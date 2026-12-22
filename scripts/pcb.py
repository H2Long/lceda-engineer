"""Read-only placement trials and line/via metrics for normalized PCB snapshots."""
import argparse
from collections import defaultdict
from hashlib import sha256
from itertools import combinations, product
import json
import math
from pathlib import Path
import sys


IDENTITY = ("project_id", "board_id", "pcb_id", "frame", "scope")
EPS = 1e-9


def require(condition, message):
    if not condition:
        raise ValueError(message)


def label(value):
    require(isinstance(value, str) and value.strip(), "expected a nonempty identifier")
    return value


def number(value):
    require(type(value) in (float, int) and math.isfinite(value), "expected finite number")
    return value


def positive(value):
    require(number(value) > 0, "expected positive measurement")
    return value


def point(value):
    require(isinstance(value, list) and len(value) == 2, "expected [x,y]")
    return tuple(map(number, value))


def rect(value):
    require(isinstance(value, list) and len(value) == 4, "expected [x0,y0,x1,y1]")
    x0, y0, x1, y1 = map(number, value)
    require(x0 < x1 and y0 < y1, "invalid rectangle")
    return x0, y0, x1, y1


def unique_keys(items):
    result = {}
    for key, val in items:
        require(key not in result, f"duplicate key: {key}")
        result[key] = val
    return result


def load(path):
    data = path.read_bytes()
    obj = json.loads(data, object_pairs_hook=unique_keys)
    while isinstance(obj, dict) and "ok" in obj:
        require(obj["ok"] is True, "unsuccessful CLI envelope")
        obj = obj["value"]
    require(isinstance(obj, dict) and obj.get("units") == "mm", "normalized mm input required")
    meta = {key: label(obj[key]) for key in (*IDENTITY, "revision")}
    meta["sha256"] = sha256(data).hexdigest()
    return meta, obj


def transform(p, pivot, angle, shift):
    x, y = p[0] - pivot[0], p[1] - pivot[1]
    for _ in range(angle // 90):
        x, y = -y, x
    return x + pivot[0] + shift[0], y + pivot[1] + shift[1]


def transformed_box(box, move):
    a, b = move(box[:2]), move(box[2:])
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def intersects(a, b):
    return not (a[2] <= b[0]+EPS or b[2] <= a[0]+EPS or
                a[3] <= b[1]+EPS or b[3] <= a[1]+EPS)


def crosses(first, second):
    """Strict interior crossing. Coincidence, tangency and shared endpoints excluded."""
    def side(p, q, r):
        area = (q[0]-p[0])*(r[1]-p[1]) - (q[1]-p[1])*(r[0]-p[0])
        return 0 if abs(area) <= EPS else (1 if area > 0 else -1)
    a, b, net = first
    c, d, other = second
    return (net != other and side(a, b, c)*side(a, b, d) < 0
            and side(c, d, a)*side(c, d, b) < 0)


def place(obj):
    pivot = point(obj["pivot"])
    left, bottom, right, top = rect(obj["window"])
    require(isinstance(obj["obstacles"], dict), "expected named obstacle rectangles")
    obstacles = {label(k): rect(v) for k, v in obj["obstacles"].items()}
    angles, shifts = obj["angles"], obj["shifts"]
    require(isinstance(angles, list) and angles and all(
        type(a) is int and a in (0, 90, 180, 270) for a in angles), "invalid angles")
    require(isinstance(shifts, list) and shifts, "no translations supplied")
    trials = set(product(angles, map(point, shifts)))
    trials.add((0, (0, 0)))  # Always report the original as a control.
    members, moving = {}, {}
    require(isinstance(obj["members"], dict) and obj["members"], "empty group")
    require(isinstance(obj["fixed_pads"], dict), "expected fixed_pads object")
    fixed = {label(k): point(p) for k, p in obj["fixed_pads"].items()}
    for ref, item in obj["members"].items():
        label(ref)
        require(item["locked"] is False, f"locked group member: {ref}")
        members[ref] = point(item["anchor"]), rect(item["box"])
        require(isinstance(item["pads"], dict), f"expected pad map: {ref}")
        for key, p in item["pads"].items():
            key = label(key)
            require(key not in fixed and key not in moving, f"duplicate pad: {key}")
            moving[key] = point(p)
    require(isinstance(obj["links"], list) and obj["links"], "no links")
    links, net_for_pad, seen = [], {}, set()
    for link in obj["links"]:
        a, b, net = (label(link[k]) for k in ("a", "b", "net"))
        for pad in (a, b):
            require(pad in moving or pad in fixed, f"unknown endpoint: {pad}")
            require(net_for_pad.setdefault(pad, net) == net, f"net mismatch: {pad}")
        pair = tuple(sorted((a, b)))
        require(a != b and pair not in seen, f"duplicate or self link: {pair}")
        seen.add(pair)
        limit = positive(link["max_mm"]) if "max_mm" in link else None
        links.append((a, b, net, positive(link.get("weight", 1)), limit))
    require(any((a in moving) != (b in moving) for a, b, *_ in links),
            "need a link between the moving group and a fixed endpoint")

    candidates = []
    for angle, shift in sorted(trials):
        def move(p):
            return transform(p, pivot, angle, shift)

        rejected, boxes, anchors = [], {}, {}
        for ref, (anchor, box) in members.items():
            anchors[ref] = move(anchor)
            bounds = boxes[ref] = transformed_box(box, move)
            if (bounds[0] < left-EPS or bounds[1] < bottom-EPS or
                    bounds[2] > right+EPS or bounds[3] > top+EPS):
                rejected.append(f"outside:{ref}")
            for name, other in obstacles.items():
                if intersects(bounds, other):
                    rejected.append(f"blocked:{ref}:{name}")
        for a, b in combinations(boxes, 2):
            if intersects(boxes[a], boxes[b]):
                rejected.append(f"group_overlap:{a}:{b}")
        pads = {**fixed, **{k: move(p) for k, p in moving.items()}}
        flights = []
        weighted = total = 0.0
        for a, b, net, weight, limit in links:
            distance = math.dist(pads[a], pads[b])
            if limit is not None and distance > limit+EPS:
                rejected.append(f"span:{net}:{a}:{b}")
            weighted += distance * weight
            total += distance
            flights.append((pads[a], pads[b], net))
        candidates.append(dict(rotation_delta_deg=angle, shift_mm=shift,
                               original=(angle == 0 and shift == (0, 0)),
                               rejected_by=rejected, anchors_mm=anchors,
                               crossings=sum(crosses(*pair) for pair in combinations(flights, 2)),
                               weighted_span=round(weighted, 6), span_mm=round(total, 6)))
    candidates.sort(key=lambda c: (bool(c["rejected_by"]), c["crossings"],
                                   c["weighted_span"], not c["original"],
                                   math.hypot(*c["shift_mm"])))
    return dict(candidates=candidates, feasible_count=sum(not c["rejected_by"] for c in candidates),
                coverage="2D padded boxes and declared straight flylines only. Check escape, "
                         "return paths, polarity, copper, mechanical fit and DRC separately.")


def routes(obj):
    lines, vias = obj["lines"], obj["vias"]
    require(isinstance(lines, list) and isinstance(vias, list), "expected lines and vias arrays")
    require(lines or vias, "empty scope, check source and filters")
    counts = obj["counts"]
    for key, actual in (("lines", len(lines)), ("vias", len(vias))):
        require(type(counts[key]) is int and counts[key] == actual,
                f"source count mismatch: {key}")
    nodes = defaultdict(list)
    nets, issues = {}, []
    edges = set()
    geometry = defaultdict(list)
    ids = set()

    def register(entry, kind):
        key = kind, label(entry["id"])
        require(key not in ids, f"duplicate {kind} ID: {key[1]}")
        ids.add(key)
        net = label(entry["net"])
        return nets.setdefault(net, dict(lines=0, vias=0, length_mm=0.0,
                                         min_width_mm=None, narrowest_line_id=None))

    for line in lines:
        record = register(line, "line")
        net, layer = line["net"], line["layer_id"]
        require(type(layer) in (int, str) and str(layer).strip(), "layer_id required")
        start, end = point(line["start_mm"]), point(line["end_mm"])
        width = positive(line["width_mm"])
        length = math.dist(start, end)
        require(length > EPS, f"zero length: {line['id']}")
        record["lines"] += 1
        record["length_mm"] += length
        if record["min_width_mm"] is None or width < record["min_width_mm"]:
            record.update(min_width_mm=width, narrowest_line_id=line["id"])
        edge = (net, layer, *sorted((start, end)))
        if edge in edges:
            issues.append(dict(kind="repeated_span", net=net, layer=layer, at=start, id=line["id"]))
        edges.add(edge)
        geometry[net].append(json.dumps([layer, *sorted((start,end)), width]))
        angle = math.degrees(math.atan2(end[1]-start[1], end[0]-start[0]))
        if abs(angle - 45*round(angle/45)) > 1:
            issues.append(dict(kind="off_grid_angle", net=net, layer=layer, at=start, id=line["id"]))
        if length < 2*width:
            issues.append(dict(kind="shorter_than_2W", net=net, layer=layer, at=start, id=line["id"]))
        nodes[net, layer, start].append((end, line["id"]))
        nodes[net, layer, end].append((start, line["id"]))
    for via in vias:
        register(via, "via")["vias"] += 1
    for (net, layer, p), neighbors in nodes.items():
        if len(neighbors) < 2:
            continue
        if len(neighbors) > 2:
            kind = "branch_candidate"
        else:
            a, b = (n[0] for n in neighbors)
            ax, ay = a[0]-p[0], a[1]-p[1]
            bx, by = b[0]-p[0], b[1]-p[1]
            degrees = math.degrees(math.atan2(abs(ax*by-ay*bx), ax*bx+ay*by))
            if degrees > 91:
                continue
            kind = "acute_or_reversal" if degrees < 89 else "right_angle"
        issues.append(dict(kind=kind, net=net, layer=layer, at=p, ids=[n[1] for n in neighbors]))
    for record in nets.values():
        record["length_mm"] = round(record["length_mm"], 6)
    total = dict(lines=len(lines), vias=len(vias), nets=len(nets),
                 length_mm=round(sum(n["length_mm"] for n in nets.values()), 6))
    for kind in ("off_grid_angle", "shorter_than_2W", "right_angle", "acute_or_reversal",
                 "branch_candidate", "repeated_span"):
        total[kind] = sum(entry["kind"] == kind for entry in issues)
    hashes = {net:sha256(json.dumps(sorted(parts)).encode()).hexdigest()
              for net,parts in geometry.items()}
    return dict(total=total, by_net=nets, review=issues, line_geometry_sha256=hashes,
                coverage="Straight lines, exact co-layer endpoints and via counts only. "
                         "No arcs, interior intersections, pad/via joins, copper, opens, "
                         "clearance, current capacity, return path or DRC verdict.")


def compare(before, after):
    old, new = before["by_net"], after["by_net"]
    changed = {}
    for key in sorted(old.keys() & new.keys()):
        a, b = old[key], new[key]
        if any(a[k] != b[k] for k in ("lines", "vias", "length_mm", "min_width_mm")):
            changed[key] = dict(before=a, after=b)
    h1,h2 = before["line_geometry_sha256"],after["line_geometry_sha256"]
    moved = sorted(n for n in h1.keys()|h2.keys() if h1.get(n)!=h2.get(n))
    return dict(changed_line_geometry=moved, added_nets=sorted(new.keys()-old.keys()), missing_nets=sorted(old.keys()-new.keys()),
                metrics_changed=changed,
                delta={k: round(after["total"][k]-v, 6) for k, v in before["total"].items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("place", "routes", "plan", "autoroute", "channels", "copper", "cam", "power", "assembly"):
        action = commands.add_parser(name)
        action.add_argument("snapshot", type=Path)
        if name == "routes":
            action.add_argument("--before", type=Path)
        if name == "cam":
            action.add_argument("archive", type=Path)
    args = parser.parse_args()
    meta, obj = load(args.snapshot)
    if args.command == "place":
        result = place(obj)
        valid = result["feasible_count"] > 0
    elif args.command == "routes":
        result = routes(obj)
        valid = True
        if args.before:
            prior, raw = load(args.before)
            for key in IDENTITY:
                require(meta[key] == prior[key], f"comparison scope mismatch: {key}")
            result.update(before=prior, comparison=compare(routes(raw), result))
    else:
        if args.command == "autoroute":
            from autoroute import autoroute
            result = autoroute(obj)
        elif args.command in ("plan","channels"):
            from planner import plan, channels
            result = (plan if args.command=="plan" else channels)(obj)
        elif args.command == "copper":
            from copper import connectivity, copper_model
            result = connectivity(obj, *copper_model(obj))
        elif args.command == "cam":
            from cam import check_zip
            result = check_zip(obj,args.archive)
        else:
            from engineering import assembly, power
            result = (assembly if args.command=="assembly" else power)(obj)
        valid = result["status"] in ("CANDIDATE","CHECKED")
    print(json.dumps(dict(ok=valid, snapshot=meta, **result), ensure_ascii=False, allow_nan=False))
    return 0 if valid else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as err:
        print(json.dumps({"ok": False, "error": str(err), "type": type(err).__name__}, ensure_ascii=False))
        sys.exit(2)
