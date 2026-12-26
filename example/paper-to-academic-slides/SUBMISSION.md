# 学术 PPT 模板与格式适配 Skill 提交说明

- **作品名称**：`paper-to-academic-slides`
- **版本**：`1.3.0`
- **Skill 入口**：`SKILL.md`
- **运行入口**：`scripts/paper2slides.py`（`prepare` / `validate` / `build` / `history` / `diff` / `rollback` / `render` / `finalize` / `run`）
- **适用平台**：Agentic Science Playground / DeepSeek Harness；也适用于任意能执行 Python 的运行环境。
- **GitHub 公开链接**：`https://github.com/Simyee0620/DeepAnalyze/tree/main/example/paper-to-academic-slides`（DeepAnalyze 的公共 fork 目录；不依赖上游仓库写权限）。
- **提交包类型**：**仅文本文件**。本目录没有 `.pptx`、`.pdf`、`.png` 等二进制文档；可编辑演示、目标模板适配层、PDF/PNG 预览、格式审计、逐页 diff 和版本快照由平台在固定案例运行时生成。

**本地/官方历史**：本 Skill 的先前版本已由平台评分两次，分别为 **60** 与 **66**。v1.3.0 尚未提交；它针对官方结果暴露的交付卫生与统一契约问题做了本地改造：输出目录只保留一个 `presentation.pptx`、使用 `presentation.pptx/presentation.pdf/slide-N.png` 规范名、`result.json` 精简为 result-first、字段值按当前输出契约回填、统一 `success/partial/failed/blocked` 状态，并新增模板部件完整性/导出/覆盖/越界/逐页证据等结构化审计。

## 好任务：为什么值得做

学术汇报最常见的“模板工作”不是换配色，而是把一套现有内容稳定地迁进另一个目标模板：

- 母版、版式、占位符和主题色被“看起来相似”的自制样式替代，指定的目标模板没有被真实套用；
- 只改了封面和前三页，后面几页仍是源 deck 的旧模板；标题位置、页脚和页码风格前后不一致；
- 文本框溢出后靠把字号压到不可读硬塞，或把长句塞进不合适的版式；
- 图片被拉伸变形成“图表适配”，图号/图注/单位与正文引用错位；
- 源演示稿多图并排、表格和原生图表在迁移后丢失；
- 导出 PDF 后字体被替换、图片丢失、标题/正文位置与 PPTX 不一致；
- 多轮修改后不知道改坏哪一页，也无法回到上一版，无法复跑同一版式。

本题聚焦“学术 PPT 模板与格式适配”，覆盖主模板继承、内容取舍、图文适配、字体颜色、图表比例、多页一致性、导出渲染和可回退编辑。目标不是做一个“通用美化器”，而是让**目标模板真实生效、内容可追溯、格式可检查、产物可复跑**。

## 好作品：方案与关键流程

### 1. 明确问题与边界

本 Skill 选择的核心问题是：**把现有源演示稿或论文内容，真实套用到目标模板的母版/版式/占位符约束中，并形成可逐页、逐格式项核验的成品**。重点解决：

1. 源 deck → 目标模板的**内容迁移**，不是只换主题色；
2. 目标母版/版式/主题/占位符的**真实继承**（可按指纹与占位符谱系核查）；
3. 标题基线、页脚/页码、字体层级、图片比例与导出的一致性；
4. 证据映射、讲稿备注与可编辑源文件；
5. 版本化编辑、逐页 diff 与回退。

不负责：重新做统计分析、科研绘图图形设计、学术写作润色、PPT 软件本身开发，也不伪造数据/模板/评分。

### 2. 输入与模式

运行时输入：实际 `.pdf`/论文材料（或实质性的源 deck）与目标 `.pptx`/`.potx` 模板、`case.json`/`task.md` 的页数/时长/听众/语言/输出契约。工作区 `/app/work`，结果 `/app/output`。无 paper 但有源 deck+目标模板时仍可迁移，结果会明确为 **partial**（论文页级证据受限）。

`prepare --mode`：

- **`auto`（默认）**：解析出**不同**的目标模板 + 源 deck 时，执行模板迁移；否则按论文生成/保留源 deck 设计。
- **`migrate`**：强制源 deck → 目标模板迁移。
- **`generate`**：论文页级计划 → 目标模板（源 deck 仅作参考）。
- **`preserve`**：把起始 deck 作为设计/编辑基础，保留其母版/版式/主题。

迁移模式会写：

- `slide_plan.from_deck.json`（源内容计划，默认选为工作计划）；
- `slide_plan.paper.json`（论文 fallback）；
- `template_audit.json` 中 `mode=template_migration`；`base_path` 指向**目标模板**；`starting_deck`/`starting_deck_audit` 保留**源 deck** 审计；`migration` 记录双方路径与页数、`content_plan=source_deck`。

### 3. 真实迁移内容

源 deck 的以下内容被导入：

- 标题/副标题、正文段落/要点、讲稿备注；
- 源版式名（目标模板有同名版式时映射，否则按内容类型/占位符结构选择目标版式）；
- 页脚引用（如 `Source: pp. 1`；模板设计页脚不会被误当证据）；
- 图片资产（多图片页在目标槽位内按原始比例组合，保留所有真实源图）；
- 表格数据；
- 原生图表数据转成可编辑数据表（保留数据与类型元数据，标记 `chart_conversion`，不冒充原生图表）。

源 deck 的母版/主题不会被复制——迁移的目标就是目标模板。每个源图都会登记为真实资产（`D…` 视觉 ID），并尽可能按图像 SHA-256 或页内图表引用匹配论文图，保留论文页码/图注/引用作为证据映射。若匹配不到，也保留真实源图和来源定位，不编造图号。

### 4. 目标模板与版式适配

- 目标模板的母版、版式、主题字体/主题色、占位符继承为格式基础；指纹在构建后核对。
- 标题/正文优先使用目标模板占位符；仅当槽位缺失才使用 fallback 文本框并记录。
- 同名源版式优先；无同名时按页面类型、标题/正文/图片占位符结构选择。
- 对“图片版式但标题基线远离目标内容标题基线”的版式降权，避免只有图页的标题上下跳。
- 内容页在文字和图片同时存在时，将内容区拆为文字区+含比例图片区，而不是压扁文本框或拉伸图。
- 目标模板有示例页时移除示例页；目标母版/版式/主题保留；源 deck 的页面顺序与内容保留。
- 图片用 `contain` 等比适配，不裁切不拉伸；图注在图片下方，来源 footer 为小号灰字。
- 内容页若无滑块/页码占位符，自动加 `N / total`（9pt 灰，右下），标题页保持干净；证据 footer 宽度为页码留出空间。
- 多页统一使用页面标题基线、页码位置、源证据 footer 规则；`format_audit.json` 逐项报告。

### 5. 页面内容、证据与讲稿

- 源 deck 讲稿备注保留；论文生成模式生成新的页级讲稿。
- 内容页有 `evidence[]`：页、章节、逐字引文、图/表标签；`validate` 对真实论文文本做归一化后核验。
- 审阅者可从 `evidence_map.json`/`page_level_evidence.json` 看到每页来源、图表 ID、引文是否逐字出现、数字是否在论文中出现、每页 support 状态。
- `page_gold_standard` 明确是 Skill 派生的页级检查清单，不是隐藏官方金标准。
- 页面数字/单位/方法/结论均来自真实源材料；示意图不用于结果主张；缺失图表/OCR 缺口显式记录。

### 6. 格式审计（本题重点）

`format_audit.json` / `result.format_audit`：

- 目标母版/版式家族、每页 layout、占位符类型、title/body 占位符是否存在；
- 从母版 `titleStyle`/`bodyStyle`/`otherStyle` 读取默认字号（如 44/32/18pt），并报告每页有效 title/body 字号（显式或继承）；
- 每张图：源像素、放置英寸、源/放置比例、畸变百分比、裁切状态、`aspect_preserved`；
- 页码、源证据 footer；
- 每个 layout 的 title/body 几何与内容页标题基线跨版式一致性；
- 主题字体/已用字体/缺失字体、显式文字颜色；
- 导出：PDF 页数 vs 页面数、PNG 数量、PDF 字体嵌入；
- 明确的 style policy：title/body 继承目标母版；fallback 28/20pt；caption 9pt；source footer 8pt；page number 9pt；图片 contain 不畸变。

格式告警会进入 `qa`/`status`，不隐藏。`finalize` 还记录真实渲染的视觉检查（`--visual-review passed/issues/not_recorded`）。

### 7. 版本化编辑（保留并加强）

- 每次 `build` 形成不可变版本；保存 plan、PPTX、build audit、逐页 diff 和 index；
- `version_history.json` 记录版本哈希、变更说明、前序版本和回退；
- `page_diff.json`/`diff.md`：页级 added/removed/changed/unchanged，字段级 before/after，bullet/evidence 增删；
- `history`、`diff --from v001 --to v002`、`rollback --to vNNN`；回退后下一次 build 记录为新的追加版本；
- `run_log.json` 记录 prepare/build/render/finalize、格式检查、渲染、错误/警告。

这使内容编辑、字体/版式调整、图表替换都能逐页解释并在改坏时恢复。

### 8. 渲染、失败与诚实降级

`render` 优先本地 LibreOffice/soffice，再转 PDF/PNG；记录工具、页数/图片数、PDF 字体嵌入与 contact sheet。没有渲染器时不伪造，状态明确 missing/partial。平台只有 office/PDF renderer 时，Agent 将真实 `main.pdf` 和 `renders/*.png` 存入输出后 `finalize --pdf --renders-dir`。

失败处理：

- 模板缺失/无版式/占位符不足：使用同一模板可用版式或 fallback，记录；可能 partial。
- 目标模板没有对应源版式：按内容类型选择并记录结构重排。
- 图片源失效：记录视觉缺口，不拉伸/不生成假图。
- 原生图表无法安全复刻：保留图表数据为可编辑表并标注限制。
- 字体缺失：保留目标主题字体，记录缺失/回退；不静默换主题。
- 页数/时长超限、OCR 缺失、渲染失败：进入 unmet/warning，状态不冒充成功。
- 源 deck 多图片：组合为源图资产而不是单独可编辑对象；明确限制，不夸大为逐图重排。

## 好效果：本地开发证据（非官方分数）

**重要声明**：正式测试由平台用 3 个固定案例、基础 Agent 与加载 Skill 的 Agent 对照运行。本题下载的元数据没有公开数据集（`datasets: []`），本地没有获取固定案例/目标模板/源 deck；以下都是合成回归，不是平台得分，也不是基础 Agent 对照分数。Skill 不编造白板、隐藏案例答案或官方得分。

### 本地运行结果

| 场景 | 结果 | 关键核验 |
|---|---|---|
| 6 页源 deck（含 1 张真实图）迁移到独立 16:9 目标模板，`--mode auto` | 6/6 页真实渲染，**complete** | 目标模板母版/版式/主题成为 base；源标题/要点/讲稿/图片保留；源 6 页；目标模板 0 源页；source/target 布局按同名映射（Title Slide、Title and Content） |
| 目标模板版式/字体/页码 | 通过 | 目标母版默认 title/body 44/32pt；所有内容页标题基线一致；布局占位符继承；页脚/来源 footer 与页码 `2/6`–`6/6` 可见；正文左/上位置一致 |
| 图片适配 | 通过 | 源图 1 张；放置比例畸变 **0.0%**；无裁切/拉伸；图注、页码不重叠；标题/正文 2 行适配 |
| 证据/来源 | 通过 | 18/18 页级引文核验；0 个无来源数字；源图与论文图匹配；模板迁移 `mode=template_migration` |
| 版本/编辑回归 | 通过 | v001 初始、v002 改 3 页标题、回退 v001 → v003、再恢复 v002 → v004；4 个不可变版本、2 条回退记录；`page_diff.json`/`diff.md`/`run_log.json` 均在结果中（上一轮合成回归） |
| 纯文本最小示例（默认模板、无源 deck） | 6/6 渲染，**partial** | 13/13 引文；0 无来源数字；partial 仅因示例无实际模板；不冒充正式案例 |
| 模板缺失/无渲染器/图片缺失 | 不伪造 | 模板默认/渲染 missing/partial/视觉缺口进入 unmet/warning；不编造 PDF/PNG 或图 |

### 可核验的能力增益

- **源内容 → 目标模板迁移**：不是从新模板重写摘要，而是导入实际源 deck 的文本、讲稿、图片、表格/图表数据并保留页序。
- **母版/版式继承可查**：`template_audit` 记录目标 base/layout/theme 与源 deck 审计；`format_audit` 报告 placeholder inheritance 与 layout 名；目标 master/layout/theme 指纹保持。
- **格式审计**：母版默认字号、标题/正文几何、图片 aspect、页码/footer、主题字体/缺失字体、PDF 页数/PNG 数，均有结构化字段和检查。
- **批量一致性**：图片版式的异常标题基线被降权；内容页标题/body 基线、页码规则统一；证据 footer 为页码留位。
- **可编辑与真实渲染**：PPTX 可继续编辑；PDF/PNG 由真实渲染器生成；不把示意图当数据，不捏造结果。
- **版本化可回退**：slide plan 是唯一内容源；每次构建留存源 deck/目标模板适配后的版本与逐页 diff。
- **证据闭环**：论文来源页码/章节/引文/图表 ID、source deck 页号、目标模板 base 和格式审计彼此关联。

### 与本任务方向的关系

本题允许聚焦模板/格式的一个明确问题；本 Skill 重点覆盖：
- **模板套用**（目标母版/版式/占位符真实继承）；
- **版式约束与批量一致性**（标题基线、页脚/页码、图片等比、内容页几何）；
- **图表适配**（源图等比、图表编号/图注/证据关联；原生图表数据保真为表）；
- **导出渲染**（真实 PDF/PNG、字体、页数一致性）；
并保留相邻的内容生成、证据和版本化编辑能力。

### 已知限制

- 多图源页组合为一张保持比例的源图资产，而不是逐图独立可编辑对象；可后续拆分为多图版式。
- 原生图表转数据表是保守降级；不假装复制了图表对象样式。
- 模板只在示例 slide 上存在的页脚/logo 不会自动复制到迁移页；目标 master/layout 与版式是 authority，需视觉核对。
- 目标模板与源 deck 版式名不一致时，结构重排需人工检查。
- 本 Skill 不执行新的统计分析、不重绘科研图、不负责论文精读/写作润色。
- 无实际模板/源 deck 时只能生成默认模板；状态 partial。

## GitHub 公开链接说明

本作品已上传到 DeepAnalyze 的公共 fork 目录：

`https://github.com/Simyee0620/DeepAnalyze/tree/main/example/paper-to-academic-slides`

该目录包含本 Skill 的全部文本源文件；上游 `ruc-datalab/DeepAnalyze` 仍保持只读，未要求上游写权限或合并。`GITHUB_URL.txt` 第一行即该目录链接。
