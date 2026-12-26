# 管线细节（9 步）与产物字段字典

按需阅读。SKILL.md 只保留执行必需信息，本文件回答"脚本到底做了什么、字段从哪来"。

## 1. 九步管线

| # | 模块 | 做什么 | 产物 |
|---|---|---|---|
| 1 | `slidefit/run.py` | 读 `case.json`，**先写 `result.json` 骨架**（`case_id` + `output_contract` 全键类型占位 + `status:in_progress`） | `result.json`（骨架） |
| 2 | `template.py` | 只读解析目标模板：`slideMaster`/`slideLayout`/`theme1.xml`、页面尺寸、每个版式的占位符 `type/idx/几何`、主题字体（major/minor × latin/ea/cs）与配色、主题 SHA-256 指纹 | `template_catalog.json` |
| 3 | `content.py` | 抽取论文（标题/摘要/章节+PDF 页码/图号/表号/数值/参考文献）与起始稿（每页标题/正文按段落/图片/表格/备注） | `content_inventory.json` |
| 4 | `apply.py::plan_pages` | 识别页角色（cover/toc/section/background/question/methods/results/comparison/discussion/conclusion/acknowledgement），按角色关键词映射到模板**真实版式**，记录匹配原因；论文来源的页面把引用到的图/表题注挂到该页 | `page_plan.json` |
| 5 | `apply.py::build_deck` | `slides.add_slide(版式)` 建页 → 填真实标题/副标题/正文占位符 → 图片按容器**等比**缩放 → 表格用原生表格 → 迁移备注；正文+图表同页时正文收窄到左 58%；**图与表同页时图上表下分区**；无正文占位符时文本框回退并置于标题/副标题下方 | `presentation.pptx`、`deviations.json` |
| 6 | `apply.py::_restore_footer_placeholders` | 从版式克隆 date/footer/slideNumber 占位符（python-pptx 的 `add_slide` 会丢弃它们），页脚/日期文本取 master，页码保留原生 `a:fld type="slidenum"` | 并入 `presentation.pptx` |
| 7 | `verify.py` | 解包逐页核查 `slide→slideLayout→slideMaster→theme` 关系、占位符 type/idx 是否在版式中声明、图片/图表关系目标是否存在、native 页码域是否存在 | `verification.json` |
| 8 | `consistency.py` | 图号/数值+单位迁移核对；输出中每个**多位数/小数**必须逐字出现在来源文本（`gate: pass / warn_not_found / skipped_no_evidence`） | `consistency.json` |
| 9 | `render.py` + `audit.py` + `evidence.py` + `baseline.py` | LibreOffice 导出 PDF + 逐页 PNG（失败自动用私有 profile 重试一次）；逐页格式对账、模板部件完整性、导出一致性、越界/重叠、页类型覆盖、引文证据、内容 diff、环境与清单；同内容无模板基线对照算五维增益 | 见下表 |

## 2. 产物字段字典

### `result.json`（评分器主入口）

| 字段 | 含义 |
|---|---|
| `case_id` / `status` / `status_label` / `status_reason` / `status_rule` | 输入标识、机器状态、人类可读状态（`complete` 等）、一句话原因、状态判定规则 |
| `status_mapping` | 若 `output_contract` 声明 status 枚举：`{internal, contract_key, declared_enum, value}` |
| `checks` / `check_summary` | 校验表（`id/ok/severity/note` + 细节）与汇总（pass/fail/unknown、critical/major 失败项） |
| `outputs` | 每个交付物/证据文件的相对路径（`pptx/pdf/pngs/speaker_notes/deviations/evidence/...`） |
| `sources` | 输入材料（论文路径+标题+页数、起始稿路径+页数） |
| `uncertainty` | 必须让评审知道的**限制**（继承问题、缺失项、渲染不可用、降级处理） |
| `warnings` | **咨询性**发现（未溯源数字、字体替换、缺页类型、疑似截断、契约标量占位），不影响 status |
| `change_log` | 机器生成的修改记录（重建页数、角色分布、chrome 恢复、溢出移备注、字号调整、渲染结果） |
| `output_contract` / `output_contract_unmapped` | 契约每个原字段的**真实值**（未映射者保留类型占位并列出） |
| `verification_summary` / `template_integrity` / `export_audit` / `coverage` / `content_diff` / `evidence_mapping` | 各证据文件的摘要（细节在对应 JSON） |
| `consistency` / `audit_evidence` / `fit_match_rate` / `gain` | 一致性报告、逐页格式对账、贴合率、五维量化增益 |
| `budget` / `rerun` | 预算使用情况、复跑命令与清单文件 |

### 其余 JSON

- `verification.json`：`ok`、逐页 `layout/master/theme/placeholder_ok/media_ok/problems`、`theme_target`、`theme_fingerprint`、`slide_number_field`。
- `template_integrity.json`：逐个 `slideMasters/slideLayouts/theme` 部件的 `raw_identical` / `c14n_identical` / `status`、`changed`、`missing`、`ok`。
- `export_audit.json`：逐页 `text_visible / clipped_suspect / missing_text / images_pptx / images_pdf / image_count_match`，deck 级 `checks`（页数、PNG 数、可见文本、图片存在）。
- `bounds_report.json`：逐页 `content_out`（我们放置的对象越界）、`inherited_out`（模板自带占位符越界）、`overlaps`（内容对象互相重叠或盖住标题/副标题）。
- `coverage.json`：`role_histogram`、`missing_required_roles`、`story_order`、`six_elements`（六类要素 → 证据文件 → check id）。
- `page_evidence_mapping.json`：逐页 `role/source/target_layout`，`claims[{text, match, quote, locator, ratio, paper_trace}]`（`match ∈ verbatim|fuzzy|partial_match|unmatched|not_checkable`），`figures`、`images`。
- `content_diff.json`：逐页 `kept / moved_to_notes / rewritten / dropped / added` 计数与清单。
- `gain.json`：`fit_match_rate{out,baseline,gain_pp}`、`changed_pages`、`manual_fix_pages`、`number_gate`、`render_completeness`、`overall_gain_note`。
- `run_manifest.json`：输入/输出逐文件 `sha256`、`command`、`slidefit` 版本、python/依赖/工具版本。
- `render_record.json`：源文件、导出件、字体声明与替换审计、模板指纹、逐页修改记录、环境。
- `speaker_notes.md`：成品每页的原生备注（可在 PowerPoint 备注窗格继续编辑）。

## 3. 版式匹配规则

角色关键词 → 版式名关键词（首个命中即用）：

| 角色 | 版式名关键词 |
|---|---|
| cover | title slide / title / 标题 / 封面 |
| toc | table of contents / contents / 目录 / agenda |
| section | section header / section / 节标题 |
| comparison | two content / comparison / 对比 / 双栏 |
| acknowledgement | closing / end / 结束 / 致谢 |
| 其余（内容页） | title and content / content / 内容 / 标题 |

无命中时回退：第一个带 title 占位符的版式 → 第一个版式，并在 `deviations` 记录"回退到第一个版式"。

## 4. `output_contract` 字段映射

| 契约键语义（名称/描述关键词） | 填入 |
|---|---|
| pptx / deck / presentation / editable | `presentation.pptx` |
| pdf | `presentation.pdf` |
| png / preview / image / thumbnail | `slide-*.png` 列表 |
| deviation / 偏差 | `deviations.json`（人读版 `deviations.md`） |
| evidence / mapping / 证据 / 映射 | `page_evidence_mapping.json` |
| render / export / record / 版本 / 记录 | `render_record.json` |
| notes / 讲稿 / 备注 / script | `speaker_notes.md` |
| uncertainty / source / change / gain | 对应真实值（列表/列表/列表/对象） |
| status / state（含枚举） | 状态值（按声明枚举映射） |
| case_id / id | `case_id` |
| 其它 | 类型保持占位（`0 / 0.0 / false / "" / [] / {} / null`），列入 `output_contract_unmapped` 与 `uncertainty` |
