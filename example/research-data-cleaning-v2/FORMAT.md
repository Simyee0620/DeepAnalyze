# 格式约定、交付契约与适用边界（v9-K）

## 1. CLI 入口与目录隔离

本 Skill 提供且仅提供三个标准库 CLI 子命令（`scripts/clean_kit.py`）：
- `init --input <dir> --workdir <dir> [--case <case.json>] [--output <dir>]`
- `build --spec <spec.json> --input <dir> --out <dir> [--case <case.json>]`
- `verify --input <dir> --out <dir> [--case <case.json>] [--workdir <dir>]`

要求 `input`、`work`、`output` 三目录互不相同且不嵌套；原始输入目录全程只读，由 `work/source-snapshot.json` 锁定 SHA-256。

## 2. 默认交付产物与契约适配

- **单表模式**：默认写出 `cleaned.csv`、`change-log.csv`、`record-map.csv`、`quality-report.json`、`data-quality-report.md`、`reproduce_clean.py` 与 `run-manifest.json`；若配置 `output_contract.result` 则写出 `result.json`（自动适配 JSON Schema `additionalProperties: false` 与 `$defs/$ref/anyOf/oneOf`）。
- **多表模式（`tables[]`）**：主表写出至 `cleaned/<name>_cleaned.csv`，全局共用统一的 `change-log.csv`、`record-map.csv`、`quality-report.json` 与 `data-quality-report.md`；可用 `output_contract.file_map` 将任意角色或表名映射到自定义路径。
- **状态枚举**：`success`（全部必交件合法，局部歧义记录在 `warnings[]`）、`partial`（缺少部分输入或仅部分交付）、`needs_review`（核心规则冲突需人工确认）、`failed`（无法继续）。

## 3. 适用边界与不适用场景

- **适用**：CSV/TSV/JSON/JSONL/SQLite/`.xlsx` 格式的已发表汇总转录表与仪器导出表，规则来自显式工单与数据字典。
- **不适用 / 拒绝猜测**：禁止从汇总表反推原始个体或总体统计量；禁止对缺失值/`ND`/`<LOD` 做统计插补；未知单位、不兼容量纲、无缓存公式值（`missing_cached_formula_value`）、月日歧义（`AMBIGUOUS_DATE`）与冲突重复组一律保留并标 `review`。
