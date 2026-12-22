"""Read the delivered file, check every rendered label and index entry against the input records."""

import gc
import warnings
from collections import Counter
import numpy as np
from PIL import Image, ImageDraw
import shapely as sh
from shapely.geometry import LineString, Point, box
from .draw import marker_style, letter


def leader_visibility(im, ln, offset):
    """Check the white centre and dark casing away from the anchor and the text box."""
    points = np.array(ln.coords)
    direction = (points[1]-points[0])/ln.length
    normal = np.array([-direction[1],direction[0]])
    samples = np.linspace(11,ln.length-5, min(80, max(8,round(ln.length/2))))
    at = points[0] + samples[:,None]*direction + (0,offset)
    pts = np.rint(at[:,None,:]+np.arange(-5,6)[None,:,None]*normal).astype(int)
    pts[:,:,0]=np.clip(pts[:,:,0],0,im.width-1)
    pts[:,:,1]=np.clip(pts[:,:,1],0,im.height-1)
    lum=np.array([im.getpixel((int(x),int(y))) for x,y in pts.reshape(-1,2)]).mean(axis=1).reshape(-1,11)
    white=lum[:,4:7].max(axis=1)
    border=np.minimum(lum[:,:4].min(axis=1),lum[:,7:].min(axis=1))
    return float(((white>158) & (white-border>66)).mean())


def verify(job, tmp, group, data, photo, tab):
    f, m = data["f"], data["m"]
    n = f["n"]
    file = tmp / photo["file"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        im = Image.open(file)
    im.load()
    assert im.size == (photo["width"], photo["height"]) and im.format == (
        "JPEG" if job.format == "jpg" else "PNG"
    )
    expected = [q for q in group["rows"] if not q["extra"]]
    extra = [q for q in group["rows"] if q["extra"]]
    missing = group["missing"]
    assert sorted(q["id"] for q in missing) == sorted(photo["missing"])
    ref = {q["id"]: q for q in expected + extra}
    gref = {(pid, k): g for pid, q in ref.items() for k, g in enumerate(q["g"].geoms, 1)}
    counts = Counter()
    assert len(gref) == len(m) and set(gref) == {(q["id"], q["sub"]) for q in m}
    displayed = photo["rows"]
    assert len(displayed) == len(ref) and {row[2] for row in displayed} == set(ref)
    rects = [box(*q["rect"]) for q in m]
    bxq = sh.STRtree(rects)
    labels = []
    leads = []
    lead_scores = []
    w = im.width
    h = f["h"]
    framed = box(f["ox"], f["oy"] - f["unit"] * h, f["ox"] + f["unit"] * w, f["oy"])
    assert all(framed.contains(g) for g in gref.values())
    for j, q in enumerate(m):
        src = ref[q["id"]]
        assert src["name"] == q["name"]
        assert displayed[int(q["code"]) - 1] == [q["code"], q["name"], q["id"], len(src["g"].geoms)]
        x = q["x"]
        y = q["y"]
        pt = Point(f["ox"] + x * f["unit"], f["oy"] - y * f["unit"])
        # Match all original components, independent of potential component reordering on import.
        matches = [no for no, g in enumerate(src["g"].geoms, 1) if g.contains(pt)]
        assert matches == [q["sub"]], (n, j, q["name"], matches)
        counts[q["id"], q["sub"]] += 1
        assert len(bxq.query(rects[j])) == 1
        assert len(bxq.query(Point(x,y),predicate="intersects")) == int(not q["leader"]), "落点被遮挡"
        if q["leader"]:
            ln = LineString([(x, y), tuple(q["end"])])
            assert list(bxq.query(ln, predicate="intersects")) == [j]
            assert all(not ln.intersects(v) for v in leads)
            assert rects[j].boundary.distance(Point(q["end"])) < 1.e-5, "引线未接到标注框"
            score = leader_visibility(im, ln, photo["intro"])
            assert score >= .85, (n, q["code"], "引线成图不完整", score)
            lead_scores.append(score)
            leads.append(ln)
        else:
            assert rects[j].contains(Point(x, y))
        l, t, r, b = q["rect"]
        o = photo["intro"]
        actual = np.asarray(im.crop((l, t + o, r + 1, b + o + 1))).astype("f")
        # Rebuild each patch in the same odd/even pixel grid so that antialiased text aligns.
        p = t % 2
        a = Image.new("RGB", (r - l + 1, b - t + 1 + p), (55, 76, 49))
        marker_style(
            ImageDraw.Draw(a, "RGBA"),
            (0, p, r - l, b - t + p),
            q["code"],
            src["name"],
            q["extra"],
            f["t"],
            f["sz"],
            f["sw"],
        )
        pred = np.asarray(a).astype("f")[p:]
        err = np.abs(pred - actual)[3:-3, 3:-3].mean()
        bright = pred.min(2) > 210
        assert bright.any()
        fraction = float((actual.min(2)[bright] > 162).mean())
        assert err < 13 and fraction > 0.97, (n, j, q["name"], err, fraction)
        labels.append((float(err), fraction))
    # Independently test the rasterised contents of each line in the index, including the parent name and ID.
    k = max(0.7, min(w / 8500, 1.36))
    edge = round(82 * k)

    checks = []
    for ix, row in enumerate(displayed):
        col, ji = divmod(ix, tab["nrows"])
        x0 = edge + col * (tab["w"] + tab["gap"])
        y0 = photo["tabletop"] + (ji + 1) * tab["h"]
        actual = np.asarray(im.crop((x0, y0, x0 + tab["w"], y0 + tab["h"])))
        src = ref[row[2]]
        values = tab["content"][ix]
        assert values[:3] == row[:3]
        assert values[3:5] == [src["plot_name"] or "—", src["plot_id"] or "—"], (n, values)
        p = y0 % 2
        a = Image.new("RGB", (tab["w"], tab["h"] + p), "#ffffff")
        d = ImageDraw.Draw(a)
        for j, (xx, anc, ww) in enumerate(tab["cols"]):
            letter(d, xx, p + tab["h"] / 2, values[j], tab["font"], "black", int(j in (0, 1)), anc)
        expected_ink = np.asarray(a)[p:, :, 0] < 36
        ink_present = actual.mean(2) < 160
        score = float(ink_present[expected_ink].mean())
        assert score > 0.98, (n, ix, score)
        checks.append(score)
    seams = photo["seams"]
    expected_seams = {
        tile["file"]+"_"+side for tile in f["specs"]
        for side,active in (("W",tile["i"]),("N",tile["j"])) if active
    } if job.background != "plain" else set()
    assert Counter(s[0] for s in seams if not s[0].endswith("_internal")) == Counter(expected_seams), "缺少分幅接缝"
    assert counts == Counter(gref.keys()), "没有逐片一一对应"
    assert all(r[1] < 9 and r[2] > 0.8 for r in seams), seams
    res = dict(
        n=n,
        file=file.name,
        w=w,
        h=im.height,
        bytes=file.stat().st_size,
        records=len(displayed),
        units=len(expected),
        extra=len(extra),
        parts=len(m),
        leaders=len(leads),
        leader_min_visible=round(min(lead_scores),5) if leads else None,
        missing=len(missing),
        max_err=round(max(x[0] for x in labels), 2),
        min_visible=round(min(x[1] for x in labels), 5),
        table_ink=round(min(checks), 5),
        seams=len(seams),
        seam_min=min((v[2] for v in seams), default=None),
    )
    im.close()
    gc.collect()
    return res
