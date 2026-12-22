"""Local I/O, geometry handling and inspection. All paths come from the request."""
from __future__ import annotations
import csv
import math
import os
import sys
from pathlib import Path
from importlib import metadata

import numpy as np
import rasterio as rio
import fiona
from pyproj import CRS, Geod, Transformer
from shapely.geometry import shape, mapping
from shapely.geometry.polygon import orient
from shapely.ops import transform, unary_union
from shapely.validation import explain_validity
from schema_geo import VERSION

GEOD = Geod(ellps="WGS84")

class NeedInput(ValueError):
    def __init__(self, field, msg):
        self.field = field
        super().__init__(msg)

def local(s, exists=True):
    if not s or not Path(s).is_absolute() or str(s).startswith(("//","\\","/vsi")):
        raise ValueError(f"请提供本地磁盘的绝对路径 {s!r}")
    p = Path(s).resolve()
    if exists and not p.is_file():
        raise FileNotFoundError(f"找不到文件 {p}")
    return p

def crs_id(crs):
    if not crs:
        return None
    c = CRS.from_user_input(crs)
    epsg = c.to_epsg()
    return f"EPSG:{epsg}" if epsg else c.name

def convert(g, source, dest):
    if CRS.from_user_input(source).equals(CRS.from_user_input(dest),ignore_axis_order=True):
        return g
    t = Transformer.from_crs(source,dest,always_xy=True)
    ans = transform(t.transform,g)
    if not np.isfinite(ans.bounds).all() or not ans.is_valid:
        raise ValueError("坐标转换失败，请检查源坐标系和数据范围")
    return ans

def parts(g):
    if hasattr(g,"geoms"):
        for one in g.geoms:
            yield from parts(one)
    else:
        yield g

def measure(g, crs):
    w = convert(g,crs,4326)
    if w.bounds[1] < -90 or w.bounds[3] > 90 or w.bounds[0] < -180 or w.bounds[2] > 180:
        raise ValueError("地理坐标越界，请核实坐标系")
    a = length = 0.
    for piece in parts(w):
        if piece.geom_type == "Polygon":
            a += abs(GEOD.geometry_area_perimeter(orient(piece,sign=1.0))[0])
            length += GEOD.geometry_length(piece.boundary)
        elif piece.geom_type != "Point":
            length += GEOD.geometry_length(piece)
    return {"area_m2": round(a,3), "area_mu": round(a*0.0015,4), "length_m":round(length,3)}

def layers(path):
    return fiona.listlayers(local(path))

def open_vector(path,layer=None):
    names = layers(path)
    if len(names) != 1 and layer is None:
        raise NeedInput("layer",f"请选择图层 {names}")
    if layer and layer not in names:
        raise NeedInput("layer",f"找不到 {layer}，可选 {names}")
    return fiona.open(local(path),layer=layer or names[0])

def features(path, layer=None, polygons=False):
    with open_vector(path,layer) as f:
        if not f.crs_wkt:
            raise NeedInput("source_crs",f"{path} 缺少坐标系，需确认后先为副本定义")
        src = CRS.from_wkt(f.crs_wkt)
        schema = dict(f.schema)
        items = []
        for row in f:
            if row.geometry is None:
                raise ValueError(f"要素 {row.id} 没有几何")
            g = shape(row.geometry)
            if not g.is_valid or g.is_empty:
                raise ValueError(f"无效要素 {row.id}，{explain_validity(g)}")
            if polygons and g.geom_type not in ("Polygon","MultiPolygon"):
                raise ValueError("裁剪和统计边界必须为面数据")
            items.append((g,dict(row.properties)))
    if not items:
        raise ValueError("空图层")
    return src, schema, items

def check_fields(schema,*fields):
    for name in fields:
        if name and name not in schema["properties"]:
            raise NeedInput("field",f"字段 {name} 不存在，可选 {list(schema['properties'])}")

def write_csv(p, rows, fields=None):
    with open(p,"w",newline="",encoding="utf-8-sig") as stream:
        rows = iter(rows)
        if fields is None:
            first = next(rows)
            fields = list(first)
        else:
            first = None
        writer = csv.DictWriter(stream,fieldnames=fields)
        writer.writeheader()
        if first is not None:
            writer.writerow(first)
        writer.writerows(rows)

def inspect_one(file):
    p = local(file)
    info = {"path":str(p), "bytes":p.stat().st_size}
    if p.suffix.lower()==".csv":
        with p.open(encoding="utf-8-sig",newline="") as stream:
            return dict(info,kind="table",fields=csv.DictReader(stream).fieldnames)
    if p.suffix.lower() in {".shp",".gpkg",".geojson",".json",".fgb"}:
        out = []
        for name in layers(p):
            with open_vector(p,name) as f:
                c = f.crs_wkt
                entry={"layer":name,"features":len(f),"geometry":f.schema["geometry"],
                       "fields":dict(f.schema["properties"]),"crs":crs_id(c),"bounds":None}
                if len(f) and f.schema["geometry"] not in (None,"None"):
                    try:
                        bounds=list(f.bounds)
                        if np.isfinite(bounds).all():
                            entry["bounds"]=bounds
                    except (ValueError, RuntimeError, fiona.errors.DriverError):
                        if any(row.geometry is not None for row in f):
                            raise
                if len(f) and entry["bounds"] is None:
                    entry["warning"]="无可用空间范围，请检查空几何或纯属性图层。"
                out.append(entry)
        return dict(info,kind="vector",layers=out)
    if p.suffix.lower() not in {".tif",".tiff",".jp2",".img",".dat",".bil",".asc",".png",".jpg",".jpeg"}:
        raise ValueError(f"不支持检查 {p.suffix}。原始 GF-2 压缩包交给 gf2-preprocess")
    with rio.open(p) as d:
        tags = {k:v[:256] for k,v in d.tags().items() if k.upper() in {
            'ACQUISITION_DATE','DATE','BANDS','SENSOR','SOURCE','MASK','SCENE','ORIENTATION',
            'PAIR','UNITS','REFLECTANCE_SCALE','MODEL','GRID','PARCEL_ID','PRODUCT','MODE'}}
        bands = [{"band":i,"name":d.descriptions[i-1],"color":d.colorinterp[i-1].name,
                  "type":d.dtypes[i-1],"nodata":str(n) if n is not None and not math.isfinite(n) else n,
                  "scale":d.scales[i-1],"offset":d.offsets[i-1]} for i,n in enumerate(d.nodatavals,1)]
        return dict(info,kind="raster",size=[d.width,d.height],crs=crs_id(d.crs),
                    crs_wkt=d.crs.to_wkt() if d.crs and not d.crs.to_epsg() else None,
                    bounds=list(d.bounds),resolution=list(d.res),transform=list(d.transform)[:6],bands=bands,metadata=tags)

def environment():
    return {"version":VERSION,"python":sys.executable,"gdal":rio.__gdal_version__,
            "packages":{k:metadata.version(k) for k in ("rasterio","fiona","pyproj","shapely","numpy","matplotlib","mcp","pydantic","pillow","httpx")},
            "map_font":next((str(p) for p in (Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"/n for n in ("msyh.ttc","simhei.ttf","simsun.ttc")) if p.exists()),None)}
