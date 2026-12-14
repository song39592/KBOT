# Notes V9 · 从问题定位课件页

2026-12-14 · Retrieval lab 构建 `2436d82514` · [V8 设计与历史成绩](README_Notes_RetrievalV8.md) · [181 题逐题对照](../outputs/Notes_V9_Compare.md)

**在既有三套测试上，页码集合完全匹配从 84/150 提高到 111/150，提升 18 个百分点。** 其中 7 题本来就应留空。只看 143 道有目标页的题，从 77 题提高到 104 题。27 题改变了页码集合，均从错误变为完全匹配。这是开发集上的结果。

## 学生端接入

普通学生登录后使用 Ask Notes，`POST /api/notes/ask` 默认通过知识服务的 `POST /api/notes/evidence` 获取 V9 页码和摘录。知识服务沿用读取密钥校验。Windows 本地实验模式直接调用同一套[检索逻辑](HKU_CoLearning_KBot_Formal_v8.0.13/student_app/notes_retrieval.py)。两条路径都沿用学生端的历史记录、反馈和原文链接。

- 学生端响应的 `retrieval_strategy` 和界面 Course coverage 显示实际检索版本。旧知识服务不支持新接口或本地模型不可用时，系统尝试 V4 并标明 `V4-fallback`。V9 没找到证据时保留原有的澄清或缺少材料提示。
- 启用 Coze 时，只向模型提供选定的引用。生成失败、漏引或编号越界时，保留 V9 本地回答和页码。检索版本与回答来源分别显示。
- 部署时先在仓库根目录运行 `git lfs pull`，确保本地有完整的 BGE 模型。在已配置环境变量的 Compose 环境中运行 `docker compose up -d --build knowledge student`，同时更新知识服务和学生端。Windows 本地实验可运行 `.\START_NOTES_WINDOWS.ps1`。已有独立 Python 服务需在知识服务环境中补装 `pip install -r requirements-notes-lab.txt` 并重启两个服务。
- 本地验收使用登录后的学生接口、独立知识服务和本地 BGE，关闭在线生成。150 道主测试、10 道专项和 21 道改写共 181 道均使用 V9，引用页、回答与证据状态逐题复现 V9 实验结果，并核对历史记录。主测试页码集合完全匹配 111/150。在线生成的异常处理和引用校验由[集成测试](HKU_CoLearning_KBot_Formal_v8.0.13/tests/test_notes_student_v9.py)模拟验证。下文记录实验阶段的数据，`../outputs` 中的题集和结果保存在本地，未随代码发布。

## V4 到 V8 的代码审查

| 优先级 | 观察与影响 | 本次处理 |
|---|---|---|
| 高 | [V3 基础分](HKU_CoLearning_KBot_Formal_v8.0.13/common/notes_evidence.py#L154) 已含排名奖励，[V6 重排](HKU_CoLearning_KBot_Formal_v8.0.13/student_app/notes_rerank.py#L33) 又给一次。合计为 0.515 / √排名。第一块相对第八块仅凭位置就高约 0.333 分。第 8 章第 34 题的 many-to-many 原文在第 87 页，段落余弦 0.779，仍输给首位第 90 页的 0.716。 | 保留 V6 到 V8 的打分以便对照。V9 在正文有明确复合词、动作或计算步骤时复核选择。位置奖励是风险因素，未单独消融，不能把全部错例归因于它。 |
| 高 | [V8 的例题核对](HKU_CoLearning_KBot_Formal_v8.0.13/student_app/notes_routes.py#L251) 主要覆盖双编号和可拆问题。单个例题可能用别题的答案，TS03 甚至引用了另一个模型的系数。题号在题头、答案在同页另一块时，单纯比较段落很容易出错。 | 单题号也可从同章核对唯一的题头和答案，检查词汇、符号和缩写。数学题还检查计算位置、重复的小题及数字序列。 |
| 高 | [V8 原候选配对](HKU_CoLearning_KBot_Formal_v8.0.13/student_app/notes_pairs.py) 要求不同页，独立路线又倾向保留已有引用。两个需求可由同一页回答时容易多引，首选页错误时则很难纠正。第 8 章第 26 题中 it 失去指代，第二路选中了只谈模型复杂度的第 12 页。 | V9 检查明确比较句、两步操作、代词指代和各自正文。第 26 题改为 66、68 页，Q27 只保留同时比较两种方法的第 22 页。 |
| 中 | [V7](README_Notes_RetrievalV7.md) 全章检索能覆盖所有目标页，但第 4 章只对 16/50。V8 在分支回退时仍把分支候选计入召回，扩大候选集可能掩盖选页问题。 | 分开统计候选、引用、完全匹配。在原始 V8-E 候选已经齐全的题中新增 24 次命中，其余 3 次需要补回缺页。 |
| 中 | 接入前，[普通 Ask Notes](HKU_CoLearning_KBot_Formal_v8.0.13/student_app/blueprints/notes.py) 走 V4 的共用检索，可由 Coze 作答。实验版使用本地选段，两者可能产生不同页码。 | 实验阶段先增加 V9 和双组对比，完成复测后将学生端默认检索切换到 V9。 |

## 实现范围

[notes_pages.py](HKU_CoLearning_KBot_Formal_v8.0.13/student_app/notes_pages.py) 接收有效问题、当前章节块和已有检索记录。测试编号、类别、标准答案与标准页不传给选页逻辑。复用 V8-E 的 BGE 余弦、BM25 和分支结果，无额外模型推理。只有明确线索才回查已有章节文本。未修改 PDF 解析、分块、原知识库、原题集和原有实验分组。

- 对可定位的编号、复合词和计算步骤检查正文。序列题核对原始数字顺序和重复题干，匹配相邻小题时要求题目与解答有明确联系。多解或冲突时优先保留旧结果。
- 对 and then、带代词的追问和选项型追问，要求第二页提供新内容或同时支撑主语及限定。对于明显的比较和多个独立请求，保留双页证据。当两页均来自原选段、未识别出明确双请求，主段余弦至少 0.60 且比次段高至少 0.03 时，可以去掉弱次页。该阈值来自开发集，仍可能误删。
- [合并引用](HKU_CoLearning_KBot_Formal_v8.0.13/student_app/notes_routes.py#L207) 时追加缺少的块，保留原候选顺序和编号。新摘录须能在对应的 850 字符引用中定位。无引用、需澄清的情况不强行补页。改选后的答案标为 partial。记录中的 before_review 是 V8-E 引用，original 是分解前的 V6-B 引用。导出表 Route summary 的得失以 V6-B 为基准，下表按同题 V8-E 与 V9 比较。

## 复测结果

页码去重后按集合计分，少引和多引都扣分。候选召回、引用召回和引用精确率仅对有目标页的题逐题平均。未引页的有页题记零。跨页题必须恰好引齐。

| 测试集 | 完全匹配 V8-E → V9 | 跨页完全匹配 | 候选召回 | 引用召回 | 引用精确率 |
|---|---:|---:|---:|---:|---:|
| ELEC4545 第 4 章 | 25 → 31 / 50 | 5 → 5 / 10 | 73.33% → 77.78% | 51.11% → 60.00% | 50.00% → 61.11% |
| ELEC4545 第 8 章 | 16 → 32 / 50 | 0 → 4 / 7 | 72.00% → 73.00% | 44.00% → 67.00% | 42.00% → 67.00% |
| ELEC6081 | 43 → 48 / 50 | 5 → 5 / 5 | 97.92% → 97.92% | 93.75% → 95.83% | 89.58% → 95.83% |
| 合计 | 84 → 111 / 150 | 10 → 14 / 22 | 81.12% → 82.87% | 62.94% → 74.48% | 60.49% → 74.83% |

**专项回归。** ELEC6081 上下文两组均为 7/8。C08 仍把 periodogram 定义指到第 20 页，目标为第 15 页。ELEC6008 两种 Bayes 问法均为 2/2。主测试与专项共 320 条记录，见[原始记录](../outputs/Notes_V9_Pages.json.gz)。

**改写检查。** 代码固定后，另写第 8 章 19 道同义改写，保留原知识点和目标页，增加 2 道卷积计算位置题。V8-E 为 7/21，V9 为 13/21，跨页均为 1/4。例如第二和第三个输出都改为第 93 页。P17 和 P26 更换问法后仍漏页。这组题与开发题共享课件，选题也偏向已知难点，未经过独立教师审核。[补充题集](../outputs/ELEC4545_Ch8_V9_Rephrased.json) · [原始记录](../outputs/Notes_V9_Rephrased.json.gz)

## 剩余问题和建议

主测试剩余 39 道未完全匹配。17 道在记录的合并检索池里就缺页，9 道在池里有目标页但最终候选没找齐，12 道候选齐全但漏引或错引，1 道多引。下一轮可优先比较独立的正文检索与现有标题加正文检索，冻结选页规则，观察这 26 道候选缺页题，同时检查已有正确题是否退步。

- 第 8 章第 23 题和 P23 仍错引第 63 页，参数 epsilon 为 0.01，标准页 58 对应 0.05。当前正文缺少能把这两个数值明确关联到例题号的标记。保留该错误，未按页序猜测。第 4 章 TS43 的 51 和 52 页只有相同标题，也无法可靠区分。
- 页码正确的摘录仍可能缺内容。例如第 8 章第 16 题只摘到管道外的点，第 31 题只摘到循环网络一侧。第 33 题摘录说的是学习序列数据，摘录内未明写 RNN。以上分数衡量页码定位，不代表回答完整率。
- 规则偏向英文课件。单独的计算步骤、标题或相邻页结构仍可能误导定位。第 4 章跨页题并未改善。建议保留 V8-E 作为对照，在新课程上做一次冻结版本的盲测。

## 如何复现

1. 本机可用项目根目录的 Start-NotesLab.ps1 启动新进程。进入 Notes → Retrieval lab → Import test dataset，选择 **Compare V8-E + V9 · 2 groups** 或单独 V9。保持权重 0.5、深度 20，每次使用新标签。面板要求已上传同名课件。第 8 章这次只放入临时快照。
2. 也可在应用目录使用 [notes_page_eval.py](HKU_CoLearning_KBot_Formal_v8.0.13/scripts/notes_page_eval.py)。下例假定 Python 环境已装好项目和本地 Notes 依赖。脚本以只读方式打开原知识库，用 SQLite backup 复制到临时目录，调用真实 Flask 批量导入接口。输出路径需使用新文件名。

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:OMP_NUM_THREADS = "4"
$env:MKL_NUM_THREADS = "4"
$sets = @(
  "../../outputs/ELEC4545_Ch4_Notes_50.json"
  "../../outputs/ELEC4545_Ch8_20261214/ELEC4545_Ch8_Notes_50.json"
  "../../outputs/ELEC6081_Notes_50.json"
  "../../outputs/ELEC6081_V4_Context.json"
  "../../outputs/ELEC6008_V8_Paraphrases.json"
)
$chapter = "$HOME/Desktop/ELEC4545/notes/Chapter 8- Machine Learning for Time Series.pdf"
python scripts/notes_page_eval.py @sets --add $chapter --strategy pages --output ../../outputs/notes-recheck.json.gz
```

3. 使用本地 bge-base-en-v1.5，未调用 Coze。首先用原构建 `d059e95e5d` 复现历史 150 题的候选页顺序、引用页和状态，随后核对新构建 V8-E 的 160 题输出与原构建一致。双组检查了题干和标注一致性、原候选块顺序、原文与引用编号的对齐。Notes 及 knowledge_chroma 测试共 109 项通过，包括[新增测试](HKU_CoLearning_KBot_Formal_v8.0.13/tests/test_notes_v9.py)。前端脚本通过 Node 语法检查，未做浏览器点选验收。
