"""Prepare the display layer. A NULL parent geometry is a catalogue entry, never a polygon at (0,0)."""

from collections import defaultdict
import math
from pyproj import CRS, Transformer
from shapely.geometry import MultiPolygon, shape
from shapely.ops import transform
import shapely as sh
import numpy as np
from spatial import open_vector, check_fields, measure, NeedInput


def _text(value, what):
    if value is None or not str(value).strip() or isinstance(value, float):
        raise ValueError(f"{what} 缺失或为浮点数。编号请以原始文本或整数提供")
    text = str(value)
    if any(ord(c) < 32 for c in text):
        raise ValueError(f"{what} 含控制字符")
    return text


def read_rows(job, layer, is_parent):
    rows = []
    with open_vector(job.source, layer) as src:
        if not src.crs_wkt:
            raise NeedInput("source_crs", "请先核对原始田界的坐标系")
        check_fields(
            src.schema,
            job.group_field,
            job.group_name_field,
            job.id_field,
            job.label_field,
            job.area_field,
            job.season_field,
            job.note_field,
            job.parent_field if job.parent_layer and not is_parent else None,
        )
        orig = CRS.from_wkt(src.crs_wkt)
        tf = (
            None
            if orig.equals(CRS.from_epsg(3857), ignore_axis_order=True)
            else Transformer.from_crs(orig, 3857, always_xy=True)
        )
        for feat in src:
            p = dict(feat.properties)
            if job.season_field and str(p[job.season_field]) != job.season:
                continue
            group = _text(p[job.group_field], "分组")
            if job.groups and group not in job.groups:
                continue
            uid = _text(p[job.id_field], "系统 ID")
            lab = _text(p[job.label_field], f"{uid} 的平台编号")
            group_name = _text(p[job.group_name_field], "分组名称") if job.group_name_field else group
            link = _text(p[job.parent_field], "所属地块 ID") if job.parent_layer and not is_parent else None
            src_mu = p[job.area_field] if job.area_field else None
            if src_mu is not None:
                src_mu = float(src_mu)
                if not math.isfinite(src_mu):
                    raise ValueError(f"登记面积非有限值 {uid}")
            g = None
            if feat.geometry is not None:
                g = sh.force_2d(shape(feat.geometry))
                if tf:
                    g = transform(tf.transform, g)
                if g.geom_type == "Polygon":
                    g = MultiPolygon([g])
                if (
                    g.geom_type != "MultiPolygon"
                    or g.is_empty
                    or not g.is_valid
                    or not np.isfinite(g.bounds).all()
                    or g.area <= 0
                ):
                    raise ValueError(f"需核实面几何 {uid}，{sh.is_valid_reason(g)}")
                if max(map(abs, g.bounds)) > 20037509:
                    raise ValueError(f"{uid} 超出 Web Mercator 范围")
            elif not is_parent:
                raise ValueError(f"种植单元 {uid} 缺坐标，不能承诺全部落图")
            rows.append(
                dict(
                    id=uid,
                    name=lab,
                    group=group,
                    group_name=group_name,
                    g=g,
                    extra=is_parent,
                    src_mu=src_mu,
                    area=measure(g, 3857)["area_mu"]
                    if g is not None and (not is_parent or g.area > 0)
                    else None,
                    plot_id=link,
                    plot_name=None,
                    parts=len(g.geoms) if g is not None else 0,
                    note=str(p.get(job.note_field) or "") if job.note_field else "",
                )
            )
    return rows


def prepare(job):
    if job.season_field and not job.season:
        raise NeedInput("season", "指定了种植季字段时请选择一季")
    if job.parent_layer and not job.parent_field:
        raise NeedInput("parent_field", "需提供种植单元指向上级地块的 ID 字段")
    units = read_rows(job, job.layer, False)
    parents = read_rows(job, job.parent_layer, True) if job.parent_layer else []
    all_rows = units + parents
    if not all_rows:
        raise ValueError("指定分组和种植季没有记录")
    if len({r["id"] for r in all_rows}) != len(all_rows):
        raise ValueError("本次导出的记录 ID 重复，请按图层与种植季构造唯一的文本 ID")
    lookup = {r["id"]: r for r in parents}
    groups = {}
    names = {}
    links = defaultdict(list)
    for r in all_rows:
        key = r["group"]
        if names.setdefault(key, r["group_name"]) != r["group_name"]:
            raise ValueError(f"分组 {key} 对应多个名称")
        groups.setdefault(
            key,
            dict(
                key=key,
                name=job.styles[key].display
                if key in job.styles and job.styles[key].display
                else names[key],
                rows=[],
                missing=[],
                parents=0,
            ),
        )
        if r["extra"]:
            groups[key]["parents"] += 1
            continue
        if job.parent_layer:
            top = lookup.get(r["plot_id"])
            if top is None or top["group"] != key:
                raise ValueError(f"上级丢失或跨组关联 {r['id']}")
            r["plot_name"] = top["name"]
            links[top["id"]].append(r["id"])
        groups[key]["rows"].append(r)
    for r in parents:
        if r["id"] in links:
            continue
        groups[r["group"]]["rows" if r["g"] is not None else "missing"].append(r)
    if job.groups and set(job.groups) != set(groups):
        raise ValueError("找不到分组 " + str(set(job.groups) - set(groups)))
    for key, g in groups.items():
        if not g["rows"]:
            raise ValueError(f"{key} 组无可定位记录")
        if len(g["rows"]) > 999:
            raise ValueError("单页超过三位数索引容量，需先拆组或扩展编号位数")
    # Keep feature order within layers, independent of the user's group filter.
    return [groups[k] for k in sorted(groups, key=lambda v: (0, int(v), v) if v.isdecimal() else (1, 0, v))]


def frame(n, items, unit):
    x1, y1, x2, y2 = sh.total_bounds([r["g"] for r in items])
    mx = (x1 + x2) / 2
    my = (y1 + y2) / 2
    cx, cy = Transformer.from_crs(3857, 4326, always_xy=True).transform(mx, my)
    cos = math.cos(math.radians(cy))
    dx, dy = (x2 - x1), (y2 - y1)
    margin = max(390, max(dx, dy) * 0.039)
    ww = int((dx + margin * 2) / unit)
    hh = int((dy + margin * 2) / unit)
    cols = max(1, math.ceil(ww / 4020))
    rr = max(1, math.ceil(hh / 4020))
    if cols > 1 and ww / (cols - 1) < 4270:
        cols -= 1
    if rr > 1 and hh / (rr - 1) < 4270:
        rr -= 1
    unit = max(unit, (dx + margin * 2) / (cols * 4020), (dy + margin * 2) / (rr * 4020))
    w = max(4600, math.ceil((dx + 2 * margin) / (unit * cols)) * cols)
    if w % cols:
        w += cols - w % cols
    h = max(2550, math.ceil((dy + 2 * margin) / (unit * rr)) * rr)
    if h % rr:
        h += rr - h % rr
    # Narrow groups still need space for the title, legend and index.
    if w // cols > 4020:
        cols = math.ceil(w / 4020)
        w = math.ceil(w / cols) * cols
    if w * h > 175000000 or cols * rr > 32:
        raise ValueError(f"分组 {n} 的图幅过大，请增大 unit 或拆组")
    x0 = mx - w * unit / 2
    y0 = my + h * unit / 2
    a = w // cols
    b = h // rr
    bleed = 10
    specs = []
    for j in range(rr):
        for i in range(cols):
            L = i * a - bleed
            top = j * b - bleed
            ri = (i + 1) * a + bleed
            bot = (j + 1) * b + bleed
            specs.append(
                dict(
                    file=f"sheet{n}_{j}_{i}",
                    w=ri - L,
                    h=bot - top,
                    i=i,
                    j=j,
                    bbox=[x0 + unit * L, y0 - unit * bot, x0 + unit * ri, y0 - unit * top],
                )
            )
    assert all(s["w"] <= 4096 and s["h"] <= 4096 for s in specs)
    return dict(
        n=n,
        w=w,
        h=h,
        dx=a,
        dy=b,
        nx=cols,
        ny=rr,
        unit=unit,
        ground=unit * cos,
        ox=x0,
        oy=y0,
        pad=bleed,
        lon=cx,
        lat=cy,
        specs=specs,
    )
