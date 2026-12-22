"""Offline, relative links. Preview cards embed small crops, not the source basemap."""

from PIL import Image
import numpy as np
import warnings
from html import escape
from html.parser import HTMLParser
from urllib.parse import quote, unquote
from io import BytesIO
import base64


def thumbnail(tmp, photo, layout):
    f, m = layout["f"], layout["m"]
    W = 960
    H = 460
    rects = np.asarray([v["rect"] for v in m])
    a, b, c, d = rects.T
    leads = np.asarray([v["leader"] for v in m], dtype=int)
    leaders = np.asarray([v["x"] for v in m])
    top = np.asarray([v["y"] for v in m])
    best = (-1e3, 0, 0)
    for j, v in enumerate(m):
        for dx in (-207, -95, 0, 95, 207):
            for dy in (-96, 0, 96):
                x = max(0, min(f["w"] - W, int((a[j] + c[j]) / 2 - W / 2 + dx)))
                y = max(0, min(f["h"] - H, int((b[j] + d[j]) / 2 - H / 2 + dy)))
                full = (
                    (a > x + 16)
                    & (b > y + 16)
                    & (c < x + W - 16)
                    & (d < y + H - 16)
                    & (leaders > x + 7)
                    & (leaders < x + W - 7)
                    & (top > y + 7)
                    & (top < y + H - 7)
                )
                cropped = (a < x + W) & (b < y + H) & (c > x) & (d > y)
                score = (
                    full.sum() * 0.8
                    + min(4, full.sum()) * 0.8
                    + (full * leads).sum() * 0.45
                    - (cropped.sum() - full.sum()) * 2.2
                    + full.sum() * 0.0001
                )
                if score > best[0]:
                    best = score, x, y
    _, x, y = best
    y += photo["intro"]
    with Image.open(tmp / photo["file"]) as im:
        sample = im.crop((x, y, x + W, y + H))
    stream = BytesIO()
    sample.save(stream, "JPEG", quality=90, subsampling=0)
    return base64.b64encode(stream.getvalue()).decode()


def album(job, tmp, images):
    stats = [item[0] for item in images]
    ext = job.format.upper()
    title = escape(job.title + ("　/　" + job.season + " 年种植季" if job.season else ""))
    page = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{TITLE}</title>
<style>
*{box-sizing:border-box}body{margin:0;border-top:6px solid #126250;background:#f4f6f3;color:#173337;font:16px/1.6 "Microsoft YaHei",sans-serif}main{max-width:1460px;margin:auto;padding:36px 4% 32px}
header{display:flex;align-items:center;justify-content:space-between;gap:24px;flex-wrap:wrap;margin-bottom:20px}
h1,h2,p{margin:0}h1{letter-spacing:.01em;font-size:clamp(25px,3vw,36px);font-weight:650}
h2{font-size:21px;line-height:1.6}.hint,footer{color:#4b6260;font-size:14px}small{color:#126250;font-weight:600;font-size:15px}
.summary{font-variant-numeric:tabular-nums;font-size:17px;letter-spacing:.025em;color:#125749}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:22px;margin:24px 0}
article{background:white;border:1px solid #d9e2dd;border-radius:10px;overflow:hidden}
img{width:100%;height:auto;display:block}article>div{padding:14px 20px 19px}
.links{display:flex;gap:11px;margin:14px 0 0}.links a{border:1px solid #cad9d3;flex:1;text-align:center;border-radius:6px;text-decoration:none;font-weight:600;font-size:15px;padding:9px 3px;color:#155347}
a.go{color:white;background:#126250;border-color:#126250}a:hover{filter:brightness(1.1);text-decoration:underline}
.meta{margin-top:2px;display:flex;gap:0 12px;flex-wrap:wrap;color:#4f645f;font-size:14px}
footer{border-top:1px solid #cbd9d4;padding-top:18px}footer a{color:#165b4c}
</style></head><body><main><header><div><small>{TITLE}</small>
<h1>分组田块编号图</h1></div><p class="summary">{SUMMARY}</p></header>
<p>下方展示各图局部。打开原图后可放大至 100% 查看田块，按三位数到图下方查完整编号、系统 ID 和面积。</p>
<p class="hint">青色实线表示种植单元，黄色虚线表示无下属单元的补充地块。每张图只标本单位，分离的面片共用同一索引。</p>
<section aria-label="分组田块图">"""
    if not job.parent_layer:
        page = page.replace("青色实线表示种植单元，黄色虚线表示无下属单元的补充地块。", "青色实线表示登记面边界。")
    page = page.replace('<section aria-label=', '<p><a href="parcel_index.csv" download>下载全部分组属性索引表（CSV）</a></p><section aria-label=')
    page = page.replace("{TITLE}", title)
    page = page.replace(
        "{SUMMARY}",
        str(len(stats))
        + " 张高清 "
        + ext
        + "　·　"
        + str(sum(s["records"] for s in stats))
        + " 条定位记录　·　"
        + str(sum(s["parts"] for s in stats))
        + " 片已标注",
    )
    for s, photo, layout in images:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            im = thumbnail(tmp, photo, layout)
        href = quote(s["file"])
        name = escape(photo["title"])
        page += f'''<article><a href="{href}" target="_blank" rel="noopener"><img width="960" height="460" src="data:image/jpeg;base64,{im}" alt="{name}田块标注局部"></a>
<div><h2>{name}</h2><p>{s["records"]} 条定位记录　·　{s["parts"]} 处标记</p>
<p class="meta"><span>{s["w"]:,} × {s["h"]:,} 像素</span><span>{s["bytes"] / 1e6:.1f} MB</span></p>
<p class="links"><a href="{href}" target="_blank" rel="noopener">打开原图</a><a class="go" href="{href}" download="{escape(s["file"])}">保存 {ext} 原图</a></p></div></article>'''
    page += "</section><footer>"
    missing = sum(s["missing"] for s in stats)
    if missing:
        page += f"另有 {missing} 条上级记录缺少坐标，详见各图底部。"
    if job.background != "plain":
        page += "底图影像可能来自不同年份。Esri World Imagery　" + escape(job.attribution)
    page += "</footer></main></body></html>"
    file = tmp / "index.html"
    file.write_text(page, "utf8")

    class Check(HTMLParser):
        def __init__(self):
            super().__init__()
            self.jpg = []
            self.pics = 0
            self.links = 0

        def handle_starttag(self, tag, attrs):
            dic = dict(attrs)
            if tag == "a" and not dic["href"].startswith("https"):
                path = tmp / unquote(dic["href"])
                assert path.is_file() and path.parent == tmp
                if path.name=="parcel_index.csv":
                    return
                self.links += 1
                if "download" in dic:
                    assert path.name == dic["download"]
                    self.jpg.append(path.name)
            if tag == "img":
                stream = BytesIO(base64.b64decode(dic["src"].split(",", 1)[1]))
                with Image.open(stream) as p:
                    assert p.size == (960, 460)
                    p.verify()
                self.pics += 1

    c = Check()
    c.feed(file.read_text("utf8"))
    c.close()
    assert (
        c.pics == len(stats)
        and c.links == 3 * len(stats)
        and sorted(c.jpg) == sorted(r["file"] for r in stats)
    )
