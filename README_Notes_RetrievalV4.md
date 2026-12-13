# Notes V4 实验报告 · Knowledge point 辅助检索

2026-12-12　基线 [V3 证据质量与多概念覆盖，含 V1、V2 记录](README_Notes_RetrievalV3.md)　·　实验标签 `ELEC6081_V4_Final`　·　代码指纹 `eb5af4ee53`

**结论**　沿用 V3 的证据筛选。学生填写的知识点可以帮助调整候选顺序，也能在有课件依据时补全省略的提问。ELEC6081 的 50 题里，引用页集合完全匹配从 44 题提高到 45 题。改对的是 Q10，另有 3 题的首个标准页排名提升。原来正确的引用集合没有退步。尚无证据表明常规问题在前八名之外找回了更多标准页。

[四版逐题对照](../outputs/ELEC6081_V1_V2_V3_V4_Final.xlsx) · [V4 单版](../outputs/ELEC6081_V4_Final.xlsx) · [50 题输入](../outputs/ELEC6081_Notes_50.json) · [8 题专项输入](../outputs/ELEC6081_V4_Context.json) · [专项结果](../outputs/ELEC6081_V4_Context.xlsx)

以上链接指向本机仓库旁的 outputs 目录。只复制仓库不会带走这些实验数据。文末保留了逐题页码，供独立阅读。

## 一、问题与设计选择

在 V3，章节限定课件范围，问题决定候选与证据，Knowledge point 主要用于记录。学生有时会把准确术语写在知识点里，正文只描述现象。例如 Q10 的正文问相邻频点相隔多远，只在知识点里出现 DFT spacing。反过来，班级里常见的 Classifier 这种分类标签太宽，也可能有人选错主题。直接把两栏拼接会把这些词和问题本身同等对待。

V4 先保留一份只用原问题的结果，再判断课件中的同一段文字是否能同时支持知识点和问题。普通问题保留原文。只有明确的指代或省略比较对象才尝试补全。规则不读取题号、标准答案或标准页。调整的是 Notes 调用层，不修改 PDF、索引、共享知识服务的检索公式、文档高亮或手动联网核对。

### 学生如何填写

- 选具体章节。跨章节的内容不会自动搜索。
- 知识点建议用课件里的短术语。例如 `DFT spacing`，比较题可用 `loss, risk`。只写 `Classifier` 也可提交，系统主要依赖正文。
- 正文尽量点明对象、条件、单位和想比较的方面。即使支持 `What is it?`，写出完整问题也更便于后续查看记录或手动联网核对。补全只用于本次本地问答，不会替换历史原问题。
- 若填写两个对象，配合 `How are they different?` 比笼统的 `Explain` 更容易触发比较逻辑。

## 二、识别与选择顺序

### 1. 共用入口与预处理

手动 Ask Notes、批量导入和 Replay 都经 `run_retrieval`。页面知识点仍为必填，最长 120 字符，问题 3 至 1000 字符。请求层将知识点转小写并合并空白，手动 API 缺省时会用问题作为知识点再校验。记录和实验键保留原问题。下文的“词”指经 V3 英文分词、去停用词、去所有格和简单复数处理后的词。匹配知识点时两侧先做 casefold，不要求词序连续。

始终以原问题在选定章节取最多 8 个文本块。保存顺序供比较，多个块可能来自同一页。每块取清洗后前 850 个字符，尝试去除长重复页眉。若知识点为空、只剩宽泛词、有效词超过 6 个或和问题相同，则跳过辅助。常规问题中，知识点词已被正文全部覆盖时也跳过。宽泛词表仅用于判断整个提示是否太泛，混合提示中的泛词仍参与全词匹配。

### 2. 省略主语与比较对象

- 单对象识别有限的英文短句，包括 What is it、What does this mean、How does it work、Explain that 等。用知识点替换代词，在同章节按知识点查最多 8 块。
- 比较题要求正文没有剩余实词并且含比较信号，如 different、difference、compare。按逗号、顿号、斜杠、and、vs 等切分，须恰好得到两个不同且各有具体词的词组。生成内部问题 `Compare A and B`。
- 比较题可临时取最多 16 块。先用 V3 选证据，优先保留被选块，再按原顺序填足最多 8 块并恢复相对顺序。随后再次用 V3 选段。每个词组的全部词都必须出现在某一条已选证据里，两个概念可以分属不同段。
- 条件不满足、补查失败或出现章节不符，返回澄清且不引用。不能只凭检索到一个概念就输出两个概念的比较。补全与澄清均在本地处理。对普通完整问题，原来的课件 AI 路径仍可用，AI 成功时自行选择引用，本地段落效用只作用于本地摘录路径。

### 3. 完整问题的候选重排

设问题词集合为 Q，知识点词集合为 H，原始候选里单块最多命中 B 个不同问题词。

1. 如果问题中有通过大写形式识别的专名且 H 与 Q 完全不相交，或问题有连字符复合词而知识点带来不同复合词，保留原结果。大小写启发式可能遗漏小写专名。
2. 被提升的块必须命中 H 全部词、问题里识别出的专名和至少一个 H 以外的问题词。问题命中数量至少为 `ceil(2B/3)`，并且交集非空时最低 1，交集为空时最低 2。无交集时还要求所有提示词与至少两个问题词出现在同一条项目符号内，降低同页不同条目偶然共现的影响。
3. 原八块中无符合项才追加一次同章节知识点检索，取最多 8 块。跳过已见块、跨章节块和不符合项，最多引入一块。按 chunk_id 去重，缺 ID 时用文档、页码和原文组合。主检索失败时返回服务错误，辅助检索不可用时普通问题沿用原结果。
4. 重新检查合并后的块。若命中数为 0 或超过 `max(2, floor(候选数/2))`，认为缺少区分力，撤回辅助。否则按下式降序排序，同分保持原顺序，最终最多 8 块。新增块排在原候选之后计算初始名次。
5. 候选分 `R = 1/√原排名 + 命中奖励`。单词命中加 0.30，两个及以上不同词加 0.75，其余加 0。多词时原第 8 名可得 1.104，足以超过未获奖的第 1 名。数值为开发集经验值，不表示概率。原词法、语义和检索相关分仍保留供诊断。

### 4. 证据选择与 V3 的关系

重排会改变 V3 的排名项 `0.23 / √新排名`。V3 基础分 S 的计算、0.26 最低门槛、目录与未解习题过滤、多概念增益和最多三段的限制保留。只有通过门槛、所在块得到提升资格且该段本身含全部知识点词，才额外加分。单词加 0.05，多词加 0.12。长块拆段后不能借相邻段的知识点加分。

`U = S + 知识点加分 + 0.07 × min(3, 新增问题词数) + 0.06 × 是否新增直接解释的术语`

每轮选 U 最大的段。后续段仍需达到 V3 的相对基础分及补充证据条件。基础分和效用随排序、覆盖状态而变。Excel 中被拒段的 Utility 可能在其他段已选之后计算，不能作为同一轮的首选分直接比较。

## 三、50 题实验

同一份 ELEC6081 光谱估计课件、同一批题目和本地 SQLite 词法索引。批量运行关闭 Coze 课件回答，未调用联网核对。四版 200 条记录逐题核对了案例键、标准页和题号。V4 的原问题候选页序列 50/50 与 V3 一致。代码指纹仅覆盖部分文件，索引无独立版本指纹。

| 版本与指纹 | Recall@8 | MRR@8 | 引用召回 | 引用精确率 | 引用页集合完全匹配 | 平均检索耗时 |
|---|---:|---:|---:|---:|---:|---:|
| V1 Baseline · 65202d579d | 97.92% | 89.84% | 85.42% | 36.81% | 2/50 | 58.30 ms |
| V2 Dynamic · 8055ea83c3 | 97.92% | 89.84% | 85.42% | 61.46% | 19/50 | 59.48 ms |
| V3 Final · 85ad79216f | 97.92% | 89.84% | 93.75% | 90.63% | 44/50 | 58.96 ms |
| V4 Final · eb5af4ee53 | 97.92% | 94.10% | 95.83% | 92.71% | 45/50 | 67.57 ms |

前四项是有标准页的 48 题逐题求平均。Recall@8 衡量标准页进入前八块的比例，MRR@8 计算首个标准页排名的倒数，未命中记零。引用召回和精确率分别以标准页数和实际引用页数为分母。完全匹配按去重页集合比较，忽略顺序，计入两道预期空引用的题。V4 有页题为 43/48 完全匹配，48 道均标为 partial，表明本地摘录没有确认完整作答。不能把 90% 报成答案正确率。

### 辅助触发与代价

| 最终决策 | 题数 | 现象 |
|---|---:|---|
| 已在问题中 | 26 | 不重复加权 |
| 宽泛、空或重复 | 2 | Q03 和 Q50，后者需澄清 |
| 保护专名或复合词 | 3 | 避免改变明确主题 |
| 无足够支持 | 11 | 触发额外查询，均退回原候选 |
| 有交叉证据 | 8 | Q04、05、10、14、25、39、42、48 |

5 题候选顺序改变，首个标准页排名提升 4 题，另 1 题 Q42 的首个标准页仍在第一位。仅 Q10 的引用集合改变。Q05 的引用顺序也有变化。原 50 题没有触发成功补全或补入新块。额外查询组 11 题平均 90.97 ms，其他 39 题平均 60.97 ms。全组比 V3 多 8.61 ms。单次本机测量包含服务通信和重排，不代表服务器并发延迟。辅助逻辑本身不新增模型调用，未测线上 token 费用。

### 改善案例 Q10

知识点 `DFT spacing`，问题 *I sample at 1 kHz and use a 250-point transform. How far apart are neighbouring spectral bins?*

- 标准第 10 页。V3 取到 13、31、18、9、30、12、27、10。第 13 页讲 DFT 定义，S = 0.555，首轮 U = 0.825。第 10 页有频点间距公式，但位列第 8，S = 0.306，最终引用第 13 页。
- V4 发现第 10 页有 DFT 和 spacing，同时包含 sample、point、transform。两栏无交集，但同一条目有足够问题词。R = 1/√8 + 0.75 ≈ 1.104，升至首位，S = 0.455，U = 0.455 + 0.12 + 0.21 = 0.785。第 13 页退到第 2 位，S = 0.488，首轮 U 约 0.758。第 10 页胜出且单独被引用。
- 内容抽查可见 `fs/N`。参考答案要求 1000 ÷ 250 = 4 Hz，实际摘录没有给出数值。此次解决了定位，计算仍需后续验证。

### 保持、失误和未解决的问题

| 题号 | 输入与依据 | 引用变化与复核 |
|---|---|---|
| Q03 | Signal representation，比较时域与频域特征 | 开发中曾把空间分布提到前面。将过泛提示排除后，V3、V4 均引用 4、3，保留两类特征 |
| Q04 | What do the two axes and colour represent in a time-frequency plot? | 标准 5，均引 5。第 2 升第 1，U 从 0.998 至 1.186。摘录明确列出时间、频率和颜色强度 |
| Q25 | Why is a spectrum less noisy when we average periodograms from separate, non-overlapping blocks? | 标准 21，均引 21。Bartlett 使第 3 升第 2，U 从 0.776 至 0.856。摘录含不重叠分段及方差约降至 1/L |
| Q01 | time-domain features，标准 3 | 两版均引 3、6。额外引用 6。知识点已在正文中 |
| Q05 | time-frequency representation，标准 5 | 16、5 变成 5、16。第 5 页已有完整坐标说明，U 从 0.727 升到 0.914，仍多引 16 |
| Q09 | DFT spacing，标准 10 | 均引 10、15。知识点已在问题中，未减少 15 |
| Q07 | How does the slide relate basis vectors to sinusoids in a periodic signal? | 标准 7 未进原候选池，均引 8，U 为 0.940。索引的第 7 页主要保留表格列名，补查 Fourier basis 仍没有可用对照。应先复核表格抽取 |
| Q39 | Why does the wavelet filter bank need a low-pass filter in addition to the wavelet branch? | 标准 32 在候选第 3，均引 31。DWT filter bank 使 31 的 U 从 0.957 升到 1.077。32 的候选文本为对照表，缺少低通支路原因。词面加分可能强化错误页 |
| Q49 | Lomb–Scargle 与不等间隔采样 | 两版均无引用。V4 为 unsupported，没有借用普通周期图页 |
| Q50 | clarification + How are they different? | 两版均无引用。V4 为 clarify，要求补全两个比较对象 |

5 题未达标由 3 道多引、1 道未召回、1 道候选已命中但引用选错组成。Q07、Q39 的文字缺失是观察，修复解析能否改变最终答案尚需重建索引做对照。

## 四、专项与反例

8 题为开发后整理的回归样例，单独运行 `ELEC6081_V4_Context`。页集合 8/8 匹配，其中 2 题另核对了澄清状态。未计入 50 题。实验没有独立盲测，不能外推为泛化准确率。

| 题号 | 知识点 | 问题 | 实际行为 |
|---|---|---|---|
| C01 | Bartlett | What is it? | 21，摘录分段平均 |
| C02 | Welch and Bartlett | How are they different? | 22，找到两者差别 |
| C03 | Wavelet denoising | How does it work? | 33，变换、阈值处理和重构 |
| C04 | MUSIC | What does it mean? | 23，特征分析方法 |
| C05 | Classifier | What is it? | 澄清，无引用 |
| C06 | Ordinary and low | How are they different? | 找不到两个明确对象，澄清 |
| C07 | Welch | How does Bartlett's method reduce the variance of a PSD estimate? | 21，保留正文中的 Bartlett |
| C08 | MUSIC | What is a periodogram? | 15，未改成 MUSIC |

另在本地 ELEC6008 Bayes 课件索引副本复测。知识点为 `loss, risk`，问 `How are they different?` 时，禁用知识点会澄清，启用后引用 17 和 12。单填 `loss function` 问 `What is it?` 引用 12。完整问题 `What's the difference between loss and risk in Bayes classifier?` 搭配 `Classifier` 时两种路径均引 12、17，说明这个完整问法的命中来自原有证据逻辑。

**错位提示对照**　以原 JSON 顺序，将第 i 题的知识点换成第 (i + k) mod 50 题的知识点，正文和标准页保持不变。用同一索引副本本地重跑，以空知识点为对照。空提示 44/50，原提示 45/50，k = 1 和 k = 17 均为 44/50。两次轮换分别仍有 5 题和 2 题得到辅助，均未改变空提示对照的最终引用集合。相邻题可能同主题，不能把此实验说成 100 个完全错误的提示。上线前仍需独立课件、拼写错误与真实学生表达。

## 五、改动位置、复现与回退

路径相对 `HKU_CoLearning_KBot_Formal_v8.0.13/`。

| 文件 | 改动 |
|---|---|
| common/notes_topic.py | 新增 retrieve_notes、短问句识别、比较候选压缩、同章节补查和重排 |
| common/notes_evidence.py | select_passages 增加 topic_bonus，同时写入决策明细 |
| common/notes_engine.py | 传递匹配词，区分本地补全和缺少比较对象，沿用 V3 证据选择 |
| student_app/blueprints/notes.py | run_retrieval 统一查询、计时、有效问题与回答路径 |
| student_app/notes_lab.py | 导入和回放也传入知识点，保存诊断与版本指纹 |
| student_app/notes_lab_export.py | 导出 Knowledge point、Candidates 与 Decisions 的新增字段 |
| student_app/templates/notes.html、notes_lab.html 和 student_app/static/notes_lab.js | 填写示例、面板显示决策与额外查询 |
| tests/test_notes_v4.py | 19 项参数化测试，包括合成的第九块补入、重复块、跨章、可选服务中断、比较缺项及排名加分 |

1. 在本机工作区根目录运行 `./Start-NotesLab.ps1`，使用相同的课件索引。进入学生端 /notes，展开 Retrieval lab，逐个导入两份 JSON，各用新标签运行 Run & export。已有标签不会切换代码。Replay 用当前代码重跑。修改检索代码后先重启服务。
2. 在 Knowledge point 表按 Test ID 查 Decision、Question-only pages、Final candidates、Assisted pages、Extra lookup、Added page 和 Resolved question。候选重排时 Assisted pages 为获得提升资格的块，补全时为补查后保留的候选。它们都不等同于正式引用。旧版本没有这一诊断表的数据。
3. 用 Candidates 检查 Question rank、Topic match 和 Topic rank score。用 Decisions 核对 Topic bonus、Utility 和 Pick order，最后查 Runs 的实际回答、状态和引用。Compare 按章节、知识点和原问题对齐。若修改知识点做对照需另按题号关联。
4. 在应用目录的项目 Python 环境执行下列检查。本次指定测试共 60 项通过。另已通过浏览器实际导入和下载，回读核对四版、单版和专项工作簿。

```powershell
python -m pytest -q tests/test_notes_v4.py tests/test_notes_v3.py tests/test_notes_dynamic.py tests/test_notes_lab.py tests/test_notes_improvements.py tests/test_knowledge_chroma.py
node --check student_app/static/notes_lab.js
```

**适用范围**　开发者面板只在本地测试启动器启用。共用检索入口在正常学生端也生效，部署后同样会影响课件 AI 看到的候选顺序。当前仅本地验证。若服务超时，额外查询可能增加一次等待。短问句识别、分词和项目符号均偏向英文课件。关键词共现仍可能误导检索，重复正文术语也不能自动改善同义改写。

**回退与后续**　在独立实验副本把 run_retrieval 传给 retrieve_notes 的最后一个参数改成空字符串，保留保存时的原 topic，重启后用新标签重跑，可隔离普通问题的辅助作用。若要完整恢复 V3 行为，直接用原问题调用 `knowledge_client().search(question, chapter_id, 8, {})`，用原问题和结果调用 answer_notes 并省略 V4 两个开关，按 V3 记录 trace。用于正式对比时优先保留本报告链接的历史导出。仅改实验标签不会回退。建议下一轮先检验第 7、32 页的图表解析，再用未见章节对比只重排、只加证据分、二者并用和关闭补查四种设置。保留本次阈值作为基线，另行统计正文正确率、澄清率及并发耗时。

## 附录 · 50 题原始页码对照

页码按实际引用顺序显示，集合相同即视为命中。标准为空时另看实际状态。排名列为第一个标准页在前八候选中的名次，未命中或无标准页记为 —。原问题和参考答案见工作簿 Runs。

| 题号 | Knowledge point | 标准页 | V3 引用 | V4 引用 | 首个标准页排名 V3 → V4 | V4 结果 |
|---|---|---|---|---|---|---|
| Q01 | time-domain features | 3 | 3, 6 | 3, 6 | 1 → 1 | 多引 |
| Q02 | frequency-domain features | 4 | 4 | 4 | 1 → 1 | 匹配 |
| Q03 | signal representation | 3, 4 | 4, 3 | 4, 3 | 1 → 1 | 匹配 |
| Q04 | time-frequency representation | 5 | 5 | 5 | 2 → 1 | 匹配 |
| Q05 | time-frequency representation | 5 | 16, 5 | 5, 16 | 2 → 1 | 多引 |
| Q06 | spatial representation | 6 | 6 | 6 | 1 → 1 | 匹配 |
| Q07 | fourier basis | 7 | 8 | 8 | — → — | 池中缺失 |
| Q08 | orthogonality | 8 | 8 | 8 | 1 → 1 | 匹配 |
| Q09 | dft spacing | 10 | 10, 15 | 10, 15 | 1 → 1 | 多引 |
| Q10 | dft spacing | 10 | 13 | 10 | 8 → 1 | 匹配 |
| Q11 | fft complexity | 10 | 10 | 10 | 1 → 1 | 匹配 |
| Q12 | fft filtering | 11 | 11 | 11 | 1 → 1 | 匹配 |
| Q13 | nonparametric estimation | 12 | 12 | 12 | 1 → 1 | 匹配 |
| Q14 | nonparametric estimation | 12 | 12 | 12 | 1 → 1 | 匹配 |
| Q15 | dft projection | 13 | 13 | 13 | 1 → 1 | 匹配 |
| Q16 | periodogram | 15 | 15 | 15 | 1 → 1 | 匹配 |
| Q17 | periodogram | 15 | 15 | 15 | 1 → 1 | 匹配 |
| Q18 | window lobes | 16 | 16 | 16 | 1 → 1 | 匹配 |
| Q19 | window selection | 16, 17 | 17, 16 | 17, 16 | 1 → 1 | 匹配 |
| Q20 | window selection | 17 | 17 | 17 | 1 → 1 | 匹配 |
| Q21 | stft | 18 | 18 | 18 | 1 → 1 | 匹配 |
| Q22 | stft example | 19 | 19 | 19 | 1 → 1 | 匹配 |
| Q23 | periodogram improvement | 20 | 20 | 20 | 1 → 1 | 匹配 |
| Q24 | bartlett | 21 | 21 | 21 | 1 → 1 | 匹配 |
| Q25 | bartlett | 21 | 21 | 21 | 3 → 2 | 匹配 |
| Q26 | bartlett | 21 | 21 | 21 | 1 → 1 | 匹配 |
| Q27 | welch | 22 | 22 | 22 | 3 → 3 | 匹配 |
| Q28 | welch | 22 | 22 | 22 | 1 → 1 | 匹配 |
| Q29 | welch | 22 | 22 | 22 | 1 → 1 | 匹配 |
| Q30 | bartlett and welch | 21, 22 | 22, 21 | 22, 21 | 1 → 1 | 匹配 |
| Q31 | music | 23 | 23 | 23 | 1 → 1 | 匹配 |
| Q32 | eigenanalysis | 23 | 23 | 23 | 1 → 1 | 匹配 |
| Q33 | non-stationary signals | 24 | 24 | 24 | 1 → 1 | 匹配 |
| Q34 | ecg holter | 25 | 25 | 25 | 1 → 1 | 匹配 |
| Q35 | emg fatigue | 26 | 26 | 26 | 1 → 1 | 匹配 |
| Q36 | emg fatigue | 26 | 26 | 26 | 1 → 1 | 匹配 |
| Q37 | stft and wavelets | 18, 27 | 27, 18 | 27, 18 | 1 → 1 | 匹配 |
| Q38 | scalogram | 28 | 28 | 28 | 1 → 1 | 匹配 |
| Q39 | dwt filter bank | 32 | 31 | 31 | 3 → 3 | 引用选错 |
| Q40 | wavelet denoising | 33 | 33 | 33 | 1 → 1 | 匹配 |
| Q41 | emd | 34 | 34 | 34 | 1 → 1 | 匹配 |
| Q42 | optimal filtering | 36 | 36 | 36 | 1 → 1 | 匹配 |
| Q43 | optimal filtering | 38 | 38 | 38 | 1 → 1 | 匹配 |
| Q44 | matched filter | 40 | 40 | 40 | 1 → 1 | 匹配 |
| Q45 | adaptive filtering | 41 | 41 | 41 | 1 → 1 | 匹配 |
| Q46 | adaptive filtering | 41, 42 | 42, 41 | 42, 41 | 1 → 1 | 匹配 |
| Q47 | welch and lomb–scargle | 22 | 22 | 22 | 1 → 1 | 匹配 |
| Q48 | wavelet denoising | 33 | 33 | 33 | 1 → 1 | 匹配 |
| Q49 | lomb–scargle | — | — | — | — → — | 证据不足 |
| Q50 | clarification | — | — | — | — → — | 澄清 |
