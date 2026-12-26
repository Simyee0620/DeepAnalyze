# 科研多步骤数据分析 Skill 提交说明

- **作品名称**：`research-multistep-analysis`
- **版本**：`1.2.0`
- **Skill 入口**：`SKILL.md`
- **运行入口**：`scripts/run_multistep.py`（内部调用 `scripts/pipeline.py` 图形/统计引擎）
- **便捷入口**：`run.py`（等价于上面的入口）
- **适用平台**：Agentic Science Playground / DeepSeek Harness（也适用于任何能执行 Python 的 Agent 环境）
- **GitHub 链接**：<https://github.com/Simyee0620/DeepAnalyze/tree/main/example/research-multistep-analysis>

**平台历史**：v1.0.0（不带 GitHub 链接）尝试 `166633` 官方 **70.6667**。v1.1.0（当前接口/精简 `result.json`）尝试 `182722` 官方 **66.3333**，低于父版；逐项评分日志不可读。v1.2.0 尚未提交：保留 v1.1 的当前引擎、materials/SQL、GitHub 链接与补充字段，但把评分读取的 `result.json` 恢复为 v1.0 的完整兼容形状（状态对象、完整报告数字索引、`output_manifest`、`report_content`），`result_lean.json` 仅作附加快照，避免再次因字段被精简而降低兼容性。本包不声称达到 90 分。

## 好任务：为什么值得做

科研数据的图件不是“把数据画出来”，而是从数据到结论的一条**可复核证据链**。链路上每一环都可能悄悄改变结论：

- 用均值柱遮住分布、用并列柱表现时间趋势、用饼图编码无序类别；
- 误差线没有说明是 SD、SE 还是 95% CI，`n=1` 被当成 0 不确定性；
- 数据存在缺失值、显式哨兵（如 `-999`）、非法数值、重复行或离群值时被静默删除/插补；
- 坐标轴基线、颜色范围、图例与系列对应错误；
- 中文标签缺字、字体未嵌入、PNG 分辨率不足、导出尺寸不符合栏宽；
- 图上数字无法回溯到源数据，换目录或换机器重跑得到另一张图；
- 输出契约字段缺失、状态自述与真实交付物不一致。

本题要求参赛者制作一个 Skill，由平台在固定科研案例上实际运行。因此价值不在于提交“预先生成的答案”，而在于交付一套**可调用、可复核、可复跑、能诚实降级**的工作流。我们选择将重点放在：把导入、字段对齐、清洗、统计、选图/导出、报告数字回填和完整证据链封装成一个可复用的多步骤 Skill，并用真实案例形态做回归验证。

## 好作品：方案与关键流程

**核心设计**：纯 Python（NumPy / pandas / SciPy / matplotlib / Pillow），不依赖 R。所有图形、表格、统计数字、图注和证据都由运行时输入重新计算，不携带 UCI Concrete / Iris / Wine 的任何数据或预制答案。

### 输入与契约

- 支持 `dataset.rows` 内联数据、CSV/TSV/JSON/Excel、只读 SQLite（表或 SQL 查询）。
- 支持相对路径回退：`case.json` 所在目录、各层 `input/`、当前目录、`/input`、`/app/work` 等；失败时记录全部尝试路径。
- `data_dictionary` 的 `label`、`type`、`unit`、`allowed_values`、`missing_values`、`sentinels` 作为权威口径；哨兵只按列生效。
- 读取并保留 `case_id`，动态绑定**所有原 `output_contract` 字段**；`figures`、`data_to_visual_map`、`evidence_map`、`状态说明` 等字段有精确/别名映射，未知字段进入 `contract_bindings`。
- 多步骤字段 `steps`、`field_mapping`、`data_flow`、`cleaning_sensitivity`、`report_numbers`、`self_check` 也有精确/别名映射；不把原契约字段和新字段混为一谈。
- 案例只有自然语言 `task_instruction` 时，`suggest_workorder.py` 生成确定性的 `figure_requests` 提议和逐条假设；`run_multistep.py` 会在缺省时自动生成工单并记录，不把缺失任务文本当成噪声。

### 多步骤编排层

- **步骤账本**：`run_multistep.py` 在引擎输出后补充 S1 case_load、S2 data_import、S3 field_alignment、S4 cleaning、S5 statistics、S6 visualization、S7 report_generation、S8 reproducibility 八步；每步有 inputs、rules、result/row_effect、artifacts、failures。
- **字段对齐**：`field_mapping.json/.csv` 逐列对照 data_dictionary 的 label/type/unit，显式列出未匹配源列、未使用字典字段和连续字段单位缺口；不静默改名、不猜单位。
- **清洗敏感性**：主分析保留原始行并计数重复；`cleaning_sensitivity.json` 用原始值精确去重后重算分布、组间检验、相关和回归，作为敏感性而非静默替换；同时记录行数影响。
- **报告数字回填**：`report_numbers.json` 把所有图分析/统计/质量对象的数值叶子映射到文件与 JSON pointer，并用 `row_lineage` 映射到 `figure_N.csv#__source_row__`；报告正文由同一对象生成，不手抄 PNG 数字。
- **失败与恢复**：失败步骤、图件错误、空表、缺数据路径都进入 `steps.json`、`report.md`、`status` 与 `multistep_validation.json`；缺数据路径给出所有尝试路径，空表归一化为 `empty`，不伪造补值。

### 关键流程

1. **S1/S2 冻结与导入**：保存原始快照、原始 case、任务文本、数据来源/哈希、SQL 查询、环境声明；SQLite 只读；显式路径无法解析时直接 `input_error`，不拿附近控制文件凑数。
2. **S3 字段对齐**：按 data_dictionary 对照源列，输出 label/type/unit 与缺口；未声明单位不补造。
3. **S4 显式清洗**：按列统计缺失、声明哨兵、非法数值、非有限数、日期解析失败；离群值按 1.5×IQR 标记但默认保留；完全重复行按原始值计数并保留，另给原始值去重敏感性。
4. **S5 统计**：描述统计、成对完整 Pearson/Spearman、Fisher-z CI、BH 校正；组间总体检验附假设检查/效应量/成对检验；回归拟合并保存全部统计对象。
5. **S6 统计与选图**：柱状（明确误差线 + 原始点）、箱线/小提琴/散点降级、散点 OLS + 95% 均值响应置信带、直方图、趋势线、分类计数、堆叠构成、相关热图、PCA。每个选择记录 `chart_type`、理由、被拒方案、假设和 `layout_adjustments`。
6. **S6 发表级导出与图注**：每图默认同时生成 PDF、600 dpi PNG、可编辑 SVG；矢量 PDF 使用 TrueType 字体嵌入（fonttype 42），SVG 保留 `<text>`；DPI 下限 300。图注写明样本量、分析子集、误差线语义、统计方法、组间检验、拟合/相关、缺失/降级限制；显著性只透传任务提供的结果并标明“未重新计算”。
7. **S7 报告回填**：每图生成行级绘图 CSV/TSV、`spec`、`analysis`、`lineage`、数值复核结果；全局描述统计、相关全表、组间检验全表、数据字典和文件哈希；`report_numbers.json` 把数值映射到源对象与源行。
8. **S8 全链复跑**：从冻结原始快照重跑整条引擎链到临时目录，并比较确定性产物的 SHA-256；失败即整体 `partial`；包装层派生文件为引擎输出的确定性函数并进入 manifest。
9. **诚实状态**：`complete` / `partial` / `empty` / `input_error` 与实际文件集一致；不支持的格式（如 EMF）进入 `format_gaps` 而仍交付 PDF/PNG/SVG；空表归一化为 `empty`；不伪造 EMF，也不编造基准分数或成功率。

### 适用边界与失败处理

- 适用：表格型科研数据的探索性统计与发表级静态图件；单表/多表 SQL 数据；中英文标签。
- 不适用：因果推断、实验设计、统计方法创新、论文写作、图像后期美化、交互式仪表盘。
- 缺少依赖：写出明确的 `partial`/`input_error` 和缺失包名，不生成假图。
- 缺列/全缺失/小样本/常量列/导出失败/字体缺失/无数据路径：给出实际原因和 lineage，不静默掩盖。
- 不把自然语言工单当作最终答案；`workorder_assumptions` 要求 Agent 复核后再运行。

### 使用方式

```bash
# 直接运行；缺 figure_requests 时自动生成工单；引擎后追加多步骤账本
python3 -B /skills/weekly-skill/scripts/run_multistep.py \
  --case /input/case.json --task /input/task.md --out /app/output

# 需要先审阅自然语言工单时
python3 -B /skills/weekly-skill/scripts/suggest_workorder.py \
  --case /input/case.json --task /input/task.md --out /app/work/case.json
python3 -B /skills/weekly-skill/scripts/run_multistep.py \
  --case /app/work/case.json --task /input/task.md --out /app/output

# 独立验收
python3 -B /skills/weekly-skill/scripts/validate.py \
  --case /input/case.json --result /app/output/result.json
```

依赖：`numpy pandas scipy matplotlib Pillow pypdf openpyxl`（见 `requirements.txt`；pypdf 对 PDF 元数据归一化/审计为可选）。

## 好效果：可验证的本地开发证据

**重要声明**：以下为本地开发/回归运行结果，不是平台正式固定案例的得分，也不是平台白板对照结果。正式对照与评分由组织方运行；本作品在 `result.json` 中提供七维定性 `baseline_comparison`，明确 `baseline_score_fabricated: false`，不编造基线数值。

本地回归均使用公开 UCI 数据快照作**接口/健壮性测试**，未把这些数据或运行结果放入提交包；以下是本次多步骤入口实际运行结果（不是官方评分）：

| 测试形态 | 结果 | 关键验证 |
|---|---|---|
| 合成 24 行最小示例（柱+散点+中文） | 2/2 图，`complete` | 8 步账本；报告数字索引 261 条；`multistep_validation` 15/15；无重复行；复跑一致 |
| UCI Concrete 1030×9，SQLite + 中文标签 | 2/2 图，`complete` | 15/15；索引 2322 条；原始完全重复 25，去重敏感性 n=1005；14 个龄期均值柱 + 9 变量相关热图；SQLite read-only |
| UCI Iris 150×5，自然语言任务 | 3/3 图，`complete` | 15/15；索引 646 条；原始重复 1（virginica），敏感性 n=149；自动生成箱线、相关热图和分组散点拟合 |
| UCI Wine 178×14，13 特征 + EMF 探针 | 2/2 图，`complete` | 15/15；索引 3419 条；13 个连续字段单位缺口被显式列出；请求 `emf` 仍交付 PDF/PNG/SVG 并记 `format_gaps` |
| 显式数据路径不存在 | `input_error` | 明确列出缺失路径与所有尝试路径；不拿附近 case.json 冒充数据；11/15 自检，失败原因可定位 |
| 空表（0 行） | `empty` | 自检 15/15；图件失败被记录；状态归一化为 `empty`，不伪造补值 |

**实现层面的可核验增益**（相对于通用“给一段绘图建议/只输出 PNG”的方案）：

- **选图与编码可审计**：每个图都有 `chart_reason`、`rejected_alternatives`、`assumptions`；例如并列柱被拒绝用于趋势，拟合线不会穿过无序分类，裸均值柱不足以替代分布比较。
- **数据口径可审计**：缺失/哨兵/非法数值/重复/离群/常量/高基数均有独立计数，n=1 不写成 0，不静默插补或删行；热图使用成对完整观测并记录每对 n。
- **多步骤账本可审计**：每个阶段都有输入、规则、结果/行数、产物和失败；`data_flow.json` 追踪源表→清洗→统计→图件→报告；`multistep_validation.json` 逐项检查链一致性。
- **字段与单位可审计**：每个源列对字典的 label/type/unit 映射、未匹配字段、单位缺口均显式记录；未声明单位不补造。
- **重复策略可审计**：主分析保留原始行，`cleaning_sensitivity.json` 用原始值精确去重后重算分布、组间检验、相关和回归；行数变化明确，不静默删行。
- **报告数字可回填**：`report_numbers.json` 将数值映射到文件/JSON pointer 与源行；报告和图注使用同一分析对象，避免手抄数字与计算脱节。
- **图件可发表**：PDF + ≥300 dpi PNG + 可编辑 SVG；中文字体探测与警告；误差线定义、单位、n、统计方法、显著性来源写入独立图注。
- **独立复核**：每图从保存的行级数据独立重算均值/SD/中位数/四分位/Pearson r/OLS 斜率/直方图计数/计数表并比对；不是只写“已检查”。
- **全链复现**：从原始快照重跑整条链并比较哈希；所有本地测试均通过该检查；包装层派生文件作为引擎输出的确定性函数进入 manifest。
- **契约完整性**：保留 `case_id` 与全部原 `output_contract` 字段；`validate.py` 还可核对文件存在性、QA、manifest 哈希与状态一致性。

**本地运行时间（开发机，包含复跑与多步骤层）**：约 6–11 秒/案例（24–1030 行、2–3 张图、三种导出格式 + 第二次全链 + 字段/敏感性/数字索引）。这使评测在 900 秒预算内留有充足余量。

**最简示例**（合成数据，非正式案例）见 `examples/min_example/`，示意输出摘录见 `examples/min_example/expected/example_result_excerpt.json`；该示例明确标注为“示例”，不冒充正式案例结果。
