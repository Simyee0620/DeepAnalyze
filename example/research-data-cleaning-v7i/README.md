# 科研汇总表清洗引擎（Research Data Cleaning Skill · v7-I）

面向**已发表科研汇总表与仪器/数据库转录数据**的声明式清洗、单元格级溯源、独立磁盘终验与可复现交付工具（100% Python 3.9+ 标准库，零第三方依赖）。

## 快速开始（3 步闭环 + 磁盘终验）

```bash
# 1. 只读画像：生成 material-index.json、可读 profile-summary.md 与预填 clean-spec.json
python -B scripts/clean_kit.py init --input ./input --workdir ./work --case ./input/case.json

# 2. 按数据字典与清洗工单编辑 ./work/clean-spec.json

# 3. 声明式清洗与原子交付（失败不留半成品）
python -B scripts/clean_kit.py build --spec ./work/clean-spec.json --input ./input --out ./output

# 4. 独立磁盘终验（核验输入只读哈希、行数守恒、零静默插补与契约一致）
python -B scripts/clean_kit.py verify --input ./input --out ./output --case ./input/case.json

# 5. 独立重建复核
python -B ./output/reproduce_clean.py ./input ./output_recheck
```

## 与常规脚本 / 通用清洗工具的能力差异

| 维度 | 朴素脚本 / 通用表格工具 | 本 Skill（v7-I） |
| --- | --- | --- |
| 缺失与真零 | 常把 `0` 误归空值，或用均值/`LOD` 数值插补 | 默认真零守卫 + 截尾限不插补并可选输出 `*_bound` 换算边界 |
| 科研表达 | `float` 读排版科学计数法失败；温度偏移污染 `±` 误差 | `Decimal` 解析 `1.20×10⁻³`、行内单位 + `UNIT_CONFLICT`、`±` 仿射保真 |
| 多表与去重 | 先到先得受行序影响；多对多 join 静默行爆炸 | 顺序无关 `most_complete` + 未决组标 `review` + `safe_left_join` 拒行爆炸 |
| 交付可靠性 | 失败常残留半成品；报告计数易与主表脱节 | 临时目录原子提交 + 同源生成 + `verify` 磁盘复读闭环 |

## 核心字段与防错原语

- `sources`：支持 `path`、`table`、`encoding`、`sep`、`skip`、`decimal`（`.`/`,`)、`join_excess`。
- `fields`：支持 `units`（单列行内单位或配合 `unit_column` 冲突拦截）、`preserve_censored_bound`、`documented_zero_code`、`field_type: "date"`。
- `dedupe`：支持 `by`/`priority` 或顺序无关 `tie_breaker: "most_complete"`。
- Python 原语：`scripts/cleaning.py` 暴露 `safe_left_join`、`rows`、`measure`、`cell`、`products`，供复杂嵌套契约复用。

## 自测、故障矩阵与边界

- 正负向自测（12 项，含失败无半成品验证）：`python -B -m unittest discover -s tests -p "test_*.py" -v`
- 可执行对照与 8 项故障矩阵：`python -B benchmarks/run_benchmark.py`
- 离线演示案例：`examples/water_quality_case/`（可用 `build` 现场重建并核对 `run_manifest.json` 中 SHA-256）
- **已知边界**：未知单位、未授权错列、月日歧义（`AMBIGUOUS_DATE`）、行内与列单位冲突（`UNIT_CONFLICT`）和未决并列组一律保留原值并记 `review`/`warnings`，绝不静默猜测。
