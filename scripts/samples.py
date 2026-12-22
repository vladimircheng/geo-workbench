"""Sample point stations on each native raster grid. Missing values stay explicit."""
import csv
from collections import Counter
from pathlib import Path
import math
import numpy as np
import rasterio as rio
from rasterio.windows import Window
from pyproj import CRS, Transformer
from spatial import NeedInput, check_fields, local, features, write_csv, crs_id

def load_points(j):
    if Path(j.points).suffix.lower()==".csv":
        if not j.points_crs:
            raise NeedInput("points_crs","CSV 需明确坐标系，不能从经纬度数值判断是否有偏移")
        crs=CRS.from_user_input(j.points_crs)
        with open(local(j.points),encoding="utf-8-sig",newline="") as f:
            reader=csv.DictReader(f)
            check_fields({"properties":reader.fieldnames or []},j.id_field,j.x_field,j.y_field)
            pts=[(p[j.id_field] if j.id_field else i,float(p[j.x_field]),float(p[j.y_field])) for i,p in enumerate(reader,1)]
    else:
        crs,schema,fs=features(j.points,j.layer)
        check_fields(schema,j.id_field)
        if any(g.geom_type!="Point" for g,_ in fs):
            raise ValueError("每个站点应为一个点")
        pts=[(p[j.id_field] if j.id_field else i,g.x,g.y) for i,(g,p) in enumerate(fs,1)]
    if not pts:
        raise ValueError("没有点位")
    return crs,pts

def run_sample(j,tmp):
    crs,pts=load_points(j)
    if j.labels and len(j.labels)!=len(j.rasters):
        raise ValueError("影像数量与日期标签数量不符")
    if any(not (math.isfinite(x) and math.isfinite(y)) for _,x,y in pts):
        raise ValueError("点位坐标含无效值")
    if crs.is_geographic and any(abs(x)>180 or abs(y)>90 for _,x,y in pts):
        raise ValueError("经纬度越界，请核查点位坐标系和经纬度顺序")
    counts=Counter()
    radius=j.window//2
    examples=[]
    def samples():
        for k,raster in enumerate(j.rasters):
            with rio.open(local(raster)) as d:
                if not d.crs:
                    raise NeedInput("source_crs","影像缺少坐标系")
                t=Transformer.from_crs(crs,d.crs,always_xy=True)
                bands=j.bands or list(d.indexes)
                if not bands or max(bands)>d.count or len(set(bands))!=len(bands):
                    raise NeedInput("bands",f"{raster} 仅有 {d.count} 个波段，请核实波段序号")
                label=j.labels[k] if j.labels else d.tags().get("ACQUISITION_DATE") or d.tags().get("DATE") or Path(raster).stem
                for seq,(sid,x,y) in enumerate(pts,1):
                    rx,ry=t.transform(x,y,errcheck=True)
                    row,col=d.index(rx,ry)
                    inside=0<=row<d.height and 0<=col<d.width
                    if inside:
                        w=Window(col-radius,row-radius,j.window,j.window).intersection(Window(0,0,d.width,d.height))
                        a=d.read(bands,window=w,masked=True,out_dtype="float64").filled(np.nan)
                    for ix,b in enumerate(bands):
                        vals=a[ix]*d.scales[b-1]+d.offsets[b-1] if inside else np.array([])
                        v=vals[np.isfinite(vals)]
                        status="outside" if not inside else ("nodata" if not v.size else ("partial" if v.size<j.window**2 else "ok"))
                        counts[status]+=1
                        rec=dict(station_number=seq,station_id=sid,x=x,y=y,point_crs=crs_id(crs),
                                 scene=k+1,label=label,file=Path(raster).name,row_0=row,col_0=col,
                                 band=b,name=d.descriptions[b-1] or str(b),valid=int(v.size),status=status,
                                 mean=float(v.mean()) if v.size else None,median=float(np.median(v)) if v.size else None,
                                 minimum=float(v.min()) if v.size else None,maximum=float(v.max()) if v.size else None)
                        if len(examples)<3:
                            examples.append(rec)
                        yield rec
    write_csv(tmp/"samples.csv",samples())
    with (tmp/"samples.csv").open("r",encoding="utf-8-sig",newline="") as f:
        n=sum(1 for _ in csv.DictReader(f))
    if n!=sum(counts.values()):
        raise RuntimeError("点位统计回读失败")
    warnings=[] if counts["ok"]==n else ["存在越界、无数据或只部分有效的窗口，已在表中标识。"]
    return {"points":len(pts),"scenes":len(j.rasters),"rows":n,"sample_status":dict(counts),
            "summary":examples,"checks":{"csv_rows":True},"warnings":warnings}
