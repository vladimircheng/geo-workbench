"""Shared, strict arguments for the CLI and the Codex stdio transport."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

VERSION = "1.1.0"

class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class Product(Request):
    output_dir: str = Field(min_length=1, description="新建成果目录的绝对路径。存在则拒绝覆盖")
    title: str = Field(default="", max_length=80, description="地图标题")
    formats: list[Literal["png","pdf","svg"]] = Field(default_factory=lambda:["png","pdf"], description="地图格式，空列表跳过制图")
    target_crs: str | None = Field(default=None, description="数据输出坐标系，如 EPSG:4326。缺省沿用源坐标系")
    note: str = Field(default="", max_length=140, description="地图备注，如数据来源、质量限制")

class Raster(Product):
    rasters: list[str] = Field(min_length=1,max_length=4,description="按时间顺序的本地影像绝对路径，对比任务首景为参考网格")
    mode: Literal["clip","rgb","band","ndvi","ndwi","mndwi","ndbi","ndci","savi","evi","gndvi","ndmi"] = "rgb"
    bands: list[PositiveInt] | None = Field(default=None, description="从1起的实际文件波段序号。RGB 红绿蓝，NDVI/SAVI 近红外红，NDWI 绿近红外，MNDWI 绿短波红外，NDBI 短波红外近红外，NDCI 红边红，EVI 近红外红蓝，GNDVI 近红外绿，NDMI 近红外短波红外。clip 缺省全波段")
    labels: list[str] | None = Field(default=None,description="各景的图题，如日期")
    boundary: str | None = Field(default=None,description="多边形矢量，重投影到目标网格后裁切并逐要素统计")
    clip_to_boundary: bool = Field(default=True,description="设为 false 时保留地块外底图，只叠加边界并额外分区统计")
    layer: str | None = None
    zone_field: str | None = Field(default=None,description="分区名称或编号列，缺省用顺序号")
    bbox: tuple[float,float,float,float] | None = Field(default=None,description="第一景坐标系的 xmin,ymin,xmax,ymax")
    masks: list[str] | None = Field(default=None,description="每景一个外部有效掩膜或一张公共掩膜，首波段非零且非空为有效")
    difference: bool = Field(default=False,description="单波段或指数增加第二期减第一期的差值图，仅两景")
    align: bool = Field(default=False,description="允许网格不同的影像重投影对齐。不会校正原始配准偏差")
    resampling: Literal["nearest","bilinear"] = "nearest"
    resolution: float | None = Field(default=None,gt=0,description="输出像元大小，按目标坐标系单位")
    scale: float | None = Field(default=None,description="原始数值乘数，省略时使用波段元数据")
    offset: float | None = Field(default=None,description="缩放后加数，省略时使用波段元数据")
    value_range: tuple[float,float] | None = Field(default=None, description="主图显示范围，默认指数有固定范围，RGB 各波段按各期共用分位数")
    diff_limit: float | None = Field(default=None,gt=0,description="差值图对称色标上界")
    unit: str = Field(default="",max_length=20,description="单波段值的单位")
    palette: Literal["auto","terrain","water","diverging","viridis","magma","gray"] = "auto"

class Vector(Product):
    source: str = Field(min_length=1,description="带有 CRS 的 SHP、GeoJSON 或 GeoPackage 绝对路径")
    layer: str | None = None
    export: Literal["gpkg","shp","geojson"] = "gpkg"
    clip_by: str | None = Field(default=None,description="可选多边形裁剪范围")
    clip_layer: str | None = None
    label_field: str | None = Field(default=None,description="标注和统计用的字段")
    color_field: str | None = Field(default=None,description="分级设色的数值字段")
    unit: str = Field(default="",max_length=20)
    vertices: bool = Field(default=True,description="导出坐标 CSV，保留原各部件和内环")

class Sample(Request):
    rasters: list[str] = Field(min_length=1,max_length=100,description="一幅或多幅栅格。按每幅原生网格独立取值")
    points: str = Field(min_length=1,description="点型矢量或 UTF-8 CSV 文件路径")
    output_dir: str = Field(min_length=1,description="尚不存在的本地成果目录")
    layer: str | None = None
    id_field: str | None = Field(default=None,description="站点编号字段，默认按文件顺序编号")
    x_field: str = Field(default="lon",description="CSV 横坐标或经度列")
    y_field: str = Field(default="lat",description="CSV 纵坐标或纬度列")
    points_crs: str | None = Field(default=None,description="必填 CSV 坐标系，如 EPSG:4326。点矢量使用其自带的坐标系")
    bands: list[PositiveInt] | None = Field(default=None,description="从1开始的波段序号，省略取全部")
    window: Literal[1,3,5,7,9] = Field(default=1,description="以落点像元为中心的取样窗口边长，越界和空值不参与统计")
    labels: list[str] | None = Field(default=None,description="对应每幅影像的日期或标识")
