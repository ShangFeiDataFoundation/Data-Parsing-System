# 本机部署与演示指南

本文面向第一次拿到本仓库的部署人员。默认场景是一台 Windows 电脑，部署人员或演示人员在浏览器中向甲方展示三个解析工具。

## 一分钟部署

前置条件：

- Windows 10/11 64 位
- 64 位 Python 3.12，安装时勾选 `Add Python to PATH`
- 首次安装可访问 Python 软件源；完全离线环境见后文
- 建议至少 8 GB 内存、12 GB 可用磁盘空间；安装缓存较多时建议预留 15 GB

克隆并安装：

```powershell
git clone https://github.com/ShangFeiDataFoundation/Data-Parsing-System.git
cd Data-Parsing-System
.\setup.ps1
```

也可以直接双击 `setup.cmd`。安装器会：

1. 在项目根目录创建统一的 `.venv`。
2. 安装三个工具和统一门户所需的依赖。
3. 安装 Nastran OP2 可选读取组件。
4. 执行一次运行时导入检查。

安装完成后双击 `start-system.cmd`。浏览器会自动打开：

```text
http://127.0.0.1:8100
```

停止系统请双击 `stop-system.cmd`，或在 PowerShell 中执行：

```powershell
.\stop.ps1
```

完整部署步骤、离线安装、日志和故障排查见下文；日常部署只需要执行 `setup.cmd` 和 `start-system.cmd`。

## 部署方式

### 推荐：在线模型演示

在统一门户右上角打开“模型配置”，填写兼容 OpenAI Chat Completions 的地址、模型和密钥，先“测试全部”，测试通过后保存。配置会同步到三个模块。

常用填写示例：

```text
接口地址：https://api.deepseek.com
模型名称：deepseek-flash
密钥：由演示负责人现场提供
```

演示前务必实际测试一次。接口地址、模型名和账户额度以现场服务商为准。

### 备用：离线或规则演示

没有模型密钥时，双击 `start-offline-demo.cmd`。该方式：

- 关闭时序模块的外部模型调用，保留确定性统计和规则生成的语义结果。
- CAX 在未配置视觉模型时回退到规则描述。
- 文档解析时请手动选择文档类别，不要选择“自动识别”。

离线模式适合展示界面、数据结构、证据链、统计图和导出能力，不涉及真实模型质量。

### 局域网访问

当前版本的四个服务默认只绑定 `127.0.0.1`，适合在本机打开浏览器投屏演示。如果甲方需要从另一台电脑访问，需要先确认网络和安全要求，再统一修改四个服务的监听地址、门户内模块 URL 和 Windows 防火墙规则。不要在未确认数据边界的情况下直接暴露到公网。

## 演示数据

仓库已经包含三套可直接使用的演示数据。

### CAX 数据解析

进入“CAD/CAE 模型解析”，把工作区设置为：

```text
<仓库根目录>\modules\cax\test_workspace
```

点击扫描。样例包含 STEP、IGES、Fluent CFF、CGNS、Nastran BDF 和 OP2。扫描结果会展示分类、检索、预览、性能指标和导出能力。

如果安装时使用了 `-SkipOp2`，OP2 文件可能显示为该格式读取器未安装，其他样例不受影响。

### 技术文档解析

进入“技术文档解析”，建议先使用：

```text
modules\document\samples\maintenance_request.txt
modules\document\samples\C919机载气象雷达间歇性失效故障报告_语义抽取测试.docx
```

在线模型演示可选择“自动识别”；离线演示请手动选择文档类别。结构解析完成后，可继续演示语义字段、原文证据、图谱和 JSON 下载。

### 时序数据解析

进入“时序数据解析”，选择以下文件夹：

```text
modules\timeseries\samples\comac_demo
```

这里包含 6 个合成样例，覆盖发动机时序、液压时序、机队宽表和多种 Schema。可以演示自动分类、字段画像、趋势、异常、汇总和导出。

## 验收

保持系统运行，在另一个 PowerShell 窗口执行：

```powershell
.\.venv\Scripts\python.exe .\scripts\smoke_test.py
```

看到最后输出 `"status": "ok"` 即表示四个服务、门户路由和文档样例解析均正常。

也可以检查健康状态：

```powershell
Invoke-RestMethod http://127.0.0.1:8100/api/portal/health
```

返回结果中的 `online_count` 应为 `3`。

## 完全离线安装

在有网络的同版本 Windows/Python 3.12 电脑上准备 wheel：

```powershell
python -m pip download -r requirements-demo.txt -d wheels --prefer-binary
python -m pip download -r requirements-demo-op2.txt -d wheels --prefer-binary --no-deps
```

把整个仓库和 `wheels` 目录复制到离线电脑，然后执行：

```powershell
.\setup.ps1 -WheelDir .\wheels
```

离线演示使用：

```powershell
.\start-offline-demo.cmd
```

## 可选能力

安装 Nastran OP2：

```powershell
.\setup.ps1
```

跳过 OP2：

```powershell
.\setup.ps1 -SkipOp2
```

重建虚拟环境：

```powershell
.\setup.ps1 -Recreate
```

指定 Python：

```powershell
.\setup.ps1 -PythonCommand "C:\Python312\python.exe"
```

扫描型 PDF 和图片 OCR 不在默认演示依赖中。需要时建议继续使用 Python 3.12，并单独执行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r modules\document\requirements-paddle.txt
```

PaddlePaddle 对 CPU、CUDA 和 Python 版本较敏感，演示前应在目标电脑提前验证。

数据库演示按需安装驱动。CSV、TSV、JSON、SQL/DDL 和 SQLite 文件演示不需要额外数据库服务。

## 日志与故障排查

运行日志位于：

```text
runtime\logs
```

进程记录位于：

```text
runtime\pids
```

常见问题：

- `python` 找不到：重新安装 64 位 Python 3.12，并勾选 `Add Python to PATH`；或使用 `.\setup.ps1 -PythonCommand "...\python.exe"`。
- 安装过程中尝试编译 NumPy：确认没有使用 32 位 Python 或 Python 3.14，优先改用 Python 3.12。
- `8000` 系列端口被占用：执行 `.\stop.ps1`，或关闭占用 `8100`、`8101`、`8102`、`8103` 的程序。
- 页面显示某个模块离线：查看 `runtime\logs` 下对应模块的 `*.err.log`，然后执行 `.\stop.ps1` 并重新启动。
- 文档“自动识别”失败：先到“模型配置”测试密钥；没有密钥时改用手动文档类别和离线演示。
- 时序模型分析失败：在线模式检查模型配置；无模型时使用 `start-offline-demo.cmd`。
- PowerShell 提示执行策略：直接使用 `setup.cmd`、`start-system.cmd` 和 `stop-system.cmd`，它们已经使用 `-ExecutionPolicy Bypass`。

## 数据与密钥

- API 密钥只通过页面配置或本地环境变量提供，不会写入 Git 仓库。
- `config*.local.json`、`.env`、运行数据、日志、缓存和 `.venv` 均已被忽略。
- 文档正文会发送到所配置的模型服务；使用真实或敏感材料前必须取得相应授权。
- 演示结束后建议执行 `stop.ps1`，并检查 `modules` 下的本地运行数据是否需要清理。
