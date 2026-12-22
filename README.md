# geo-workbench

供 Codex 调用的本地遥感分析与制图工具。Windows 版 1.1.0 提供命令行、stdio MCP 和中文技能。栅格处理、矢量分析、站点采样和分组图集可独立运行。GF-2 原始包预处理需要另行配置已有的 gf2-preprocess 服务。

> 按连队每队出一张 Esri 卫星底图 JPG。每块田的每个独立面片都要标号，重名分开，小地块拉引线。附完整 ID 和面积表，检查后给我选图页。

这类任务使用 `geo_parcel_atlas`。每个面片有一个内点，标明三位图内索引和原名。图件下方附完整属性表。各组同时写入可搜索的 CSV 索引。任何一组排不下、图面回读失败或接缝不达标，整个作业都不会发布残缺成果。

## 入口

| CLI 动作 | MCP 工具 | 主要用途 |
| --- | --- | --- |
| doctor | geo_doctor | 环境、版本、中文字体和检查状态 |
| inspect | geo_inspect | 元数据、波段、坐标系、图层与字段 |
| raster | geo_raster | 裁剪、重投影、指数、分区统计、双期差值和出图 |
| vector | geo_vector | 坐标转换、量算、顶点表和专题图 |
| sample | geo_sample | 多时相站点取值与窗口统计 |
| parcel_atlas | geo_parcel_atlas | 按属性分组的 JPG/PNG 图集、索引和逐片核验 |

[自然语言选用规则](SKILL.md) · [作业示例](references/recipes.md) · [图集参数、精度和限制](references/parcel-atlas.md)

## 新机安装

在 Windows PowerShell 使用 Python 3.12、Git 和 Codex CLI。制图需有微软雅黑、黑体或宋体，逐字节对照还要求相同字体、依赖和影像版本。以下命令用于首次安装。已有安装请先备份并在原仓库更新。

```powershell
$skill = Join-Path $env:USERPROFILE '.codex\skills\geo-workbench'
$venv = Join-Path $env:LOCALAPPDATA 'CodexGIS\geo-workbench\venv'
git clone https://github.com/vladimircheng/geo-workbench.git $skill
py -3.12 -m venv $venv
$py = Join-Path $venv 'Scripts\python.exe'
& $py -m pip install -r "$skill\scripts\requirements.txt"
& "$skill\scripts\geo.cmd" doctor
codex.cmd mcp add geo-workbench -- $py -E -s -B -X utf8 "$skill\scripts\server.py"
```

大图集可在 Codex 配置中为该服务设置 `tool_timeout_sec = 1800`。重新加载服务后可在新会话中直接描述任务。准备输入数据时保留原始 ID 的文本格式。

## 制图

先检查数据，再按实际字段修改 [单图层样例](examples/one_layer.json) 或 [双图层 Esri 样例](examples/esri_group.json)。必须使用新的输出目录。默认纯色离线，在线 Esri 模式只向影像服务发送范围和打印参数，需保留适用署名。已有匹配的打印图可离线回放。

```powershell
$geo = Join-Path $skill 'scripts\geo.cmd'
& $geo inspect 'D:\example\fields.gpkg'
& $geo parcel_atlas 'D:\example\atlas.json'
& $geo run 'D:\example\jobs.json'
```

通用 run 接受含 action 的对象或数组，数组中的每个作业独立提交。专用 parcel_atlas 子命令接受单个作业，可省略 action。MCP 传入 `job` 对象时去掉 action。每个成功目录保存 job.json、run.json。图集还包含各组原图、逐页 audit、parcel_index.csv 和可选的 index.html。CSV 中的原名和长 ID 建议按文本导入。

## 测试

```powershell
& $py -E -s -B -X utf8 "$skill\scripts\check_geo.py" -v
$results = Join-Path $env:TEMP ("geo-atlas-" + [guid]::NewGuid())
& $py -E -s -B -X utf8 "$skill\tests\run.py" demo $results
```

离线测试自建数据，覆盖多面、内洞、重合、重名、空几何、细小面、长 ID、CLI、MCP、JPEG/PNG、异常拒绝和模拟分幅重试。测试目录包含 acceptance.json，可直接检查原图及选图页。可选联网测试 `tests/live_esri.py` 使用固定公共城市区域，只请求小幅图并在内存核验。

持有私有案例资料时，可在本地执行以下回归。case 文件指定真实 source、styles 与 replay_manifest，原图目录只用于最终按字节比对。expected 是逐组基准 JSON 数组，每项含 n、units、extra、records、parts、leaders、missing、w、h、seams。将 replay 换成 four 可单跑键为 4 的分组。

```powershell
& $py -E -s -B -X utf8 "$skill\tests\run.py" replay 'D:\validation\new-run' --case 'D:\private\replay.json' --originals 'D:\private\reference' --expected 'D:\private\expected.json'
```

仓库仅含工具、说明、通用示例和测试程序。真实田界、卫星图幅、图集、业务标识和本机配置均不随代码分发。
