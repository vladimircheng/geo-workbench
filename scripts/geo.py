"""Codex GIS. Entry points for local JSON jobs and the stdio server."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import shutil
import gc
import time
from datetime import datetime
from threading import RLock

# Isolate from an activated ArcGIS/QGIS/conda shell. Changes are process local.
for key in ("PROJ_LIB","PROJ_DATA","GDAL_DATA","GDAL_DRIVER_PATH"):
    os.environ.pop(key,None)
os.environ.update(PROJ_NETWORK="OFF",GDAL_PAM_ENABLED="NO",MPLBACKEND="Agg",CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".localonly")
from pydantic import ValidationError
from schema_geo import Raster, Vector, Sample
from spatial import local, environment, inspect_one, NeedInput
import rasterio as rio
LOCK = RLock()

def save_json(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")

def execute(action, params):
    from rasters import run_raster
    from vectors import run_vector
    from samples import run_sample
    if action=="doctor":
        from parcel_atlas import ParcelAtlas
        from parcel_atlas.layout import font
        info=environment()
        info["actions"]=["doctor","inspect","raster","vector","sample","parcel_atlas"]
        info["parcel_atlas"]={"enabled":bool(__debug__ and info["map_font"]),
            "checks_enabled":__debug__,"default_background":ParcelAtlas.model_fields["background"].default,
            "font":font(31,1).getname()[0] if info["map_font"] else None}
        return dict(status="ok",**info)
    if action=="inspect":
        return dict(status="ok",inputs=[inspect_one(p) for p in params["paths"]])
    routes={"raster":(Raster,run_raster),"vector":(Vector,run_vector),"sample":(Sample,run_sample)}
    if action == "parcel_atlas":
        from parcel_atlas import ParcelAtlas, run_parcel_atlas
        routes["parcel_atlas"] = (ParcelAtlas, run_parcel_atlas)
    if action not in routes:
        raise ValueError("action 可用 doctor、inspect、raster、vector、sample 或 parcel_atlas")
    model,worker=routes[action]
    job=model.model_validate(params)
    out = local(job.output_dir,False)
    if out.exists():
        raise FileExistsError("成果目录已存在，请另选新目录，原文件未动。"+str(out))
    out.parent.mkdir(exist_ok=True,parents=True)
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    tmp = Path(tempfile.mkdtemp(dir=out.parent,prefix=".geo-working-"))
    try:
        if action=="raster":
            items=[*job.rasters,job.boundary,*(job.masks or [])]
        elif action=="sample":
            items=[job.points,*job.rasters]
        elif action == "parcel_atlas":
            items = [job.source]
        else:
            items=[job.source,job.clip_by]
        sources = [inspect_one(p) for p in dict.fromkeys(items) if p]
        res = worker(job,tmp)
        request = {"action":action,**job.model_dump(mode="json")}
        save_json(tmp/"job.json",request)
        files = {p.name:p.stat().st_size for p in sorted(tmp.iterdir()) if p.is_file()}
        if not files or min(files.values())<=0:
            raise RuntimeError("存在空文件，取消提交成果")
        save_json(tmp/"run.json", {"status":"ok","started":started,"finished":datetime.now().astimezone().isoformat(timespec="seconds"),
                                   "environment":environment(),"job":request,"sources":sources,"bytes":files,"result":res})
        if out.exists():
            raise FileExistsError("同名目录已存在，原成果未动")
        # On Windows an image previewer or scanner can briefly hold the new files.
        for attempt in range(7):
            try:
                tmp.rename(out)
                break
            except PermissionError:
                if out.exists() or attempt==6:
                    raise
                gc.collect()
                time.sleep(.08*2**attempt)
    finally:
        if tmp.exists() and tmp.parent==out.parent and tmp.name.startswith(".geo-working-"):
            shutil.rmtree(tmp,ignore_errors=True)
    return {"status":"ok","output_dir":str(out),"files":[str(out/f) for f in [*files,"run.json"]],**res}

def dispatch(action,params):
    try:
        with LOCK, rio.Env(GDAL_CACHEMAX=192*1024*1024):
            return execute(action,params)
    except NeedInput as e:
        return {"status":"needs_input","field":e.field,"message":str(e)}
    except ValidationError as e:
        return {"status":"invalid_parameters","message":str(e)}
    except Exception as e:
        return {"status":"error","error":type(e).__name__,"message":str(e)}

def main():
    parser=argparse.ArgumentParser(description="Codex GIS 分析与制图。run 支持 raster、vector、sample、parcel_atlas。")
    sub=parser.add_subparsers(dest="cmd",required=True)
    sub.add_parser("doctor")
    sub.add_parser("inspect").add_argument("paths",nargs="+")
    sub.add_parser("run").add_argument("job",help="UTF-8 JSON 文件路径或 - 读取标准输入，支持多个任务的数组")
    sub.add_parser("parcel_atlas",help="按组导出逐片标注图集").add_argument(
        "job",help="单个 UTF-8 JSON 文件路径或 - 读取标准输入，可省略 action")
    args=parser.parse_args()
    try:
        if args.cmd in ("run","parcel_atlas"):
            body=json.loads((sys.stdin.buffer.read() if args.job=="-" else Path(args.job).read_bytes()).decode("utf-8-sig"))
            if args.cmd=="parcel_atlas":
                if not isinstance(body,dict) or body.get("action","parcel_atlas")!="parcel_atlas":
                    raise ValueError("parcel_atlas 入口只接受一个图集作业，批量请使用 run")
                body["action"]="parcel_atlas"
            def one(obj):
                return dispatch(obj.get("action"),{k:v for k,v in obj.items() if k!="action"})
            if isinstance(body,list):
                if not body:
                    raise ValueError("空任务")
                results=[one(obj) for obj in body]
                data={"status":"ok" if all(o["status"]=="ok" for o in results) else "incomplete","results":results}
            else:
                data=one(body)
        else:
            data=dispatch(args.cmd,vars(args))
    except Exception as e:
        data={"status":"error","error":type(e).__name__,"message":str(e)}
    print(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))
    return 0 if data["status"]=="ok" else 2

if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
