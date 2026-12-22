"""Offline multi-terminal trial routing. Geometry stays in mm, indices go to C++."""

import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
import shapely as sh
from shapely import LineString, Point, box

from copper import levels, shape, stack, copper_model, connectivity
from pcb import label, number, point, positive, rect, require
from planner import expanded, limit


def compile_kernel(directory):
    compiler = shutil.which("g++") or shutil.which("clang++")
    require(compiler, "C++17 compiler required: install g++ or clang++")
    target = Path(directory) / ("router.exe" if os.name == "nt" else "router")
    source = Path(__file__).with_name("router.cpp")
    proc = subprocess.run(
        [compiler, "-std=c++17", "-O2", str(source), "-o", str(target)],
        capture_output=True,
        text=True,
        timeout=90,
    )
    require(proc.returncode == 0, proc.stderr[:2000])
    return target


def outer(spec):
    """Circumscribe round caps from copper.shape (32 segments per quadrant)."""
    g = shape(spec)
    if "circle" in spec or "path" in spec or spec.get("kind") in ("oval", "circle"):
        r = (
            spec["circle"][2]
            if "circle" in spec
            else spec["width"] / 2
            if "path" in spec
            else min(spec["size"]) / 2
        )
        return expanded(g, r * (1 / math.cos(math.pi / 128) - 1))
    return g


def inset(area, distance):
    return area.buffer(-distance / math.cos(math.pi / 64), quad_segs=16)


def axis(lo, hi, grid, values):
    count = int((hi - lo) / grid)
    require(count <= 9900, "crop window or increase grid")
    # Drop almost coincident regular axes, never round or move a physical port.
    exact = set(values)
    regular = {lo + i * grid for i in range(count + 1)}
    for coord in exact:
        near = lo + round((coord - lo) / grid) * grid
        if abs(near - coord) < 1e-9:
            regular.discard(near)
    return sorted(regular | exact)


def compress(nodes):
    result = []
    last = None
    for p in nodes:
        heading = None
        if result and p[2] == result[-1][2]:
            heading = tuple(np.sign(p[i] - result[-1][i]) for i in (0, 1))
            if heading == last:
                result.pop()
        result.append(p)
        last = heading
    return result


class Grid:
    """One graph per net. Nonuniform axes include all exact terminal centers."""

    def __init__(self, bounds, grid, areas, holes, pins):
        x0, y0, x1, y1 = bounds
        self.x = axis(x0, x1, grid, [p[0] for p in pins])
        self.y = axis(y0, y1, grid, [p[1] for p in pins])
        self.layers = list(areas)
        self.areas = areas
        self.nx = len(self.x)
        self.size = self.nx * len(self.y)
        require(self.size * len(areas) <= 1_000_000, "grid too large: crop or increase grid")
        self.dirs = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
        xs, ys = np.asarray(self.x)[None, :], np.asarray(self.y)[:, None]

        def mask(region):
            sh.prepare(region)
            return sh.contains_xy(region, xs, ys).reshape(-1)

        self.edges = np.concatenate([mask(g) for g in areas.values()]).astype("uint8") * 255
        self.holes = mask(holes) if holes is not None else np.zeros(self.size, dtype=bool)
        self.ids = [
            (self.layers.index(k) * self.size + self.y.index(y) * self.nx + self.x.index(x))
            for x, y, k in pins
        ]

    def xyz(self, cell):
        layer, offset = divmod(cell, self.size)
        j, i = divmod(offset, self.nx)
        return [self.x[i], self.y[j], self.layers[layer]]

    def search(self, exe, tree, goal, bend, via, budget):
        header = [
            self.nx,
            len(self.y),
            len(self.layers),
            budget,
            bend,
            via,
            len(tree),
            goal,
            *self.x,
            *self.y,
            *sorted(tree),
        ]
        raw = (" ".join(map(str, header)) + "\n").encode()
        proc = subprocess.run(
            [str(exe)],
            input=raw + self.edges.tobytes() + self.holes.tobytes(),
            capture_output=True,
            timeout=60,
        )
        require(proc.returncode == 0, "grid search failed: " + proc.stderr.decode()[:500])
        state, count, *rest = proc.stdout.split()
        return state.decode(), int(count), rest

    def refine(self, cells):
        # Vertex tests cannot detect thin slots or diagonal corner crossings.
        # Remove both directions of each offending edge and repeat the search.
        changed = False
        for layer, region in self.areas.items():
            pairs = [
                (a, b)
                for a, b in zip(cells, cells[1:])
                if self.layers[a // self.size] == layer and a // self.size == b // self.size
            ]
            if not pairs:
                continue
            segments = sh.linestrings([[self.xyz(a)[:2], self.xyz(b)[:2]] for a, b in pairs])
            for idx in np.flatnonzero(~sh.covers(region, segments)):
                a, b = pairs[idx]
                direction = self.dirs.index((b % self.nx - a % self.nx, b // self.nx - a // self.nx))
                self.edges[a] &= 255 ^ (1 << direction)
                self.edges[b] &= 255 ^ (1 << ((direction + 4) % 8))
                changed = True
        return changed


class Router:
    def __init__(self, data):
        self.data = data
        require("placement" not in data, "freeze placement first or use plan")
        self.layers = stack(data)
        self.bounds = rect(data["window"])
        self.board = box(*self.bounds)
        if "outline" in data:
            require("polygon" in data["outline"], "use polygon for outline")
            self.board = self.board.intersection(shape(data["outline"]))
        require(self.board.area > 0, "empty routing area")
        self.pitch = positive(data["grid"])
        self.access = data.get("pad_access", "center")
        require(self.access in ("center", "interior"), "invalid pad_access")
        self.inner = {}
        self.gap = positive(data["clearance"])
        require(isinstance(data["requests"], list), "expected requests array")
        self.gaps = {label(r["net"]): positive(r.get("clearance", self.gap)) for r in data["requests"]}
        require(all(g >= self.gap for g in self.gaps.values()), "cannot relax base clearance")
        self.edge = positive(data.get("edge_clearance", self.gap))
        require(self.edge >= self.gap, "cannot relax board clearance")
        self.allow_vias = {}
        self.max_refinements = limit(data.get("max_refinements", 32), 256)
        self.bend = number(data.get("bend_cost", self.pitch))
        require(self.bend >= 0, "negative bend cost")
        self.attempts = limit(data.get("attempts", 4), 24)
        self.max_nodes = limit(data.get("max_nodes", 200000), 9000000)
        self.remaining = limit(data.get("budget", 2000000), 20000000)
        self.expanded = 0
        self.refinements = 0
        require(isinstance(data["blockers"], list), "expected blockers array")
        self.fixed = [(levels(o, self.layers), outer(o)) for o in data["blockers"]]
        self.pins = {}
        self.pads = {}
        self.conflict = None
        for key, port in data["ports"].items():
            label(key)
            require(
                port.get("pth", False) is False and "hole" not in port and "layers" not in port,
                "only single-layer surface ports are supported",
            )
            x, y = point(port["at"])
            layer = port["layer"]
            require(self.layers[layer] == "signal", "pad on plane")
            require(
                not set(port).intersection(("path", "polygon", "circle", "box")),
                "port requires radius or size and kind",
            )
            if "size" in port:
                require("radius" not in port, "ambiguous pad")
                self.inner[key] = shape(port)
                pad = outer(port)
            else:
                radius = positive(port["radius"])
                self.inner[key] = Point(x, y).buffer(radius, quad_segs=32)
                pad = expanded(Point(x, y), radius)
            self.pins[key] = (x, y, layer)
            net = label(port["net"])
            gap = self.gaps.get(net, self.gap)
            if (
                not self.board.covers(pad)
                or self.board.boundary.distance(pad) < max(gap, self.edge)
                or any(layer in ls and pad.distance(g) < gap for ls, g in self.fixed)
                or any(
                    k == layer and pad.distance(g) < max(gap, self.gaps.get(n, self.gap))
                    for n, k, g in self.pads.values()
                )
            ):
                self.conflict = key
            self.pads[key] = (net, layer, pad)
        self.via = data.get("via")
        if self.via is not None:
            v = self.via
            require(
                v.get("type", "through") == "through" and "layers" not in v,
                "only full-stack through vias are supported",
            )
            require(positive(v["hole"]) < positive(v["diameter"]), "invalid via")
            positive(v["cost"])
            self.windows = sh.union_all([shape(o) for o in v["windows"]])
            require(self.windows.area > 0, "missing through-via windows")
        self.references = {}
        order = list(self.layers)
        for k, spec in data.get("references", {}).items():
            ref = spec["layer"]
            require(
                self.layers[k] == "signal"
                and self.layers[ref] == "plane"
                and abs(order.index(k) - order.index(ref)) == 1,
                "invalid adjacent plane",
            )
            self.references[k] = shape(spec)
        require(isinstance(data["protected_nets"], list), "expected protected_nets array")
        protected = {label(n) for n in data["protected_nets"]}
        self.jobs = {}
        for r in data["requests"]:
            net = label(r["net"])
            require(net not in protected and net not in self.jobs, "protected or repeated net: " + net)
            ls = levels(r, self.layers)
            require(all(self.layers[k] == "signal" for k in ls), "plane reserved")
            require(
                set(r)
                <= {
                    "a",
                    "b",
                    "layers",
                    "terminals",
                    "reference",
                    "allow_vias",
                    "net",
                    "width",
                    "clearance",
                },
                "unsupported request fields: " + net,
            )
            self.allow_vias[net] = r.get("allow_vias", True)
            require(type(self.allow_vias[net]) is bool, "allow_vias must be boolean")
            ref = r.get("reference", False)
            require(
                type(ref) is bool and (not ref or set(ls) <= self.references.keys()),
                "bad reference or missing coverage",
            )
            if "terminals" in r:
                require("a" not in r and "b" not in r, "ambiguous endpoints")
                ids = r["terminals"]
            else:
                ids = [r["a"], r["b"]]
            require(
                isinstance(ids, list) and 2 <= len(ids) <= 64 and len(set(ids)) == len(ids),
                "expected 2..64 distinct terminals",
            )
            require(
                set(ids) == {p for p, (n, _, _) in self.pads.items() if n == net}
                and all(self.pins[p][2] in ls for p in ids),
                "port coverage mismatch: " + net,
            )
            self.jobs[net] = (ids, ls, positive(r["width"]), ref)
        require(1 <= len(self.jobs) <= 128, "expected 1..128 nets")

    def graph(self, net, pins, extra):
        _, layers, width, ref = self.jobs[net]
        gap = self.gaps[net]
        margin = gap + width / 2
        boundary = inset(self.board, max(self.edge, gap) + width / 2)

        # Earlier nets and not-yet-routed pads retain their larger clearance.
        def adjusted(n, g):
            excess = self.gaps.get(n, self.gap) - gap
            return expanded(g, excess) if excess > 0 else g

        obs = self.fixed + [(ls, adjusted(n, g)) for n, ls, g in extra]
        pads = [(n, k, adjusted(n, g)) for n, k, g in self.pads.values()]
        areas = {}
        for layer in layers:
            obstacles = [g for ls, g in obs if layer in ls]
            obstacles += [g for n, k, g in pads if k == layer and n != net]
            free = boundary.difference(expanded(sh.union_all(obstacles), margin))
            if ref:
                free = free.intersection(inset(self.references[layer], margin))
            areas[layer] = free
        holes = None
        if self.via and self.allow_vias[net] and len(layers) > 1 and not ref:
            cut = gap + self.via["diameter"] / 2
            forbidden = sh.union_all([g for _, g in obs] + [g for _, _, g in pads])
            holes = (
                inset(self.windows, cut)
                .intersection(inset(self.board, max(gap, self.edge) + self.via["diameter"] / 2))
                .difference(expanded(forbidden, cut))
            )
        return Grid(self.bounds, self.pitch, areas, holes, pins)

    def branch(self, exe, grid, tree, goal, vias, gap):
        left = self.max_nodes
        via = self.via["cost"] if self.via else 0
        initial = self.refinements
        while left > 0 and self.remaining > 0 and self.refinements - initial <= self.max_refinements:
            state, count, result = grid.search(
                exe, tree, goal, self.bend, via, min(left, self.remaining)
            )
            self.expanded += count
            self.remaining -= count
            left -= count
            if state != "found":
                return state, None
            cost = float(result[0])
            cells = list(map(int, result[1:]))
            require(cells[0] in tree and cells[-1] == goal, "invalid path endpoints")
            if grid.refine(cells):
                self.refinements += 1
                continue
            new = []
            for a, b in zip(cells, cells[1:]):
                if a // grid.size == b // grid.size:
                    continue
                p = Point(grid.xyz(a)[:2])
                require(grid.holes[a % grid.size] and a % grid.size == b % grid.size, "invalid via")
                if any(p.distance(other) < self.via["diameter"] + gap for other in vias + new):
                    grid.holes[a % grid.size] = False
                    self.refinements += 1
                    break
                new.append(p)
            else:
                vias.extend(new)
                tree.update(cells)
                return "found", (compress([grid.xyz(i) for i in cells]), cost)
        return "budget", None

    def access_point(self, key, width):
        # Only change the trace endpoint. The actual pad stays fixed and the
        # complete end cap must fit inside an inscribed copper approximation.
        x, y, k = self.pins[key]
        if self.access == "interior":
            a, b = [
                lo + round((v - lo) / self.pitch) * self.pitch for v, lo in zip((x, y), self.bounds[:2])
            ]
            if self.inner[key].covers(expanded(Point(a, b), width / 2)):
                return (a, b, k)
        return x, y, k

    def connect(self, exe, net, extra, reverse):
        ids, layers, width, _ = self.jobs[net]
        if reverse:
            ids = ids[::-1]
        pins = [self.access_point(k, width) for k in ids]
        grid = self.graph(net, pins, extra)
        if not all(grid.edges[i] for i in grid.ids):
            return "blocked_endpoint", None
        tree = {grid.ids[0]}
        paths, vias = [], []
        pending = list(range(1, len(ids)))
        attached = [0]
        while pending:
            # Prim-like terminal order, with actual search starting on the whole tree.
            goal = min(pending, key=lambda i: min(math.dist(pins[i][:2], pins[j][:2]) for j in attached))
            state, branch = self.branch(exe, grid, tree, grid.ids[goal], vias, self.gaps[net])
            if not branch:
                return state, None
            path, cost = branch
            paths.append(dict(net=net, width=width, path=path, cost=round(cost, 8), to=ids[goal]))
            pending.remove(goal)
            attached.append(goal)
        # Commit to this attempt only after the whole net succeeds.
        for branch in paths:
            pts = branch["path"]
            for a, b in zip(pts, pts[1:]):
                if a[2] == b[2]:
                    line = LineString([a[:2], b[:2]])
                    require(grid.areas[a[2]].covers(line), "compressed segment outside free area")
                    extra.append((net, [a[2]], expanded(line, width / 2)))
        for p in vias:
            extra.append((net, self.layers, expanded(p, self.via["diameter"] / 2)))
        return "found", paths

    def verify(self, paths, vias):
        # Reconstruct from emitted primitives only. Do not rely on the tree's
        # internal labels when deciding if the physical terminals are joined.
        pads = []
        for key, (net, k, _) in self.pads.items():
            if net not in self.jobs:
                continue
            spec = self.data["ports"][key]
            geom = (
                dict(circle=[*spec["at"], spec["radius"]])
                if "radius" in spec
                else {name: spec[name] for name in ("at", "size", "kind", "angle") if name in spec}
            )
            pads.append(dict(id=key, net=net, layers=[k], **geom))
        copper = pads.copy()
        for path in paths:
            for a, b in zip(path["path"], path["path"][1:]):
                if a[2] == b[2]:
                    copper.append(dict(layers=[a[2]], path=[a[:2], b[:2]], width=path["width"]))
        drills = []
        for v in vias:
            copper.append(dict(layers=v["layers"], circle=[*v["at"], v["diameter"] / 2]))
            drills.append(dict(circle=[*v["at"], v["hole"] / 2], plated=True))
        model = dict(
            stack=self.data["stack"], pads=pads, pad_count=len(pads), copper=copper, drills=drills
        )
        return connectivity(model, *copper_model(model))

    def solve(self, exe):
        if self.conflict is not None:
            return dict(status="BLOCKED", history=[dict(port=self.conflict, reason="pad_clearance")])
        history = []
        jobs = list(self.jobs)
        seen = set()
        for i in range(self.attempts):
            if not self.remaining:
                break
            order = jobs[::-1] if i % 2 else jobs[:]
            shift = (i // 2) % len(order)
            order = order[shift:] + order[:shift]
            reverse = bool((i // 2) % 2) if len(jobs) > 1 else bool(i % 2)
            key = (tuple(order), reverse)
            if key in seen:
                continue
            seen.add(key)
            extra, paths = [], []
            for net in order:
                state, branches = self.connect(exe, net, extra, reverse)
                if not branches:
                    history.append(dict(order=order, reverse=reverse, failed=net, reason=state))
                    break
                paths.extend(branches)
            else:
                vias = [
                    dict(
                        net=p["net"],
                        at=a[:2],
                        hole=self.via["hole"],
                        diameter=self.via["diameter"],
                        layers=list(self.layers),
                    )
                    for p in paths
                    for a, b in zip(p["path"], p["path"][1:])
                    if a[2] != b[2]
                ]
                check = self.verify(paths, vias)
                if check["status"] != "CHECKED":
                    history.append(dict(order=order, reverse=reverse, reason="copper", details=check))
                    continue
                return dict(
                    status="CANDIDATE",
                    paths=paths,
                    order=order,
                    history=history,
                    access={
                        p: self.access_point(p, width)
                        for ids, _, width, _ in self.jobs.values()
                        for p in ids
                    },
                    cost=round(sum(p["cost"] for p in paths), 8),
                    length_mm=round(
                        sum(
                            math.dist(a[:2], b[:2])
                            for p in paths
                            for a, b in zip(p["path"], p["path"][1:])
                        ),
                        8,
                    ),
                    vias=vias,
                    trial_copper=check,
                )
        exhausted = not self.remaining or any(h["reason"] == "budget" for h in history)
        return dict(status="INCOMPLETE" if exhausted else "BLOCKED", history=history)


def autoroute(data, exe=None):
    router = Router(data)
    if exe is None:
        with tempfile.TemporaryDirectory(prefix="lceda-route-") as tmp:
            result = router.solve(compile_kernel(tmp))
    else:
        result = router.solve(exe)
    result.update(
        expanded=router.expanded,
        refinements=router.refinements,
        coverage="Declared geometry only. Candidate requires native DRC and copper review.",
    )
    return result
