"""Render one group to an independent map and printed index."""

import math
import re
from .layout import font, geo2pixel
from PIL import Image, ImageDraw

coast = "#61FFEF"
sun = "#FFD17A"
forest = "#073e37"
ink = "#132f30"
muted = "#4e6969"
textc = "#294544"
sea = "#006e5e"


def points_rings(g):
    for h in g.geoms:
        yield list(h.exterior.coords)
        for i in h.interiors:
            yield list(i.coords)


def dashed(draw, p, color, width):
    left = 0
    stroke = True
    for s, e in zip(p, p[1:]):
        x, y = s
        dx = e[0] - x
        dy = e[1] - y
        length = math.hypot(dx, dy)
        if length < 0.001:
            continue
        t = 0
        while t < length:
            if left < 0.001:
                left = 24.0 if stroke else 12.0
            t1 = min(length, t + left)
            if stroke:
                draw.line(
                    [
                        (x + t * dx / length, y + t * dy / length),
                        (x + t1 * dx / length, y + t1 * dy / length),
                    ],
                    width=width,
                    fill=color,
                )
            left -= t1 - t
            t = t1
            if left < 0.001:
                stroke = not stroke


def letter(dr, x, y, s, sz, color=ink, b=0, anc="lm"):
    fontx = font(round(sz), b)
    bb = fontx.getbbox(str(s), anchor="lt")
    dr.text((round(x), round(y - (bb[3] - bb[1]) / 2)), str(s), font=fontx, fill=color, anchor=anc[0] + "t")


def marker_style(dr, bx, code, label, extra, ts, sz, sw):
    l, t, r, b = bx
    c = (b + t) * 0.5
    col = sun if extra else coast
    dr.rounded_rectangle(bx, radius=6, fill=(4, 25, 30, 235), outline=(3, 19, 22, 225), width=2)
    dr.rounded_rectangle((l + 2, t + 2, l + sw, b - 2), radius=5, fill=col)
    dr.rectangle((l + sw - 8, t + 2, l + sw, b - 2), fill=col)
    letter(dr, l + sw / 2 + 1, c, code, sz, "#002e2a", 1, "mm")
    letter(dr, l + sw + 11, c, label, ts, "#ffffff", 1)


def label_layer(img, ds, ts):
    f, marks = ds["f"], ds["m"]
    dr = ImageDraw.Draw(img, "RGBA")
    for over in [0, 1]:
        for ex in [0, 1]:
            for r in ts:
                if int(r["extra"]) != ex:
                    continue
                g = geo2pixel(r["g"], f)
                for p in points_rings(g):
                    if not over:
                        col = (0, 22, 28, 200)
                    else:
                        col = sun if ex else coast
                    if ex:
                        dashed(dr, p, col, 8 if not over else 5)
                    else:
                        dr.line(p, fill=col, width=6 if not over else 3, joint="curve")
    for v in marks:
        if not v["leader"]:
            continue
        x, y = v["x"], v["y"]
        c = sun if v["extra"] else coast
        dr.line([(x, y), tuple(v["end"])], width=8, fill=(0, 23, 29, 236))
        dr.line([(x, y), tuple(v["end"])], width=3, fill="#fffffc")
        dr.ellipse((x - 9, y - 9, x + 9, y + 9), fill="#082326", outline="#f8fffd", width=2)
        dr.ellipse((x - 4, y - 4, x + 4, y + 4), fill=c)
    for v in marks:
        marker_style(
            dr,
            v["rect"],
            v["code"],
            v["name"],
            v["extra"],
            f["ts"] if "ts" in f else f["t"],
            f["sz"],
            f["sw"],
        )
    w, h = img.size
    k = max(0.68, min(1.3, w / 8100))
    # Scale and north in the map margin.
    x = w - int(124 * k)
    y = int(150 * k)
    d = int(70 * k)
    dr.rounded_rectangle((x - d, y - 1.35 * d, x + d, y + 1.35 * d), radius=12, fill=(8, 31, 34, 220))
    letter(dr, x, y - 0.78 * d, "N", d * 0.66, "white", 1, "mm")
    dr.polygon(
        [(x, y - 0.28 * d), (x + 0.57 * d, y + d), (x, y + 0.68 * d), (x - 0.57 * d, y + d)], fill="white"
    )
    dr.polygon([(x, y - 0.11 * d), (x + 0.43 * d, y + 0.83 * d), (x, y + 0.60 * d)], fill="#61918a")
    scale = 1000 if w > 9500 else 500 if w > 5000 else 250
    steps = 4
    length = round(scale / (f["ground"]))
    x = round(48 * k)
    bar = round(15 * k)
    y = h - round(88 * k)
    ht = round(33 * k)
    dsz = round(18 * k)
    dr.rounded_rectangle(
        (x, y - ht * 2, x + length + dsz * 4, y + bar + dsz * 1.5), radius=9, fill=(3, 23, 25, 201)
    )
    x += dsz * 2
    for j in range(steps):
        l = x + round(j * length / steps)
        r = x + round((j + 1) * length / steps)
        dr.rectangle(
            (l, y, r, y + bar), fill="white" if j % 2 == 0 else "#112f32", outline="white", width=2
        )
    letter(dr, x, y - ht * 0.86, "0", ht, "white", 1)
    letter(
        dr, x + length, y - ht * 0.86, "1 km" if scale == 1000 else str(scale) + " m", ht, "white", 1, "rm"
    )


def tablecols(ts, idxw, k, columns):
    count = len(ts)
    ng = columns or min(4, max(1, idxw // 2350))
    colnames = [
        "索引",
        "平台编号",
        "系统 ID",
        "所属上级地块",
        "上级系统 ID",
        "登记亩数",
        "图形亩数",
        "片数",
    ]
    contents = []
    for code, r in enumerate(ts, 1):
        value = r["area"]
        cells = [
            f"{code:03}",
            r["name"],
            r["id"],
            r["plot_name"] or "—",
            r["plot_id"] or "—",
            f"{r['src_mu']:.2f}" if r["src_mu"] is not None else "—",
            f"{value:.2f}" if value > 1 else f"{value:.4f}",
            str(r["parts"]),
        ]
        contents.append(cells)
    counts = math.ceil(count / ng)
    gutter = round(58 * k)
    wid = (idxw - gutter * (ng - 1)) // ng
    hfit = round(41 * min(1.08, max(0.78, k)))
    while hfit >= 18:
        widths = []
        for i, name in enumerate(colnames):
            widths.append(
                math.ceil(
                    max(
                        [font(hfit, 1).getlength(name)]
                        + [font(hfit, 1 if i in (0, 1) else 0).getlength(row[i]) for row in contents]
                    )
                )
            )
        if sum(widths) + hfit * (len(widths) + 0.8) < wid:
            break
        hfit -= 1
    if hfit < 22:
        if ng > 1:
            return tablecols(ts, idxw, k, ng - 1)
        raise ValueError("索引表过宽，需增大画布或缩短非编号字段")
    padding = (wid - sum(widths)) / (len(widths) + 0.4)
    starts = []
    x = padding * 0.65
    for j, width in enumerate(widths):
        if j in (5, 6, 7):
            starts.append((round(x + width), "rm", width))
        else:
            starts.append((round(x), "lm", width))
        x += width + padding
    return dict(
        w=wid,
        ng=ng,
        nrows=counts,
        font=hfit,
        h=round(hfit * 1.78),
        cols=starts,
        gap=gutter,
        names=colnames,
        content=contents,
    )


def sheet(job, tmp, group, ds, style, make_base):
    f, marks = ds["f"], ds["m"]
    ts = group["rows"]
    n = f["n"]
    name = group["name"]
    assert len(ts) == len({v["id"] for v in marks})
    coords = {v["id"]: v["code"] for v in marks}
    assert all(coords[r["id"]] == f"{i:03}" for i, r in enumerate(ts, 1))
    w, h = f["w"], f["h"]
    k = max(0.7, min(w / 8500, 1.36))
    edge = round(82 * k)
    tab = tablecols(ts, w - 2 * edge, k, style.columns)
    intro = round(403 * k)
    lineheight = round(55 * k)
    extra = sum(r["extra"] for r in ts)
    no = group["missing"]
    tabletop = intro + h + round(170 * k)
    last = tabletop + (tab["nrows"] + 1) * tab["h"]
    missed_lines = []
    for i, r in enumerate(no):
        txt = r["name"] + "   /   " + r["id"]
        if not i:
            txt = "未定位的上级地块　　" + txt
        if i == len(no) - 1:
            txt += "　　　平台缺少坐标和下属单元，仅列于此。"
        if (
            missed_lines
            and font(round(34 * k), 1).getlength(missed_lines[-1] + "　　　" + txt) < w - 2 * edge
        ):
            missed_lines[-1] += "　　　" + txt
        else:
            missed_lines.append(txt)
    if any(font(round(34 * k), 1).getlength(v) > w - 2 * edge for v in missed_lines):
        raise ValueError("未定位记录过长")
    height = last + round(193 * k) + lineheight * len(missed_lines)
    if w * height > 175000000 or max(w, height) > 65000:
        raise ValueError("成图超出安全尺寸，请拆组或调大 unit")
    if font(round(103 * k), 1).getlength(name + "   田块编号图") > w - 2 * edge - 1550 * k:
        raise ValueError("标题过长，缩短分组显示名称")
    heading = job.title + ("    /    " + job.season + " 年种植季" if job.season else "")
    if font(round(44 * k), 1).getlength(heading) > w - 2 * edge - 1500 * k:
        raise ValueError("地图标题太长")
    paper = Image.new("RGB", (w, height), "#f9faf7")
    d = ImageDraw.Draw(paper, "RGBA")

    def label(x, y, s, z, c=ink, b=0, anchor="lm"):
        letter(d, x, y, s, z * k, c, b, anchor)

    d.rectangle((0, 0, w, round(17 * k)), fill="#0b6756")
    # Hierarchy and count cards.
    label(edge, 91 * k, heading, 44, sea, 1)
    label(edge, 210 * k, name + "   田块编号图", 103, ink, 1)
    stats = [("种植单元" if job.parent_layer else "地块记录", len(ts) - extra), ("补充地块", extra), ("图形分片", len(marks))]
    for j, (key, v) in enumerate(stats):
        x = w - edge - (2 - j) * round(545 * k)
        label(x, 141 * k, str(v), 83, forest, 1, "rm")
        label(x, 237 * k, key, 42, muted, 0, "rm")
        if j < 2:
            d.line((x + round(150 * k), 96 * k, x + round(150 * k), 258 * k), fill="#c1d3ce", width=3)
    d.line((edge, 291 * k, w - edge, 291 * k), width=2, fill="#c5d6d1")
    y = 348 * k
    x = edge
    d.rounded_rectangle((x, y - 25 * k, x + 139 * k, y + 25 * k), radius=5, fill=forest)
    d.line((x + 10 * k, y, x + 129 * k, y), fill=coast, width=6)
    label(x + 169 * k, y, "种植单元" if job.parent_layer else "地块边界", 39)
    x += 464 * k
    if extra:
        d.rounded_rectangle((x, y - 25 * k, x + 139 * k, y + 25 * k), radius=5, fill=forest)
        dashed(
            d,
            [(x + 10 * k, y), (x + 129 * k, y)],
            sun,
            5,
        )
        label(x + 169 * k, y, "无下属单元的上级地块", 39)
        x += 713 * k
    d.rounded_rectangle(
        (x, y - 25 * k, x + 124 * k, y + 25 * k), radius=5, fill="#b2f5e9", outline=sea, width=2
    )
    label(x + 62 * k, y, "001", 35, forest, 1, "mm")
    label(x + 150 * k, y, "图内索引　｜　同一编号的各分片共用一个索引", 39)
    label(w - edge, y, "平台原名与完整系统 ID 见下方索引表", 38, muted, 0, "rm")
    img, seams = make_base(job, f)
    label_layer(img, ds, ts)
    paper.paste(img, (0, intro))
    del img
    label(edge, intro + h + 86 * k, "田块索引", 61, forest, 1)
    label(
        edge + 358 * k,
        intro + h + 90 * k,
        "按图内三位数查找　·　同名记录按系统 ID 区分　·　平台编号保留末尾数字和前导零",
        34,
        muted,
    )
    label(w - edge, intro + h + 90 * k, f"共 {len(ts)} 条定位记录", 36, sea, 1, "rm")
    printed = []
    for col in range(tab["ng"]):
        size = tab["font"]
        x0 = edge + col * (tab["w"] + tab["gap"])
        for ji in range(-1, tab["nrows"]):
            ix = ji + col * tab["nrows"]
            if ji != -1 and ix >= len(ts):
                break
            first = ji == -1
            y0 = tabletop + (ji + 1) * tab["h"]
            ym = y0 + tab["h"] / 2
            vals = tab["names"] if first else tab["content"][ix]
            isextra = not first and ts[ix]["extra"]
            color = (
                "#164d45" if first else "#fff1d2" if isextra else "#eaf2ef" if ji % 2 == 0 else "#ffffff"
            )
            d.rectangle((x0, y0, x0 + tab["w"], y0 + tab["h"]), fill=color)
            if not first and ji % 5 == 0 and ji > 0:
                d.line((x0, y0, x0 + tab["w"], y0), width=2, fill="#b4ccc6")
            for j, (xx, anc, ww) in enumerate(tab["cols"]):
                value = vals[j]
                bold = 1 if first or j in (0, 1) else 0
                assert font(size, bold).getlength(value) <= ww + 0.02
                tc = (
                    "#ffffff"
                    if first
                    else "#865424"
                    if isextra and j == 0
                    else sea
                    if j == 0
                    else ink
                    if j == 1
                    else textc
                )
                letter(d, x0 + xx, ym, value, size, tc, bold, anc)
            if not first:
                printed.append([vals[0], vals[1], vals[2], ts[ix]["parts"]])
        d.line((x0, y0 + tab["h"], x0 + tab["w"], y0 + tab["h"]), width=2, fill="#bcd1ca")
    assert len(printed) == len(ts) and len(set(t[2] for t in printed)) == len(printed)
    assert set((t[0], t[1], t[2]) for t in printed) == set((p["code"], p["name"], p["id"]) for p in marks)
    y = last + round(60 * k)
    for message in missed_lines:
        label(edge, y, message, 34, "#835426", 1)
        y += lineheight
    label(
        edge, y, "图形亩数按 WGS 84 椭球量算。细小分片以圆点和引线标出，重叠图形保留各自记录。", 34, muted
    )
    label(w - edge, y, "数据与制图  EPSG:3857　　北向上　　比例尺按图幅中心计算", 32, muted, 0, "rm")
    if job.background == "plain":
        label(edge, y + round(65 * k), "纯色底图　·　仅显示所选分组的登记范围", 32, muted)
    else:
        label(edge, y + round(65 * k), "底图  Esri World Imagery     /     " + job.attribution, 32, muted)
        label(w - edge, y + round(65 * k), "年份指种植季，底图影像可能来自不同时期。", 32, muted, 0, "rm")
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")
    file = tmp / f"{n:02d}_{safe}_田块全标注.{job.format}"
    if job.format == "jpg":
        paper.save(file, quality=95, subsampling=0, dpi=(300, 300))
    else:
        paper.save(file, compress_level=4, dpi=(300, 300))
    paper.close()
    return dict(
        width=w,
        height=height,
        title=name,
        file=file.name,
        rows=printed,
        marks=len(marks),
        missing=[q["id"] for q in no],
        font=tab["font"],
        gap=tab["gap"],
        h=tab["h"],
        ng=tab["ng"],
        tabletop=tabletop,
        intro=intro,
        seams=seams,
    ), tab
