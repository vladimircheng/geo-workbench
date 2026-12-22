"""Run the integrated CLI and stdio MCP against a fresh fixture or a user-supplied offline replay."""

import argparse, asyncio, filecmp, json, os, sys, subprocess, csv
from pathlib import Path
KIT = Path(__file__).resolve().parents[1]
from fixture import setup


def read(p):
    return json.loads(p.read_text("utf-8-sig"))


def write(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")


def command(staged, args):
    run = subprocess.run(
        [sys.executable, "-E", "-s", "-B", "-X", "utf8", str(staged / "geo.py"), *args],
        cwd=staged,
        capture_output=True,
        encoding="utf8",
    )
    if not run.stdout:
        raise RuntimeError(run.stderr)
    resp = json.loads(run.stdout)
    if run.returncode and resp.get("status") == "ok":
        raise RuntimeError(run.stderr)
    return resp


async def stdio_test(staged, job):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    spec = StdioServerParameters(
        command=sys.executable,
        args=["-E", "-s", "-B", "-X", "utf8", str(staged / "server.py")],
        cwd=str(staged),
        env={
            k: os.environ[k]
            for k in (
                "TEMP",
                "TMP",
                "TMPDIR",
                "LOCALAPPDATA",
                "MPLCONFIGDIR",
                "PROJ_USER_WRITABLE_DIRECTORY",
                "XDG_CACHE_HOME",
                "CPL_TMPDIR",
                "GDAL_PAM_ENABLED",
                "PROJ_NETWORK",
                "WINDIR",
                "SYSTEMROOT",
            )
            if k in os.environ
        },
    )
    async with stdio_client(spec) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            assert {
                "geo_inspect",
                "geo_doctor",
                "geo_raster",
                "geo_vector",
                "geo_sample",
                "geo_parcel_atlas",
            } <= tools
            request = {k: v for k, v in job.items() if k != "action"}
            reply = await session.call_tool("geo_parcel_atlas", {"job": request})
            if reply.isError:
                raise ValueError(reply.content[0].text)
            return reply.structuredContent or json.loads(reply.content[0].text)


def offline_export_test(staged):
    # Mock the ArcGIS response. Force a timeout-style failure, then return two matching halves.
    import io, httpx
    from PIL import Image
    import numpy as np

    sys.path.insert(0, str(staged))
    from parcel_atlas import background
    from parcel_atlas.qa import leader_visibility
    from shapely.geometry import LineString

    state = []

    def handle(req):
        q = req.url.params
        x, y, X, Y = map(float, q["bbox"].split(","))
        w, h = map(int, q["size"].split(","))
        state.append((w, h))
        if h == 160:
            return httpx.Response(502)
        yy, xx = np.indices((h, w))
        rgb = np.stack([xx, (160 - round(Y)) + yy, xx // 2 + yy * 0 + 20], axis=-1).astype("uint8")
        b = io.BytesIO()
        Image.fromarray(rgb).save(b, format="JPEG", quality=97, subsampling=0)
        return httpx.Response(200, headers={"Content-Type": "image/jpeg"}, content=b.getvalue())

    s = dict(file="mock", w=160, h=160, bbox=[0, 0, 160, 160])
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        seams = []
        im = background.export(client, s, seams)
        assert state == [(160, 160), (160, 160), (160, 88), (160, 88)] and im.size == (160, 160)
        assert len(seams) == 1 and seams[0][2] > 0.99
        assert abs(im.getpixel((50, 118))[1] - 118) < 3
    try:
        background.compare(np.zeros((4, 4)), np.ones((4, 4)) * 235, "deliberate")
    except ValueError:
        pass
    else:
        raise AssertionError("接缝错误未被拒绝")
    flat = np.full((30,40,3),[240,100,25],dtype="uint8")
    for bad in (flat, np.roll(np.indices((30,40))[0],14,axis=0)):
        try:
            background.compare(bad if bad.ndim==3 else np.indices((30,40))[0],bad,"flat or shifted")
        except ValueError:
            continue
        raise AssertionError("错误或无纹理的重叠区未被拒绝")
    with Image.new("RGB",(64,64),"white") as blank:
        assert leader_visibility(blank,LineString([(10,10),(48,48)]),0)==0
    return dict(full_failures=2, half_prints=2, overlap_corr=seams[0][2], bad_seam_rejected=True,
                flat_seam_rejected=True, missing_leader_detected=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["demo", "replay", "four"])
    parser.add_argument("output", type=Path, help="New directory for test products")
    parser.add_argument("--skill", type=Path, default=KIT)
    parser.add_argument("--case", type=Path, help="Offline esri_replay JSON job")
    parser.add_argument("--originals", type=Path, help="Directory with reference JPGs")
    parser.add_argument("--expected", type=Path, help="Expected counts and dimensions for each group")
    args = parser.parse_args()
    if not __debug__:
        raise ValueError("Do not use -O")
    tmp = args.output.resolve()
    tmp.mkdir(parents=True,exist_ok=False)
    staged = args.skill.resolve() / "scripts"
    doc = command(staged, ["doctor"])
    assert doc["status"] == "ok" and doc["parcel_atlas"]["enabled"], doc
    if args.mode == "demo":
        job = setup(tmp)
    else:
        if not (args.case and args.originals and args.expected):
            parser.error("离线回放请指定 --case、--originals、--expected")
        job = read(args.case)
        assert job["action"]=="parcel_atlas" and job["background"]=="esri_replay"
        job["output_dir"] = str(tmp / "replay")
        if args.mode == "four":
            job["groups"] = ["4"]

    def runfile(job):
        path = tmp / (Path(job["output_dir"]).name + ".job.json")
        write(path, job)
        return command(staged, ["run", str(path)])

    meta = command(staged, ["inspect", job["source"]])
    assert meta["status"] == "ok", meta
    res = runfile(job)
    if res["status"] != "ok":
        raise RuntimeError(str(res))
    dest = Path(res["output_dir"])
    assert (dest / "run.json").is_file() and (dest / "job.json").is_file()
    totals = res["totals"]
    with (dest/"parcel_index.csv").open(encoding="utf-8-sig",newline="") as stream:
        table=list(csv.DictReader(stream))
    assert len(table)==totals["records"]+totals["missing"]
    assert len(set(row["系统ID"] for row in table))==len(table)
    assert sum(int(row["片数"]) for row in table)==totals["parts"]
    assert sum(row["类型"]=="未定位" for row in table)==totals["missing"]
    assert res["checks"]["rendered_leaders_verified"] and res["checks"]["index_csv_verified"]
    assert res["checks"]["all_located"] == (totals["missing"]==0)
    summary = dict(
        mode=args.mode,
        version=doc["version"],
        packages=doc["packages"],
        totals=totals,
        checks=res["checks"],
        sheets=res["sheets"],
    )
    if args.mode == "demo":
        null_layer = next(r for r in meta["inputs"][0]["layers"] if r["layer"]=="null_only")
        assert null_layer["bounds"] is None and null_layer["warning"]
        assert "parcel_index.csv" in (dest/"index.html").read_text(encoding="utf-8")
        assert [row["系统ID"] for row in table if not row["图内索引"]]==["P5"]
        single = {k:v for k,v in job.items() if k not in ("action","parent_layer","parent_field")}
        single.update(groups=["甲"],format="png",gallery=False,output_dir=str(tmp/"one_layer"))
        write(tmp/"single.json",single)
        one = command(staged,["parcel_atlas",str(tmp/"single.json")])
        assert one["status"]=="ok" and one["totals"]["parts"]==4 and one["checks"]["all_located"],one
        assert not (tmp/"one_layer"/"index.html").exists()
        summary["single_layer"]=one["totals"]
        assert [totals[k] for k in ("records", "parts", "units", "extra", "missing")] == [5, 7, 4, 1, 1]
        assert (
            len(list(dest.glob("*.jpg"))) == 2 and totals["leaders"] > 0 and (dest / "index.html").exists()
        )
        page = next(s for s in res["sheets"] if s["group"] == "甲")
        idx = read(dest / page["audit"])["index"]
        assert idx[0][2] == "0000123456789012345" and idx[0][1] == idx[1][1] and idx[0][0] != idx[1][0]
        failures = {}
        for name, params, target in [
            ("duplicate", dict(layer="dup"), "error"),
            ("missing", dict(layer="missing_unit"), "error"),
            ("bad_field", dict(group_field="no_such_field"), "needs_input"),
            ("bad_group", dict(groups=["不存在"]), "error"),
            ("bad_format", dict(format="pdf"), "invalid_parameters"),
            ("no_season",dict(season=None),"needs_input"),
            ("duplicate_group",dict(groups=["甲","甲"]),"error"),
            ("duplicate_sheet",dict(styles={"甲":{"sheet_no":2},"乙":{"sheet_no":2}}),"error"),
            (
                "wrong_frame",
                dict(background="esri_replay", replay_manifest=str(tmp / "wrong.json")),
                "error",
            ),
        ]:
            bad = tmp / name
            if name == "wrong_frame":
                write(tmp / "wrong.json", [dict(n=1, w=5)])
            rr = runfile(dict(job, output_dir=str(bad), **params))
            assert rr["status"] == target and not bad.exists(), rr
            failures[name] = rr["status"]
        assert runfile(job)["status"] == "error" and (dest / "index.html").is_file()
        failures["refuse_overwrite"] = "error"
        png = dict(job, output_dir=str(tmp / "mcp_png"), groups=["甲"], format="png")
        via = asyncio.run(stdio_test(staged, png))
        assert (
            via["status"] == "ok"
            and via["totals"]["parts"] == 6
            and len(list((tmp / "mcp_png").glob("*.png"))) == 1
        ), via
        old = command(staged, ["doctor"])
        assert old["status"] == "ok"
        summary.update(
            rejected_as_expected=failures,
            stdio_mcp=dict(format="png", status=via["status"], totals=via["totals"]),
            mock_export=offline_export_test(staged),
        )
        fixture = job.copy()
        fixture["source"] = "D:/example/synthetic.gpkg"
        fixture["output_dir"] = "D:/example/result"
        write(tmp / "demo_template.json", fixture)
    else:
        ref = args.originals
        baseline = read(args.expected)
        selected = [x for x in baseline if args.mode == "replay" or x["n"] == 4]
        assert len(selected) == len(res["sheets"])
        for row, want in zip(res["sheets"], selected):
            assert all(row[k] == want[k] for k in want), row
            row["same_bytes"] = filecmp.cmp(dest / row["file"], ref / row["file"], shallow=False)
        summary["identical_jpgs"] = sum(row["same_bytes"] for row in res["sheets"])
    write(tmp / "acceptance.json", summary)
    if args.mode != "demo":
        assert summary["identical_jpgs"] == len(res["sheets"]), "成图与原件字节不符，详见 acceptance.json"
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("Map directory", dest)


if __name__ == "__main__":
    main()
