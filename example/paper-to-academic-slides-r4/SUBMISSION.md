# SUBMISSION — 学术 PPT 模板与格式适配 Skill（source-bound-slide-template）

> 本提交为 MIT 许可公开作品 hcl274/zzu-campus-challenge R4 的署名改编；LICENSE 原样保留，改编范围见 UPSTREAM.md。

## 好任务

学术汇报里"套模板"是高频刚需，但常见 Agent 的做法是"把论文整段粘进默认模板"或"截一张模板背景图垫底"：
母版与版式没有真正继承，占位符是假装的；文本框溢出后靠把字号压到不可读来硬塞；图表被拉伸变形、图号与正文错位；
只修好封面和前几页，其余仍是旧模板；导出 PDF 后字体被替换、图片丢失。结果"看起来像 PPT"，却进不了真实科研流程，也无法复核。

本题的真实难点不是"生成一份 PPT"，而是**让"模板是否被真实套用、内容是否与源材料一致、导出是否可信"变成可检验的事实**。
本作品把这三件事做成机器证据：关系链与模板部件完整性证明继承，逐字引文与数字门禁证明内容一致，导出审计证明 PDF 与 pptx 一致；
再叠加"同内容无模板基线"的量化对照，把"质量增益"从自述变成可复算的数字。

## 好作品

一个离线、确定性的 Skill：**一条命令**完成「读模板 → 读内容 → 版式匹配 → 真实继承重建 → OOXML 校验 → 内容一致性与数字门禁 →
逐页格式对账 → 模板完整性/导出一致性/覆盖/引文/内容 diff 审计 → 无模板基线量化增益 → PDF/PNG 渲染 → result.json（先骨架后成品）」。

- **怎么用**：`python3 /skills/weekly-skill/run.py --input /input --task /input/task.md --work /app/work --out /app/output`（任意目录可运行；`--selfcheck` 可预检）。
- **真实继承**：`slides.add_slide(目标版式)` 建页并填真实占位符；恢复 date/footer 与 **native 页码**（`a:fld type="slidenum"`）；
  正文+图表同页时正文收窄到左 58%，图与表同页时图上表下分区；无正文占位符时文本框回退并置于标题下方。
- **继承可证**：`verification.json`（逐页 slide→layout→master→theme + 占位符声明）与 `template_integrity.json`
  （模板的 13 个 master/layout/theme 部件与成品逐项一致，字节级 13/13）。
- **内容可证**：`page_evidence_mapping.json` 每条主张给 `match/quote/locator`（逐字引文 + 源幻灯片或论文页码/章节）；
  `consistency.json` 数字门禁四态；`content_diff.json` 证明源文本未被改写或丢弃。
- **导出可证**：`export_audit.json` 核对 PDF 页数、逐页可见文本（token 覆盖率，避免分栏误判）、图片是否在 PDF 中；
  `bounds_report.json` 查越界与内容重叠；`render_record.json` 记录字体声明与实际替换。
- **状态可信**：`result.json.checks` 是 18 项 pass/fail 表，`status` 由 critical/major 校验决定；
  咨询性发现（未溯源数字、字体替换、缺页类型）只进 `warnings`，**不会**把可用交付降级为 partial。
- **契约完整**：`output_contract` 每个原字段都有真实值（文件/列表/对象/状态枚举映射），未映射者保留类型占位并列入 `uncertainty`。
- **可复跑**：`run_manifest.json` 给输入/输出 SHA-256、精确命令、python/依赖/工具版本；成品 zip 已规范化，同输入重复运行字节一致。
- **适用条件**：目标模板含至少一个母版与版式；论文/起始稿可读；不重算统计、不重绘原图（如实声明）。

## 好效果

本地合成案例实测（6 页中文汇报 + 16:9 模板 + 论文 + 图片/表格；`tests/` 三套共 112 项断言全过；
数字为 `gain.json` / `result.json` 实读值，属**自测对照**，非官方案例结果）：

| 指标 | 基础 Agent（同内容、python-pptx 默认模板重建） | 本 Skill | 增益 |
|---|---|---|---|
| 模板贴合率（`format_fit` 匹配占比） | 69.23% | 94.87% | **+25.64 pp** |
| 真实换版页数 | 0/6 | 6/6 | 全部页落到目标版式 |
| 需人工修正页数 | — | 1（封面版式无正文占位符→文本框回退，已记录） | 5/6 页全自动 |
| 数字逐字溯源 | — | 4/4（100%，gate=pass） | 门禁通过 |
| 母版/版式/主题部件一致 | — | 13/13（字节级） | 继承未被改写 |
| 导出一致性 | — | 18/18 校验通过（页数/可见文本/图片/越界/重叠） | PDF 与 pptx 一致 |
| 交付目录 pptx 数 | — | 1（`presentation.pptx`） | 基线稿在 `/app/work` |

- **对照方式**：平台以「基础 Agent vs 加载本 Skill 的 Agent」同输入对照评分；本 Skill 把对照做成交付物的一部分
  （`/app/work/baseline.pptx` + `gain.json` 五维：贴合率、改版页数、人工修正页数、数字溯源、渲染完整性），第三方可复算。
- **可核验性**：每条结论都能指到一个 JSON 字段；`deviations.md` 逐页给出"规划页序 / 成品第 N 张 / 目标版式 / 占位符映射 / 字号调整 / 降级 / 待复核"。

## 量规 → 证据索引

| 评分点 | 可核验产物 |
|---|---|
| 任务完成度 15（套进模板、可编辑 pptx + 导出件） | `presentation.pptx`、`presentation.pdf`、`slide-*.png`、`result.json.outputs` |
| 结果正确性 15（继承真实、内容对得上、导出一致） | `verification.json`、`template_integrity.json`、`consistency.json`、`content_diff.json`、`export_audit.json` |
| 结果完整性 5（封面→结论页类型、六类要素） | `coverage.json`（`role_histogram` + `six_elements`）、`page_plan.json` |
| 结果可核验性 5（他人可复跑） | `run_manifest.json`（SHA-256 + 命令 + 版本）、`deviations.md`、`references/evidence_rules.md` |
| 质量增益 15 / 效率增益 5 / 增益可验证 5 | `gain.json` + `baseline_evidence.json`（同运行、同输入、同检查脚本的五维对照） |
| 新增能力 5 / 方法改进 5 / 创新证据 5 | 模板部件完整性审计、逐字引文证据映射、导出一致性审计、校验表驱动状态机（`references/checks.md`） |
| 调用与易用性 3 / 运行稳定性 4 / 异常处理 3 | 绝对路径入口 `run.py`、`--selfcheck`、骨架先行、渲染重试与多级回退、`blocked/partial/failed` 分离 |
| 文档完整性 3 / 资源可复用 4 / 分享推广 3 | `SKILL.md` + `references/` + `README.md` + `checklist.md` + `examples/`（MIT） |

## 适用边界与已知限制

- 需要目标模板才能"继承"；没有模板时应回答"缺少前提"而不是伪造模板（本 Skill 输出 `blocked`）。
- 不重算统计/显著性，不重绘原始图表（仅等比迁移），不迁移 SmartArt/OLE/音频（遇到时记录限制）。
- 引文匹配基于文本层，扫描版 PDF 不做 OCR；溢出判断为保守估算，最终以导出审计与 PNG 目检为准。
- 字体替换取决于运行环境：声明字体与 PDF 内嵌字体的差异会被如实记录，而不是宣称"无替换"。
- 基线对照为自测对照，不代表平台评分；本文件不包含任何官方测评分数。
