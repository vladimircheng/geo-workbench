"""Print maps. Metric display coordinates never replace analysis georeferencing."""
from __future__ import annotations
import math
import textwrap
import numpy as np
import matplotlib
matplotlib.use("Agg")
from matplotlib import colors, patheffects, font_manager, ticker
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.patches import Rectangle, PathPatch
from matplotlib.path import Path
from matplotlib.lines import Line2D
from matplotlib.colorbar import ColorbarBase
from pyproj import CRS, Transformer
import rasterio as rio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from spatial import crs_id, convert, environment, parts, GEOD

INK="#172F34"
SAGE="#597173"
ACCENT="#087A73"
PAPER="#FFFFFF"
BACK="#F3F6F5"
PAL = {
  "terrain":["#9e6447","#dbad63","#f5e7aa","#ccdd8c","#78bd73","#289665","#04634e","#003834"],
  "water":["#8c6546","#dcbe88","#f7f4e5","#b6e4e6","#43a8c4","#1662a1","#183366"],
  "diverging":["#a53328","#de7041","#f5bd89","#f8f6ed","#9bd5ca","#329992","#04525a"],
}
TITLES={"rgb":"真彩色","clip":"裁剪结果","band":"单波段","ndvi":"归一化植被指数","ndwi":"归一化水体指数",
        "mndwi":"改进归一化水体指数","ndbi":"归一化建筑指数","ndci":"归一化叶绿素指数","savi":"土壤调节植被指数",
        "evi":"增强植被指数","gndvi":"绿光归一化植被指数","ndmi":"归一化水分指数"}

def ramp(name):
    return colors.LinearSegmentedColormap.from_list(name,PAL[name]) if name in PAL else matplotlib.colormaps[name]

def display_crs(src,bounds):
    c = CRS.from_user_input(src)
    if c.is_projected and c.axis_info and abs(c.axis_info[0].unit_conversion_factor-1)<1.e-8 and c.to_epsg()!=3857:
        return c
    x,y=(bounds[0]+bounds[2])/2,(bounds[1]+bounds[3])/2
    lon,lat=Transformer.from_crs(c,4326,always_xy=True).transform(x,y)
    if -80<=lat<=84:
        zone = min(60,max(1,int((lon+180)//6)+1))
        return CRS.from_epsg((32600 if lat>=0 else 32700)+zone)
    return CRS.from_epsg(3413 if lat>0 else 3031)

def compass(crs,bounds):
    l,b,r,t=bounds
    x,y=(l+r)/2,(t+b)/2
    to_geo=Transformer.from_crs(crs,4326,always_xy=True)
    to_map=Transformer.from_crs(4326,crs,always_xy=True)
    lon,lat=to_geo.transform(x,y)
    lon2,lat2,_=GEOD.fwd(lon,lat,0,100)
    nx,ny=to_map.transform(lon2,lat2)
    angle=math.atan2(nx-x,ny-y)
    _,_,dist=GEOD.inv(lon,lat,*to_geo.transform(x+100,y))
    return angle,dist/100,lon,lat

def font():
    fn=environment()["map_font"]
    if not fn:
        raise RuntimeError("缺少中文字体，无法制图。可设置 formats=[] 只导出数据")
    font_manager.fontManager.addfont(fn)
    prop=font_manager.FontProperties(fname=fn)
    matplotlib.rcParams.update({"font.family":[prop.get_name(),"DejaVu Sans"],"axes.unicode_minus":False,
        "pdf.fonttype":42,"svg.fonttype":"path","text.color":INK,"font.size":10})

def short(s,n):
    out=""
    width=0
    for c in s:
        width += 2 if ord(c)>255 else 1
        if width>n:
            return out+"…"
        out+=c
    return out

def page(j,n,title,subtitle,crs,source,extent,legends):
    font()
    cols = n if n<=3 else 2
    rows = math.ceil(n/cols)
    w = {1:8.35,2:12.4,3:14.3}[cols]
    margin=.37
    gap=.17
    panel_w=(w-2*margin-(cols-1)*gap)/cols
    l,b,r,t=extent
    ratio=(t-b)/max(.0001,r-l)
    panel_h=panel_w*max(.60,min(1.13,ratio))
    head=.96
    band=.42
    bottom=(.92 if legends else .19) + (.66 if j.note else .40)
    h=head+rows*(panel_h+band)+bottom+(rows-1)*.20
    fig=Figure(figsize=(w,h),facecolor=PAPER)
    FigureCanvasAgg(fig)
    def text(x,y,s,**opts):
        return fig.text(x/w,1-y/h,s,va="center",**opts)
    fig.add_artist(Rectangle((margin/w,1-.66/h),.065/w,.40/h,transform=fig.transFigure,fc=ACCENT,ec="none"))
    cap = int((w-2*margin-2.3)*7.1)
    text(margin+.17,.45,short(j.title or title,cap),fontsize=17,fontweight="bold")
    text(w-margin,.45,short(subtitle,28),fontsize=10.5,color=ACCENT,ha="right",fontweight="bold")
    fig.add_artist(Line2D([margin/w,1-margin/w],[1-.82/h]*2,transform=fig.transFigure,color="#bed0cd",lw=.8))
    ang,factor,lon,lat=compass(crs,extent)
    cx,cy=(r+l)/2,(t+b)/2
    dx = max(r-l,1.)*1.10
    dy = max(t-b,1.)*1.10
    dx = max(dx,dy*panel_w/panel_h)
    dy = dx*panel_h/panel_w
    data = []
    for i in range(n):
        col,row=i%cols,i//cols
        x=margin+col*(panel_w+gap)
        y=head+row*(band+panel_h+.20)
        ax=fig.add_axes([x/w,1-(y+band+panel_h)/h,panel_w/w,panel_h/h])
        ax.set_xlim(cx-dx/2,cx+dx/2)
        ax.set_ylim(cy-dy/2,cy+dy/2)
        ax.set_aspect("equal",adjustable="box")
        ax.set_facecolor(BACK)
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_color("#dce6e3")
            sp.set_linewidth(.7)
        data.append((ax,x,y))
        # A north arrow follows the local geodesic, also on oblique strip grids.
        per_inch=dx/panel_w
        x0=cx+dx/2-.28*per_inch
        y0=cy+dy/2-.38*per_inch
        sn,cs=math.sin(ang),math.cos(ang)
        shadow=[patheffects.withStroke(linewidth=2.5,foreground="white")]
        def pt(u,v):
            return x0+(cs*u+sn*v)*per_inch,y0+(-sn*u+cs*v)*per_inch
        ax.fill(*zip(pt(0,.115),pt(-.064,-.115),pt(0,-.070),pt(.064,-.115)),
                facecolor=INK,edgecolor="white",lw=1.0,zorder=21)
        ax.text(x0,y0+.19*per_inch,"N",ha="center",va="center",fontsize=8.3,fontweight="bold",
                path_effects=shadow,zorder=22)
        m=dx*factor*.22
        order=10**math.floor(math.log10(m))
        length=max(s*order for s in (1,2,5) if s*order<=m+1.e-12)
        sx=cx-dx/2+.18*per_inch
        sy=cy-dy/2+.18*per_inch
        ex=sx+length/factor
        ax.plot([sx,sx,ex,ex],[sy+.045*per_inch,sy,sy,sy+.045*per_inch],lw=1.35,color=INK,
                zorder=20,path_effects=shadow)
        label=f"{length:g} m" if length<1000 else f"{length/1000:g} km"
        ax.text(sx,sy+.075*per_inch,label,ha="left",va="bottom",fontsize=8.3,path_effects=shadow,zorder=22)
    def caption(i,name,suffix=""):
        _,x,y=data[i]
        available=panel_w-(1.55 if suffix else .1)
        text(x,y+.16,short(name,int(available*11)),fontsize=10.3,fontweight="bold")
        if suffix:
            text(x+panel_w,y+.16,suffix,fontsize=9,color=ACCENT,ha="right")
    def legend(begin,end,cmap,norm,name,extend="neither"):
        x=data[begin][1]+.14
        width=data[end][1]-data[begin][1]+panel_w-.28
        text(x,h-bottom+.24,short(name,int(width*12)),fontsize=9.1,color=INK)
        cax=fig.add_axes([x/w,(bottom-.51)/h,width/w,.12/h])
        bar=ColorbarBase(cax,cmap=cmap,norm=norm,orientation="horizontal",extend=extend,
                         ticks=np.linspace(norm.vmin,norm.vmax,5),format=ticker.FuncFormatter(lambda v,pos: f"{0 if abs(v)<1e-10 else v:.4g}"))
        bar.outline.set_visible(False)
        bar.ax.tick_params(labelsize=8.2,length=2,width=.45,pad=3,colors=INK)
    display=crs_id(crs)
    original=crs_id(source)
    crs_txt = f"数据  {original}     制图  {display}" if original!=display else f"坐标系  {display}"
    foot=.46 if j.note else .23
    text(margin,h-foot,short(crs_txt,int((w-3.4)*13)),fontsize=8.2,color=SAGE)
    text(w-margin,h-foot,f"中心  {abs(lon):.4f}°{'E' if lon>=0 else 'W'}    {abs(lat):.4f}°{'N' if lat>=0 else 'S'}",
         fontsize=8.2,color=SAGE,ha="right")
    if j.note:
        text(margin,h-.20,short(j.note,int((w-.75)*12.5)),fontsize=8.2,color=SAGE)
    return fig,[d[0] for d in data],caption,legend,dict(display_crs=display,north_deg_clockwise=math.degrees(ang),centre_lonlat=[lon,lat])

def save(fig,tmp,j):
    from PIL import Image
    for fmt in dict.fromkeys(j.formats):
        p=tmp/("map."+fmt)
        fig.savefig(p,dpi=240,facecolor=PAPER)
        if fmt=="png":
            with Image.open(p) as im:
                im.verify()
        elif fmt=="pdf":
            with p.open("rb") as f:
                if f.read(5)!=b"%PDF-":
                    raise RuntimeError("PDF 校验失败")
        elif fmt=="svg":
            import xml.etree.ElementTree as ET
            ET.parse(p)
    fig.clear()

def draw_geom(ax,g,fill,edge,lw=1):
    for part in parts(g):
        if part.geom_type=="Polygon":
            poly=orient(part,sign=1.0)
            rings=[Path(np.asarray(r.coords)[:,:2],closed=True) for r in [poly.exterior,*poly.interiors]]
            ax.add_patch(PathPatch(Path.make_compound_path(*rings),facecolor=fill,edgecolor=edge,lw=lw,joinstyle="round"))
        elif part.geom_type=="Point":
            ax.scatter([part.x],[part.y],s=42,c=[fill],edgecolors=edge,lw=1.0,zorder=4)
        elif part.geom_type=="LineString":
            ax.plot(*part.xy,color=fill,lw=1.65)

def preview(file,crs):
    # Limit display sampling only. Quantitative GeoTIFFs are never downsampled here.
    with rio.open(file) as d:
        from contextlib import nullcontext
        warp = d.crs!=crs or d.transform.b!=0 or d.transform.d!=0 or d.transform.e>=0 or d.transform.a<=0
        ctx = WarpedVRT(d,crs=crs,resampling=Resampling.nearest,nodata=np.nan) if warp else nullcontext(d)
        with ctx as v:
            scale = min(1.,1700/max(v.width,v.height))
            arr=v.read(out_shape=(v.count,max(1,round(v.height*scale)),max(1,round(v.width*scale))),
                    masked=True,resampling=Resampling.nearest).filled(np.nan)
            return arr,tuple(v.bounds)

def span(lo,hi):
    if hi<=lo:
        extra=max(.001,abs(lo)*.05)
        return lo-extra,hi+extra
    return lo,hi

def extend_for(arrays, limits):
    lo,hi=limits
    low=any(np.any(a<lo) for a in arrays)
    high=any(np.any(a>hi) for a in arrays)
    return "both" if low and high else "min" if low else "max" if high else "neither"

def raster_map(j,tmp,products,regions):
    with rio.open(tmp/products[0]["file"]) as d:
        source=d.crs
        display=display_crs(d.crs,d.bounds)
    data=[]
    for item in products:
        a,ext=preview(tmp/item["file"],display)
        data.append(a)
    l,b,r,t=ext
    outlines=[convert(g,source,display) for g in regions]
    n=len(data)
    rgb=j.mode=="rgb"
    name=TITLES[j.mode]
    topic=name if j.mode in ("rgb","clip","band") else j.mode.upper()+"   /   "+name
    fig,axes,caption,legend,info=page(j,n,name,topic,display,source,ext,not rgb)
    count=n-int(j.difference)
    def combined(c):
        return np.concatenate([a[c][np.isfinite(a[c])][::max(1,a[c].size//300000)] for a in data[:count]])
    if rgb:
        ranges=[j.value_range or span(*np.percentile(combined(c),[2,98]).tolist()) for c in range(3)]
        info["rgb_stretch"]=ranges
    else:
        pal=j.palette
        if pal=="auto":
            pal="water" if j.mode in ("ndwi","mndwi","ndmi") else ("viridis" if j.mode in ("clip","band") else "terrain")
        limits=j.value_range or ((-1.,1.) if j.mode not in ("clip","band") else span(*np.percentile(combined(0),[2,98]).tolist()))
        info["value_range"]=limits
        norm=colors.Normalize(*limits)
        cm=ramp(pal)
        legend(0,min(count-1,2 if n<=3 else 1),cm,norm,(j.mode.upper() if j.mode not in ("band","clip") else "像元值")+
               (f"  /  {j.unit}" if j.unit else "")+("     各期共用色标" if count>1 else ""),
               extend_for([a[0] for a in data[:count]],limits))
        if j.difference:
            diff_limit=j.diff_limit or max(.001,float(np.nanpercentile(np.abs(data[-1][0]),98)))
            info["diff_limit"]=diff_limit
            delta_norm=colors.Normalize(-diff_limit,diff_limit)
            delta_cm=ramp("diverging")
            legend(n-1,n-1,delta_cm,delta_norm,"差值     负值为减少，正值为增加",
                   extend_for([data[-1][0]],(-diff_limit,diff_limit)))
    for i,(ax,a,item) in enumerate(zip(axes,data,products)):
        kw=dict(extent=(l,r,b,t),interpolation="nearest",origin="upper",zorder=0)
        caption(i,item["label"])
        if rgb:
            ok=np.isfinite(a).all(axis=0)
            img=np.stack([np.clip((a[c]-low)/(high-low),0,1) for c,(low,high) in enumerate(ranges)]+[ok.astype("float32")],axis=-1)
            ax.imshow(np.nan_to_num(img,nan=0.),**kw)
        else:
            delta=i>=count
            ax.imshow(np.ma.masked_invalid(a[0]),cmap=delta_cm if delta else cm,norm=delta_norm if delta else norm,**kw)
        for g in outlines:
            draw_geom(ax,g,"none",INK if not rgb else "#ffe796",.78)
    save(fig,tmp,j)
    return info

def vector_map(j,tmp,records,src):
    bounds=unary_union([g for g,_,_,_ in records]).bounds
    dest=display_crs(src,bounds)
    geoms=[convert(g,src,dest) for g,_,_,_ in records]
    bounds=unary_union(geoms).bounds
    if bounds[0]==bounds[2] and bounds[1]==bounds[3]:
        x,y=bounds[:2]
        bounds=x-100,y-100,x+100,y+100
    fig,axes,caption,legend,info=page(j,1,"矢量专题图",j.color_field or "地理要素",dest,src,bounds,bool(j.color_field))
    ax=axes[0]
    from spatial import measure
    area=measure(records[0][0],src)["area_mu"] if len(records)==1 else 0.
    caption(0,"空间分布",f"{area:,.2f} 亩" if area else f"{len(records)} 个要素")
    if j.color_field:
        values=[v for _,_,v,_ in records if v is not None]
        cm=ramp("viridis")
        norm=colors.Normalize(*span(min(values),max(values)))
        legend(0,0,cm,norm,j.color_field+("   /   "+j.unit if j.unit else "")+("    灰色为缺失值" if len(values)<len(records) else ""))
    for g,(_,label,value,_) in zip(geoms,records):
        fill=("#b8c1c1" if value is None else cm(norm(value))) if j.color_field else "#87c5ae"
        draw_geom(ax,g,fill,ACCENT if not j.color_field else "white",1.1)
        if j.label_field and len(records)<=65:
            p=g.representative_point()
            ax.annotate(short(label,28),xy=(p.x,p.y),xytext=(0,9 if g.geom_type.endswith("Point") else 0),
                     textcoords="offset points",ha="center",va="center",fontsize=9.5,zorder=8,
                     path_effects=[patheffects.withStroke(linewidth=2.8,foreground="white")])
    save(fig,tmp,j)
    info["labels_skipped"]=bool(j.label_field and len(records)>65)
    return info
