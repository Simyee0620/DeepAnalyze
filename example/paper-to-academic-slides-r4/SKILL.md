---
name: source-bound-slide-template
description: >-
  Use when an academic presentation must be migrated onto a SPECIFIED PPTX/POTX
  template with REAL master/layout/theme inheritance (never a screenshot
  background), while keeping the science, editability and per-page evidence.
  One offline command reads the template's masters/layouts/placeholders/theme,
  extracts the paper and/or starting deck, rebuilds every page on a real target
  layout with slides.add_slide(layout), restores footer/date/native slide
  numbers, verifies the slide→layout→master→theme OOXML chain and that the
  template's own master/layout/theme parts are unchanged, gates every number
  against the source text, renders PDF/PNG, and emits per-page deviations, a
  claim→quote evidence map, an export-consistency audit and a type-preserving
  result.json. Not for building a deck from scratch when no template must be
  honored.
---

# 学术 PPT 模板与格式适配（source-bound-slide-template）

把论文/起始稿迁到**指定模板**上：母版/版式/主题**真实继承**（不是截图背景），内容不改写，每页留下可复核的机器证据。

## 何时用 / 不用

- 用：案例给了目标模板（`.pptx/.potx`）+ 论文或起始稿，要交付可编辑 pptx、PDF/PNG 预览、逐页偏差与页级证据映射。
- 不用：没有目标模板（无从继承）；要从零写稿；需要重算统计或重绘原图。

## 输入 → 输出

输入：`/input/case.json`（`case_id` + `output_contract`）、`/input/task.md`、目标模板、论文、可选起始稿。
输出：`/app/output/presentation.pptx`（**唯一** pptx）、`presentation.pdf`、`slide-*.png`、`speaker_notes.md`、`deviations.md`、`result.json`（镜像全部契约字段）+ 证据 JSON（见「产物」）。

## 流程（一条命令，不要手工搬内容）

```bash
python3 /skills/weekly-skill/run.py --input /input --task /input/task.md \
    --work /app/work --out /app/output --deadline-seconds 800
```

- 安装路径不是 `/skills/weekly-skill` 时先 `ls /skills/*/SKILL.md`，把命令里的目录换成实际目录。
- 该命令**可在任意工作目录运行**（入口自带路径引导）；等价于在安装目录执行 `python3 -m slidefit.run`。
- 可选预检（约 2 秒）：`python3 /skills/weekly-skill/run.py --selfcheck`。

**第 1 次响应**：抄录 `case.json` 的 `output_contract` 全键与 `case_id`，立刻跑上面这条命令——它会先落 `result.json` 骨架，再干活，任何一步失败都有可核验记录。
**第 2 次响应起**：读 `result.json` 的 `checks` 与 `warnings`，按 `uncertainty` 补能补的（如显式指定 `--template/--paper/--deck`），必要时重跑一次。**对账/增益/偏差数字一律从脚本 JSON 复制，禁止手写或估算。**

## 执行协议（预算）

- 每案例 64 次模型请求 / 900 秒；本 Skill 的机械步骤只需 **1 次命令调用**（可选再加 1 次自检），其余预算留给读结果与补救。
- 熔断：超过 **48 请求 / 700 s** 立即停止可选步骤，交付现状并把未做项写进 `uncertainty`；剩余不足 180 s 时带 `--deadline-seconds <剩余秒数>` 重跑，run 会跳过 PNG/基线构建并仍落 `result.json`。

## 硬规则（违反即返工）

1. 只用 `slides.add_slide(目标版式)` 建页并填**真实占位符**；禁止截图背景/贴图冒充继承。判据：`verification.json.ok` 且 `template_integrity.json.ok`。
2. 输出数字必须**逐字**来自来源（`consistency.json.gate`）；图号/数值缺失写进 `uncertainty`，不改写、不四舍五入。
3. `/app/output` 只允许一个 pptx（`presentation.pptx`）；对照基线稿只写 `/app/work/baseline.pptx`。
4. 状态由校验决定：`success`（完成态）只在关键+主要校验全过时成立；咨询性发现（未溯源数字、字体替换、缺页类型）只进 `warnings`，**不得**把状态降为 partial。
5. 不编造数据、引文、分数或软件状态；材料缺失 → `blocked`，运行异常 → `failed`，都写明原因。

## 校验与状态（result.json）

`checks` 每行 `{id, ok, severity, note}`，`severity ∈ critical | major | minor | info`；`ok=null` 表示环境不支持该项（如无 pdfimages），不计失败。

- `status`：`success`（`status_label: complete`）/ `partial` / `failed` / `blocked`，附 `status_reason`。
- 只有 `critical`/`major` 失败才降级；`minor`/`info` 失败只出现在 `warnings`。
- `output_contract` 若声明 status 枚举，按枚举映射后写入该字段，映射过程记在 `status_mapping`。

## 异常与降级

| 情况 | 处理 |
|---|---|
| 模板缺失/不可读 | `blocked` 并写明原因，不造伪模板 |
| 版式缺正文占位符 | 文本框回退（置于标题/副标题下方），记入 `deviations` |
| 图与表同页 | 图上表下分区，避免重叠 |
| 长标题/多行正文 | 有界缩字号（正文≥12pt、标题≥20pt），溢出要点移入原生备注 |
| 图片文件缺失 | 跳过并记录，不静默丢弃 |
| 字体缺失 | 按回退链替换，`render_record.json.fonts` 如实记录替换 |
| 渲染失败/无 LibreOffice | 保留可编辑 pptx，`pdf_rendered` 失败 → `partial` |
| 图表/数值缺失 | 记入 `consistency.json` 与 `uncertainty` |

## 产物（/app/output）

- 交付：`presentation.pptx`、`presentation.pdf`、`slide-*.png`、`speaker_notes.md`、`deviations.md`、`result.json`
- 继承证据：`verification.json`（关系链）、`template_integrity.json`（母版/版式/主题部件逐项一致）、`template_catalog.json`
- 内容证据：`consistency.json`（图号/数值门禁）、`content_diff.json`（源文本→成品未改写）、`page_evidence_mapping.json`（逐条主张→逐字引文+定位）
- 版式与导出：`audit_evidence.json`（主题字体/几何/图片比例）、`export_audit.json`（pptx↔PDF 页数/可见文本/图片）、`bounds_report.json`（越界/重叠）、`coverage.json`（页类型 + 六类要素）
- 增益与复跑：`gain.json` + `baseline_evidence.json`（同内容无模板基线五维对比）、`run_manifest.json`（输入/输出 SHA-256 + 版本 + 命令）、`render_record.json`、`page_plan.json`

## 细节文档（按需读，不要全读）

- `references/pipeline.md`：9 步管线、产物字段字典、版式匹配规则
- `references/checks.md`：校验表语义、状态机、契约映射规则
- `references/evidence_rules.md`：引文/数字取证、基线对照、他人复跑方法
- `checklist.md`：交付前逐页目检清单

## 依赖与限制

- 必需 python3 + python-pptx + lxml；建议 Pillow（图片等比）、LibreOffice + poppler（PDF/PNG 与导出审计）。缺失时如实降级并记录，不崩。
- 不重算统计/显著性、不重绘原图（仅等比迁移）、不迁移 SmartArt/OLE/音频（记录限制）。
- 文本溢出为保守估算，最终以 `export_audit.json` 与 PNG 目检为准。
