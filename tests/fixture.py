"""Tiny synthetic geometries, no field boundaries or imagery from the farm."""

import fiona
from shapely.geometry import MultiPolygon, Polygon, box, mapping
from shapely.ops import transform
from pyproj import Transformer


def setup(tmp):
    source = tmp / "synthetic.gpkg"
    schema = {
        "geometry": "MultiPolygon",
        "properties": {
            "keytxt": "str:32",
            "caption": "str:40",
            "groupid": "str:12",
            "grouptext": "str:24",
            "parentkey": "str:32",
            "mu": "float",
            "year": "int32",
        },
    }
    inverse = Transformer.from_crs(3857, 4326, always_xy=True).transform

    def write(layer, rows):
        with fiona.open(source, "w", driver="GPKG", layer=layer, schema=schema, crs="EPSG:4326") as dst:
            for key, label, gid, par, g in rows:
                if g is not None:
                    if g.geom_type == "Polygon":
                        g = MultiPolygon([g])
                    g = transform(inverse, g)
                attrs = dict(
                    keytxt=key,
                    caption=label,
                    groupid=gid,
                    grouptext="示例" + gid,
                    parentkey=par,
                    mu=99.8,
                    year=2026,
                )
                dst.write(dict(geometry=mapping(g) if g is not None else None, properties=attrs))

    a = MultiPolygon([box(-900, -500, -500, -100), box(-450, -450, -448, -447)])
    b = Polygon(box(120, 60, 680, 610).exterior.coords, [box(280, 200, 400, 350).exterior.coords])
    units = [
        ("0000123456789012345", "01北0", "甲", "P1", a),
        ("0000123456789012346", "01北0", "甲", "P2", b),
        ("0000123456789012347", "重合单元0", "甲", "P2", b),
        ("0000123456789012348", "02旱角0", "乙", "P3", box(4500, 300, 4800, 800)),
    ]
    parents = [
        ("P1", "北地", "甲", None, a),
        ("P2", "中地", "甲", None, b),
        ("P3", "东地", "乙", None, None),
        ("P4", "单列上级", "甲", None, MultiPolygon([box(-710, 50, -480, 320), box(-245, 10, -230, 20)])),
        ("P5", "未定位上级", "乙", None, None),
    ]
    write("units", units)
    write("plots", parents)
    write("dup", units[:1] + units[:1])
    write("missing_unit", [units[0], ("U", "01", "甲", "P1", None)])
    write("null_only", [("NULL1", "名录", "甲", None, None)])
    return dict(
        source=str(source),
        action="parcel_atlas",
        layer="units",
        parent_layer="plots",
        group_field="groupid",
        group_name_field="grouptext",
        label_field="caption",
        id_field="keytxt",
        parent_field="parentkey",
        season_field="year",
        season="2026",
        area_field="mu",
        unit=1.2,
        title="离线验收样例",
        background="plain",
        format="jpg",
        output_dir=str(tmp / "demo"),
    )
