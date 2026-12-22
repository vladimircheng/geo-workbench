"""Optional geo-workbench action: parcel_atlas. This module never changes the input vector."""

from typing import Literal

import json, gc, csv
from pydantic import Field
from schema_geo import Request
from .prepare import prepare, frame
from .layout import layout
from .background import make_base
from .draw import sheet
from .qa import verify
from .gallery import album


class PageStyle(Request):
    sheet_no: int | None = Field(default=None, ge=1, le=99999)
    display: str | None = Field(default=None, min_length=1, max_length=48)
    unit: float | None = Field(default=None, ge=0.15, le=15, description="Web Mercator 投影单位每像素")
    font_px: int = Field(default=31, ge=24, le=56)
    columns: int | None = Field(default=None, ge=1, le=6)


class ParcelAtlas(Request):
    source: str = Field(min_length=1, description="单图层矢量或含种植单元与上级地块的 GPKG")
    output_dir: str = Field(min_length=1, description="新的本地绝对目录")
    layer: str | None = None
    parent_layer: str | None = None
    group_field: str = "team_no"
    group_name_field: str | None = None
    id_field: str = "platform_id"
    label_field: str = "label_txt"
    parent_field: str | None = None
    season_field: str | None = None
    season: str | None = Field(default=None, min_length=1, max_length=12)
    area_field: str | None = None
    note_field: str | None = None
    groups: list[str] | None = Field(default=None, min_length=1, description="分组键的文本值。留空导出全部")
    title: str = Field(default="田块编号图", min_length=1, max_length=80)
    format: Literal["jpg", "png"] = "jpg"
    background: Literal["plain", "esri_replay", "esri"] = Field(
        default="plain", description="纯色离线、复用本地分幅、在线向 Esri 请求图幅。在线仅发送范围与出图参数")
    attribution: str = Field(
        default="© Esri, Vantor, Earthstar Geographics, and the GIS User Community",
        min_length=1,
        max_length=105,
    )
    replay_manifest: str | None = Field(default=None, description="本地 printframes.json，原分幅须在其同级 esri_print 目录中")
    unit: float = Field(default=1.73, ge=0.15, le=15)
    styles: dict[str, PageStyle] = Field(default_factory=dict)
    gallery: bool = True


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")


def run_parcel_atlas(job, tmp):
    # The stock geo.py publishes tmp only when every group passes. Never disable checks.
    if not __debug__:
        raise RuntimeError("请使用未启用 -O 的解释器，避免禁用断言")
    groups = prepare(job)
    summaries = []
    warnings = []
    images = []
    numbers = set()
    index = []
    if job.background != "esri_replay" and job.replay_manifest:
        raise ValueError("指定 replay_manifest 时请选择 esri_replay，防止误用其他底图")
    if job.season and not job.season_field:
        raise ValueError("指定种植季时请同时指定 season_field，避免把其他年份画入本季")
    if job.groups and len(job.groups) != len(set(job.groups)):
        raise ValueError("分组键重复")
    if job.background == "esri":
        warnings.append("在线请求只含范围和制图参数。Esri 底图拍摄期可能与种植季不同。")
    for i, group in enumerate(groups, 1):
        key = group["key"]
        style = job.styles.get(key, PageStyle())
        n = style.sheet_no or i
        if n in numbers:
            raise ValueError("分组页号重复，请指定唯一的 styles.sheet_no")
        numbers.add(n)
        rows = group["rows"]
        f = frame(n, rows, style.unit or job.unit)
        try:
            data = layout(f, rows, style.font_px)
            photo, tab = sheet(job, tmp, group, data, style, make_base)
            res = verify(job, tmp, group, data, photo, tab)
        except AssertionError as exc:
            raise ValueError(f"分组 {key} 全标注核验失败，整批不提交。{exc}") from exc
        for row in rows + group["missing"]:
            status = ("未定位" if row["g"] is None else "补充地块" if row["extra"] else
                      "种植单元" if job.parent_layer else "地块")
            index.append([str(n), key, group["name"], row.get("code",""), row["name"], row["id"],
                          row["plot_name"] or "", row["plot_id"] or "", row["src_mu"], row["area"],
                          row["parts"], status, row["note"], photo["file"]])
        notes = [dict(id=r["id"], note=r["note"]) for r in rows if r["note"]]
        if group["missing"]:
            warnings.append(f"{group['name']} 有 {len(group['missing'])} 条无坐标的上级记录，已在图底单列")
        if notes:
            warnings.append(f"{group['name']} 有 {len(notes)} 条来源备注，详见核验文件")
        audit = f"{n:02d}_audit.json"
        res.update(group=key, title=group["name"], audit=audit, parent_count=group["parents"])
        # All coordinates are relative to the map panel, before adding the title offset.
        dump(
            tmp / audit,
            dict(
                summary=res,
                photo=photo,
                layout=data,
                index=tab["content"],
                unlocated=[dict(id=q["id"], name=q["name"]) for q in group["missing"]],
                notes=notes,
            ),
        )
        summaries.append(res)
        images.append((res, photo, data))
        gc.collect()
    index_file = tmp / "parcel_index.csv"
    with index_file.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream,quoting=csv.QUOTE_ALL)
        writer.writerow(["页号","分组键","分组名称","图内索引","原名","系统ID","上级地块","上级系统ID",
                         "登记面积_亩","图形面积_亩","片数","类型","备注","图件"])
        writer.writerows(index)
    with index_file.open(encoding="utf-8-sig",newline="") as stream:
        saved=list(csv.reader(stream))[1:]
    assert saved==[["" if x is None else str(x) for x in row] for row in index], "属性索引回读不一致"
    if job.gallery:
        album(job, tmp, images)
    totals = {
        k: sum(p[k] for p in summaries)
        for k in (
            "units",
            "extra",
            "records",
            "parts",
            "leaders",
            "parent_count",
            "missing",
            "seams",
            "bytes",
        )
    }
    assert len(index)==totals["records"]+totals["missing"] and sum(x[10] for x in index)==totals["parts"]
    checks = dict(
        all_components_verified=True,
        inside_anchors=True,
        no_overlapping_labels=True,
        no_leader_crossings=True,
        printed_rows_verified=True,
        rendered_labels_verified=True,
        rendered_leaders_verified=True,
        index_csv_verified=True,
        seams_verified=True if job.background != "plain" else None,
        all_located=totals["missing"] == 0,
    )
    # A missing parent is an explicit limitation, not a failed check of located parts.
    return dict(sheets=summaries, totals=totals, checks=checks, warnings=warnings, index_file=index_file.name)
