---
name: research-data-cleaning
version: v7-I
description: 清洗已发表科研汇总表和转录数据，保留原始证据，按声明式规则生成可复跑交付物并执行磁盘独立终验。
---

# 科研汇总表清洗

处理已发表科研汇总表、仪器或数据库转录件。先读 `case.json`、数据字典和清洗工单。交付路径、字段、类型、状态和计数口径服从案例。禁止从汇总表反推总体统计量，禁止插补缺失或无效值，禁止把 0 当空值，原始文件只读。

## 标准 3 步闭环（`init` → 精修规格 → `build` → `verify`）

保持输入目录只读，使用独立工作目录与空输出目录。复杂嵌套契约可在同一处理结果上用普通 Python 做最终投影。

```text
python -B scripts/clean_kit.py init --input /input --workdir /work [--case /input/case.json]
阅读 /work/profile-summary.md 与 /work/material-index.json，填写 /work/clean-spec.json
python -B scripts/clean_kit.py build --spec /work/clean-spec.json --input /input --out /output
python -B scripts/clean_kit.py verify --input /input --out /output [--case /input/case.json]
```

`init` 生成 `material-index.json`、精简 `profile-summary.md` 和预填 `case_id` 契约骨架的 `clean-spec.json`。检查来源是否为工单指定数据表，排除字典与附件。再次运行不会覆盖已编辑规则。

## 规则草案（`clean-spec.json`）

只填写已定义键，禁止添加未定义配置键：

- `sources`：数据文件及可选 `table`、`encoding`、`sep`、`skip`、`decimal`（`.`/`,`)、`join_excess`。
- `key` 与 `keep`：复合主键与透传列（`>=16` 位整数 ID 或前导零编码须作文本保留）。
- `fields`：每个目标指标的 `source`、`rule_id`、可选 `basis`、`units`/`target_unit`（支持 `unit_column` 或单元格行内单位）、`marks`、`digits`、`low`/`high`、`field_type`（`"date"`）、`documented_zero_code`、`preserve_censored_bound`。
- `dedupe`：指定 `by`/`priority` 或顺序无关 `tie_breaker: "most_complete"`。缺键、未知优先级或未配置平局裁决的并列组必须保留并标 `review`。
- `layout`：`wide` 或 `long`。`output_contract` 仅列题目允许的文件与字段（支持 `result` 的 `metadata`/`links`/`inline`）。

### 核心科研红线与计算顺序

1. **缺失与截尾限分离（零静默插补）**：先识别显式 `marks`（默认真零守卫，未显式设 `documented_zero_code: true` 绝不抹零）与截尾限（`< LOD` / `> ULOQ` 不填数值，配 `preserve_censored_bound: true` 输出换算边界列 `*_bound`）。
2. **单位与双分量保真**：严格区分大小写（`mW` ≠ `MW`）；支持行内单位拆分（与 `unit_column` 冲突标 `UNIT_CONFLICT` 保留原值）、排版科学计数法（`1.20×10⁻³`）、区间（`10 – 20`）与 `±` 不确定度仿射换算（偏移量不加到误差宽度），按 `Decimal` 执行 QC 后舍入。
3. **日期与软告警隔离**：`field_type: "date"` 将无歧义日期转 `YYYY-MM-DD`，月日歧义保留原文并标 `AMBIGUOUS_DATE`；局部歧义记入 `warnings`，不误降级整表 `status`。
4. **错列拼回**：仅在工单明确行号与列时设 `"join_excess": {"4": "reading"}`，其余错列拒绝解析。

### 字段速查示例

```json
{"mass":{"source":"reading","rule_id":"U7","basis":"字典表 2 第 7 行","unit_column":"u","units":{"kg":"1000","g":"1"},"target_unit":"g","marks":{"ND":"nd","":"blank"},"missing_flags":["nd","blank","absent","null"],"zero":"zero","digits":2,"rounding":"ROUND_HALF_UP","stage":"target","high":"80","preserve_censored_bound":true}}
```

## 原子交付与磁盘终验

- `build` 从同一批事件原子写出主表、逐格 `change-log`、逐行 `record-map`、`quality-report` 和无绝对路径依赖的 `reproduce_clean.py`（失败时不留半成品）。
- `verify` 从磁盘独立复读，核验输入 SHA-256 只读未改、行数守恒（`input_rows - removed_rows == retained_rows`）、零静默插补与 `case.json`/`result.json` 契约一致。
- 需定制投影或安全横向关联时，可直接复用 `workflow.execute` 或 `cleaning.safe_left_join`（拒绝多对多行爆炸）。严禁引入第三方依赖。
