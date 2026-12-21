"""Bounded orthogonal/octilinear trial routing on explicit local geometry."""
import heapq
import itertools
import math

import shapely as sh
from shapely import LineString, Point, box
from copper import levels, shape, stack
from pcb import point, positive, require, label, rect, place, transform


def expanded(g, distance):
    # Circumscribe round corners rather than clipping them with inscribed chords.
    return g.buffer(distance / math.cos(math.pi/64), quad_segs=16)


def obstacles(data, layers):
    return [(levels(o, layers), shape(o)) for o in data["blockers"]]


def channels(data):
    roles = stack(data)
    obs = obstacles(data, roles)
    for pad in data.get("ports",{}).values():
        require(pad["layer"] in roles, "unknown pad layer")
        obs.append(([pad["layer"]],Point(point(pad["at"])).buffer(positive(pad["radius"]),quad_segs=32)))
    boundary = box(*rect(data["window"]))
    result = []
    for s in data["sections"]:
        layer = s["layer"]
        require(roles[layer] == "signal", "plane reserved")
        width, gap = positive(s["width"]), positive(s["gap"])
        n = s["required"]
        require(type(n) is int and n > 0, "bad lane count")
        cut = LineString([point(s["a"]), point(s["b"])])
        require(cut.length > 0 and boundary.covers(cut), "bad channel section")
        keep = positive(s["margin"]) + width/2
        # Section endpoints represent walls; expand all other obstacles independently.
        free = cut.intersection(boundary.buffer(-keep))
        for p in cut.coords:
            free = free.difference(Point(p).buffer(keep,quad_segs=32))
        for ls,g in obs:
            if layer in ls:
                free = free.difference(expanded(g, keep))
        spans = [part.length for part in sh.get_parts(free) if part.length > 1e-9]
        lanes = [1 + math.floor((x+1e-9)/(width+gap)) for x in spans]
        result.append(dict(id=label(s["id"]), layer=layer, lanes_by_interval=lanes,
                           total=sum(lanes), contiguous=max(lanes,default=0), required=n,
                           bottleneck=max(lanes,default=0)<n))
    require(result, "no sections")
    return dict(status="REVIEW" if any(r["bottleneck"] for r in result) else "CHECKED",
                sections=result, coverage="Conservative equal-width straight cross sections only")


def limit(n, cap):
    require(type(n) is int and 0 < n <= cap, f"expected integer in 1..{cap}")
    return n


class Trial:
    def __init__(self, data):
        self.data = data
        self.layers = stack(data)
        self.bounds = rect(data["window"])
        self.step = positive(data["grid"])
        self.clearance = positive(data["clearance"])
        self.obs = obstacles(data, self.layers)
        self.refs = {}
        for layer, reference in data.get("references", {}).items():
            other = reference["layer"]
            ids = list(self.layers)
            require(self.layers[layer]=="signal" and self.layers[other]=="plane"
                    and abs(ids.index(layer)-ids.index(other))==1, "invalid adjacent reference")
            self.refs[layer] = shape(reference)
        self.via = data.get("via")
        if self.via is not None:
            v = self.via
            require(positive(v["hole"]) < positive(v["diameter"]), "invalid via")
            positive(v["cost"])
            self.windows = sh.union_all([shape(w) for w in v["windows"]])
            require(not self.windows.is_empty, "no authorized through-via area")
        self.attempts = limit(data.get("attempts", 4), 24)
        self.max_nodes = limit(data.get("max_nodes", 20000), 200000)
        self.remaining = limit(data.get("budget", 150000), 1000000)
        self.elapsed = 0
        self.allowed = {}
        protected = {label(n) for n in data["protected_nets"]}
        for r in data["requests"]:
            net = label(r["net"])
            require(net not in protected, f"protected net: {net}")
            require(net not in self.allowed, "one point-to-point request per net")
            require(type(r.get("reference",False)) is bool, "reference flag must be boolean")
            ls = levels(r,self.layers)
            require(all(self.layers[k]=="signal" for k in ls), "plane reserved")
            if r.get("reference"):
                require(set(ls) <= self.refs.keys(), "missing reference area")
            self.allowed[net] = (ls,positive(r["width"]))
        require(1 <= len(self.allowed) <= 12, "expected 1..12 nets")
        for pin in data["ports"].values():
            label(pin["net"])
            point(pin["at"])
            positive(pin["radius"])
            require(self.layers[pin["layer"]]=="signal", "ports must be on signal layers")
        for r in data["requests"]:
            for key in ("a","b"):
                p = data["ports"][r[key]]
                require(p["net"]==r["net"] and p["layer"] in r["layers"], "port mismatch")
            require(r["a"]!=r["b"], "same endpoint")

    def route(self, ports, request, extra, reverse):
        net = request["net"]
        layers, width = self.allowed[net]
        a,b = request["a"], request["b"]
        if reverse:
            a,b = b,a
        start, end = ports[a], ports[b]
        x0,y0,x1,y1 = self.bounds
        boundary = box(*self.bounds)
        # Add exact endpoint axes to avoid snapping an off-grid pad onto another net.
        def axis(lo, hi, dim):
            n = int((hi-lo)/self.step)
            require(n <= 5000, "crop the trial window or increase grid size")
            return sorted({round(lo+i*self.step,9) for i in range(n+1)} |
                          {start["at"][dim],end["at"][dim]})
        xs,ys = axis(x0,x1,0),axis(y0,y1,1)
        def cell(port):
            x,y = port["at"]
            return xs.index(x),ys.index(y),port["layer"]
        src,dst = cell(start),cell(end)
        require(src != dst, "coincident endpoints")
        obs = self.obs + extra
        pads = [(key,p["layer"],Point(p["at"]).buffer(p["radius"],quad_segs=32))
                for key,p in ports.items()]
        margin = self.clearance + width/2
        areas = {}
        for layer in layers:
            shapes = [g for ls,g in obs if layer in ls]
            shapes.extend(g for key,k,g in pads if k==layer and key not in (a,b))
            area = boundary.buffer(-margin).difference(expanded(sh.union_all(shapes),margin))
            if request.get("reference"):
                area = area.intersection(self.refs[layer].buffer(-margin))
            sh.prepare(area)
            areas[layer] = area
        if not all(areas[p["layer"]].covers(Point(p["at"])) for p in (start,end)):
            return "blocked", None
        # Through vias only, and no automatic plane changes for reference-sensitive nets.
        via_ok = self.via is not None and len(layers)>1 and not request.get("reference")
        if via_ok:
            radius = self.via["diameter"]/2
            cut = self.clearance + radius
            forbidden = sh.union_all([g for _,g in obs]+[g for _,_,g in pads])
            holes = self.windows.intersection(boundary).buffer(-cut).difference(expanded(forbidden,cut))
            sh.prepare(holes)
        source = (*src, None)
        cost, prev, queue = {source:0.0}, {}, [(0,0,0,source)]
        counter = itertools.count(1)
        edges = {}
        expanded_nodes = 0
        while queue:
            _,_,d,u = heapq.heappop(queue)
            if d != cost[u]:
                continue
            if expanded_nodes >= self.max_nodes or self.remaining <= 0:
                return "budget", None
            self.remaining -= 1
            self.elapsed += 1
            expanded_nodes += 1
            i,j,k,heading = u
            if u[:3] == dst:
                chain = [u]
                while u in prev:
                    u = prev[u]
                    chain.append(u)
                chain.reverse()
                simple = []
                for idx,node in enumerate(chain):
                    if (idx and idx+1<len(chain) and node[3] is not None
                            and node[3]==chain[idx+1][3]):
                        continue
                    simple.append([xs[node[0]],ys[node[1]],node[2]])
                if reverse:
                    simple.reverse()
                return "candidate", dict(net=net,width=width,path=simple,cost=round(d,6))
            x,y = xs[i],ys[j]

            def push(next_node, distance):
                nd = d+distance
                if nd+1e-10 >= cost.get(next_node,math.inf):
                    return
                cost[next_node], prev[next_node] = nd,u
                h = math.hypot(xs[next_node[0]]-xs[dst[0]],ys[next_node[1]]-ys[dst[1]])
                heapq.heappush(queue,(nd+h,next(counter),nd,next_node))

            for dx,dy in ((1,0),(0,1),(-1,0),(0,-1),(1,1),(-1,-1),(1,-1),(-1,1)):
                m,n = i+dx,j+dy
                if not (0<=m<len(xs) and 0<=n<len(ys)):
                    continue
                vx,vy = xs[m]-x,ys[n]-y
                if dx and dy and abs(abs(vx)-abs(vy))>1e-8:
                    continue
                if heading and dx*heading[0]+dy*heading[1] <= 0:
                    continue
                key = i,j,k,m,n
                if key not in edges:
                    edges[key] = areas[k].covers(LineString([(x,y),(xs[m],ys[n])]))
                if edges[key]:
                    bend = self.step if heading and (dx,dy)!=heading else 0
                    push((m,n,k,(dx,dy)),math.hypot(vx,vy)+bend)
            if via_ok and heading and holes.covers(Point(x,y)):
                for target in layers:
                    if target != k:
                        push((i,j,target,None), self.via["cost"])
        return "blocked", None

    def reserve(self, path):
        occupied, vias = [], []
        for a,b in itertools.pairwise(path["path"]):
            if a[2] == b[2]:
                occupied.append(([a[2]],LineString([a[:2],b[:2]]).buffer(path["width"]/2)))
            else:
                p = Point(a[:2])
                if any(p.distance(q)<self.via["diameter"]+self.clearance for q in vias):
                    return None
                vias.append(p)
                occupied.append((self.layers,p.buffer(self.via["diameter"]/2,quad_segs=32)))
        return occupied

    def solve(self, ports):
        requests = self.data["requests"]
        # The window is a board-inside routing crop. Port discs also need clearance.
        fixed = list(self.obs)
        for name, p in ports.items():
            pad = Point(p["at"]).buffer(p["radius"],quad_segs=32)
            if not box(*self.bounds).covers(pad) or any(
                    p["layer"] in ls and pad.distance(g)+1e-9 < self.clearance for ls,g in fixed):
                return dict(status="BLOCKED",history=[dict(port=name,reason="pad_clearance")])
            fixed.append(([p["layer"]],pad))
        history = []
        exhausted = False
        for attempt in range(self.attempts):
            if attempt >= 2*math.factorial(len(requests)) or self.remaining <= 0:
                break
            order = list(requests)
            if attempt % 2:
                order.reverse()
            shift = attempt//2 % len(order)
            order = order[shift:] + order[:shift]
            extra, paths = [], []
            for request in order:
                reverse = (attempt//2)%2==1 or (len(order)==1 and attempt==1)
                state, path = self.route(ports,request,extra,reverse)
                if path:
                    copper = self.reserve(path)
                    if copper is not None:
                        extra.extend(copper)
                        paths.append(path)
                        continue
                    state = "via_spacing"
                exhausted |= state=="budget"
                history.append(dict(order=[r["net"] for r in order],failed=request["net"],reverse=reverse,reason=state))
                break
            else:
                return dict(status="CANDIDATE",paths=paths,history=history,
                            cost=round(sum(p["cost"] for p in paths),6))
        return dict(status="INCOMPLETE" if exhausted or not self.remaining else "BLOCKED", history=history)


def plan(data):
    trial = Trial(data)
    if "placement" not in data:
        result = trial.solve(data["ports"])
    else:
        spec = data["placement"]
        require(len(spec["angles"])*len(spec["shifts"])<=48, "too many poses")
        owners = {}
        for group, refs in spec["owners"].items():
            label(group)
            for ref in refs:
                require(ref not in owners, f"multiple owners: {ref}")
                owners[ref] = group
        require(set(owners)==set(spec["members"]) and len(set(owners.values()))==1,
                "one explicit owner of this rigid group required")
        moving = {}
        targets = {r[k] for r in data["requests"] for k in ("a","b")}
        for ref, member in spec["members"].items():
            require(member["free_smd"] is True and member["pads"], f"not a free SMD: {ref}")
            for pin, xy in member["pads"].items():
                require(pin in targets and xy==data["ports"][pin]["at"], f"unmodelled pad: {pin}")
                moving[pin] = xy
        require(len({data["ports"][pin]["layer"] for pin in moving})==1,"mixed-side group")
        for pin,xy in spec["fixed_pads"].items():
            require(data["ports"][pin]["at"]==xy, "stale fixed pad")
        for link in spec["links"]:
            for k in ("a","b"):
                require(data["ports"][link[k]]["net"]==link["net"], "stale link")
        options = place(spec)["candidates"]
        for c in options:
            if c["rejected_by"]:
                c["status"]="GEOMETRY"
                continue
            ports = data["ports"].copy()
            for name,p in moving.items():
                xy = transform(p,spec["pivot"],c["rotation_delta_deg"],c["shift_mm"])
                ports[name] = dict(ports[name],at=list(xy))
            c.update(trial.solve(ports))
        options.sort(key=lambda c:(c["status"]!="CANDIDATE",c.get("cost",math.inf),
                                   c["crossings"],c["weighted_span"]))
        status = options[0]["status"] if options[0]["status"]=="CANDIDATE" else (
            "INCOMPLETE" if any(c["status"]=="INCOMPLETE" for c in options) else "BLOCKED")
        result = dict(status=status,candidates=options)
    result.update(expanded=trial.elapsed, coverage="Local grid and declared geometry only. "
                  "Single-ended point pairs. Check native DRC, planes, clearance and actual pads before use.")
    return result
