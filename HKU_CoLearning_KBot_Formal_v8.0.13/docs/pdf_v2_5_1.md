# PDF V2.5.1 分级复核

2026-12-19 · 在 [V2.5 上传流程](pdf_v2_5.md) 上增加本地复核、自动保留原文和可选的教师审核。Bot、提示词、裁图尺寸和调用预算保持不变。

## 教师使用

日常上传无需额外操作。系统先保存本地正文，后台响应通过校验后才追加证据。报告中的状态按下表理解。

| 状态或筛选项 | 处理结果 | 教师操作 |
|---|---|---|
| Added / Already indexed | 可信片段已新增，或同一页已有该内容 | 无需处理 |
| Passed local recheck | 经过本地二次核验的片段，包含在通过总数内 | 可查看 Layout verified 或 Whitespace verified 标记 |
| Local only | 无可用转录、结果截断或教师选择忽略。保留原有文本 | 无需处理，不会重试 |
| Held for review | 仍有冲突，候选不进入 Note 索引 | 可随时点 Review 核对，也可以完全不处理 |
| Retry pending | 上传、聊天或回包校验出错 | 单独的付费重试操作可能再次计费 |

旧报告如果还有未处理的 V2.5 暂缓项，会出现 **Recheck locally · 0 tokens**。只读取该文档记录的批次、区域 ID 和本地缓存的成功回执。缓存缺失或不符合协议时维持暂缓，不自动付费补发。旧报告里已入库的内容不会被清除或重新编号。

点击 **Review** 查看原图和候选文字。核对后可选择 **Approve and add**，直接编辑文字后选择 **Save correction and add**，或选择 **Ignore · keep original**。关闭窗口不改变状态。确认与修改只向原页追加独立片段，不能覆盖原 PDF。操作会记录教师账号、时间和方式。审核只在任务完成或部分完成时可用，旧窗口提交会被拒绝，需要刷新。

## 主要判断规则

1. 低风险内容通过 V2.5 基础校验后直接处理。补充检查普通公式小字号字符所在的上下标位置、本地两路数值冲突及原文缺口中的无依据数字。
2. 对可能的格式差异进行本地二次判断。文字仅归一重复空白，仍需匹配上下文。公式根据 PDF 的字符坐标、基线与矢量图形重新比较，核对根号覆盖范围、分式上下行、简单矩阵行列、转置标记、符号顺序、正负号及精度。省略的行首对齐等号仅在 PDF 明确存在该字形且其余内容匹配时复原。
3. 数值冲突、大小写不同、复杂多行布局、缺少可靠原文依据等情况保留待审。不会用数值误差阈值合并小数，不进行数学推导。无法判定的复杂公式会有漏收。
4. Bot 返回 unreadable 或 uncertain 时，协议要求值为空。两者连同以运算符或分隔符截断的表达式归入 Local only。若本地本来没有该区域的文字，就不新增文字。无效图片仍在上传前过滤，API 错误沿用单独的待重试队列。

## 代码与数据

- [复核调度与报告统计](../knowledge_service/pdf_fallback.py) 及 [公式版面核对](../knowledge_service/pdf_geometry.py)。
- [本地任务与入库事务](../knowledge_service/pdf_jobs.py) 使用已有 pdf_jobs 表，核对原始 PDF 摘要、任务运行 ID 及报告更新时间。只允许操作暂缓项。新内容、片段计数及报告在同一事务内保存。
- [知识服务](../knowledge_service/app.py) 的 POST /api/admin/documents/<document_id>/extraction/review 需要管理鉴权。[教师端](../teacher_app/app.py) 使用登录状态代理 POST /knowledge/extraction/<document_id>/review。action 可选 preview、recheck、approve、edit、ignore。updated 为报告的原始时间戳，除 recheck 外需要从 1 开始的 region 编号，edit 还需要 value。
- [报告模板](../teacher_app/templates/pdf_report.html) 保留原统计口径。新增 local_only、direct、rechecked、reviewed 和 legacy_held。rechecked 统计二次核验通过的区域，reviewed 统计教师操作，二者不能与新增片段直接相加。查看原图只在本地服务渲染对应区域，审核接口不调用外部服务。
- [自动测试](../tests/test_pdf_fallback.py) 覆盖新旧流程。候选文字、截图、审核记录可能含有课件内容，按教师资料保存。
