# 交付前核对清单

分两层：**A 机器校验**（读 JSON，秒级）与 **B 人工目检**（逐页看 PNG）。A 层全绿再进入 B 层。

## A. 机器校验（`result.json.checks` 应全部 pass）

- [ ] `status == success`（`status_label == complete`）；若为 `partial`，`status_reason` 列出的失败项已逐条处理或如实说明
- [ ] `pptx_written` / `inheritance_chain`（critical）通过：`verification.json.ok == true`
- [ ] `template_parts_intact` 通过：`template_integrity.json.ok == true`（master/layout/theme 部件未被改写）
- [ ] `pdf_rendered` / `pdf_pages_match_slides` / `export_consistency` 通过：PDF 页数、逐页可见文本、图片与 pptx 一致
- [ ] `content_in_bounds` / `media_no_overlap` 通过：`bounds_report.json` 无越界、无内容重叠
- [ ] `images_aspect_preserved` 通过：图片宽高比与源图一致（≤2% 偏差）
- [ ] `figure_tokens` / `number_provenance`：图号无缺失；数字门禁非 `warn_not_found`（若是，已在 `warnings` 说明）
- [ ] `quote_evidence` / `content_not_rewritten`：每条主张可定位到逐字引文；`content_diff.json` 的 `rewritten/dropped` 为 0
- [ ] `page_role_coverage`：封面→结论的必需页类型齐全（材料不足时缺项已记录）
- [ ] `contract_fields_filled`：`output_contract` 每个字段都有真实值；`output_contract_unmapped` 只剩语义不明的标量
- [ ] `single_pptx_in_output`：`/app/output` 只有 `presentation.pptx` 一个 pptx
- [ ] `png_previews` / `no_autofit_shrink`：PNG 张数 == 页数；无实际缩放（`fontScale<100%`）

## B. 逐页目检（`slide-*.png`，看到可读字号）

- [ ] 封面：标题/副标题/作者行层次清楚，无重叠、无压边
- [ ] 每页标题位置一致（批量一致性），长标题换行不乱
- [ ] 正文与图表分区正确（左文右图 / 图上表下），无遮挡
- [ ] 图片未拉伸、未裁切；坐标轴与图例可读
- [ ] 表格不越界、列宽可读、表头与数据对齐
- [ ] 中英文混排无乱码/方框（字体替换已记录在 `render_record.json.fonts`）
- [ ] 页脚/日期/页码位置正确，页码随页序递增（native 域）
- [ ] 演讲备注存在且与该页内容相关（`speaker_notes.md`）

## C. 记录与复跑

- [ ] `deviations.md` 覆盖每一页：规划页序、成品第 N 张、目标版式、占位符映射、字号调整、降级、待复核
- [ ] `page_evidence_mapping.json` 每条主张有 `quote` + `locator`；`unmatched` 已作为缺口记录（未补写）
- [ ] `run_manifest.json` 含输入/输出 SHA-256、命令与版本；`result.json.rerun.command` 可直接复跑
- [ ] `warnings` 中的咨询性发现已逐条看过（未溯源数字、字体替换、缺页类型、疑似截断）
- [ ] `uncertainty` 写清了限制（缺失材料、降级处理、渲染环境）
