"""Conservative mechanical checks and DC estimates for declared paths."""
from itertools import combinations
import math
from pcb import require, positive, number, label


def assembly(data):
    objects = {}
    for entry in data["bodies"]:
        ident = label(entry["id"])
        require(ident not in objects, "duplicate physical object")
        bounds = list(map(number, entry["bounds"]))
        require(len(bounds)==6 and all(bounds[i]<bounds[i+3] for i in range(3)), "invalid volume")
        objects[ident] = bounds
    require(len(objects)>=2, "need at least two body envelopes")
    gap = number(data["min_gap"])
    require(gap >= 0, "negative gap")
    reports = []
    for a,b in combinations(objects,2):
        p,q = objects[a],objects[b]
        overlap = [min(p[i+3],q[i+3])-max(p[i],q[i]) for i in range(3)]
        distance = math.sqrt(sum(min(0,v)**2 for v in overlap))
        if min(overlap)>0 or distance<gap:
            reports.append(dict(pair=[a,b],gap_mm=distance,overlap_xyz=overlap))
    return dict(status="REVIEW" if reports else "CHECKED", risks=reports, bodies=len(objects),
                coverage="3D axis-aligned body and access envelopes. No mesh or tolerance inference.")


def power(data):
    rows = []
    require(data["paths"], "missing DC paths")
    for path in data["paths"]:
        t = number(path["copper_c"])
        require(-100 <= t <= 200, "temperature outside estimation range")
        rho = 0.01724 * (1+0.00393*(t-20))  # mOhm mm
        parts, risks = [], []
        for side in ("outbound", "return"):
            require(path[side], "include supply and return")
            for s in path[side]:
                key = label(s["id"])
                i = positive(s["amps"])
                if s["kind"] == "trace":
                    area = positive(s["width"])*positive(s["copper_um"])/1000
                    r = rho*positive(s["length"])/area
                elif s["kind"] == "via":
                    n = s["count"]
                    effective = positive(s["effective"])
                    require(type(n) is int and effective <= n, "invalid via bank")
                    wall = positive(s["plating_um"])/1000
                    area = math.pi*wall*(positive(s["finished_hole"])+wall)*effective
                    r = rho*positive(s["length"])/area
                else:
                    require(s["kind"]=="part", "unknown DC stage")
                    r = positive(s["resistance_mohm"])
                if "rated_a" not in s or not s.get("basis"):
                    risks.append([key,"rating_unverified"])
                elif positive(s["rated_a"]) < i:
                    risks.append([key,"current_exceeded"])
                parts.append(dict(id=key,side=side,mohm=r,drop_mv=i*r,loss_mw=i*i*r))
        drop = sum(p["drop_mv"] for p in parts)
        if drop > positive(path["limit_mv"]):
            risks.append([path["id"],"drop_exceeded"])
        rows.append(dict(id=label(path["id"]),stages=parts,drop_mv=drop,risks=risks,
                         loss_mw=sum(p["loss_mw"] for p in parts)))
    return dict(status="REVIEW" if any(r["risks"] for r in rows) else "CHECKED",paths=rows,
                coverage="Steady-state series paths with specified stage currents. No thermal or transient solve.")
