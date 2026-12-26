# 证据规则：引文、数字、基线对照与复跑

本文件说明"证据是怎么算出来的"，供第三方按同一输入复跑并核对。

## 1. 页级证据映射（`page_evidence_mapping.json`）

对每一页的每条正文主张（最多 8 条）：

1. **确定候选来源**：有起始稿时，先用该页对应的源幻灯片（`source_index`）；否则用论文章节。
2. **定位**：
   - `verbatim`：主张去空白/标点后是来源文本的子串 → 引文取包含它的最短句子，`ratio=1.0`。
   - `fuzzy`：无子串命中时按 token 重合率（中文字符 + 英文/数字词，集合交集 / 较短集合）取最高，`≥0.85` 记 `fuzzy`。
   - `partial_match`：`0.55 ≤ ratio < 0.85`，表示"找到相关句但不是逐字"，需人工确认。
   - `unmatched`：`< 0.55`，**按缺口记录，绝不补写引文**。
   - `not_checkable`：主张短于 4 个有效字符（如作者行、页码），不计入分母。
3. **二级溯源**：起始稿来源的主张再用论文文本匹配一次，命中则写入 `paper_trace`（`{match, quote, locator, ratio}`），用于证明"起始稿内容本身可回溯到论文"。
4. **定位符**：`起始演示稿 slide N` 或 `论文 §章节 p.<PDF 页码>`（页码由 `pdftotext` 的换页符计数得到，无换页符时省略页码）。
5. `traced_rate = (verbatim + fuzzy + partial_match) / (claims_total - not_checkable)`，`verbatim_rate` 只算逐字命中。

## 2. 数字与图号门禁（`consistency.json`）

- **主来源**：案例给了起始稿时，起始稿就是被迁移的内容（`primary_source: deck`），论文只作溯源参考；
  没有起始稿时以论文为主（`primary_source: paper`）。
- 主来源 token：`数值+单位`、`图/Fig./Table/表 N`（按**编号**归一，`Fig. 1` 与 `图 1` 视为同一图）、纯数字。
- 副来源（论文）中未被成品引用的图号单列为 `secondary_fig_not_cited`，**只告警**——起始稿不必引用论文的每一张图。
- 输出侧 token：成品每页文本（**排除** date/footer/slideNumber 占位符，避免把模板日期当内容数字）。
- `missing_fig` / `missing_num_unit`：来源有、成品没有 → 记为缺失。
- `ungrounded_numbers`：成品有、来源没有的多位数/小数（一位整数视为序号噪音剔除）。
- `gate` 四态：`pass` / `warn_not_found` / `skipped_no_evidence`（+ `checked`、`rate`、`note`）。
- 立场：门禁是**咨询性**的——`warn_not_found` 进 `warnings`，不改 `status`；因为"来源里没有"可能是材料不全，而编造才是不可接受的。

## 3. 内容 diff（`content_diff.json`）

逐页把"规划页的源文本（标题+正文）"与"成品该页文本"对照：

| 分类 | 判定 | 含义 |
|---|---|---|
| `kept` | 归一化后是成品正文子串 | 未改写 |
| `moved_to_notes` | 不在正文、但在该页备注中 | 溢出移入备注（有意为之） |
| `rewritten` | 与某段成品文本 token 重合率 ≥0.6 | 疑似改写，需人工复核 |
| `dropped` | 以上都不满足 | 疑似丢弃，需人工复核 |
| `added` | 成品文本不在源文本中 | 模板自带页或规划新增内容 |

`rewritten`/`dropped` 任一非零 → `content_not_rewritten` 失败（major）。

## 4. 模板完整性（`template_integrity.json`）

对目标模板中的每个 `ppt/slideMasters/*.xml`、`ppt/slideLayouts/*.xml`、`ppt/theme/*.xml`：

- `raw_identical`：成品中同名字节完全一致（未被 python-pptx 重新序列化）。
- `c14n_identical`：字节不同但 canonical XML 相同（只是序列化差异，语义未变）。
- `changed`：两者都不同 → 说明母版/版式/主题被改写（"贴图冒充继承"的典型特征）。
- `missing`：成品中缺失该部件。

`ok = 有部件 && 无 changed && 无 missing`。这与 `verification.json` 的关系链检查互补：关系链证明"用的是哪个版式"，完整性证明"版式本身没被换掉"。

## 5. 导出一致性（`export_audit.json`）

| 检查 | 方法 | 失败含义 |
|---|---|---|
| `pdf_page_count_matches_slides` | `pypdf` → `pdfinfo` → PyMuPDF → `pdftotext` 换页符计数（多级回退，不依赖 PyMuPDF） | 渲染丢页或多余页 |
| `text_visible_in_pdf` | 每条正文按 **token 覆盖率**与该页 PDF 文本比对（`pdftotext -layout` 会把分栏文本交错，故不能用连续子串） | 覆盖率 <0.5 判"未见"，0.5–0.9 判"疑似截断" |
| `images_present_in_pdf` | `pdfimages -list` 逐页图片数 ≥ 成品图片数（工具缺失时记 `unknown`） | 图片在导出中丢失 |
| `png_preview_count_matches_slides` | PNG 张数 == 幻灯片数 | 预览不全 |

## 6. 基线对照与量化增益（`gain.json`）

同一运行内、同一份 `page_plan`，用 python-pptx **默认模板**重建一份对照稿（`/app/work/baseline.pptx`，不进交付目录），
再用同一套 `evidence.collect_evidence` 对两份稿子逐页对账，得到五维对比：

| 维度 | 计算 | 方向 |
|---|---|---|
| `fit_match_rate` | 成品 vs 基线各自的 `format_fit` 匹配率（主题字体、占位符几何、图片宽高比），`gain_pp = (out - baseline) × 100` | 越高越好 |
| `changed_pages` | 两稿逐页匹配向量不同的页数 | 越高说明换版越彻底 |
| `manual_fix_pages` | `deviations` 中有 `degradations/review/unresolved` 的页数 | 越低越好 |
| `number_gate` | 直接引用 `consistency.gate` | `pass` 最好 |
| `render_completeness` | PDF 页数 == 幻灯片数 | `true` 最好 |

这是**自测对照**（同一输入、同一环境、同一套检查脚本），不是平台基准分，也不宣称代表官方评分。

## 7. 他人如何独立复跑

1. `run_manifest.json` 给出每个输入文件与输出文件的 SHA-256、精确命令行、python/依赖/工具版本。
2. 在同一环境执行 `result.json.rerun.command`（或 `run_manifest.json.command`）。
3. 比对 `verification.json`、`template_integrity.json`、`export_audit.json`、`content_diff.json`：
   前三者与输入/环境强相关（字体替换会让 PDF 字体审计变化），`content_diff` 与 `checks` 应当一致。
4. 成品 pptx 由确定性 zip 规范化（固定时间戳 + 成员排序），同输入重复运行字节一致。
5. 逐页核对入口：`deviations.md`（每页"规划页序 / 成品第 N 张 / 目标版式 / 占位符映射 / 字号调整 / 降级 / 待复核"）。

## 8. 已知边界

- 引文匹配基于文本层；扫描版 PDF 无文本层时 `quote_evidence` 会大量 `unmatched`（如实记录，不做 OCR）。
- 表格内容不参与引文匹配，只参与数字门禁。
- 溢出判断是保守估算（每行字数 × 行高），最终以 `export_audit.json` 与 PNG 目检为准。
- 基线对照只覆盖"版式贴合"这一维度的可量化部分，不评价科学内容质量（那属于人工评审）。
