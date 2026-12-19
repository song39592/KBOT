# PDF V2.5 自动化 Coze 兜底集成

2026-12-19 · 教师端、知识服务及 Note 证据入库

## 教师操作

1. 先按 [PDF 与 Notes V10 启动说明](../../README_Notes_PDF_V10.md) 配置本地模型和 PDF Bot。在仓库根目录运行 `./START_NOTES_WINDOWS.ps1 -PdfCoze`。教师端位于 <http://127.0.0.1:15000>。使用已有教师账号，在知识库上传原始 PDF。旧服务需要重启才能加载新代码。
2. 上传成功就可以使用原文。点击 **View extraction report** 打开进度页，也可以在知识库列表中点击文件旁的 **Extraction report**。页面每 3 秒刷新排队中或运行中的任务。
3. 报告中按状态筛选，展开 **Request history** 看每批的页码、布局、调用来源和消耗。**Download JSON** 导出当前快照。需要做整套测试时，等后台任务进入终态后再导出。
4. 出现 **Retry pending** 时先检查令牌、网络或额度，再点 **Retry unfinished requests**。超时请求可能已计费，教师确认后才重试。**Held for review** 表示结果未通过内容校验，重试按钮不会把它强制写入知识库。
5. 同一个文件重复上传会返回原文档的累计报告。旧版或关闭兜底时导入的 PDF，可在开启后重传相同原件，复用原片段并重建诊断。已完成文档不会因为修改了提示词而自动重跑。建议用独立测试知识库做版本比较。

不加 `-PdfCoze` 时保留本地公式、数字 OCR、标题处理及 Notes V10 设置，关闭外部识别。两种模式共用本机测试知识库，切换开关不会删除已写入的证据。本机启动脚本将课程回答设为本地摘录，PDF Bot 的开关与课程回答开关分开。审核和本地复核功能见 [V2.5.1 更新说明](pdf_v2_5_1.md)。

## 独立部署

知识服务沿用现有数据库，启动时自动创建 `pdf_jobs` 表。普通部署默认关闭外部识别，启用时需在知识服务的进程环境中设置以下选项。教师端只访问知识服务，不需要持有 PDF 令牌。

```dotenv
COZE_ENABLED=true
KBOT_PDF_COZE=on
KBOT_PDF_MATH=structure
KBOT_PDF_TITLE_LAYERS=on
KBOT_PDF_OCR=numeric
```

- 在项目根目录的私有 `.env.pdf` 或进程环境中配置 `COZE_PDF_BOT_ID`、`COZE_PDF_TOKEN`、`COZE_PDF_API_BASE`、`COZE_PDF_REVISION`。环境变量优先，避免在主配置中留下覆盖专用值的空串。模型或提示词变更时更新 revision。Bot 协议见 [提示词](../knowledge_service/pdf_coze_prompt.txt)。
- 图片数字识别需要 [本地 OCR 依赖](../requirements-pdf-ocr.txt)，并把 `KBOT_TESSDATA` 指向包含 `eng.traineddata` 的目录。缺失依赖时可能只提取文字层，需检查服务日志。
- `KBOT_PDF_CACHE_DIR` 默认位于知识服务数据目录的 `pdf_receipts`。如需复用已有回执，启动前设置为原缓存目录。缓存含转录内容，需和课件一起保护。删除文档会删除其报告，独立回执会保留以便复用。
- 只向配置好的 Coze 服务发送符合条件的区域 PNG 及布局、区域 ID 和类型。文件名、整份 PDF、学生问题、本地锚点和令牌都不放进 Bot 提示词。区域像素本身可能包含课件原文。

## 从上传到入库

1. [教师端](../teacher_app/app.py) 的 `POST /knowledge/upload` 通过 [知识客户端](../common/knowledge_client.py) 调用 `POST /api/admin/documents`。上传和报告接口沿用教师登录与知识服务管理鉴权。
2. [文档解析器](../knowledge_service/document_parser.py) 返回带页码的正文、版面块和区域诊断。[知识库](../knowledge_service/repository.py) 在同一事务内保存本地页、片段和初始报告。提交之后才将识别交给 [后台任务](../knowledge_service/pdf_jobs.py)，每个服务进程使用一个工作线程。
3. [兜底模块](../knowledge_service/pdf_fallback.py) 读取本地无法可靠还原的公式、数字或单位冲突、含 1 至 3 处内部缺字且有足够英文上下文的 OCR 行。保留原始页码与坐标。缺少本地锚点的任意图片、图表语义、整页扫描件不在全自动识别范围。整份文件没有可用本地片段时，上传仍可能被解析器拒绝。
4. [裁图](../knowledge_service/pdf_crop.py) 恢复公式边缘，避开切断笔画的边界。[过滤](../knowledge_service/pdf_image_filter.py) 以同类区域去白边后的尺寸与精确像素摘要认定重复，近似图不合并。同图在不同页出现时只需识别一次，每个来源仍独立核对。空白、越界、过大或带裁切警告的区域不上传。
5. [拼接器](../knowledge_service/pdf_review.py) 依据下表选择可用的最大组数。在布局允许时优先减少调用次数，同次数优先四拼，再比较面积。尺寸指实际裁图像素，不能用源 PDF 页尺寸代替。

| 布局 | 单块最长边 | 单块面积 | 额外条件 |
|---|---:|---:|---|
| 四拼 2×2 | ≤ 800 px | ≤ 160,000 px² | 凑齐 4 块，画布 ≤ 640,000 px² |
| 双拼，上下或左右 | ≤ 1,200 px | ≤ 400,000 px² | 凑齐 2 块，画布 ≤ 960,000 px² |
| 单图 | 超过双拼限制、结构复杂或未能配组 | 每批 ≤ 1,600,000 px² | 满足安全裁图和 PNG 大小限制 |

拼图采用 16 px 间隔，最长边 ≤ 1,600 px，额外空白不超过各原图总面积的 35%。图片不缩小。连写多步、重音行、矩阵括号、多行等号、多个分式或字符过多可强制单图。单个区域面积最多占页的 35%，每批 PNG 总量上限为 4,000,000 字节。这些是项目设定的阈值，无法据此精确推算 Token。

## 验证、缓存和重试

- [Coze 客户端](../knowledge_service/pdf_coze.py) 校验完整事件、唯一 JSON 字段、区域 ID 集合、状态、长度和基本语法。缺项、重复 ID 或非法回包整批记为待重试。`uncertain` 和 `unreadable` 留档，不入库。
- 对 `ok` 继续核对。公式检查可用命令、括号、分式参数、原 PDF 字符及运算符数量、普通行次序、分数线上下两侧的字符次序和明显不成立的上下标。数字、单位需与本地候选一致，合计冲突暂缓。文字只补全锚点之间的短缺口。校验是保守的筛选，不能证明数学等价或完全正确，复杂排版可能被误拦。
- 通过校验后，仅在原页追加带 `[MATH]` 或 `[OCR]` 的独立片段。同页已存在的原文行不重复加入。片段、页文本、数量和报告一起提交，原有片段 ID、题对和事实不改写。Note 下一次查询可读到新片段，是否作为答案引用仍由 Note 决定。
- 缓存键由官方接口地址、Bot、revision、布局指令和实际 PNG 内容组成。命中时再次校验。拼图邻居或布局改变可能无法复用原批次。缓存与重复文件检查是两层独立机制。
- 每批保存状态。网络或服务错误会停止后续外发，把未完成区域列入待重试，先前可用结果仍可提交。教师重试时跳过成功批次。进程重启会恢复尚未开始的排队任务。运行中断且 15 分钟没有更新时，报告会标为中断。磁盘上只有 `pending` 的请求可能已经收费，系统不会自动清除或重发，需先核对回执和平台记录。

## 报告与统计口径

教师页面为 `GET /knowledge/report/<document_id>`。教师 JSON 接口为 `GET /knowledge/extraction/<document_id>`，重试为同路径追加 `/retry` 的 POST，请求体为 `{"retry":true}`。对应的 [知识服务接口](../knowledge_service/app.py) 为 `/api/admin/documents/<document_id>/extraction` 和其 `/retry`。

| 字段 | 解释 |
|---|---|
| calls / completed / uploads | 实际发起的聊天、完成且协议通过的聊天、尝试上传的批次。文件上传失败且未进入聊天时不计聊天 |
| tokens / input_tokens / output_tokens | 只累计新聊天回执报告的用量。missing_usage 单列缺失回执的聊天，不能用已知合计推断上限 |
| cached / duplicates / filtered | 批次缓存命中数、文件内完全重复区域数、被过滤区域数 |
| recognized / attempted / success_rate | 按区域最新记录计算。分母为已进入聊天或具有相应缓存回执的去重区域，分子为返回 ok 的区域。无分母显示空值 |
| validated / held / retry | 本地校验通过、暂缓入库、待重试的区域数。通过数可包含复用后在不同页分别核验的区域 |
| added / existing / chunks | 新增片段数、已存在的内容数、文档当前总片段数 |
| items / batches | 每个区域的坐标、页码、校验结果或原因，以及每批布局、阶段和用量。批次 ids 使用区域数组的零基下标 |

`complete` 只代表任务已结束，仍需检查暂缓与过滤数量。识别率、转录准确率和 Note 答题准确率要分别评估。回归用例见 [自动化测试](../tests/test_pdf_fallback.py)。
