# 商用飞机数据解析系统

该目录集成 CAD/CAE 模型、技术文档和时序数据三个解析模块。用户通过统一入口访问系统，各模块分别运行在内部端口。

## 快速部署

首次部署需要 64 位 Python 3.10-3.13，推荐 Python 3.12。克隆仓库后执行：

```powershell
.\setup.ps1
```

也可以直接双击 `setup.cmd`。安装完成后双击 `start-system.cmd`，浏览器会打开：

```text
http://127.0.0.1:8100
```

没有模型密钥时，可双击 `start-offline-demo.cmd` 进行离线规则演示。

完整安装、离线部署、演示数据和故障排查见 [DEPLOYMENT.md](DEPLOYMENT.md)。

停止系统：

```powershell
.\stop.ps1
```

## 模块端口

| 模块 | 内部地址 |
|---|---|
| 统一门户 | `http://127.0.0.1:8100` |
| CAX 数据解析 | `http://127.0.0.1:8101` |
| 文档数据解析 | `http://127.0.0.1:8102` |
| 时序数据解析 | `http://127.0.0.1:8103` |

首页会聚合三个模块的模型配置状态和最近任务。点击任务可直接恢复对应模块的解析结果。

顶部“任务中心”支持按模块和状态筛选任务。“模型配置”可统一查看三个模块的状态、批量测试连接，并通过启动器生成的内部令牌将配置同步到三个模块。

## 开发

单独启动模块：

```powershell
cd modules\document
python -m uvicorn app.main:app --host 127.0.0.1 --port 8102
```

```powershell
cd modules\timeseries
python -m uvicorn app.main:app --host 127.0.0.1 --port 8103
```

```powershell
cd modules\cax
python -m uvicorn cax_pipeline.api:create_app --factory --host 127.0.0.1 --port 8101
```

文档模块新 Web 入口依赖：

```powershell
pip install -r modules\document\requirements-web.txt
```

扫描型 PDF 和图片 OCR 仍按需安装：

```powershell
pip install -r modules\document\requirements-paddle.txt
```

时序模块的兼容 Web 入口依赖：

```powershell
pip install -r modules\timeseries\requirements-web.txt
```

数据库驱动按实际数据源安装，不要求在基础运行环境中全部安装。

## 运行数据与日志

- 门户、模块运行日志：`runtime\logs`
- 系统进程记录：`runtime\pids`
- 文档模块历史：`modules\document\data\runs`
- 时序模块结果：`modules\timeseries\data`
- CAX 模块运行索引：`modules\cax\data`

CAX 原始数据集、文档附件和批量解析产物没有复制进 `合并版`。在 CAX 页面中选择原始工作区目录即可扫描现有数据。

## 验收

服务启动后可运行 API 冒烟测试：

```powershell
python scripts\smoke_test.py
```

该测试会检查四个服务、门户路由、文档上传解析、历史记录和未配置模型时的安全失败提示。

如本机安装了 Playwright，可运行浏览器交互测试：

```powershell
python scripts\ui_smoke.py
```

浏览器测试使用本机 Edge，覆盖门户导航、文档历史上传与解析、模块模型设置弹窗、嵌入二级导航和控制台错误检查。

门户任务聚合和深链接回归：

```powershell
python scripts\iteration_smoke.py
```

后续迭代方向见 [迭代规划.md](迭代规划.md)。

## 设计边界

- 三个模块保持独立进程、接口和数据目录。
- 门户只负责入口、导航、状态和展示，不承载解析业务。
- 一期不统一三类业务的 JSON Schema，也不建设跨模块统一检索。
