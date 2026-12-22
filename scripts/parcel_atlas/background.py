"""A single pixel grid with shared margins. No platform account is needed."""

import io, json, time
from PIL import Image
import numpy as np
import httpx
from spatial import local, NeedInput

URL = "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/export"


def compare(left, right, name):
    left = np.asarray(left, dtype="f")
    right = np.asarray(right, dtype="f")
    if left.shape != right.shape or min(left.shape[:2]) == 0:
        raise ValueError(f"接缝条带尺寸不符 {name}")
    # A spatially flat colour can have high variance across channels.
    if any(np.max(x.std(axis=(0,1))) < .5 for x in (left, right)):
        raise ValueError(f"接缝条带缺少空间纹理 {name}")
    a, b = left.ravel(), right.ravel()
    err = float(np.abs(a - b).mean())
    corr = float(np.corrcoef(a, b)[0, 1]) if a.std() and b.std() else 0.0
    if not np.isfinite(corr) or corr <= 0.80 or err >= 9:
        raise ValueError(f"接缝超差 {name}，请确认两片在同一网格和同一影像版本")
    return [name, round(err, 3), round(corr, 5)]


def decode(data, s):
    with Image.open(io.BytesIO(data)) as img:
        if img.size != (s["w"], s["h"]) or img.format != "JPEG":
            raise ValueError("底图类型或尺寸不符")
        small = np.asarray(img.resize((100, 100)))
        if np.max(small.std(axis=(0,1))) <= 5 or not 5 < small.mean() < 245:
            raise ValueError("疑似空白底图片段")
        return img.convert("RGB")


def export(client, s, seams, depth=0):
    """Retry only transient failures. Split failed print requests without changing pixel size."""
    args = {
        "bbox": ",".join(f"{v:.7f}" for v in s["bbox"]),
        "bboxSR": 3857,
        "imageSR": 3857,
        "format": "jpg",
        "size": f"{s['w']},{s['h']}",
        "f": "image",
    }
    for i in range(2):
        try:
            r = client.get(URL, params=args)
            if r.status_code not in (500, 502, 503, 504):
                r.raise_for_status()
                if not r.headers.get("content-type", "").lower().startswith("image/"):
                    raise ValueError("服务没有返回图片，请检查授权或服务错误")
                return decode(r.content, s)
        except (httpx.TimeoutException, httpx.ReadError):
            pass
        if i == 0:
            time.sleep(1.5)
    if depth >= 2:
        raise RuntimeError("Esri 输出失败 " + s["file"])
    w, h = s["w"], s["h"]
    x, y, X, Y = s["bbox"]
    u = (X - x) / w
    im = Image.new("RGB", (w, h))
    last = None
    for j, (st, sp) in enumerate(((0, h // 2), (h // 2, h))):
        lt = max(0, st - 8)
        bb = min(h, sp + 8)
        sub = dict(file=f"{s['file']}_p{j}", bbox=[x, Y - u * bb, X, Y - u * lt], w=w, h=bb - lt)
        with export(client, sub, seams, depth + 1) as patch:
            if j:
                seams.append(compare(last, patch.crop((0, 0, w, 16)), sub["file"] + "_internal"))
            else:
                last = np.asarray(patch.crop((0, bb - 16, w, bb)))
            im.paste(patch.crop((0, st - lt, w, sp - lt)), (0, st))
    return im


def replay_path(job, f):
    if not job.replay_manifest:
        raise NeedInput("replay_manifest", "离线实景回放需要原始 printframes.json 和同级 esri_print")
    manifest = local(job.replay_manifest)
    frames = json.loads(manifest.read_text("utf-8-sig"))
    old = [x for x in frames if x["n"] == f["n"]]
    if len(old) != 1:
        raise ValueError("分幅序号未唯一匹配")
    old = old[0]
    for k in ("w", "h", "nx", "ny", "pad", "dx", "dy"):
        if old[k] != f[k]:
            raise ValueError("图幅尺寸发生变化，拒绝错用缓存")
    if len(f["specs"]) != len(old["specs"]):
        raise ValueError("分幅数错误")
    for a, b in zip(f["specs"], old["specs"]):
        if any(a[k] != b[k] for k in ("file", "w", "h", "i", "j")) or not np.allclose(
            a["bbox"], b["bbox"], atol=1e-6, rtol=0
        ):
            raise ValueError("分幅范围或网格与缓存不符，不能直接缩放替代")
    return manifest.parent / "esri_print"


def make_base(job, f):
    w, h = f["w"], f["h"]
    a, b, p = f["dx"], f["dy"], f["pad"]
    img = Image.new("RGB", (w, h), "#435f61")
    if job.background == "plain":
        return img, []
    replay = replay_path(job, f) if job.background == "esri_replay" else None
    if not replay and job.background != "esri":
        raise ValueError("未知底图")
    right = {}
    bottom = {}
    quality = []
    client = (
        None if replay else httpx.Client(timeout=httpx.Timeout(85.0, connect=12.0), follow_redirects=False)
    )
    try:
        for s in f["specs"]:
            i, j = s["i"], s["j"]
            patch = (
                decode((replay / (s["file"] + ".jpg")).read_bytes(), s)
                if replay
                else export(client, s, quality)
            )
            with patch as m:
                assert m.size == (a + p * 2, b + p * 2) and m.mode == "RGB"
                if i:
                    quality.append(
                        compare(right.pop((i - 1, j)), m.crop((0, 0, p * 2, m.height)), s["file"] + "_W")
                    )
                if j:
                    quality.append(
                        compare(bottom.pop((i, j - 1)), m.crop((0, 0, m.width, p * 2)), s["file"] + "_N")
                    )
                if i + 1 < f["nx"]:
                    right[i, j] = np.asarray(m.crop((a, 0, m.width, m.height)))
                if j + 1 < f["ny"]:
                    bottom[i, j] = np.asarray(m.crop((0, b, m.width, m.height)))
                img.paste(m.crop((p, p, a + p, b + p)), (i * a, j * b))
    finally:
        if client:
            client.close()
    return img, quality
