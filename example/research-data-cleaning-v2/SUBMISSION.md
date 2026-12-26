# 科研汇总表清洗 v9-K · 参赛说明

> 本提交为 Larry-Fr/folio-7c4e29 公开 v9-K 的署名改编；上游无 license 文件，版权归原作者，详见 UPSTREAM.md。

## 好任务
按论文转录工单恢复单表或多表汇总数据中可证实的测量值与样本身份。保留原文、真零、未检出、截尾限边界、缺失原因与异常值，避免静默插补、单位精度漂移、词头误转或从汇总统计反推个体。

## 好作品
以 `v7_I`（官方 `75.3333`）为稳健基座，结合对历史版本与实证探针（Probe 0~5）的逐项修复，全模块 100% Python 3.9+ 标准库实现且每个脚本严格 `≤ 400` 行：
1. **沙盒防污染护栏（`guardrails.py`）与安全 `init`**：三目录隔离、`source-snapshot.json`、≤32 KB `corpus-digest.md`、契约感知早期检查点 + `.checkpoint_sha`（绝不写非契约调试键）、`run-manifest.json` 残留隔离，并彻底消除启发式误切多表与误判主键。
2. **精确有理数 SI 引擎与全格式支持（`units_engine.py` / `table_probe.py` / `cleaning.py`）**：先 `Fraction` 仿射再量化（`212 °F → 100 °C` 零漂移）、`'t'` 防 `ft`/`pt`/`ct` 碰撞、Unicode 等价单位归一、千分位逗号、多编码打分、纯标准库 `.xlsx` 解析、跨小数点安全 `consistent_superset` 合并与 `safe_left_join`。
3. **全量交叉核验、封闭契约兜底与动态 `verify`**：恢复全量 `cross_check()` 与 `cleaning.check()`；自适应 `additionalProperties: false` / `$ref`；`verify` 动态解析自定义交付路径并执行 `NaN`/零插补/算术守恒/`checknums` 全核对。

## 好效果
- 本地全量正负向与对抗回归自测（`tests/test_suite.py`）：`22 / 22` 全通过，100% 覆盖 Probe 0~5 实证缺陷。
- 本地无硬编码可执行基准（`benchmarks/run_benchmark.py`，5 案例 + 10 项故障矩阵，非官方隐藏案例）：v9-K `5 / 5` 通过（`15 / 15` 目标单元格 `0` 错、`verify` 全通过、`reproduce_clean.py` SHA-256 一致），真实运行朴素脚本共产生 `14` 处错误单元格与 `2` 次文件崩溃；10 项故障矩阵拦截 `10/10`（基线 `0/10`），合法重排与真零误报 `0`。
- 合规体检 `check_submission.py` 达成 **`0 FAIL / 0 WARN`**。
- 历史平台实测：`159992`（71.33）→ `171116`（73.33）→ `171266`（74.33）→ `181472`（75.00）→ `181625`（75.33）；v9-K 待本地盲测胜出并获批准后提交评测。
