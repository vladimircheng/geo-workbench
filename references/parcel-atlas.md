# 分组地块图集

## 准备

每个有坐标的独立面片必须能在最终图像上找到自己的编号和原名。用 `geo_inspect` 检查本地 GPKG、SHP 或 GeoJSON，按 [作业示例](recipes.md) 填字段。多图层文件要指定 layer。原始数据须有正确的坐标系、有效面几何和唯一 ID。一次作业处理同一季。工具不访问农场业务平台。

| 参数 | 规则 |
| --- | --- |
| source、output_dir | 本地绝对路径，成果目录须新建 |
| group_field、group_name_field | 必须有分组键，显示名称可选。每个键只能对应一个显示名 |
| groups | 按实际键选组，如 `["4","6"]`。省略时按所有键导出 |
| id_field、label_field | 唯一 ID 和原名。允许不同 ID 重名。使用原始文本或整数，长 ID 与前导零务必保留为文本 |
| parent_layer、parent_field | 上级面层可省略。提供时按子层的上级 ID 关联。上下层使用共同分组、名称、ID 和季节字段名 |
| season_field、season | 两者一起指定，对两层同时过滤。省略时应已限定单季 |
| area_field、note_field | 可选的登记面积（亩）和备注列。另按 WGS 84 椭球量算面积 |
| title、format、gallery | 每组一张 jpg 或 png，默认 JPG，默认生成离线选图页。JPEG 质量 95，4∶4∶4，300 dpi |
| unit、styles | EPSG:3857 投影米每像素，默认 1.73。分组键可单独指定 sheet_no、display、unit、font_px 和 columns。页号不可重复。实际网格见逐页核验文件 |

有子单元的上级只在索引中关联。没有子单元但有几何的上级作为补充地块。无子单元又无坐标时列于图底及 CSV。子层无坐标、重复 ID、跨组关联或无效面会报错。一个 ID 的多个面片须保存在同一个多部件要素中，洞不单独编号。同一 ID 的分片共用图内编号，每片分别标注。三位编号按组内源记录顺序生成，跨版本关联请用原始 ID。

## 卫星底图

- `plain` 为纯色背景，完全离线。
- `esri_replay` 使用当地缓存。设置 `replay_manifest` 为原 printframes.json 的绝对路径，同级 esri_print 目录应含对应 sheet*.jpg。页号、范围、网格、尺寸和边距都要匹配。仅选一组时注意用 styles 保留原页号。
- `esri` 向 [Esri World Imagery 打印服务](https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/export) 发送范围、投影和尺寸。地块属性、名称和 ID 留在本地。按服务使用条件选择并保留适用署名，可用 attribution 指定。种植季不能用作底图拍摄日期。新联网作业仅交付成图与核验参数，不保存原始打印底片。

以同一网格分幅，单幅核心区最大 4020 像素，每边多取 10 像素。超时、读取错误和部分 5xx 错误会重试并按原网格切半，最多两级。权限、限流、错误内容或尺寸直接停止。逐条检查重叠区，要求相关系数大于 0.80 且 RGB 平均绝对差小于 9，拒绝空白或近常量条带。裁掉缓冲再拼接。中心地面尺度约为投影米每像素乘以中心纬度余弦，不能据此推断卫星原生分辨率或实测空间精度。

## 成果与排查

- 每页独立出图，图底带编号、名称、原 ID、上级归属、登记与量算面积、片数。parcel_index.csv 汇总全部分组，包括未定位的上级条目。Excel 通过“从文本或 CSV”导入，编号和 ID 列均选文本。仅汇总各行面积可能重复计入重叠区域。
- index.html 是可选的离线浏览页，和原图、索引表放在同一目录。NN_audit.json 的 layout.m 含逐片锚点、引线终点和文字矩形，以地图面板左上角为原点。换算到整图时纵坐标加 photo.intro。
- 检查 totals.records、parts、leaders、missing、seams 及 checks。每个 (ID, 片号) 恰有一个内点。检查文字框相交、锚点遮挡、引线互穿、实际引线像素、标记模板、图底索引、接缝覆盖、CSV 和选图页链接。无底图时 seams_verified 为 null。all_located 为 false 时应披露缺坐标上级记录。检查结果只说明本次输入到输出的一致性。
- 单组最多 999 条定位记录，输出最大 1.75 亿像素，单边不超过 65000 像素。排不开时先试减小 unit、减小字号或调整分组。画布过大时增大 unit 或经用户确认拆组。同位极小面无法分开时会报错。不得自动丢弃对象。所有组核验通过才提交成果目录。
