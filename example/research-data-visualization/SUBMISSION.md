# 科研数据可视化 Skill 提交说明

- **作品名称**：`research-data-visualization`
- **版本**：`1.2.0`
- **Skill 入口**：`SKILL.md`
- **运行入口**：`scripts/pipeline.py`
- **适用平台**：Agentic Science Playground / DeepSeek Harness（也适用于任何能执行 Python 的 Agent 环境）
- **GitHub 链接**：<https://github.com/Simyee0620/DeepAnalyze/tree/main/example/research-data-visualization>

## 好任务：为什么值得做

科研数据的图件不是“把数据画出来”，而是从数据到结论的一条**可复核证据链**。链路上每一环都可能悄悄改变结论：

- 用均值柱遮住分布、用并列柱表现时间趋势、用饼图编码无序类别；
- 误差线没有说明是 SD、SE 还是 95% CI，`n=1` 被当成 0 不确定性；
- 数据存在缺失值、显式哨兵（如 `-999`）、非法数值、重复行或离群值时被静默删除/插补；
- 坐标轴基线、颜色范围、图例与系列对应错误；
- 中文标签缺字、字体未嵌入、PNG 分辨率不足、导出尺寸不符合栏宽；
- 图上数字无法回溯到源数据，换目录或换机器重跑得到另一张图；
- 输出契约字段缺失、状态自述与真实交付物不一致。

本题要求参赛者制作一个 Skill，由平台在固定科研案例上实际运行。因此价值不在于提交“预先生成的答案”，而在于交付一套**可调用、可复核、可复跑、能诚实降级**的工作流。我们选择将重点放在：把图表选择、统计口径、标注、可读性、发表级导出和完整证据链封装成一个可复用的 Skill，并用真实案例形态做回归验证。

## 好作品：方案与关键流程

**核心设计**：纯 Python（NumPy / pandas / SciPy / matplotlib / Pillow），不依赖 R。所有图形、表格、统计数字、图注和证据都由运行时输入重新计算，不携带 UCI Concrete / Iris / Wine 的任何数据或预制答案。

### 输入与契约

- 支持 `dataset.rows` 内联数据、CSV/TSV/JSON/Excel、只读 SQLite（表或 SQL 查询），以及**当前公开接口**的 `materials` 角色映射（`data` / `dictionary` / `workorder`）与 SQL 文本导出。
- 材料角色路径只在 case/input 树内解析，不会把字典或工单误当数据，也不会用无关的同名文件回退；失败时记录全部尝试路径。
- `data_dictionary` 的 `label`、`type`、`unit`、`allowed_values`、`missing_values`、`sentinels` 作为权威口径；哨兵只按列生效。
- 读取并保留 `case_id`，动态绑定**所有原 `output_contract` 字段**；当前接口的 `figure`、`figure_vector`、`plotting_code`、`caption`、`data_summary`、`clean_table`、`quality_checks`、`chart_selection_rationale`、`exceptions`、`status` 填充真实相对路径/值，旧接口的 `figures`、`data_to_visual_map`、`evidence_map`、`状态说明` 继续支持；未知字段进入 `contract_bindings`。
- 字段要求原文保存在 `contract_requirements`；`output_contract` 保存已解析的字段值。当前公开状态为 `success` / `partial` / `refused`，对应详细状态在 `status_detail`。
- 案例只有自然语言 `task_instruction` 时，`suggest_workorder.py` 生成确定性的 `figure_requests` 提议和逐条假设；`pipeline.py` 也可在缺省时自动生成工单并记录，不把缺失任务文本当成噪声。

### 关键流程

1. **冻结输入**：保存原始数据快照、原始 case、任务文本、数据来源/哈希、SQL 查询、环境声明。
2. **显式清洗**：按列统计缺失、声明哨兵、非法数值、非有限数、日期解析失败；离群值按 1.5×IQR 标记但默认保留；完全重复行按原始值计数并保留（可按任务显式规则处理）。
3. **统计与选图**：柱状（明确误差线 + 原始点）、箱线/小提琴/散点降级、散点 OLS + 95% 均值响应置信带、直方图、趋势线、分类计数、堆叠构成、相关热图、PCA。每个选择记录 `chart_type`、理由、被拒方案、假设和 `layout_adjustments`。
4. **发表级导出**：每图默认同时生成 PDF、600 dpi PNG、可编辑 SVG；矢量 PDF 使用 TrueType 字体嵌入（fonttype 42），SVG 保留 `<text>`；DPI 下限 300。
5. **独立图注**：图注写明样本量、分析子集、误差线语义、统计方法、组间检验、拟合/相关、样本量/缺失/降级限制；显著性只透传任务提供的结果并标明“未重新计算”。
6. **可复核证据**：每图生成行级绘图 CSV/TSV、`spec`、`analysis`、`lineage`、数值复核结果；另有全局描述统计、相关全表、组间检验全表、数据字典和文件哈希。
7. **全链复跑**：从冻结原始快照重跑整条链到临时目录，并比较确定性产物的 SHA-256；失败即整体 `partial`。
8. **诚实状态**：当前公开 `status` 为 `success` / `partial` / `refused`，详细状态（`complete` / `partial` / `empty` / `input_error`）和缺口在 `status_detail`，与实际文件集一致；不支持的格式（如 EMF）进入 `format_gaps` 而仍交付 PDF/PNG/SVG；不伪造 EMF，也不编造基准分数或成功率。

### 适用边界与失败处理

- 适用：表格型科研数据的探索性统计与发表级静态图件；单表/多表 SQL 数据；中英文标签。
- 不适用：因果推断、实验设计、统计方法创新、论文写作、图像后期美化、交互式仪表盘。
- 缺少依赖：写出明确的 `partial`/`input_error` 和缺失包名，不生成假图。
- 缺列/全缺失/小样本/常量列/导出失败/字体缺失/无数据路径：给出实际原因和 lineage，不静默掩盖。
- 不把自然语言工单当作最终答案；`workorder_assumptions` 要求 Agent 复核后再运行。

### 使用方式

```bash
# 直接运行；缺 figure_requests 时自动生成工单
python3 -B /skills/weekly-skill/scripts/pipeline.py \
  --case /input/case.json --task /input/task.md --out /app/output

# 需要先审阅自然语言工单时
python3 -B /skills/weekly-skill/scripts/suggest_workorder.py \
  --case /input/case.json --task /input/task.md --out /app/work/case.json
python3 -B /skills/weekly-skill/scripts/pipeline.py \
  --case /app/work/case.json --task /input/task.md --out /app/output

# 独立验收
python3 -B /skills/weekly-skill/scripts/validate.py \
  --case /input/case.json --result /app/output/result.json
```

依赖：`numpy pandas scipy matplotlib Pillow pypdf openpyxl`（见 `requirements.txt`；pypdf 对 PDF 元数据归一化/审计为可选）。

## 好效果：可验证的本地开发证据

**重要声明**：以下为本地开发/回归运行结果，不是平台正式固定案例的得分，也不是平台白板对照结果。正式对照与评分由组织方运行；本作品在 `result.json` 中提供七维定性 `baseline_comparison`，明确 `baseline_score_fabricated: false`，不编造基线数值。

表中 `complete` 指详细状态 `status_detail.overall`；当前公开顶层 `status` 对应为 `success`。

当前工作版本的平台历史：v1.0.0（无 GitHub 链接）官方 **71.33**；v1.1.0（加 GitHub、当前 materials/契约接口）attempt `182352` 官方 **76.6667**。v1.2.0 尚未提交；它把主结果压缩到约 13–20 KB，并把完整审计移入 `result_full.json`，同时补上异常源行定位与 `source_line` 清洗表。

本地回归均使用公开 UCI 数据快照作**接口/健壮性测试**，未把这些数据或运行结果放入提交包：

| 测试形态 | 图件结果 | 关键验证 |
|---|---|---|
| 合成 24 行最小示例（柱+散点+中文） | 2/2 交付，`complete` | 误差线、原始点、总体拟合、PDF/PNG/SVG、数值复核、复跑一致；示例输出仅为示例 |
| UCI Concrete 1030×9，SQLite + 中文标签 | 2/2 交付，`complete` | 9×9 Pearson 热图（`[-1,1]`、中文标签、数值标注）、14 个龄期的均值柱（±SD、原始点）、SQLite read-only |
| UCI Iris 150×5，自然语言任务 | 3/3 交付，`complete` | 自动生成箱线分布比较、4 变量相关热图、按物种分组的散点+分组拟合 |
| UCI Wine 178×14，13 特征 + EMF 探针 | 2/2 交付，`complete` | 13×13 热图；请求 `emf` 时仍交付 PDF/PNG/SVG 并记录 `format_gaps` |
| 缺失/哨兵/无效/重复行/`n=1` 边界 | 2/2 交付，`complete` | 按列哨兵计数、非法值计数、重复行计数（按原始值而非类型转换后值）、`n=1` 误差为 `null`、小样本自动降级为点图 |
| 任务提供显著性标注 | 1/1 交付，`complete` | `* / ** / ***` 透传绘制并记录 `provided_not_recomputed`；未自造星号 |
| 多图表压力（直方图/折线/计数/堆叠/小提琴/PCA） | 6/6 交付，`complete` | 多图类型、图例不遮挡数据、PCA 置信椭圆、全链复跑 |
| 当前 `materials` 合成示例（24 行，data+dictionary+task，10 个顶层契约字段） | 2/2 交付，`success` | 字典标签/单位生效、`figure`/`figure_vector`/`plotting_code`/`caption`/`data_summary`/`clean_table`/`quality_checks`/`chart_selection_rationale`/`exceptions`/`status` 均为真实值或路径，复跑一致 |
| 公开接口 CSV/字典夹具（38 行，缺测 + 重复） | 1/1 交付，`success` | 材料角色自动解析（data/dictionary/workorder），字典缺测哨兵、图注、文件路径、复跑全部通过 |
| 公开接口 SQL dump 夹具（29 行，SQLite 文本导出） | 1/1 交付，`success` | `.sql` 文本在内存 SQLite 中执行、表选择、数据快照一致；快照重跑 CSV 与主链类型判定一致 |
| UCI 三案去掉 `dataset`、改走 `materials.data`（SQLite/CSV） | 2/2、3/3、2/2，`success` | 当前接口与旧接口在同一数据上结果一致；不依赖顶层 `dataset` |

**实现层面的可核验增益**（相对于通用“给一段绘图建议/只输出 PNG”的方案）：

- **选图与编码可审计**：每个图都有 `chart_reason`、`rejected_alternatives`、`assumptions`；例如并列柱被拒绝用于趋势，拟合线不会穿过无序分类，裸均值柱不足以替代分布比较。
- **数据口径可审计**：缺失/哨兵/非法数值/重复/离群/常量/高基数均有独立计数，n=1 不写成 0，不静默插补或删行；热图使用成对完整观测并记录每对 n。
- **图件可发表**：PDF + ≥300 dpi PNG + 可编辑 SVG；中文字体探测与警告；误差线定义、单位、n、统计方法、显著性来源写入独立图注。
- **独立复核**：每图从保存的行级数据独立重算均值/SD/中位数/四分位/Pearson r/OLS 斜率/直方图计数/计数表并比对；不是只写“已检查”。
- **全链复现**：从原始快照重跑整条链并比较哈希；所有本地测试均通过该检查。
- **契约完整性**：保留 `case_id` 与全部原 `output_contract` 字段；`validate.py` 还可核对文件存在性、QA、manifest 哈希与状态一致性。
- **result-first 精简**：当前接口主结果约 13–20 KB，完整审计另存 `result_full.json`；字段值、图件路径、异常源行定位与状态仍在主结果可查。
- **异常定位**：缺失/非法值、重复行和越界值带 `file:line`（CSV）或表行号（SQLite）证据；`data_table_clean.csv` 首列提供 `source_line`。

**本地运行时间（开发机，包含复跑）**：约 4–10 秒/案例（24–1030 行、1–6 张图、三种导出格式 + 第二次全链）。这使评测在 900 秒预算内留有充足余量。

**最简示例**（合成数据，非正式案例）见 `examples/min_example/`，示意输出摘录见 `examples/min_example/expected/example_result_excerpt.json`；当前 `materials` + 顶层契约字段的合成示例见 `examples/materials_example/`。两者均明确标注为“示例”，不冒充正式案例结果。
