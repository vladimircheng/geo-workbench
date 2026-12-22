# 调用示例

下列示例为 CLI 的作业对象。通过 MCP 调用时去掉 action，余下的对象作为对应工具的 job 参数传入。路径仅为示例，先检查真实文件。可用 geo_inspect 检查 TIFF、JP2、SHP、GPKG、GeoJSON、UTF-8 CSV 等。

## 两期影像与地块统计

```json
{
  "action": "raster",
  "rasters": ["D:/data/first.tif", "D:/data/second.tif"],
  "boundary": "D:/data/parcels.shp",
  "zone_field": "pid",
  "mode": "ndvi",
  "difference": true,
  "title": "地块植被指数对比",
  "formats": ["png", "pdf", "svg"],
  "output_dir": "D:/results/ndvi_01"
}
```

- 单次 1 至 4 景，差值用两景。期名优先从 ACQUISITION_DATE 或 DATE 读取，也可指定 labels。可设 value_range 与 diff_limit 固定图例范围，超出范围的原始数值仍保留。设 formats 为空数组可只做分析。首景网格限定输出范围，单期不必对齐其他影像。
- boundary 缺省按面裁剪。clip_to_boundary 设为 false 可保留外部影像并叠加边界。bbox 为首景坐标系的 [xmin,ymin,xmax,ymax]。masks 为一份公共有效栅格或每景一份的路径数组。掩膜首波段有效且非零时参与计算。
- statistics.csv 中 zone_number=0 为整体，其余行为各地块。grid_pixels 为输出网格中落入区域的像元中心数。valid_pixels 计入有效值，zone_geometry_mu 为参与分析的矢量几何面积，不代表影像内有效面积。重叠面分别统计，避免直接求和。
- mode 可取 clip、rgb、band 及下表指标。clip 默认保留全部波段，输出已应用缩放和偏移的 Float32 数据，多波段裁剪预览仅展示第一波段。rgb 输出红绿蓝三波段定量值，主图共用分波段 2% 至 98% 拉伸。band 用单一波段。缩放和偏移默认取自文件的 scales、offsets。指定 scale、offset 时分别覆盖，值等于源像元乘 scale 再加 offset。
- 指数按下表中波段顺序绑定。不填 bands 时按波段说明自动识别，也可明确给出文件序号。已证实是蓝绿红近红外顺序的四波段文件可指定 rgb 为 [3,2,1]，ndvi 为 [4,3]，ndwi 为 [2,4]。缺少波段不能强配。除 SAVI 和 EVI 外，以下指数为两波段之差除以两波段之和。

| mode | 波段顺序 | 说明 |
| --- | --- | --- |
| ndvi | 近红外，红 | 植被 |
| gndvi | 近红外，绿 | 绿光植被指数 |
| ndwi | 绿，近红外 | 开阔水面 |
| mndwi | 绿，短波红外 1 | 改进水体指数 |
| ndmi | 近红外，短波红外 1 | 水分指数 |
| ndbi | 短波红外 1，近红外 | 建成区线索 |
| ndci | 红边 1，红 | 叶绿素相关指数 |
| savi | 近红外，红 | 反射率，L=0.5 |
| evi | 近红外，红，蓝 | 反射率，2.5(N−R)/(N+6R−7.5B+1) |

## 矢量处理

```json
{
  "action":"vector",
  "source":"D:/data/fields.gpkg",
  "layer":"parcels",
  "target_crs":"EPSG:4326",
  "label_field":"name",
  "export":"shp",
  "vertices":true,
  "output_dir":"D:/results/fields_01"
}
```

用 clip_by 指定裁剪面，用 color_field 对数值字段设色，unit 指定色标单位。默认 gpkg 保留完整字段。GeoJSON 统一 WGS 84，经纬度按 x、y 排列。SHP 同一组配套文件一起交付。measurements.csv 按 WGS 84 椭球量算面积和边界长度。vertices.csv 的 part 区分多部件，ring=0 为外环，正数为洞，闭合点不重复写。仅能在明确坐标系的情况下做标准投影转换，GCJ-02 等偏移坐标需单独核对。

## 站点与传感器取样

```json
{
  "action":"sample",
  "points":"D:/data/stations.csv",
  "id_field":"站号",
  "x_field":"经度",
  "y_field":"纬度",
  "points_crs":"EPSG:4326",
  "rasters":["D:/data/t1.tif","D:/data/t2.tif"],
  "window":3,
  "output_dir":"D:/results/stations_01"
}
```

点矢量自带 CRS，CSV 需指定。每景按其原网格取值，窗口边长可用 1、3、5、7、9。samples.csv 的行列从 0 开始，波段从 1 开始。status 分为 ok、partial、nodata、outside。对水体边缘先用水域有效掩膜排除陆地混合像元，再取值。按采样日期另作匹配，不能默认所有点与所有影像同期。

## 一组一张带完整田块编号的高清图

用户可以说“用我给的田界和 Esri 底图，按连队各导出一张 JPG。每一小片都要能查到平台原名，同名的分开，小地块用引线，附系统 ID 和面积表。”

最简作业需要本地矢量、分组字段、文本唯一 ID、显示编号和新的输出目录。示例按单图层离线制图。

```json
{
  "action": "parcel_atlas",
  "source": "D:/example/fields.gpkg",
  "layer": "fields",
  "group_field": "division",
  "id_field": "uid",
  "label_field": "name",
  "title": "田块编号图",
  "background": "plain",
  "format": "png",
  "output_dir": "D:/example/result_01"
}
```

使用 `geo.cmd run` 时作业 JSON 带 `action`。使用 `geo_parcel_atlas(job=...)` 时，把其余字段作为 `job`。目标目录必须尚不存在。`format` 传 `jpg` 或 `png`，每组一张。`gallery` 默认开启。

若同时有上下级两层，可采用下列配置。`groups` 为可选参数，省略时导出所有分组。保留 `styles` 可以让仅导出某一连时仍使用全场相同的页号、字号和索引列组数。

```json
{
  "action": "parcel_atlas",
  "source": "D:/example/farm.gpkg",
  "layer": "planting_units",
  "parent_layer": "farm_plots",
  "group_field": "team_no",
  "group_name_field": "team_name",
  "groups": ["4"],
  "id_field": "platform_id",
  "label_field": "label_txt",
  "parent_field": "plot_id",
  "season_field": "season",
  "season": "2026",
  "area_field": "src_mu",
  "title": "示例农场",
  "background": "esri",
  "format": "jpg",
  "styles": {"4":{"sheet_no":4,"display":"第四连","unit":1.73,"font_px":30,"columns":4}},
  "output_dir": "D:/example/fourth_company_01"
}
```

图幅左右、上下位置都按同一投影网格计算。`unit` 为 EPSG:3857 投影米每像素，减小可获得更大的画布。`columns` 控制图底索引列组数。与登记缺失、上下级关联或底图可用性有关的提醒保留在结果中。不得凭截图补造未知坐标。

若已备好打印分幅，改为用 esri_replay 并设置 replay_manifest 指向 printframes.json。也可用 geo.cmd parcel_atlas 运行单个无 action 的作业。详见 [图集参数与核验](parcel-atlas.md)。
