# PDF V2.5.1 与 Notes V10

本次更新把教师端 PDF 上传、公式和图片识别、分级复核及学生端按页检索放在同一版本里。学生端默认选用 V10，保留 V9 和 V4 降级路径。PDF 自动外发需要单独启用。新版本不要求人工逐页审核。

如需比较 V10 与 V11 的跨页选证、语义重排和公式排序，可在 Notes Lab 选择 **Compare V10 + V11**。实验入口与学生端配置见 [Notes V11 说明](HKU_CoLearning_KBot_Formal_v8.0.13/docs/notes_v11.md)。

## 首次部署或更新模型

安装 Git LFS，切换到包含 V10 的分支，在仓库根目录执行以下命令。BGE 负责召回候选内容，MiniLM 负责按问题对候选页重新排序。两份权重都由 Git LFS 管理，正常部署无需再从 Hugging Face 下载模型。

```powershell
git lfs install
git lfs pull
git lfs ls-files
```

确认两个 `model.safetensors` 前均显示 `*`。若显示 `-`，本地仍是指针文件，请先完成拉取再构建 Docker 镜像。MiniLM 权重为 90,870,598 字节，[模型来源和许可证](HKU_CoLearning_KBot_Formal_v8.0.13/models/ms-marco-MiniLM-L-6-v2/README.md) 随仓库提供。

## Windows 本地启动

仓库根目录下的 [START_NOTES_WINDOWS.ps1](START_NOTES_WINDOWS.ps1) 使用 Python 3.11 和仓库内的虚拟环境。启动时离线核对 MiniLM 六个文件的 SHA-256 校验值。校验未通过会提示原因，服务仍可启动，相关请求可能降级到 V9。

```powershell
.\START_NOTES_WINDOWS.ps1
```

如需本地图片 OCR，准备 Tesseract 的 eng.traineddata，给 `-Tessdata` 传入其所在目录。启动脚本会检查本地 OCR 依赖。Coze 识别使用应用目录 `HKU_CoLearning_KBot_Formal_v8.0.13` 下私有的 `.env.pdf`，配置 `COZE_PDF_API_BASE`、`COZE_PDF_BOT_ID`、`COZE_PDF_TOKEN` 及 `COZE_PDF_REVISION`。服务进程已设置的变量优先于文件值。不要将令牌、真实课件、回执或知识库加入提交。确认允许向 Bot 发送疑难区域后运行以下命令，替换示例路径。

```powershell
.\START_NOTES_WINDOWS.ps1 -PdfCoze -Tessdata "C:\path\to\tessdata"
```

本地入口为 [教师端](http://127.0.0.1:15000)、[学生端](http://127.0.0.1:18000) 和 [知识服务状态](http://127.0.0.1:15100/health)。教师上传 PDF 后可直接使用本地片段。查看提取报告可以跟踪后台任务和新增片段。复查旧版暂缓项可用 **Recheck locally**，只读原回执。**Retry unfinished requests** 可能再次产生费用。

## 服务部署

- 在应用目录安装 `requirements.txt` 和 `requirements-notes-lab.txt`，按需安装 `requirements-pdf-ocr.txt`。使用 `python scripts/prepare_notes_v10.py` 离线校验 MiniLM。BGE 与 MiniLM 应位于相邻的 `models/bge-base-en-v1.5` 和 `models/ms-marco-MiniLM-L-6-v2` 目录。自定义 BGE 路径时，给校验脚本传入 `--directory` 指向相邻的 MiniLM 目录。
- 如果 Git LFS 暂时无法拉取 MiniLM，可显式执行 `python scripts/prepare_notes_v10.py --download`，或在 Windows 启动时加 `-PrepareV10`。这会从 Hugging Face 的固定版本补齐缺失文件或替换对应指针，下载通过校验后才写入。BGE 仍需单独通过 Git LFS 拉取。
- Docker 部署需要在构建镜像前完成上述两个模型的准备。现有知识服务镜像安装了 Notes 依赖，使用数值 OCR 时还需在知识服务镜像安装可选 OCR 依赖和语言数据。私有配置文件不打入镜像，向知识服务单独注入 PDF Bot 配置和开关。使用持久化的知识服务数据目录以保留报告和回执。
- 学生服务使用 `KBOT_NOTES_STRATEGY=V10`，可显式设为 `V9`。知识服务使用 `KBOT_PDF_MATH=structure`、`KBOT_PDF_TITLE_LAYERS=on`，启用数字 OCR 时设置 `KBOT_PDF_OCR=numeric` 和 `KBOT_TESSDATA`。配置 PDF Bot 后设置 `COZE_ENABLED=true` 和 `KBOT_PDF_COZE=on` 才会发起外部识别。变更提示词或模型后更新 `COZE_PDF_REVISION`。
- 升级时同步更新知识服务、教师端及学生端。原有 SQLite 知识库启动时会补建任务表，旧文档可通过重传相同 PDF 创建提取报告。保留原片段编号和既有引用。

## 验证重点

V10 依据文档、章节和页码聚合正文、OCR 及公式。先处理有明确例题编号、结果类型或互补证据的问题，再按需使用 BGE 和 MiniLM 评分。不要仅凭分数给缺少原文证据的问题补答案。部分模型不可用时会降级，检查学生接口 `/api/notes/ask` 的 `retrieval_strategy` 可以确认实际使用了哪一版。启用实验室的账号可以使用 **Compare V9 + V10** 做同题对照。

在应用目录使用安装了 pytest 的项目环境执行以下离线回归。跨模块测试会模拟 Coze 回包，核对学生答案实际引用的片段编号和页码。

```powershell
python -m pytest -q tests/test_pdf_fallback.py tests/test_notes_v10.py tests/test_notes_model.py tests/test_notes_student_v9.py tests/test_notes_server_lab.py
```

详见 [PDF 提取及统计](HKU_CoLearning_KBot_Formal_v8.0.13/docs/pdf_v2_5.md)、[分级复核](HKU_CoLearning_KBot_Formal_v8.0.13/docs/pdf_v2_5_1.md) 和 [V10 联调用例](HKU_CoLearning_KBot_Formal_v8.0.13/tests/test_notes_v10.py)。
