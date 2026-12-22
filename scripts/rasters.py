"""Windowed raster calculations. All statistics are computed before display scaling."""
from __future__ import annotations
from contextlib import ExitStack
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re
import numpy as np
import rasterio as rio
from rasterio.warp import calculate_default_transform
from rasterio.vrt import WarpedVRT
from rasterio.features import geometry_window, geometry_mask
from rasterio.windows import Window, transform as win_transform
from rasterio.enums import Resampling
from shapely.geometry import box
from shapely.strtree import STRtree
from shapely.ops import unary_union
from spatial import NeedInput, local, features, check_fields, convert, crs_id, write_csv, measure

SPEC = {"rgb":["red","green","blue"],"ndvi":["nir","red"],"ndwi":["green","nir"],
    "mndwi":["green","swir1"],"ndbi":["swir1","nir"],"ndci":["rededge1","red"],
    "savi":["nir","red"],"evi":["nir","red","blue"],"gndvi":["nir","green"],"ndmi":["nir","swir1"]}
S2 = {"B02":"blue","B03":"green","B04":"red","B05":"rededge1","B08":"nir","B11":"swir1"}
ALIASES = {"nearinfrared":"nir","近红外":"nir","蓝":"blue","绿":"green","红":"red",
           "蓝波段":"blue","绿波段":"green","红波段":"red","红边1":"rededge1","短波红外1":"swir1"}

def band_roles(d):
    tags = d.tags()
    roles = {}
    for i,(description,col) in enumerate(zip(d.descriptions,d.colorinterp),1):
        name = (description or "").strip()
        tokens = re.sub(r"^b[0-9]{1,2}a?[\W_]+","",name,flags=re.I)
        short = re.sub(r"[\W_]+","",tokens.lower())
        role = ALIASES.get(short,short)
        if role not in {"red","green","blue","nir","rededge1","swir1"}:
            role = None
        if role is None and "sentinel-2" in tags.get("SENSOR","").lower():
            role = S2.get(name.upper())
        if role is None and not name and col.name in {"red","green","blue"}:
            role = col.name
        if role:
            roles[i] = role
    return roles

def resolve_bands(d,j):
    roles = band_roles(d)
    expected = SPEC.get(j.mode)
    if j.bands is not None:
        chosen = list(j.bands)
    elif j.mode=="clip":
        chosen = list(d.indexes)
    elif j.mode=="band":
        if d.count!=1:
            raise NeedInput("bands","多波段文件需要指定要分析的一个波段序号")
        chosen = [1]
    else:
        chosen = []
        for role in expected:
            matches = [i for i,r in roles.items() if r==role]
            if len(matches)!=1:
                raise NeedInput("bands",f"{Path(d.name).name} 无法唯一确认 {role}，所需顺序 {expected}，已识别 {roles}。缺少波段时请更换数据")
            chosen.append(matches[0])
    if (not chosen or max(chosen)>d.count or len(set(chosen))!=len(chosen)
        or (expected and len(chosen)!=len(expected)) or (j.mode=="band" and len(chosen)!=1)):
        raise NeedInput("bands",f"该文件有 {d.count} 个波段，请核实序号和顺序 {expected or j.mode}")
    if expected:
        for band,role in zip(chosen,expected):
            if band in roles and roles[band]!=role:
                raise NeedInput("bands",f"第 {band} 波段标记为 {roles[band]}，计算 {j.mode} 此处需要 {role}")
    scales = [d.scales[i-1] if j.scale is None else j.scale for i in chosen]
    offsets = [d.offsets[i-1] if j.offset is None else j.offset for i in chosen]
    if 0 in scales or not np.isfinite(scales+offsets).all():
        raise ValueError("无效的缩放参数")
    if j.mode in ("savi","evi") and j.scale is None and any(np.issubdtype(np.dtype(d.dtypes[b-1]),np.integer) and k==1 for b,k in zip(chosen,scales)):
        raise NeedInput("scale","SAVI 和 EVI 需反射率，先确认整数波段的缩放和偏移")
    return {"source":d.name,"bands":chosen,"names":[d.descriptions[i-1] or f"Band {i}" for i in chosen],
            "scale":scales,"offset":offsets,"date":d.tags().get("ACQUISITION_DATE") or d.tags().get("DATE")}

@dataclass
class Grid:
    crs: object
    transform: object
    width: int
    height: int

def same(a,b):
    return a.crs==b.crs and a.width==b.width and a.height==b.height and a.transform.almost_equals(b.transform, precision=1e-10)

def read_grid(d,g,stack,method):
    if same(d,g):
        return d
    return stack.enter_context(WarpedVRT(d,crs=g.crs,transform=g.transform,width=g.width,height=g.height,
        dtype="float32",nodata=float("nan"),resampling=Resampling[method],warp_mem_limit=128))

def calculate(d,win,b,mode):
    arr = d.read(b["bands"],window=win,masked=True,out_dtype="float32").filled(np.nan)
    for idx,(k,c) in enumerate(zip(b["scale"],b["offset"])):
        arr[idx] *= k
        arr[idx] += c
    if mode in ("rgb","clip","band"):
        return arr
    x,y = arr[:2]
    denominator = x+y
    numerator = x-y
    if mode=="savi":
        denominator += .5
        numerator *= 1.5
    elif mode=="evi":
        denominator = x+6*y-7.5*arr[2]+1
        numerator *= 2.5
    with np.errstate(invalid="ignore",divide="ignore"):
        result = np.divide(numerator,denominator,out=np.full_like(x,np.nan),where=np.abs(denominator)>1.e-8)
    return result[None,:,:]

class Summary:
    def __init__(self):
        self.n = 0
        self.mean = self.m2 = 0.
        self.lo, self.hi = np.inf,-np.inf
    def update(self,val):
        n = val.size
        if n:
            v = val.astype("float64")
            diff = float(v.mean())-self.mean
            self.m2 += float(v.var())*n + diff**2*self.n*n/(self.n+n)
            self.mean += diff*n/(self.n+n)
            self.n += n
            self.lo,self.hi = min(self.lo,float(v.min())),max(self.hi,float(v.max()))
    def values(self):
        return dict(valid_pixels=self.n,mean=self.mean if self.n else None,
                    minimum=self.lo if self.n else None,maximum=self.hi if self.n else None,
                    std=(self.m2/self.n)**.5 if self.n else None)

def run_raster(j,tmp):
    n = len(j.rasters)
    if j.labels and len(j.labels)!=n:
        raise ValueError("图题数与影像数不一致")
    if j.masks is not None and len(j.masks) not in {1,n}:
        raise ValueError("请提供一幅公共有效掩膜或每景一幅有效掩膜")
    if j.difference and (n!=2 or j.mode in ("rgb","clip")):
        raise ValueError("差值仅支持两期单波段或指数")
    if j.zone_field and not j.boundary:
        raise ValueError("分区字段需同时指定边界")
    if j.value_range and j.value_range[0]>=j.value_range[1]:
        raise ValueError("色标下界应小于上界")
    if j.bbox and (j.bbox[0]>=j.bbox[2] or j.bbox[1]>=j.bbox[3]):
        raise ValueError("bbox 应为第一景坐标系下的 xmin, ymin, xmax, ymax")
    total = defaultdict(Summary)
    counts = defaultdict(int)
    regions = []
    zone_ids = []
    zone_areas = []
    warnings = []
    with ExitStack() as stack:
        sources = [stack.enter_context(rio.open(local(p))) for p in j.rasters]
        mask_sources = [stack.enter_context(rio.open(local(p))) for p in (j.masks or [])]
        if not all(s.crs for s in sources+mask_sources):
            raise NeedInput("source_crs","输入栅格缺少空间参考，请先确认坐标系")
        ref = sources[0]
        warped = [not same(ref,d) for d in sources+mask_sources]
        if any(warped) and not j.align:
            raise NeedInput("align","网格不同，确认允许重投影对齐到首景后设置 align=true，掩膜始终最近邻")
        if any(warped):
            warnings.append("已做网格对齐，几何配准精度需另行核验。")
        bands = [resolve_bands(d,j) for d in sources]
        if any(len(b["bands"])!=len(bands[0]["bands"]) for b in bands):
            raise ValueError("多景输出波段数不一致")
        crs = rio.crs.CRS.from_user_input(j.target_crs) if j.target_crs else ref.crs
        if crs!=ref.crs or j.resolution:
            tr,w,h = calculate_default_transform(ref.crs,crs,ref.width,ref.height,*ref.bounds,resolution=j.resolution)
            grid = Grid(crs,tr,w,h)
        else:
            grid = Grid(crs,ref.transform,ref.width,ref.height)
        if not (grid.width>0 and grid.height>0):
            raise ValueError("目标网格为空")
        aoi = None
        if j.bbox:
            aoi = convert(box(*j.bbox).segmentize(max(j.bbox[2]-j.bbox[0],j.bbox[3]-j.bbox[1])/100),ref.crs,crs)
        if j.boundary:
            vc,schema,fs = features(j.boundary,j.layer,True)
            check_fields(schema,j.zone_field)
            for i,(g,props) in enumerate(fs,1):
                region = convert(g,vc,crs)
                if aoi is not None:
                    region = region.intersection(aoi)
                if region.is_empty or region.area==0:
                    continue
                regions.append(region)
                zone_ids.append(str(props[j.zone_field]) if j.zone_field else str(i))
                zone_areas.append(measure(region,crs)["area_mu"])
            if not regions:
                raise ValueError("地块和选定范围没有交集")
            tree = STRtree(regions)
            if j.clip_to_boundary:
                aoi = unary_union(regions)
        try:
            win = geometry_window(grid,[aoi]) if aoi is not None else Window(0,0,grid.width,grid.height)
        except rio.errors.WindowError as e:
            raise ValueError("指定范围与影像无交集") from e
        width,height = int(win.width),int(win.height)
        geo = win_transform(win,grid.transform)
        ds = [read_grid(d,grid,stack,j.resampling) for d in sources]
        masks = [read_grid(d,grid,stack,"nearest") for d in mask_sources]
        if len(masks)==1:
            masks *= n
        if j.mode=="clip" and len(bands[0]["bands"])>1 and j.formats:
            warnings.append("多波段裁剪图仅显示第一个输出波段，全部波段存于 GeoTIFF。")
        if j.mode in SPEC and j.mode!="rgb" and not j.masks:
            warnings.append("使用文件自带有效范围和给定边界，未额外执行云、阴影及物候筛查。")
        if j.mode in SPEC and j.mode!="rgb" and j.scale is None and any(
            np.issubdtype(np.dtype(d.dtypes[b-1]),np.integer) and k==1
            for d,bb in zip(sources,bands) for b,k in zip(bb['bands'],bb['scale'])):
            warnings.append("输入含未标定缩放的整数，请核实反射率单位及加性偏移。")
        labels = j.labels or [b["date"] or Path(b["source"]).stem for b in bands]
        stems = [f"t{i+1}_{j.mode}" for i in range(n)]
        descriptions = [bb["names"] if j.mode in ("rgb","clip","band") else [j.mode.upper()] for bb in bands]
        if j.difference:
            labels = labels+["变化量   T2 − T1"]
            stems.append("delta_"+j.mode)
            descriptions.append(["T2 - T1"])
        outputs = []
        for stem,names in zip(stems,descriptions):
            dst = stack.enter_context(rio.open(tmp/(stem+".tif"),"w",driver="GTiff",width=width,height=height,
                count=len(names),dtype="float32",nodata=np.nan,crs=crs,transform=geo,compress="deflate",
                predictor=3,tiled=True,blockxsize=512,blockysize=512,BIGTIFF="IF_SAFER"))
            for bx,name in enumerate(names,1):
                dst.set_band_description(bx,name)
            dst.update_tags(MODE=j.mode,PRODUCT=stem,VALIDITY="finite output, source and user masks, pixel centre")
            if j.mode=="rgb":
                dst.colorinterp = (rio.enums.ColorInterp.red,rio.enums.ColorInterp.green,rio.enums.ColorInterp.blue)
            outputs.append(dst)
        for _,tile in outputs[0].block_windows(1):
            frame = Window(win.col_off+tile.col_off,win.row_off+tile.row_off,tile.width,tile.height)
            tt = win_transform(tile,geo)
            shape = int(tile.height),int(tile.width)
            def inside(g):
                return geometry_mask([g],out_shape=shape,transform=tt,invert=True)
            if aoi is None:
                footprint = np.ones(shape,dtype=bool)
            else:
                footprint = inside(aoi)
            zones = [(0,footprint)]
            if regions:
                corners = np.array([tt*xy for xy in ((0,0),(tile.width,0),(tile.width,tile.height),(0,tile.height))])
                for z in tree.query(box(*corners.min(0),*corners.max(0))):
                    zones.append((int(z)+1,inside(regions[z]) & footprint))
            for z,zm in zones:
                counts[z] += int(zm.sum())
            first = None
            for k,dst in enumerate(outputs):
                if k<n:
                    a = calculate(ds[k],frame,bands[k],j.mode)
                    valid = footprint.copy()
                    if masks:
                        m = masks[k].read(1,window=frame,masked=True).filled(0)
                        valid &= np.isfinite(m) & (m!=0)
                    a[:,~valid] = np.nan
                    if j.mode=="rgb":
                        a[:,~np.isfinite(a).all(axis=0)] = np.nan
                    if j.difference and k==0:
                        first = a
                else:
                    a = a-first
                a[~np.isfinite(a)] = np.nan
                dst.write(a,window=tile)
                for c,values in enumerate(a):
                    ok = np.isfinite(values)
                    for z,zm in zones:
                        total[(k,c,z)].update(values[ok & zm])
    rows = []
    products = []
    for k,stem in enumerate(stems):
        with rio.open(tmp/(stem+".tif")) as check:
            if not same(check,Grid(crs,geo,width,height)) or check.count!=len(descriptions[k]) or not np.isnan(check.nodata):
                raise RuntimeError("输出网格或波段与预期不符")
            pixels = [0]*check.count
            for _,win in check.block_windows(1):
                for ix,arr in enumerate(check.read(window=win)):
                    pixels[ix] += int(np.isfinite(arr).sum())
            for c,name in enumerate(descriptions[k]):
                if pixels[c]!=total[(k,c,0)].n:
                    raise RuntimeError("回读有效像元数不一致")
                if not pixels[c]:
                    raise ValueError(f"{stem} 第 {c+1} 波段没有有效像元，请检查掩膜、范围或影像交集")
                for z in range(len(regions)+1):
                    rows.append(dict(product=stem,label=labels[k],band=c+1,variable=name,
                        zone_number=z,zone=zone_ids[z-1] if z else "ALL",zone_geometry_mu=zone_areas[z-1] if z else None,
                        grid_pixels=counts[z],**total[(k,c,z)].values()))
            products.append(dict(file=stem+".tif",label=labels[k],valid_pixels=pixels))
    write_csv(tmp/"statistics.csv",rows)
    if regions and not any(counts[z+1] for z in range(len(regions))):
        raise ValueError("指定边界未覆盖输出网格的任何像元中心")
    if regions and any(not counts[z+1] for z in range(len(regions))):
        warnings.append("部分分区未覆盖网格内的像元中心，详见 statistics.csv。")
    view = {}
    if j.formats:
        from cartography import raster_map
        view = raster_map(j,tmp,products,regions)
    return {"crs":crs_id(crs),"size":[width,height],"transform":list(geo)[:6],"inputs":bands,
            "zones":len(zone_ids),"products":products,"summary":[r for r in rows if not r["zone_number"]][:16],
            "warnings":warnings,"map":view,"checks":{"grid":True,"valid_pixel_counts_reopened":True}}
