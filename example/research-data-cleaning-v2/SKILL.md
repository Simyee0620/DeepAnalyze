---
name: research-data-cleaning
version: v9-K
description: 单表/多表科研汇总表声明式清洗与质控引擎：安全画像与语料摘要、纯标准库SI量纲与.xlsx解析、近似主键互补合并、封闭契约兜底与动态磁盘终验。
---

# 科研汇总表清洗与质控引擎（v9-K）

处理已发表科研汇总表、仪器或数据库转录件（支持 CSV/TSV/JSON/JSONL/SQLite/XLSX）。先读工单、数据字典和质控原件。交付路径、字段、类型、状态和计数口径完全服从案例。**禁止从汇总表反推总体统计量，禁止插补缺失/无效值，禁止把 0 当空值，输入目录只读。**

## 一、标准 3 步闭环（`init` → 填写规格 → `build` → `verify`）

保持 `input`、`work`、`output` 三个目录互不相同且不嵌套：

```bash
python -B scripts/clean_kit.py init --input /input --workdir /work [--case /input/case.json] [--output /output]
# 1) 阅读 /work/corpus-digest.md（≤32KB 工单/字典摘要）与 /work/profile-summary.md（全表客观画像）
# 2) 按工单填写 /work/clean-spec.json（init 只给保守单表骨架，不擅自猜测主键或切分多表）
python -B scripts/clean_kit.py build --spec /work/clean-spec.json --input /input --out /output [--case /input/case.json]
python -B scripts/clean_kit.py verify --input /input --out /output [--case /input/case.json] [--workdir /work]
```

- `init` 记录 `source-snapshot.json`，仅当 `case.json` 契约需要 `result.json` 且 `/output` 为空时写合规早期 `partial` 检查点（无调试脏键）并记 `.checkpoint_sha`。
- `build` 原子写出全部产物与 `run-manifest.json`（失败不留半成品）；`verify` 动态解析 `run-manifest.json`/`result.json`/`case.json` 实际路径，核验只读哈希、零 `NaN`、零静默插补、行数守恒与 Markdown 报告 `checknums`。

## 二、`clean-spec.json` 规则要点

仅填写已定义键，禁止添加未定义配置键：

- **`sources`**：`path` 及可选 `table`（SQLite 表名或 `.xlsx` Sheet 名）、`encoding`、`sep`、`skip`、`decimal`（`.`/`,`)、`join_excess`（仅授权行拼回，如 `{"4":"reading"}`）。
- **`key` / `keep` / `normalize_key` / `key_aliases`**：指定复合主键与透传列（`>=16` 位整数 ID 与前导零须作文本保留）；`normalize_key` 支持 `strip`、`casefold`、`nfkc`、`collapse_spaces`、`strip_separators`。
- **`fields`**：每项指定 `source`、`rule_id`、可选 `basis`、`unit`/`unit_column`/`units`/`target_unit`/`auto_units`、`marks`、`missing_flags`、`zero`、`digits`、`rounding`、`low`/`high`、`stage`（`raw|target|rounded`）、`decimal`、`fullwidth`、`field_type`（`"date"`）、`documented_zero_code`、`preserve_censored_bound`、`preserve_as_reported_unit`。
- **`dedupe`**：基于顶层 `key` 去重，**必填 `"rule"`**（如 `{"rule":"D1","tie_breaker":"most_complete"}`）；支持 `by`（单列名）+`priority`、`policy: "consistent_superset"`（互补缺失且数值等价无损合并；冲突整组标 `UNRESOLVED_DUPLICATE_CONFLICT`）、`most_complete`（顺序无关内容哈希）与 `hold`。
- **单表 vs 多表 `tables[]`**：单表或单主表附带字典时用顶层 `sources`/`key`/`fields`；仅当需各自独立清洗多张异构表时用顶层 `tables: [{"name":"t1","sources":[...],"key":[...],"fields":{...}}]`（产出 `cleaned/<name>_cleaned.csv`）。
- **`layout` 与 `output_contract`**：`wide` 或 `long`；`output_contract` 支持 `cleaned_table`、`change_log`、`record_map`、`quality_report`、`quality_report_md`、`reproduce`、`file_map` 及 `result`（自动适配 `additionalProperties: false` 与 `$ref`）。

## 三、核心科研红线与计算顺序

1. **缺失与截尾限分离**：先匹配显式 `marks`（默认真零守卫，未显式设 `documented_zero_code: true` 绝不抹零）与截尾限（`< LOD` / `> ULOQ` 不填数，配 `preserve_censored_bound: true` 输出 `*_bound` 换算边界列）。
2. **精确有理数单位与科研表达**：`auto_units: true` 用 `Fraction` 可逆代数精确换算复合单位与温标（`mg/cm²→g/m²`、`212 °F→100 °C` 零漂移，`mW≠MW`，`℃==°C`/`µ==μ` 归一，隔离 `%`/`ppm`，绝不误吞 `12C`/`10A` 样本号）；支持千分位逗号（`decimal="."`）、排版科学计数法（`1.20×10⁻³`）、双侧带单位区间与 `±` 不确定度（偏移量不污染误差宽度）；行内与列单位冲突标 `UNIT_CONFLICT`。
3. **日期与软告警**：`field_type: "date"` 标准化无歧义日期为 `YYYY-MM-DD`，月日歧义标 `AMBIGUOUS_DATE`；局部歧义记 `warnings[]` 不误降级整表 `status`。

## 四、字段速查与 Python 逃生通道

```json
{"mass":{"source":"reading","rule_id":"U7","basis":"字典表2","unit_column":"u","target_unit":"g","auto_units":true,"marks":{"ND":"nd","":"blank"},"missing_flags":["nd","blank","absent","null"],"zero":"zero","digits":2,"rounding":"ROUND_HALF_UP","stage":"target","high":"80","preserve_censored_bound":true}}
```

复杂跨表关联或特殊嵌套契约，可在 Python 中直接调用 `workflow.execute(spec, input_dir)` 与 `cleaning.safe_left_join`（拒绝多对多行爆炸）做最终投影，落盘后仍用 `clean_kit.py verify` 复核。严禁引入第三方依赖。
