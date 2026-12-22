"""No GUI or network listener. The Codex client owns this server's lifetime."""
from geo import dispatch
from parcel_atlas import ParcelAtlas
from schema_geo import Raster, Vector, Sample
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("geo-workbench",log_level="WARNING",instructions="本机 GIS 与遥感分析。先 geo_inspect 检查输入。分组制图或每个面片都要标注时用 geo_parcel_atlas。GF-2 原始包转交 gf2-preprocess。成果目录必须不存在。")

@mcp.tool()
def geo_doctor() -> dict:
    """检查本地遥感分析、矢量转换、地图引擎和中文字体。"""
    return dispatch("doctor",{})

@mcp.tool()
def geo_inspect(paths:list[str]) -> dict:
    """只读检查本地影像与矢量，返回波段序号、像元大小、坐标系、仿射参数、图层与字段。"""
    return dispatch("inspect",{"paths":paths})

@mcp.tool()
def geo_raster(job:Raster) -> dict:
    """处理1至4幅栅格。裁剪、重投影、指数、掩膜、分区统计、双期差值、真彩色与专题地图。按描述自动认波段。输出浮点 GeoTIFF、CSV、地图及可复跑记录。"""
    return dispatch("raster",job.model_dump())

@mcp.tool()
def geo_vector(job:Vector) -> dict:
    """矢量裁剪、坐标转换、面积与长度量算、坐标表、字段设色和中文地图。可输出 SHP、GPKG 或 GeoJSON。"""
    return dispatch("vector",job.model_dump())

@mcp.tool()
def geo_sample(job:Sample) -> dict:
    """从一组栅格按采样点或传感器站点逐景提取波段值，支持带坐标系的点图层与指定坐标系的 CSV。输出站点、日期、波段和有效窗口统计。"""
    return dispatch("sample",job.model_dump())

@mcp.tool()
def geo_parcel_atlas(job: ParcelAtlas) -> dict:
    """按连队、村或任意属性逐组导出高清 JPG/PNG。每个独立面片必须有编号和原名，重名按 ID 区分，小面引线避让。返回索引、逐图核验与未定位数。plain 离线，esri_replay 读原分幅，esri 在线传图幅范围。"""
    return dispatch("parcel_atlas", job.model_dump())

if __name__=="__main__":
    mcp.run(transport="stdio")
