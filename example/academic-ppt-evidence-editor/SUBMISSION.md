# 学术 PPT 生成与编辑（ppt-6ad93034）

## 好任务

这道题的真实问题不是“把论文摘要塞进 PPT”，而是把同一份科研材料可靠地做成
**可讲、可核验、可编辑、可继续修改**的学术汇报：每一页要承担一个明确的主线
角色，标题是主张而不是“方法/结果”标签；页面上的数字、单位、图注、表号和引用
必须回到论文页码/章节/图表；模板母版、版式、主题、字体、页脚和页码不能被随手
覆盖；导出后要真的能打开、渲染、逐页复核；多轮修改要能看出改了什么、为什么改、
怎样回到上一版。

本 Skill 面向以下输入/场景：

- 输入：真实论文/材料（PDF/文档/文本）、真实的目标模板或起始 deck、固定受众、
  时长、语言、页数/页数上限、输出契约，以及可选的定点编辑/适配指令。
- 输出：一份实际可编辑的 PPTX，页级证据映射，讲稿备注，真实 PDF/按页 PNG 预览，
  模板/版本/渲染记录，以及满足 `output_contract` 的 `result.json`。
- 适用：论文 → 学术汇报、组会/答辩/开题/评审、模板约束生成、起始 deck 局部
  编辑、同设计局部修改、不同设计模板迁移、证据复核和多轮版本管理。
- 不处理：论文精读/文献综述、重新计算统计、科研绘图算法、学术写作润色、PPT
  软件本身开发。也不从位图上“目测还原”数据、伪造数字/图表、伪造渲染或官方分数。

这类任务值得做成 Skill，是因为它频繁发生，但基础 Agent 很容易在四个地方失控：
整段搬运造成文字墙；数字/单位/图注和论文不一致；改一页时修改了母版或其他页；
渲染/语言/版本状态说不清。把“论文事实—页级主张—模板槽位—讲稿—证据—导出”
做成可失败、可复核的流水线，比再写一段“做个漂亮 PPT”的提示词更有价值。

## 好作品

### 总体方案

`SKILL.md` 是入口。核心脚本 `scripts/paper2slides.py` 负责确定性工程，测试时的
AI 负责读实际论文、做取舍、写页面主张和证据；两者分工明确：

1. **先读真实输入**：`prepare` 读取实际论文（PDF 文本优先阅读顺序，支持双栏；
   处理断行连字符；从首页字号恢复标题/作者；抽取章节、图注、图表/图像）、
   真实模板与起始 deck，审计 master/layout/theme/placeholder/slide size/fonts/
   footer/page-number 和样式指纹。
2. **先把状态落盘**：即使论文/模板/渲染器缺失，也写出合法 `result.json` 和明确
   状态，不伪造完成。
3. **AI 作者化大纲**：`slide_plan.draft.json` 只是脚手架。交付计划要求一页一个
   可证伪主张、2–4 条短要点、逐页讲稿、2–4 条逐字证据；所有数字/单位/图注/引用
   绑定真实页码/章节/图表。语言、受众、时长、页数/上限和显式编辑指令是硬约束。
4. **三种路径自动路由**：
   - 生成：论文 → 目标模板；
   - 适配/迁移：实质性起始 deck + 不同设计目标模板 → 目标 master/layout/theme，
     起始内容/图像/表格迁移进入；
   - 编辑：同设计起始 deck → 以起始 deck 为内容和版式基座；未改页保留原始
     slide XML/内容，只重建真正修改的页。
   占位样例（"Old title"/"Click to add"）不会被误当成有内容的起始 deck；目标模板
   也不会被起始 deck 的主题悄悄替换。
5. **强校验门**：页数精确匹配、正文/标题/讲稿、证据和语言、数字可追溯性、
   图表/表格真实资产、模板/版式/字体/页脚/页码、图片宽高比、文本拟合、空占位符。
   缺失图/表资产、空讲稿/证据、错误语言和页数不符都是阻断项；字号/数字/图表等
   咨询项进入 warnings，不会伪装成已通过。
6. **真实导出**：本地 soffice/pdftoppm 可用则直接渲染；否则使用运行时的 office
   renderer 生成真实 PDF、PDF render tool 生成逐页 PNG，再 `finalize`。没有
   PDF/逐页 PNG 或未记录视觉检查时结果是 partial，不是 complete。
7. **版本与来源**：每次 build 生成不可变版本、逐页 diff、变更/运行日志，可
   `history/diff/rollback`；同设计编辑以未改页保留为目标。编辑后仍要重新渲染和
   视觉复核，不能只写“已完成”。

### 关键规则

- 证据引文必须逐字来自真实论文；不允许改写、取整、换算、拼凑。
- 页面数字必须能回到论文/材料/任务原文；找不到出处就删除并记录限制，而不是保留
  “看起来合理”的数字。
- 不使用占位图/假曲线/假表格；图表只有真实源图、真实页渲染或真实数据表。
- 目标语言不同于论文语言时，翻译标题/要点/讲稿，但证据引文保留原文并保留定位。
- 所有状态、失败、OCR/渲染/字体/模板限制如实写入 `result.json`、`result_full.json`
  和 `uncertainty`；不宣称不存在的渲染、检查或分数。
- `result.json` 做 result-first 紧凑视图（case_id、status 字符串、全部契约字段、
  slides、page evidence、template/render/version/QA 摘要）；完整审计在
  `result_full.json`，避免正文被几十万字节的重复审计淹没。
- `gain_report.json` 给同一次运行内“启发式论文草稿/源计划 → 交付计划”的本地
  对照，明确不是平台 base Agent 对照，不冒充官方分。

### 调用方式

```bash
D="python3 -B /skills/weekly-skill/scripts/paper2slides.py"
$D prepare --case /input/case.json --task /input/task.md --work /app/work
# 读实际论文，编辑 /app/work/slide_plan.json（不要直接交付 draft）
$D validate --case /input/case.json --work /app/work --plan /app/work/slide_plan.json
$D build --case /input/case.json --plan /app/work/slide_plan.json \
  --work /app/work --out /app/output
$D render --pptx /app/output/main.pptx --out /app/output
# 若无本地 renderer：
# $D finalize --case ... --work ... --out ... --pdf /app/output/main.pdf \
#   --renders-dir /app/output/renders --visual-review passed --visual-review-note ...
$D finalize --case /input/case.json --work /app/work --out /app/output \
  --pdf /app/output/main.pdf --renders-dir /app/output/renders \
  --visual-review passed --visual-review-note "已逐页检查渲染。"
```

`run` 仅用于本地 smoke/开发；它使用启发式 draft，不是最终交付路径。编辑用
`history`/`diff`/`rollback` 和 `version_note` 管理多轮。

### 交付文件

- `SKILL.md`、`README.md`、`SUBMISSION.md`、`GITHUB_URL.txt`
- `scripts/paper2slides.py`
- `references/`：论文抽取、页面/证据、模板/排版、迁移与格式、渲染与 QA、版本编辑
- `examples/min_example/`：文本化合成示例（标注为示例，不是正式案例）
- 运行时生成：`main.pptx`、`main.pdf`、`renders/slide_*.png`、`result.json`、
  `result_full.json`、`evidence_map.json`、`page_level_evidence.json`、
  `page_gold_standard.json`、`page_diff.json`、`diff.md`、`versions`、`run_log.json`、
  `change_log.json`、`format_audit.json`、`template_audit.json`、`gain_report.json`、
  `manifest.json`。

## 好效果

以下都是本机实际运行的合成/公开论文验证，**不是组织方 3 个固定案例的逐案结果**。
组织方固定输入未下载到本机；官方只返回总分，历史已提交版本为 61.33、63 与
66.33/100，没有逐案例细节。本包不宣称达到 90 分，也不伪造白板或分数。

### 1. 端到端真实渲染

自建 6 页论文 PDF + 16:9 模板 + 6 页起始 deck（含图、页脚、页码、正文占位符）：

- `prepare → validate → build → 真实 PPTX→PDF（DSH office renderer）→ 6 张逐页
  PNG → finalize --visual-review passed` 结束；
- 结果 `status=complete`，6 页，PDF 6 页，PNG 6 张；
- 6 页渲染均含标题、正文、来源页脚和页码；实际查看确认无明显裁切/重叠；图页
  为左文右图且保留宽高比；
- 目标模板的母版/版式/主题继承；构建记录包含模板/内容哈希、复用/新增/替换页、
  页脚/页码/字体/图片几何与版本；
- `result.json` 为紧凑 result-first 视图（约 17 万字节，含 slides/page evidence/
  template/render/version/QA 摘要）；`result_full.json` 保留完整审计；
- `gain_report.json` 记录本地 heuristic paper draft → 交付计划的指标对照。

### 2. 真实公开论文的抽取回归

使用公开 arXiv 论文（非正式隐藏案例）测试：

- *Attention Is All You Need*（15 页，单栏）：正确恢复标题和作者首行；章节从
  Abstract/Introduction/Results/Conclusion 到 References；10 个图表候选（6 个图、
  4 个表），3 个实际嵌入图像；8 页计划，0 个验证错误（1 个内容密度 warning）。
- *BERT: Pre-training of Deep Bidirectional Transformers for Language
  Understanding*（16 页，双栏）：优先 plain reading order，避免列交错；恢复
  两行标题、作者、Abstract/Introduction/Related Work/BERT/…/Conclusion；
  23 个视觉候选（15 个图、8 个表），12 个实际嵌入图像；8 页计划，0 个验证错误（1 个 warning）。
  这证明两个真实论文抽取问题的修复：双栏阅读顺序、标题/作者与章节恢复。

### 3. 起始 deck 与模板路由

- 仅含 `Old title 1...` / `Old body...` 的起始 deck 被判定为非实质性，生成路径
  改用论文内容和目标模板；
- 有真实内容的起始 deck + 同设计目标模板 + “只修改第 2 页标题” → 路由到
  **starting_deck_edit**；
- 同一源文件 + 编辑指令 → 5 个未改页的 slide XML 与源文件 **逐字节一致**，
  仅被修改页重建；构建审计记录 `preserved`；
- 有真实内容起始 deck + 目标模板（无编辑指令时）→ **template_migration**；目标模板的
  master/layout/theme 为基座，源内容进入；
- 无编辑意图/明确“从论文生成”时，使用目标模板从论文生成；路由、style
  fingerprint、base_path 和 decisions 都写入 `template_audit.json`。

### 4. 证据、语言、质量门与负向测试

- 计划校验在真实论文上执行 0 errors；实际人为将页标题/正文/证据/页数/图表
  资产/语言改错时，验证器分别报出对应错误或 warning；
- 中文 task + 英文 Attention PDF：因所有内容页标题仍为英文，`validate` 报
  `language_mismatch` 并退出非 0；需要翻译标题后重新生成计划（证据引文仍保留
  英文原文）；
- 缺图/缺表资产、空讲稿/空证据、精确页数不符、中英语言不符等有阻断级反馈；
  没有把“未运行/未检查”伪装成通过；
- 生成计划中的 Source 页脚和图片图注来自真实章节/页码，不编造图号；数字由
  论文语料检查。

### 5. 版本、结果和 gain

- 每次 build 产生不可变 vNNN、page_diff.json/diff.md、版本索引；修改一页后
  仍能比较/回退；
- `result.json` 保留 case_id、输出契约全部字段、status 字符串（不是嵌套对象
  冒充字符串）、slides、page evidence、模板/渲染/版本/QA 摘要；
- `gain_report.json` 只报告本地计划层代理（如标题主张数、逐页证据、讲稿长度、
  可视化页数），明确不是平台 base Agent 对照。

### 6. v1.6 的输入/契约/图表回归（公开合成 fixture，不是组织方固定案例）

- 使用一个公开解题仓库的 `caseA` 合成 fixture（`materials/paper.txt`、4 张图、
  `template.pptx`，`case.json` 本身不写路径）。`prepare` 从 `task.md`/`materials/`
  找到论文、模板和 4 张图，标题从 “Title: ...” 恢复为真实标题，模板模式不再是
  default；
- 将该 fixture 的 role/claim/figure/chart/evidence.source.locator 风格 outline
  规范化为本包 plan：8 页中文，11/11 条引文逐字验证，数字检查 0 unsupported，
  1 张实际论文图、1 个原生可编辑柱状图上版；构建审计记录 chart/figure；
- 用 DSH office renderer 和 PDF renderer 真实导出 8 页 PDF/PNG 后
  `finalize --visual-review passed` 得到 `complete`；`render/deck.pdf`、
  `render/slide-1.png…slide-8.png`、`deck.pptx`、`evidence.json`、
  `work/diff.json`、`work/edit_report.json` 均按 `output_contract.artifacts`
  实际生成；`result.json` 的 `artifacts` 保留契约路径；
- 额外回归：`.potx` 模板可打开/可构建；TXT 论文可被选中；stale render_status
  不再能在没有真实 PDF/PNG 时伪造 complete；仅改讲稿/证据时未改页保持原样；
  `Table 1 / §5.1` 这类 locator 不再被当成科学数字或视觉编号缺失；
- 这是公开 fixture，不是组织方隐藏案例；它验证的是输入发现、契约产物和图表
  链路，不代表官方得分。

### 7. v1.7 可核验记录

- 最终交付额外落盘 `verification.json`（阻断/咨询分列 + 六要素覆盖）、
  `page_audit.json`（逐页主线/结构/图表/讲稿/模板/导出）、
  `requirements.json`（页数/时长/语言/受众/契约/渲染硬约束）、
  `source_inventory.json`（输入与图件哈希）、`font_record.json`、
  `export_record.json`；
- 同一公开合成 fixture 复核：`status=complete`，`verification.overall=pass`，
  6/6 六要素通过，8 页 page_audit 全通过，requirements pass；
- 这仍不替代组织方固定案例的官方评分。

### 8. 模拟官方 Agent 的独立使用测试（公开合成 fixture）

- 用一个未参考公开 `reference-outline` 的模拟 Agent，仅按本 `SKILL.md` 和脚本
  在公开 `caseA` fixture 上从零读 `paper.txt`、4 张图与模板并作者化计划；
- 结果：9 页（任务 6–10 页），29 条逐字证据，4 张真实提供图 + 1 个原生图表，
  中文主张式标题与逐页讲稿；真实 9 页 PDF/PNG 渲染后 `status=complete`，
  无阻断项；它自行根据渲染把一页标题从绕行/重叠问题改短并重新导出了版本；
- 该测试暴露并已修复：`prepare` 曾把 `output_contract.artifacts` 中的输出路径
  （如 `/app/output/deck.pptx`）当作输入而报假 `input_error`；v1.8 已排除；
  外部 office/PDF 工具提供的真实预览现在记录
  `provenance=external_provided`（本地 soffice 为 `local_office_renderer`）；
- 这是模拟 Agent + 公开 fixture，不是组织方固定案例、不是官方 Agent 分数。

### 9. v1.9 result.json 精简

- 在保持契约字段与页级证据、slides、verification/page_audit/requirements、
  render/version 摘要的前提下，把公开 fixture 的 `result.json` 从约 176 KB
  压到约 56 KB；完整的 page_diff、run_log、逐 check 细节和完整渲染审计放在
  `result_full.json`；
- 另把 `output_contract.artifacts` 指定路径与外部 office/PDF 渲染的来源记录
  纳入 v1.8/v1.9；这解决模拟 Agent 暴露的假输入错误与渲染来源缺失；
- 第二次模拟时不再额外提示“必须作者化”，Agent 仍按 SKILL 从零写了 8 页
  （26 条逐字证据、原生图表、3 张供应图），经真实 PDF/PNG 后 complete；
  SKILL 本体的阻断项为 0，模板/字体/外部 renderer 限制均已如实记录；
- 官方总分历史为 61.33、63 与 66.33（v1.6）；v1.8/v1.9 等待平台再评分，
  本版不宣称 90。

### 10. 已知限制（如实）

- 组织方 3 个固定案例始终未下载到本机（Bohr/平台数据下载被本地 Application Control
  阻断），因此没有逐案例结果；官方总分历史为 61.33、63（v1.3）与 **66.33/100**
  （v1.6）；v1.8/v1.9 尚未最终评分，不宣称达到 90；
- 本地没有 LibreOffice/soffice 可执行文件；上面的真实导出使用运行时 DSH office
  renderer 完成，逐页 PNG 由同一真实 PDF 渲染。若评测运行时没有可用 renderer，
  Skill 会诚实返回 partial；
- 自动抽取仍可能受扫描 PDF、复杂双栏、矢量表格、多子图/公式位图影响；需要真实
  页渲染/OCR 或人工核对时已写入限制；
- 表格/图表必须由测试 AI 提供真实源数据或使用真实页渲染/原图；Skill 不会从
  位图猜数，也不会自动完成所有复杂图表重绘；
- 启发式 draft 只作为脚手架，最终质量取决于测试 AI 读论文、改写主张/证据/讲稿
  和做视觉复核；`gain_report` 不是官方 base-Agent 对照；
- 公开同题作品有更高历史分，本包不引用其代码；本次只提交本包实际运行与限制。
