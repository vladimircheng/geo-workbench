"""A placement belongs to one polygon. No labels are dropped to resolve a collision."""

import os
import numpy as np
import shapely as sh
from shapely.geometry import box
from PIL import ImageFont
from shapely import affinity
from shapely.geometry import LineString, Point
from functools import lru_cache
from pathlib import Path
import math


@lru_cache(None)
def font(px, bd=0):
    folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for filename in (
        ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc")
        if bd
        else ("msyh.ttc", "simhei.ttf", "simsun.ttc")
    ):
        if (folder / filename).is_file():
            return ImageFont.truetype(str(folder / filename), round(px))
    raise ValueError("未找到可用的中文字体")


def geo2pixel(g, fr):
    s = 1 / fr["unit"]
    return affinity.affine_transform(g, [s, 0, 0, -s, -fr["ox"] * s, fr["oy"] * s])


def center(g):
    tol = min(0.65, math.sqrt(g.area) * 0.01)
    q = sh.maximum_inscribed_circle(g, tolerance=tol)
    p = Point(*q.coords[0])
    if not g.contains(p):
        p = g.representative_point()
    assert g.contains(p)
    return p.x, p.y, g.boundary.distance(p)


def form(f, t, ts):
    f["t"] = ts
    f["sz"] = round(ts * 0.76)
    f["sw"] = round(font(f["sz"], 1).getlength("000") + 22)
    f["height"] = round(ts * 1.51)
    marks = []
    for num, r in enumerate(t, 1):
        r["code"] = f"{num:03}"
        gm = geo2pixel(r["g"], f)
        for j, g in enumerate(gm.geoms, 1):
            x, y, radius = center(g)
            a = dict(
                x=x,
                y=y,
                sx=x,
                sy=y,
                r=radius,
                g=g,
                id=r["id"],
                code=r["code"],
                name=r["name"],
                sub=j,
                count=r["parts"],
                extra=r["extra"],
                a=g.area,
                leader=False,
                tiny=g.area < 8,
            )
            marks.append(a)
    # For coincident registry units reserve two independent interior points.
    nearest = []
    for i, u in enumerate(marks):
        for k, v in enumerate(marks[:i]):
            dst = math.hypot(v["x"] - u["x"], v["y"] - u["y"])
            if dst < 69:
                nearest.append((dst, i, k))
    for _, i, k in sorted(nearest):
        u, v = marks[i], marks[k]
        if math.hypot(v["x"] - u["x"], v["y"] - u["y"]) >= 69:
            continue
        best = (-1e10, None)
        for sign in (-1.0, 1.0):
            for angle in (0, -0.25, 0.25, -0.5, 0.5, -0.75, 0.75, -1.0, 1.0, -1.32, 1.32):
                for d in [42.0, 56.0, 32.0, 24.0, 16.0]:
                    pa, pb = (
                        Point(m["sx"] + q * d * math.sin(angle), m["sy"] + q * d * math.cos(angle))
                        for m, q in [(u, sign), (v, -sign)]
                    )
                    if not u["g"].contains(pa) or not v["g"].contains(pb):
                        continue
                    ca = u["g"].boundary.distance(pa)
                    cb = v["g"].boundary.distance(pb)
                    sepy = abs(pa.y - pb.y)
                    sep = pa.distance(pb)
                    if min(ca, cb) < 3 or sep < 37:
                        continue
                    score = (
                        1.5 * min(83, sepy)
                        + min(91, sep) * 0.42
                        + 0.55 * (min(30, ca) + min(30, cb))
                        - 0.19 * d
                    )
                    if score > best[0]:
                        best = (score, (pa, pb, ca, cb))
        if best[1]:
            pa, pb, ca, cb = best[1]
            u.update(x=pa.x, y=pa.y, r=ca)
            v.update(x=pb.x, y=pb.y, r=cb)
    for a in marks:
        w = math.ceil(font(ts, 1).getlength(a["name"])) + f["sw"] + 24
        a.update(w=w, h=f["height"])
    return f, t, marks


def arrange(f, t, ts, trial=0):
    n = f["n"]
    f, t, m = form(f, t, ts)
    w, h = f["w"], f["h"]
    xyz = np.array([(v["x"], v["y"]) for v in m])
    dist = np.hypot(xyz[:, None, 0] - xyz[None, :, 0], xyz[:, None, 1] - xyz[None, :, 1])
    np.fill_diagonal(dist, 1e6)
    lines = []
    boxes = []
    marked = []
    sortkeys = []
    # Smallest and more crowded fragments go first.
    for j, v in enumerate(m):
        d = dist[j].min()
        v["near"] = float(d)
        sortkeys.append(
            ((min(d, 320) * 0.40 + min(v["r"], 160) - 0.05 * v["w"] + trial * (j % 5) * 1.5), j)
        )
    for _, j in sorted(sortkeys):
        b = m[j]
        x, y = b["x"], b["y"]
        bw, bh = b["w"], b["h"]
        hw = bw / 2
        hh = bh / 2
        outside = b["r"] < bh * 0.69 or b["a"] < bw * bh * 1.12
        neighbors = np.flatnonzero((dist[j] < 1300))
        anchors = [(xyz[ii, 0], xyz[ii, 1]) for ii in neighbors]
        nrboxes = [
            (x0, y0, x1, y1)
            for x0, y0, x1, y1 in boxes
            if x0 - 1350 < x < x1 + 1350 and y0 - 1300 < y < y1 + 1300
        ]
        nrlines = [
            (a, l) for a, l in lines if a[0] - 1180 < x < a[2] + 1180 and a[1] - 1150 < y < a[3] + 1150
        ]

        def test(u, v, leader):
            x0, y0 = round(u - hw), round(v - hh)
            x1, y1 = x0 + bw, y0 + bh
            rect = (x0, y0, x1, y1)
            if x0 < 24 or x1 > w - 24 or y0 < 24 or y1 > h - 24:
                return None
            if x1 > w - 285 and y0 < 340:
                return None
            scale = 1000 if w > 9500 else 500 if w > 5000 else 250
            if y1 > h - 220 and x0 < scale / f["ground"] + 220:
                return None
            for a0, a1, a2, a3 in nrboxes:
                if x1 + 8 > a0 and x0 - 8 < a2 and y1 + 8 > a1 and y0 - 8 < a3:
                    return None
            for ax, ay in anchors:
                if x0 - 16 < ax < x1 + 16 and y0 - 16 < ay < y1 + 16:
                    return None
            for (a0, a1, a2, a3), l in nrlines:
                if (
                    x1 + 5 > a0
                    and x0 - 5 < a2
                    and y1 + 5 > a1
                    and y0 - 5 < a3
                    and sh.intersects(l, box(x0 - 5, y0 - 5, x1 + 5, y1 + 5))
                ):
                    return None
            if not leader:
                if not (x0 + 8 < x < x1 - 8 and y0 + 6 < y < y1 - 6):
                    return None
                if not sh.contains_xy(b["g"], u, v):
                    return None
                return (rect, [], 0)
            ex = min(max(x, x0 + 9), x1 - 9)
            ey = min(max(y, y0 + 7), y1 - 7)
            if x < x0:
                ex = x0
            if x > x1:
                ex = x1
            if y < y0:
                ey = y0
            if y > y1:
                ey = y1
            if (x0 <= x <= x1 and y0 <= y <= y1) or math.hypot(ex - x, ey - y) < 24:
                return None
            ll = LineString([(x, y), (ex, ey)])
            left, up, right, bot = ll.bounds
            for (a0, a1, a2, a3), l in nrlines:
                if right + 6 > a0 and left - 6 < a2 and bot + 6 > a1 and up - 6 < a3 and ll.distance(l) < 7:
                    return None
            for a0, a1, a2, a3 in nrboxes:
                if (
                    right + 4 > a0
                    and left - 4 < a2
                    and bot + 4 > a1
                    and up - 4 < a3
                    and ll.intersects(box(a0 - 4, a1 - 4, a2 + 4, a3 + 4))
                ):
                    return None
            for ax, ay in anchors:
                if (
                    left - 11 < ax < right + 11
                    and up - 11 < ay < bot + 11
                    and ll.distance(Point(ax, ay)) < 11
                ):
                    return None
            return (rect, [ex, ey], ll.length)

        best = None
        if not outside:
            for f1, f2 in [
                (0, 0),
                (-0.22, 0),
                (0.22, 0),
                (0, -0.55),
                (0, 0.55),
                (-0.46, 0),
                (0.46, 0),
                (-0.72, 0),
                (0.72, 0),
            ]:
                candidate = test(x + hw * f1, y + hh * f2, False)
                if candidate is not None:
                    best = candidate
                    break
        if best is None:
            # Directional search starts outside the label rectangle. Never cover another anchor.
            optimum = 1e8
            for r in [36, 50, 67, 86, 108, 134, 163, 196, 234, 276, 321, 375, 435, 501, 578, 664, 781, 902]:
                if r > optimum + 8:
                    break
                for edge in range(32):
                    angle = edge * 2 * math.pi / 32
                    dx = round(math.cos(angle), 5)
                    dy = round(math.sin(angle), 5)
                    u = x + dx * r + (hw if dx > 0.03 else -hw if dx < -0.03 else 0)
                    v = y + dy * r + (hh if dy > 0.03 else -hh if dy < -0.03 else 0)
                    c = test(u, v, True)
                    if not c:
                        continue
                    priority = abs(dy) * 5 if edge % 8 == 0 else 13
                    value = c[2] + priority + (0.04 * abs(x - u))
                    if value < optimum:
                        optimum = value
                        best = c
        if best is None:
            if trial < 4:
                return arrange(f, t, ts, trial + 1)
            raise RuntimeError(f"第 {n} 张图的 {b['name']}（{b['id']} 第 {b['sub']} 片）无法完整排版，请减小 unit 或字号，所有面片均须保留")
        rect, end, _ = best
        b.update(rect=rect, end=end, leader=bool(end))
        boxes.append(rect)
        marked.append(j)
        if end:
            l = LineString([(x, y), tuple(end)])
            lines.append((l.bounds, l))
    assert len(marked) == len(m) == len(set(marked))
    return f, t, m


def check(f, t, m):
    assert len(m) == sum(r["parts"] for r in t)
    assert len({v["id"] for v in m}) == len(t)
    assert all(r["g"].area > 0 for r in t)
    bxs = [box(*v["rect"]) for v in m]
    trs = sh.STRtree(bxs)
    inter = 0
    for j, (b, v) in enumerate(zip(bxs, m)):
        x, y = v["x"], v["y"]
        p = Point(x, y)
        assert v["g"].contains(p)
        assert len(trs.query(b)) == 1
        assert len(trs.query(p)) == int(not v["leader"])
        if v["leader"]:
            ln = LineString([(x, y), tuple(v["end"])])
            assert list(trs.query(ln, predicate="intersects")) == [j]
            for v1 in m[:j]:
                if v1["leader"]:
                    l1 = LineString([(v1["x"], v1["y"]), tuple(v1["end"])])
                    if l1.intersects(ln):
                        inter += 1
    assert inter == 0


def layout(frame, rows, text_height):
    f, t, m = arrange(frame, rows, text_height)
    check(f, t, m)
    return dict(f=f, m=[{k: v for k, v in a.items() if k != "g"} for a in m])
