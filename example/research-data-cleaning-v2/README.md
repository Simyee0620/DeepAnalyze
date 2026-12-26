# 科研汇总表清洗与质控引擎（Research Data Cleaning Skill · v9-K）

> 本提交基于 Larry-Fr/folio-7c4e29 的公开 v9-K 做署名与文档/链接改编；上游无 license 文件，原始版权归作者，详见 UPSTREAM.md。

面向**已发表科研汇总表与仪器/数据库转录数据**的单/多表声明式清洗、精确有理数 SI 量纲代数、纯标准库 `.xlsx` 解析、近似主键互补合并、封闭契约兜底与动态磁盘终验引擎（100% Python 3.9+ 标准库，零第三方依赖）。

## 快速开始（3 步闭环）

```bash
# 1. 安全只读画像：生成 ≤32KB corpus-digest.md、profile-summary.md、source-snapshot.json 与保守 clean-spec.json
python -B scripts/clean_kit.py init --input ./input --workdir ./work --case ./input/case.json --output ./output

# 2. 对照 corpus-digest.md 与工单填写 ./work/clean-spec.json

# 3. 声明式清洗与原子交付（生成 cleaned、change-log、record-map、quality-report.json、data-quality-report.md 与 run-manifest.json）
python -B scripts/clean_kit.py build --spec ./work/clean-spec.json --input ./input --out ./output --case ./input/case.json

# 4. 动态磁盘终验（解析实际契约路径，核验只读哈希、零 NaN、零静默插补、算术守恒、.checkpoint_sha 与 checknums）
python -B scripts/clean_kit.py verify --input ./input --out ./output --case ./input/case.json --workdir ./work

# 5. 独立重建复核
python -B ./output/reproduce_clean.py ./input ./output_recheck
```

## 核心工程特性

- **零启发式误伤**：`init` 不私自切换多表、不截断复合主键、不把整数列误判为 `keep`、不擅自映射哨兵；契约感知早期检查点不写入调试脏键。
- **精确 `Fraction` 单位代数**：公吨 `'t'` 防词头碰撞（`ft`/`pt`/`ct` 绝不误转）、先有理数仿射再量化（`212 °F → 100 °C` 零漂移）、无量纲比例（`%`/`ppm`/`ppb`）隔离、等价 Unicode 单位（`℃==°C`/`µ==μ`）归一、防 `12C`/`10A` 样本号误吞。
- **全格式与跨小数点鲁棒性**：原生支持 CSV/TSV/JSON/JSONL/SQLite 与纯标准库 `.xlsx`、千分位逗号（`1,250.5`）、多编码打分、跨 `.` / `,` 来源 `consistent_superset` 互补合并与来源溯源。
- **封闭契约与零盲区 `verify`**：支持 JSON Schema `additionalProperties: false` 与 `$defs/$ref` 自适应兜底；`verify` 动态解析自定义文件名并校验 Markdown 报告 `checknums`。

## 验证与示例

- 全量正负向与对抗回归自测（22 项）：`python -B -m unittest discover -s tests -p "test_*.py" -v`
- 无硬编码真实可执行基准与 10 项故障矩阵：`python -B benchmarks/run_benchmark.py`
- 离线演示案例：`examples/water_quality_case/`
