# SUBMISSION — 多步骤科研数据分析 Skill

> This submission is an attributed derivative of the public repository
> 8731030lu/multistep-data-analysis-skill (v2 official 76.67; v2.1.1 fixes).
> The analysis engine is preserved unchanged; `run.py`, `run_manifest.json`,
> `README.md` and `UPSTREAM.md` are local additions. See `UPSTREAM.md`.

### v2.1.1 加固（2026-12-25，提交前预检修复）

- **异常值 MAD 自适应门控**：仅当 `mad >= 0.5*iqr`（或 `iqr=0`）时才启用 MAD(3.5) 规则，IQR(1.5) 始终生效。合成 v2 三用例异常值标记数保持 1/1/1，真实 UCI Concrete 的 `Blast Furnace Slag` 误标 301→2 行（全表 398→99），真实 Wine 仅 `malic_acid` 9→3。
- **SQLite-only 回退**：无表格文件但存在 SQLite 数据库时，取最大表作为主分析表走清洗/统计/作图；CSV+DB 并存用例不受影响。仅含 `wine.db` 的 v3 prose_sql 用例从 partial 变为 complete（tables=1, figures=1）。
- **无表头 CSV 检测与列名规范化**：首行多数为数值时按无表头读取，列名优先从 `task.md` 的 “columns are …” 解析（数量匹配时），否则 `col_1..col_n`；列名提及匹配支持连写形式（`sepallength` ↔ “sepal length”），不再把 4 个数值列全部当成被点名指标。
- 本地复验：18 用例回归、fresh-dir 隔离运行、3 种 Iris 变体（空格表头/连写表头/无表头）、DB-only 冒烟与 finalize 幂等全部通过。

## v2.1 更新说明（最小修订，基于 v2 基线）

v2 提交（attempt 172175）得分 76.67/100，为目前最佳；v3（attempt 173326）因默认输出膨胀与新增回归系数 CI 的零宽度数值 bug 回落至 72.67。v2.1 直接回退到 v2 代码基线，只保留已通过本地验证、且不改变 v2 默认统计结果的最小修复：

1. **修复 `resources/result_schema.json` 非法 JSON**（v2 中 `figures.columns` 示例的 `[...]` 占位导致解析失败）。
2. **finalize.py 契约发现**：保留 v2 的宽松发现逻辑；新增 fenced ```` ```json/```yaml ```` 契约块解析、`{"required":[...],"optional":[...]}` 与 JSON-Schema `properties` 分组（可选字段记 `required=false`，缺失不降级）、`tables/data/dataset/cleaned_dataset_path/key_figures/analysis_report/sql_query_results` 别名与规范化键名回退。
3. **pipeline.py 回归目标识别**：新增“关键词后短语 vs 列名 token 重叠”的模糊回退层，修复真实 UCI Concrete 数据下目标被误选为 `Fly Ash` 的问题（现正确选中 `Concrete compressive strength(MPa, megapascals)`）；列名启发式提前到“被提及列”回退之前；异常值检测仅跳过常数/哨兵列（IQR=0 且 MAD=0），其余保持 v2 的并集规则与报告体量。
4. **未引入 v3 的默认新增能力**：回归系数 CI、Breusch-Pagan/VIF/残差正态、残差图、异常值敏感性、表 join、自然语言自动 SQL、配对/卡方、one-hot 回归、数字溯源表与 checklist 的 `required` 列均不进入默认路径。

**v2.1 本地验证摘要**：合成用例（v1×5、v2×4、v3×5）与内置 example 全部按预期通过；与 v2 在 v2 形态合成用例上核心数值逐项一致（Concrete R²=0.6903、Iris Kruskal p、Wine ANOVA p 相同），报告长度与 v2 持平；真实 UCI 数据冒烟：Iris 契约字段 1→8 且 complete，Wine 8 字段 + SQL 结果一致，Concrete 目标正确、回归 complete、契约字段全部解析并回填（缺失可选项 `notes` 不降级）；finalize 连续两次运行幂等。

## v2 更新说明（相对 v1 的改进）

v1 提交获得 71.33/100（"Solid — refine for a more complete and rigorous solution."，无分项日志）。v2 针对五处不足逐项修补：

1. **契约闭环（新增 `finalize.py`）**：递归发现 output_contract 的全部来源（case.json 字段 + 独立 `output_contract.json/.md/.txt/.yaml`、`synthetic_public_interface.*`、`deliverables.*` 等契约/接口文件），按别名把计算产物回填到 result.json 顶层，校验字段非空、case_id 一致、引用文件存在，输出 `evidence/final_validation.json` 并把检查清单追加到 report.md。任何必填字段无法填写时如实标 `partial` 并列出缺失字段；Agent 补齐后重跑 finalize 可恢复 `complete`。
2. **任务→设计自动推导**：扫描 task.md 中出现的列名实体；被点名的类别列优先作为分组列，被点名的数值列才进入比较（分组列不再被误当指标列）；多个指标逐一检验并用 Benjamini-Hochberg 校正（输出 p_raw / p_bh）；回归目标按"预测/回归/拟合"关键词邻近的列名推断；残余歧义写入 run_summary.md 的 "NEEDS YOUR DECISION" 与 result.uncertainty。
3. **行级与单元级溯源**：清洗表保留 `_row_id`（原始行号）与 `_flag_outlier_<col>`；新增 `evidence/cleaning_changes.csv`（table,row_id,column,original,cleaned,rule_id,reason）、`evidence/field_mapping.csv`（列角色/dtype/单位/字典说明）、`evidence/task_analysis.json`；去重记录被删/保留的 row_id，异常值记录完整 row_id 列表。
4. **报告与 QC 升级**：report.md 按任务语言（中/英）生成，数字约 4 位有效数字，Markdown 表格呈现描述统计、组间比较、相关、回归系数；QC 去掉恒真检查，改为逐指标从清洗表重算均值对拍、图形/清洗文件存在性、契约字段非空校验。
5. **文档与测试**：SKILL.md 精简为 7 步非协商闭环（含 finalize 与缺失字段处置）；protocol.md / result_schema.json 同步；本地新增 3 个 v2 形态测试（独立契约 JSON、中文任务多指标比较、SQLite+SQL+Markdown 契约）与不可填契约字段的诚实降级测试，全部通过。

## 好任务

科研人员交给 Agent 的往往不是一道干净的编程题，而是一批原始表格加一句需求：缺失值和重复记录怎么处理、几个分组有没有差异、该画什么图、最后要一份能放进组会材料的说明。这类任务是一串相互依赖的多步骤编排——导入、清洗、统计、作图、报告，任何一步口径走偏，后面的数字和图形整体失真。现有 Agent 的常见失败是：只给一段通用脚本而不读数据字典；缺失值按列均值一填了事；异常值和近似重复静默残留；报告里的数字与结果表对不上；失败后无法定位，只能从头再来。结果是结论难以进入真实科研流程，科研人员仍要自己重做一遍。

本作品解决的核心问题：**让一条真实的多步骤数据分析链在同一环境里串通，并且每一步都可复核**——给出结果的同时保留计算依据。这与题面"给出结果，也保留计算依据"的要求一致，聚焦题面五个突破方向中的清洗与异常处理、统计分析与假设校验、可视化与图表选型、报告生成与数字回填，并覆盖数据导入与字段对齐和数据库查询。

## 好作品

本作品是一个可被 Agent 加载的 Skill（`SKILL.md` + 确定性流水线 `pipeline.py` + 方法指南与模板资源）。

**核心设计**：把"导入 → 清洗 → 统计 → 作图 → 报告 → result.json → 质量自检"整条链做成一个确定性、可重复执行的流水线。Agent 的职责从"重写分析代码"变成"读题、写规则、跑流水线、核对、补缺口、定稿"，一次运行产出全部可复核产物，显著降低请求数与出错面。

**关键流程**（详见 SKILL.md 与 resources/protocol.md）：

1. **读取与盘点**：读 `/input/case.json`、`task.md` 与数据字典；递归发现 CSV/TSV/Excel/JSON/SQLite 文件；记录原始文件 SHA-256。
2. **导入与字段对齐**：编码回退链（utf-8/gb18030/latin-1）、分隔符嗅探、全列先按字符串读入以保证缺失码计数无遗漏、逐列数值强制转换并记录失败值。
3. **清洗（规则先行、全程记账）**：缺失码（含 -999/9999 等哨兵值）仅在任务或字典授权时转 NaN；完全重复仅在任务要求去重时删除（保留首条）；近似重复（大小写/空白/全半角归一后）只报告不删除；异常值按 IQR(1.5)∪MAD(3.5) 标记、默认保留；填补仅在中位数/分组中位数/常数被明确授权时执行；单位换算只生成新列、保留原列。每一步写入 `change_log.jsonl`（规则、理由、影响行数）。
4. **统计与假设校验**：比较两组——Shapiro 正态 + Levene 方差齐性 → Student t / Welch t / Mann-Whitney U；多组——ANOVA+Tukey 或 Kruskal-Wallis+Dunn(Bonferroni)；相关 Pearson+Spearman；回归 OLS（系数 SE、p、R²、RMSE、MAE，n≥80 且任务要求预测时做 70/30 留出验证）。每次检验记录前提检验结果、效应量（Cohen's d / η² / rank-biserial）与 95% CI。
5. **可视化**：按数据形态选图（组间比较→箱线+散点叠加；关系→散点；分布→直方+密度；趋势→折线；多变量→带 r 标注的相关热图）；每图带变量、单位、n 与检验结果的 caption.txt，150 dpi PNG。
6. **数据库查询**：SQLite 只读连接，列出表与 schema、行数与样本，执行任务或规则中的 SQL，查询结果写 CSV，查询失败如实记录。
7. **报告与数字回填**：`report.md` 全部数字由计算结果程序化写入；`statistics.json` 与报告同源；`result.json` 携带 case_id、状态、主结果、证据定位、不确定性与异常说明，并逐项回填题面 output_contract 字段。
8. **质量自检**：行数守恒、从清洗表重算头条数字对拍、图形文件存在性、result.json 可解析且含 case_id，全部写入 `qc_report.json`。

**输入输出**：输入为 `/input` 下的 case.json、task.md 与数据文件（可选 `/app/work/case_rules.json` 规则覆盖）；输出为 `/app/output` 下的一组产物：`result.json`、`report.md`、`run_summary.md`、`statistics.json`、`data/*_cleaned.csv`、`figures/*.png(+caption)`、`database/*_qN.csv`、`evidence/`（快照、规则、变更日志、环境、QC）。

**调用方式**：

```
python3 /skills/weekly-skill/pipeline.py --case /input --work /app/work --out /app/output [--rules /app/work/case_rules.json]
python3 /skills/weekly-skill/finalize.py --case /input --out /app/output
```

**适用条件与边界**：适用于表格型科研数据（CSV/TSV/Excel/JSON/SQLite，行数 ≤ 约 10 万）的清洗、描述与推断统计、作图、数据库查询与报告生成；环境依赖为 Python 3.8+ 与 scientific-python 工具集（numpy/pandas/scipy/matplotlib，缺失时自动降级并如实记录）。不适用于图像/PDF 内容重建、非结构化文本任务、深度模型训练、流式或超大规模数据。

**异常处理**：空表、列缺失、类型不符、编码回退、除零、数据库连接失败、库缺失均按协议处置（见 resources/protocol.md 第 8 节）：记录异常、跳过该环节、其余环节继续、状态如实标 partial，绝不静默伪造。

**最小调用示例**：`resources/example/` 提供一组合成演示数据（13 行、注入缺失哨兵/重复/异常值），含 case.json、task.md、规则文件与标注为示例的输出说明；本地实测该示例完整跑通（status=complete、QC 全过）。示例为合成数据，明确不冒充正式案例结果。

## 好效果

**质量增益的机制**（对应题面评分点"质量增益"）：把最容易失真的四个环节固化为确定性规则——(a) 清洗规则外置为 `case_rules.json` 并逐条记账，杜绝静默丢数据；(b) 检验选择由前提检验（Shapiro/Levene）门控，避免在违反正态假设时误用 t 检验/ANOVA；(c) 图型由数据形态决策表选择，避免用柱状图掩盖小样本分布；(d) 报告数字与统计结果同源，回算一致性由 QC 阶段自动对拍。

**效率增益的机制**：一次流水线调用产出全部产物，评测预算（64 请求/900 秒）下每个案例预计 8–12 次请求即可完成"读题→运行→核对→定稿"闭环，避免了基础 Agent 常见的多轮手工写脚本、反复试错与补字段。

**本地验证（合成用例，非正式评测数据）**：流水线在 5 个 v1 合成用例与 3 个 v2 形态用例（独立契约 JSON 的混凝土型回归、中文任务多指标比较的鸢尾花型、SQLite+SQL+Markdown 契约的酒型）上完成端到端自测；另测空表退化（如实标 partial）、GBK 编码（回退链生效）与"不可填契约字段→partial→补齐后 finalize 恢复 complete"的诚实降级路径。全部用例行数守恒与逐指标重算对拍通过；纯 numpy 统计回退函数与 scipy 结果对拍一致（相对误差 < 1e-9）。本 Skill 不预先包含任何正式案例的答案或输出。

**增益的可验证性**：平台按题面统一用 3 个固定案例对比基础 Agent 与加载本 Skill 的 Agent（白板由平台固定）；复现与核查路径为每个案例 `/app/output/evidence/` 下的输入快照、规则文件、变更日志与 QC 报告——任何数字都可回溯到原始数据行。

**诚实声明**：本文不宣称任何平台评测分数；所有自测均为合成数据上的本地结果。正式效果以平台固定案例的对照评分为准。

## 使用与方法说明（部署者视角）

**GitHub 公开链接**：本作品的公开仓库为 https://github.com/8731030lu/multistep-data-analysis-skill （无需登录即可查看；仓库根目录即本次提交包全部内容）。

1. **依赖**：Python 3.8+；numpy、pandas（可选，缺失时清洗降级）、scipy（可选，统计回退到纯 numpy 实现）、matplotlib（可选，缺失时跳过作图并记录）。
2. **安装**：将本目录整体作为 Skill 安装（评测环境安装到 `/skills/weekly-skill`），`SKILL.md` 位于根目录并带合法 name/description frontmatter。
3. **运行**：见上文调用方式；规则文件 schema 见 `resources/result_schema.json`。
4. **自查方法**：运行后读 `/app/output/run_summary.md`、`evidence/qc_report.json` 与 `evidence/final_validation.json`；对任一数字可用 `evidence/change_log.jsonl`、`evidence/cleaning_changes.csv` 与清洗表逐行复核。
5. **失败处理**：分阶段隔离，单阶段失败不影响其余产物；状态、异常与不确定性在 `result.json` 中如实呈现。
6. **维护信息**：pipeline.py v2 + finalize.py；统计与作图决策表集中在 `resources/stats_guide.md` 与 `resources/chart_guide.md`，规则调整不改代码。
