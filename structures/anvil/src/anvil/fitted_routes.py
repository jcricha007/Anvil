"""Detect single attachment losses and geometric conflicts with service keep-outs."""
from collections import defaultdict

import numpy as np
from pydantic import Field, FiniteFloat

from .models import Record
from .fitted_case import read_kit
from .fitted_bearing import split


class Box(Record):
    name: str = Field(min_length=1, max_length=120)
    skin: str = Field(min_length=1, max_length=120)
    minimum_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    maximum_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]


def loss_paths(names, joints, fixed):
    """Use distinct attachment vertices. A bearing can join more than two bodies."""
    graph = defaultdict(set)
    for i, group in enumerate(joints):
        for n in group.get("members") or [group["a"], group["b"]]:
            graph[n].add(i)
            graph[i].add(n)
    if not fixed:
        raise ValueError("Select at least one physical restraint for route checks.")
    # Iterative articulation search from a virtual fixture. Keep parallel joints distinct.
    fixture = None
    graph[fixture].update(fixed)
    for n in fixed:
        graph[n].add(fixture)
    order, low, parent = {fixture: 0}, {fixture: 0}, {}
    stack, sequence, losses = [(fixture, iter(graph[fixture]))], [fixture], []
    while stack:
        node, edges = stack[-1]
        try:
            other = next(edges)
        except StopIteration:
            stack.pop()
            if node is not fixture:
                p = parent[node]
                low[p] = min(low[p], low[node])
                if p is not fixture and low[node] >= order[p]:
                    lost = [v for v in sequence[order[node]:] if isinstance(v, str)]
                    if lost:
                        losses.append((p, lost))
            continue
        if other not in order:
            parent[other] = node
            order[other] = low[other] = len(sequence)
            sequence.append(other)
            stack.append((other, iter(graph[other])))
        elif other != parent.get(node):
            low[node] = min(low[node], order[other])
    if set(names)-order.keys():
        raise ValueError("Assembly already contains disconnected members.")
    merged = defaultdict(set)
    for node, lost in losses:
        merged[node].update(lost)
    rows = []
    for key, lost in merged.items():
        joint = isinstance(key, int)
        rows.append(dict(kind="joint" if joint else "member",
                         name=joints[key]["label"] if joint else key,
                         affected=len(lost), examples=sorted(lost)[:12]))
    return sorted(rows, key=lambda r: (-r["affected"], r["name"], r["kind"]))


def intersects(start, end, lo, hi):
    """Inclusive slab intersection for segments, including zero-length sites."""
    near, far = np.zeros(len(start)), np.ones(len(start))
    for k in range(3):
        a = start[:, k]
        d = end[:, k]-a
        still = abs(d) < 1.e-12
        far[still & ((a < lo[k]) | (a > hi[k]))] = -1.
        left, right = [(b[k]-a)/np.where(still, 1., d) for b in (lo, hi)]
        near = np.where(still, near, np.maximum(near, np.minimum(left, right)))
        far = np.where(still, far, np.minimum(far, np.maximum(left, right)))
    return near <= far


def run(view, settings, progress):
    data = view["preview"]["data"]
    bodies = {b["name"]: b for b in data["bodies"]}
    groups = data["audit"]["connectors"]
    fixed = {s["part"] for s in data["setup"]["supports"]}
    loss = loss_paths(bodies, groups, fixed)
    cuts = read_kit(view["root"]/"kit").get("service", [])
    known = {r["name"]: r["skin"] for r in cuts}
    boxes = settings.get("boxes", [])
    if not isinstance(boxes, list) or len(boxes) > 96:
        raise ValueError("Supply up to 96 service boxes in a list.")
    by_name = {}
    for raw in boxes:
        box = Box.model_validate(raw)
        if (box.skin not in bodies or box.name in by_name or
                known.get(box.name, box.skin) != box.skin or
                not np.all(np.less(box.minimum_mm, box.maximum_mm))):
            raise ValueError("Check box identity, host and increasing limits.")
        by_name[box.name] = box
    x = view["x"]*1000.
    links, bolts = split(view["operators"][1])
    missing, conflicts = [], []
    for name in sorted(set(known) | set(by_name)):
        host = by_name[name].skin if name in by_name else known[name]
        if name in by_name:
            lo, hi = map(np.asarray, (by_name[name].minimum_mm, by_name[name].maximum_mm))
        elif name in bodies:
            b = bodies[name]
            nodes = x[b["start"]:b["end"]]
            lo, hi = nodes.min(0), nodes.max(0)
        else:
            missing.append(name)
            continue
        body = bodies[host]
        sub = slice(body["start"], body["end"])
        if np.any(x[sub].max(0) < lo) or np.any(x[sub].min(0) > hi):
            raise ValueError(f"{name} misses the host bounds. Check installed coordinates in mm.")
        for g in groups:
            participants = g.get("members") or [g["a"], g["b"]]
            if host not in participants or name in participants:
                continue
            if g["kind"] == "bearing":
                ids = bolts[g["bolt"]].nodes
                points = x[ids[(ids >= sub.start) & (ids < sub.stop)]]
                hit = intersects(points, points, lo, hi)
            else:
                op = links[g["first"]:g["first"]+g["count"], sub].tocsr()
                sums = np.asarray(op.sum(axis=1)).ravel()
                if not np.allclose(abs(sums), 1.):
                    raise ValueError("Unresolved joint interpolation on "+host)
                centre = (op@x[sub])/sums[:, None]
                r, c = op.nonzero()
                hit = intersects(centre[r], x[sub][c], lo, hi)
            if hit.any():
                conflicts.append(dict(service=name, host=host, joint=g["label"], hits=int(hit.sum())))
    return dict(single_losses=loss, conflicts=conflicts, missing_bounds=missing,
                boxes_checked=len(set(known) | set(by_name))-len(missing))
