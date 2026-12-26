# 最小调用示例（示意，非正式案例结果）

> 本示例只说明接口与流程；示意输入输出**不是**平台正式案例的结果，正式结果由平台用固定案例运行产生。

## 1. 输入目录 `/input`

```
/input/
├── case.json
├── task.md
├── template.pptx      # 目标模板（含母版/版式/主题）
├── paper.md           # 论文（或 .pdf/.txt）
└── start.pptx         # 可选：起始演示稿
```

`case.json` 示例：

```json
{
  "case_id": "example-case",
  "task_instruction": "把起始稿迁移到 16:9 模板，保留图号与数值",
  "output_contract": {
    "pptx": {"type": "file", "description": "editable pptx with inherited master/layout"},
    "pdf": {"type": "file", "description": "rendered pdf preview"},
    "deviations": {"type": "file", "description": "per-page deviation record"},
    "page_evidence_mapping": {"type": "file", "description": "claim-level evidence map"},
    "status": {"type": "string", "enum": ["complete", "partial", "failed"]}
  }
}
```

## 2. 运行（任意工作目录）

```bash
python3 /skills/weekly-skill/run.py --input /input --task /input/task.md \
    --work /app/work --out /app/output --deadline-seconds 800
```

可选预检：`python3 /skills/weekly-skill/run.py --selfcheck`

## 3. 输出 `/app/output`（节选）

```
presentation.pptx            # 真实继承母版/版式的可编辑文件（唯一 pptx）
presentation.pdf  slide-*.png  speaker_notes.md
result.json                  # case_id + 全部契约字段 + status/checks/warnings/uncertainty
verification.json            # OOXML 继承关系链核查
template_integrity.json      # 母版/版式/主题部件与模板逐项一致
export_audit.json            # pptx ↔ PDF 页数/可见文本/图片一致性
bounds_report.json           # 越界与内容重叠
coverage.json                # 页类型覆盖 + 六类要素
consistency.json             # 图号/数值门禁
content_diff.json            # 源文本 → 成品文本逐条对照
page_evidence_mapping.json   # 逐条主张 → 逐字引文 + 定位
gain.json  baseline_evidence.json   # 同运行无模板基线五维对照
run_manifest.json  render_record.json  page_plan.json
deviations.json/.md          # 逐页偏差（含成品幻灯片序号）
```

## 4. 结果判读

- `result.json.status`：`success`（`status_label: complete`）/ `partial` / `failed` / `blocked`，`status_reason` 给原因；
- `checks`：18 项 pass/fail 表，`critical`/`major` 失败才会降级，`minor`/`info` 失败只出现在 `warnings`；
- `verification.json.ok == true` 且 `template_integrity.json.ok == true` → 母版/版式/主题继承真实且未被改写；
- `consistency.json.gate.state == "pass"` → 输出数字全部逐字来自来源；
- `content_diff.json` 的 `rewritten`/`dropped` 为 0 → 源文本未被改写或丢弃；
- `warnings` 是咨询性发现（字体替换、缺页类型等），不影响状态，但应逐条看过。
