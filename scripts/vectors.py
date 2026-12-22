"""Vector conversion, clipping, geodesic measurements and coordinate lists."""
import math
import numpy as np
import fiona
from pyproj import CRS
from shapely.geometry import mapping, shape, MultiPolygon, MultiLineString, MultiPoint
from shapely.ops import unary_union
from spatial import features, parts, check_fields, convert, measure, crs_id, write_csv

def positions(records):
    for i,(g,label,_,_) in enumerate(records,1):
        for ip,p in enumerate(parts(g),1):
            rings = [p.exterior,*p.interiors] if p.geom_type=="Polygon" else [p]
            for ir,ring in enumerate(rings):
                coords = list(ring.coords)
                if p.geom_type=="Polygon" and coords[0]==coords[-1]:
                    coords.pop()
                for iv,xy in enumerate(coords,1):
                    yield dict(feature=i,label=label,part=ip,ring=ir,vertex=iv,x=xy[0],y=xy[1],
                               z=xy[2] if len(xy)>2 else "")

def run_vector(j,tmp):
    source,schema,fs = features(j.source,j.layer)
    check_fields(schema,j.label_field,j.color_field)
    crs = CRS.from_user_input(j.target_crs or (4326 if j.export=="geojson" else source))
    if j.export=="geojson" and not crs.equals(CRS("EPSG:4326"),ignore_axis_order=True):
        raise ValueError("GeoJSON 统一使用 WGS 84 经纬度。投影坐标请用 GPKG 或 SHP")
    border = None
    if j.clip_by:
        cc,_,other = features(j.clip_by,j.clip_layer,True)
        border = unary_union([convert(x,cc,source) for x,_ in other])
    records = []
    rows = []
    kinds = set()
    for idx,(g,props) in enumerate(fs,1):
        base = g.geom_type.removeprefix("Multi")
        if base not in {"Polygon","LineString","Point"}:
            raise ValueError("仅支持点、线、面及其多部件")
        if border is not None:
            clipped = [p for p in parts(g.intersection(border)) if p.geom_type==base and not p.is_empty]
            if not clipped:
                continue
            g = clipped[0] if len(clipped)==1 else {"Polygon":MultiPolygon,"LineString":MultiLineString,"Point":MultiPoint}[base](clipped)
        result = convert(g,source,crs)
        kinds.add(result.geom_type)
        label = str(props[j.label_field]) if j.label_field else str(idx)
        value = float(props[j.color_field]) if j.color_field and props[j.color_field] is not None else None
        if value is not None and not math.isfinite(value):
            value = None
        records.append((result,label,value,props))
        rows.append({"feature":len(records),"source_number":idx,"label":label,"crs":crs_id(crs),
                     "geometry":result.geom_type,**measure(result,crs)})
    if not records:
        raise ValueError("没有与裁剪区相交的同维度要素")
    if j.color_field and all(row[2] is None for row in records):
        raise ValueError("设色字段没有有效数值")
    schema["geometry"] = next(iter(kinds)) if len(kinds)==1 else "Unknown"
    if any(g.has_z for g,_,_,_ in records) and len(kinds)==1:
        schema["geometry"] = "3D "+schema["geometry"]
    path = tmp/("features."+j.export)
    if j.export=="shp":
        if any(len(k.encode("utf-8"))>10 for k in schema["properties"]):
            raise ValueError("字段名超过 SHP 的 10 字节限制，请改用 GPKG 保留字段")
        if len({k.removeprefix("Multi") for k in kinds})>1:
            raise ValueError("混合几何类型请用 GPKG")
        if schema["geometry"] in {"Unknown","MultiPolygon","MultiLineString"}:
            schema["geometry"] = next(iter(kinds)).removeprefix("Multi")
    driver = {"shp":"ESRI Shapefile","geojson":"GeoJSON","gpkg":"GPKG"}[j.export]
    with fiona.open(path,"w",driver=driver,crs_wkt=crs.to_wkt(),schema=schema,encoding="UTF-8") as f:
        for geom,_,_,props in records:
            f.write(dict(geometry=mapping(geom),properties=props))
    with fiona.open(path) as check:
        if len(check)!=len(records) or not CRS.from_wkt(check.crs_wkt).equals(crs,ignore_axis_order=True):
            raise RuntimeError("输出坐标系或要素数量不一致")
        if set(check.schema["properties"])!=set(schema["properties"]):
            raise ValueError("属性字段在导出时发生变化，请改用 GPKG")
        for feat,(g,_,_,props) in zip(check,records):
            back = shape(feat.geometry)
            if not back.is_valid or not np.allclose(back.bounds,g.bounds,rtol=0,atol=1.e-7):
                raise RuntimeError("回读几何不一致")
            for key,value in props.items():
                if isinstance(value,str) and value != feat.properties[key]:
                    raise ValueError(f"属性 {key} 导出后变化，请尝试 GPKG")
    write_csv(tmp/"measurements.csv",rows)
    if j.vertices:
        write_csv(tmp/"vertices.csv",positions(records))
    (tmp/"crs.wkt").write_text(crs.to_wkt(pretty=True),encoding="utf-8")
    view = {}
    if j.formats:
        from cartography import vector_map
        view = vector_map(j,tmp,records,crs)
    return {"features":len(records),"crs":crs_id(crs),"source_features":len(fs),
            "feature_area_sum_mu":round(sum(r["area_mu"] for r in rows),4),
            "summary":rows[:5],"map":view,"checks":{"crs":True,"features":True,"bounds":True},
            "warnings":["面积逐要素相加，重叠地块会重复计入。"] if len(rows)>1 and any(r["area_mu"] for r in rows) else []}
