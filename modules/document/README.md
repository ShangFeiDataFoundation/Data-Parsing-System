# Document and Text Data Resource Construction System

这是一个可演进的文档与文本数据资源构建原型。它不是单纯的 OCR 页面，而是把原始文档加工为包含结构、领域实体、关系、质量状态和原文证据的资源包。

## 能力范围

- 接收 PDF、图片、DOCX、PPTX、XLSX、XLS、CSV、TXT、Markdown 和 HTML。
- 自动模式先快速分流：DOCX、HTML 和常见 Office 文档使用 Microsoft MarkItDown；PDF 抽样检测文本层，文本型 PDF 使用 MarkItDown，扫描型 PDF 和图片使用 PP-StructureV3。
- MarkItDown 实例在文件夹批处理中复用，避免逐文件重复初始化；转换后统一调用已配置的大模型判断文档类型。
- TXT 和 Markdown 保留原生轻量解析；旧的逐页文本层＋轻量 OCR 模式仍可手动选择。
- PP-StructureV3 保留为手动选择的精细模式，不再用于所有 PDF。
- 按文件哈希、格式、解析引擎、配置与依赖版本缓存解析结果，支持强制重新解析。
- 解析完成后可调用用户配置的兼容大模型 API，从固定航空文种枚举中自动识别文档类型；也可手动指定。
- 可选调用用户配置的兼容大模型 API，以第一步完整资源 JSON（或结构化分批片段）抽取业务语义 JSON，并检查 Schema 和证据引用。
- 将不同解析器输出统一为“文档—页面—区块”结构。
- 使用可解释规则抽取维修申请编号、飞机型号、登记号、部件、问题、措施、人员、日期等字段。
- 为每个实体保留页码、区块、坐标、原文片段和置信度。
- 执行必填字段、证据完整性、置信度和解析状态检查。
- 输出 Markdown、JSON、证据表、质量问题表及可视化图片。
- 预留 LayoutLMv3、Donut 或领域大模型的替换接口。

## 推荐环境

- Windows 10/11
- Python 3.10 或 3.11
- 首次体验可使用 CPU；处理复杂 PDF 时推荐 NVIDIA GPU

## 安装

### 轻量模式

轻量模式可验证界面、DOCX/文本解析、数据模型、规则抽取、证据链和质量检查，不包含扫描件 OCR。

```powershell
cd "D:\CursorProgram\shangfei\Document and Text Data Resource Construction System"
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
```

### 完整文档解析模式

PP-StructureV3 的依赖较多，建议在独立虚拟环境中安装：

```powershell
python -m pip install -r requirements-paddle.txt
```

如果 PaddlePaddle 安装因 CUDA 或平台版本失败，请根据本机硬件使用 PaddlePaddle 官方安装命令，然后再次安装 `paddleocr[doc-parser]`。

## 启动网页

```powershell
python app.py
```

打开终端显示的本地地址，通常为：

```text
http://127.0.0.1:7860
```

四个页面右上角始终显示大模型设置齿轮。当天没有有效配置时，应用会自动弹出设置窗口；填写 API 地址、模型名称和密钥并点击“测试连接并保存”后，系统会验证同步 Chat Completions 接口及 JSON 模式，只有测试成功才保存为当天配置。测试失败只显示安全的分类原因，不展示服务端响应正文。该配置由文档类型自动识别和后续业务语义抽取共同使用；切换页面、刷新浏览器、重启 `app.py`、更换文档或恢复历史结果均无需重复输入。已配置时密钥输入框显示固定掩码，不回显真实密钥，窗口同时明确显示“今日 API 已配置”。进入下一个自然日后旧配置自动失效并删除，设置窗口会再次提示填写。Windows 下落盘密钥使用当前 Windows 用户账户加密，配置位于忽略版本控制的 `data/.runtime/` 中，不会写入解析结果、模型输入或缓存。结构解析完成后，系统从固定文种枚举中选择一个类型。状态栏显示耗时、缓存命中、分类置信度和判断依据；完整分类结果保存在 `processing_info.classification`。选择具体文种时不调用分类模型。JSON 的 `processing_info.routing.page_routes` 给出逐页路由。前端不再显示解析可视化和敏感等级选择，后端保留原有等级默认值和资源字段。

快速模式需要 PyMuPDF；扫描页和图片还需要安装 `requirements-paddle.txt`。PP-OCRv5 mobile 模型首次使用会自动下载到 PaddleX 的模型缓存，下载与初始化耗时计入第一次处理。模型在同一应用进程内复用。

界面使用白底深蓝配色，顶部横向导航分为“文档上传”“结构化文本解析”“业务语义抽取”和“可视化展示”。在“文档上传”中统一配置大模型，选择文件、解析引擎、文档类别、业务阶段和缓存选项，点击“开始解析”后自动进入解析结果页。结构化文本解析页突出显示文档分类结果，并只展示恢复后的 Markdown；完整 `resource.json` 仍在后台生成，供历史恢复和后续语义抽取使用，但不在该页面显示或提供下载。业务语义抽取页采用与解析页一致的主从布局：页面标题右侧提供一键提取全部文档按钮，左侧保留本批文档列表和每篇文档的实时提取状态，右侧只展示当前选中文档的纵向统一字段、原文证据、单篇提取按钮及下载入口；切换文档会恢复已有结果，不显示整批横向宽表。一键提取会跳过已完成文档，隔离单篇失败，并让全部文档及其内部片段共同遵守最多 4 个模型请求的并发上限。批量任务每完成一篇就立即刷新左侧状态；已完成文档可以在其他文档仍在提取时打开查看，且不会阻塞后台任务。该页下载当前文档最终 `document-resource.json` 关键数据增强包；最终可视化页固定展示一份文档一行的业务语义汇总表，并按文档列出第三阶段 `semantic.json`（部分结果为 `semantic.partial.json`）下载入口，已完成几份文档就提供几份 JSON。下载文件名与原文档同步，例如 `飞行手册_业务语义.json`，部分结果使用 `飞行手册_业务语义_部分结果.json`。API 需支持 Chat Completions、`response_format: {"type":"json_object"}`。地址示例为 `https://your-provider.example/v1`，也接受完整 `/chat/completions` 地址。外部地址必须使用 HTTPS，本地回环服务可使用 HTTP。

上传页下方提供“历史文档（本地上传）”，每页 5 条，可刷新并恢复已有解析及完整语义结果，无需重复解析。记录来自本机 `data/runs/`，重启后仍可查看；只展示已生成资源 JSON 的记录。确认移除仅在 `data/history-hidden.json` 中隐藏记录，不删除原始文件、结果或缓存。API 密钥不随历史记录保存，但当前 `app.py` 进程内已经配置的密钥会继续复用。当前原型为本机共享历史，不提供按用户隔离。

密钥不写入资源包、缓存、历史记录、日志或长期浏览器存储，只保存在当前应用进程内存中。文档正文将发送到所填 API；内部/机密资料必须先获得必要批准。API 失败不会删除结构解析结果。手动指定文档类型时，没有凭证仍可完成结构解析；自动分类和业务语义抽取需要已配置密钥。

前端默认预填 DeepSeek 调用地址 `https://api.deepseek.com` 和当前官方示例模型 `deepseek-flash`，两项仍可编辑。`platform.deepseek.com` 是平台网站，不应作为聊天 API 地址。密钥始终默认留空，发送授权也不自动勾选。

## 命令行运行

```powershell
python -m document_and_text_data_resource_construction_system.cli "..\layoutlmv3-english-maintenance-form.png" --engine auto
```

轻量模式可先使用 TXT 或 DOCX 验证：

```powershell
python -m document_and_text_data_resource_construction_system.cli ".\samples\maintenance_request.txt" --engine native --category 其他
```

命令行自动识别使用环境变量传递密钥，避免密钥出现在命令历史中：

```powershell
$env:DOCUMENT_TEXT_DATA_RESOURCE_MODEL_API_KEY = "your-key"
python -m document_and_text_data_resource_construction_system.cli ".\samples\maintenance_request.txt" --engine native --category auto
```

可通过 `DOCUMENT_TEXT_DATA_RESOURCE_MODEL_BASE_URL` 和 `DOCUMENT_TEXT_DATA_RESOURCE_MODEL_NAME` 修改默认分类接口和模型。

## 输出目录

每次处理都会在 `data/runs/<运行编号>/` 下生成：

```text
original/                 原始文件副本
visuals/                  PP-StructureV3 可视化结果
resource.json             完整数据资源包
document.md               恢复或生成的 Markdown
semantic.json             内部大模型业务语义和图谱结果
semantic.partial.json     批次失败时的部分成功结果，明确标为 partial
document-resource.json    最终关键数据增强 JSON
document-resource.partial.json  批次失败时可下载的部分增强结果
semantic_batches/         成功批次和自动拆分计划的本机检查点
```

`resource.json` 是核心成果，包含：

- 文件哈希、来源、业务阶段和密级；
- 页面与版面区块；
- 实体、属性和关系；
- 原文证据位置；
- 质量问题和人工复核状态；
- 解析器、抽取器及其版本。
- 大模型文档类型、置信度、判断依据、证据短语和复核状态。

`document-resource.json` 是面向交付和下游系统的最终成果。它引用同目录的
`document.md`，并在 `document_enrichment.enriched_contents[]` 中按“关键原文
`original_content` → 对应语义增强 `semantic_enrichment`”组织内容。增强结果包含
摘要、业务含义、关键事实、关键词和业务记录；原始值与标准化值同时保留。最终文件
不包含图谱 `nodes`、`edges`，也不包含 `bbox`、`x0`、`y0` 等版面坐标。

自动文档类型严格限定为：需求规范、设计说明、接口控制文件、评审纪要、更改申请、符合性计划、分析报告、试验报告、批准文件、工艺文件、工作指令、检验记录、偏离单、不合格品报告、试验大纲、任务书、记录单、测试报告、问题闭环材料、AFM、FCOM、QRH、MEL、CDL、运行通告、技术记录本、MPD、AMM、工作单卡、维修记录、工具材料清单、故障报告、FIM/TSM、WDM、SRM、CMM、IPC、AD、SB、SL、可靠性报告、事件报告、风险评估和其他。无法可靠判断时返回“其他”；API 失败或输出不符合枚举时明确报错，不回退到关键词分类。

解析缓存独立位于 `data/cache/<缓存键>/`。只缓存解析中间结果，不缓存业务阶段、密级等用户选择，也不缓存模型凭证。修改业务参数或重新进行大模型抽取时，无需重跑 PDF 解析。失效/损坏缓存自动重建，空结果和解析失败不写入缓存；“忽略缓存”可强制重新解析。已有历史运行保留，不会自动迁移为新缓存。

原始文件、正文、解析缓存及语义结果都存放在本机磁盘，未提供加密或自动保留期管理，请按数据敏感等级管理这些目录。生产部署前还需核查第三方依赖许可。

## 商飞业务语义与最终增强 JSON

业务语义阶段从当前运行目录实际保存的 `resource.json` 读取输入，根据其中已经确定的中文文档类型映射典型场景，不重新分类。当前场景的字段枚举直接构成固定图谱节点；模型不能创建、删除或重命名节点，只能为节点填充值并在固定节点之间建立受控关系。

`semantic.json` 使用 3.0 图谱结构，包含 `document_type`、`scenario`、`business_stage`、`nodes`、`edges` 和批次摘要。八类典型场景及字段枚举定义在 `src/document_and_text_data_resource_construction_system/semantic_taxonomy.py`，输出 Schema、关系类型和证据校验定义在 `src/document_and_text_data_resource_construction_system/semantic.py`。旧版 2.x 结果不再转换或展示，需要重新执行语义抽取。

`semantic.json` 继续承担严格证据校验和页面图谱展示，但不再作为用户下载的最终
JSON。语义抽取完成后，系统将其与 `document.md`、文档身份、业务上下文和质量信息
转换为固定 1.0 结构的 `document-resource.json`。历史中的 3.0 语义结果在恢复时会
自动补生成最终增强文件。

- `nodes[]` 与当前典型场景的字段枚举一一对应，节点携带原字段类别用于着色，但页面不再按一级、二级折叠展示。
- `nodes[].values[]` 保存一个或多个原文值，并分别记录 `evidence_block_ids` 和 `confidence`；原文未出现的节点保留空数组，前端显示“无”。
- 三列及以上表格中的字段值还保存 `record_id` 和 `source_location`。同一原表数据行的值共享 `record_id`，禁止根据数组下标猜测对应关系。
- `edges[]` 只能连接固定枚举节点，关系类型来自受控枚举。“同一记录”不由模型输出，系统会根据字段值共享的 `record_id` 确定性生成对应关系边；前端将相同字段之间的这些边显示为“表格同行关联（N条）”，详情中列出逐行对应值。
- 图谱会把起点、关系类型和终点均相同的重复关系合并为一条可视连线，例如“验证（5条）”，并汇总去重后的原文证据。
- 业务语义页和最终可视化页复用本地打包的 Cytoscape.js 图谱组件；最终可视化页同时展示完整 `document-resource.json`，点击节点或边可查看详情和原文证据。

每个非空字段值和关系必须引用有效的原文区块编号，供关联 `resource.json.blocks` 查看页码和坐标。表格记录还要通过真实行列范围校验。JSON 校验不等于业务正确性，结果始终标为 `pending_review`。超长内容会完整分批处理，不截断尾部；同一记录和值的跨批证据会合并，不推断没有原文支持的跨批关系。

### 大模型输入与长度处理

- 页面执行抽取时读取第一步落盘的完整 `resource.json`，但完整资源只留在本地用于证据校验、历史恢复和最终文件生成。发送给大模型的是固定白名单构造的 `semantic-input/1.0` 精简输入包，只包含文档编号、文件名、已确定文种、业务阶段、程序统计的区块/章节/表格数、区块来源索引，以及带 `block_id` 来源标记的单份 Markdown 正文。不会发送原始文件、图片内容、坐标、解析器与缓存信息、分类理由、质量内部字段、规则实体关系、旧语义结果或 API 密钥。
- Markdown 是发送正文的唯一表示。`blocks[].text`、完整 `markdown` 和 `attributes.cells` 不再作为三份重复内容同时发送；表格继续以 Markdown 表格形式出现，完整单元格和版面信息保留在本地。模型通过每段前的来源标记引用真实 `block_id`，程序再用完整资源校验证据和表格位置。
- 精简输入序列化后不超过约 30000 字符时单次发送；更大资源按章节和区块分批，正文预算约 7000 字符。分批阈值按真实模型输入计算，不再受本地坐标、运行信息或重复表格单元格影响。
- 顶层语义批次最多使用两路并发请求，每路使用独立 HTTP 客户端；单批发生截断后的递归拆分仍在所属线程内串行执行。最终结果按原始批次顺序合并，部分失败时保留其他并发批次的成功检查点。
- 超大文本区块优先在换行处分片，保留原区块编号与原文字符范围；超大表格按数据行分片、重复表头并记录原行范围，不在 JSON 字符串中间硬切。单个过大的表格行保持完整；达到最小结构粒度仍截断时明确失败。
- 默认输出额度为 8192 tokens。官方 DeepSeek 地址的请求显式设置 `thinking: {"type":"disabled"}`，避免默认思考过程消耗抽取时间和输出预算；其他兼容服务不附加该专有参数。参见 [DeepSeek 思考模式文档](https://api-docs.deepseek.com/guides/thinking_mode/)。
- 收到 `finish_reason="length"` 时不接受截断 JSON，而是将当前资源拆为两批，最多递归拆分 4 层；界面显示拆分进度。Schema 或证据校验失败时直接将该批标记为失败，不再调用模型修复或因校验失败自动拆小；错误提示不包含原始模型输出或业务属性值。JSON 解析和本地 Schema/证据检查仍保留，它们不产生额外模型请求。
- 同一次运行中，每个通过校验的批次立即写入 `semantic_batches/`，检查点键包含输入资源、提示词/Schema、接口地址、模型与输出配置，不包含密钥。再次点击抽取复用成功批次和拆分计划；模型/配置变化或检查点损坏会重新处理相关批次。更换文件重新开始第一步属于新的运行，不共享这些语义检查点。
- 全部批次完成才写入 `semantic.json`，其 `completion_status` 为 `complete`。中途失败时显示并提供 `semantic.partial.json`，明确标为 `partial`，不覆盖原有完整结果或第一步结构化文本。检查点与部分结果同样含文档业务信息，请按本机数据保管要求管理。

## 性能验证与边界

目标是常规文档结构解析多数在 300 秒以内，大模型阶段单独运行，不计入结构解析目标。超过目标会提示，不会为满足时间而静默截断文档。

2026-09-16 本机 CPU 测试：此前耗时约 10 分钟的 9 页 PDF，改用 PyMuPDF 后正文中文正常，首次处理约 0.42 秒，缓存命中约 0.04 秒；输出 95 个区块、9 个候选表格。单张维修表单图片首次 mobile OCR 约 69 秒，包含首次模型下载。这些是个别样例实测，不代表所有文档性能或准确率。

同一样例的前 8 页转为扫描式 PDF 后，首次处理约 66 秒（模型文件已下载，进程重新初始化），输出 183 个区块、6 个对齐推断表格。扫描式样例由清晰电子文档生成，不代表真实低清晰度扫描件。

原生 PDF 表格依据几何结构检测；扫描表格根据 OCR 文本对齐推断，并以 `structure_source=ocr_alignment_heuristic` 和 `header_inferred=true` 标明，需检查表头与单元格。OCR 行保留坐标但不能保证复杂跨栏结构。DOCX/HTML 未进行排版，页码为占位值，应按区块顺序定位。暂不支持旧版 `.doc`、复杂合并表格和超长扫描件的性能保证。

## 现实边界

- 规则抽取是第一版可解释基线，不代表航空领域最终准确率。
- LayoutLMv3 基础权重不能零样本识别项目自定义字段；接入前需要领域标注和微调。
- PP-StructureV3 的 Markdown 不能直接视为高质量数据资源，仍需语义抽取、证据绑定和质量检查。
- 生产化还需增加身份鉴权、文档密级继承、任务队列、数据库、审计、模型版本治理及人工复核工作台。

## 测试

```powershell
python -m unittest discover -s tests -v
```
