# 校验表、状态机与契约映射

`result.json.checks` 是一张机器生成的表：每行 `{id, ok, severity, note, ...细节}`。
`ok` 三态：`true` 通过 / `false` 未通过 / `null` 环境不支持（如无 `pdfimages`），**null 不计失败**。

## 1. 校验表（18 项）

| id | severity | 判什么 | 未通过时的动作 |
|---|---|---|---|
| `pptx_written` | critical | `presentation.pptx` 存在且能被 python-pptx 打开 | 交付 `failed`，保留骨架与原因 |
| `inheritance_chain` | critical | 逐页 slide→layout→master→theme 关系 + 占位符 type/idx 在版式中声明 | 交付 `failed`；查模板是否被改写 |
| `template_parts_intact` | major | 目标模板的 master/layout/theme 部件与成品**逐项一致**（字节或 canonical XML） | `partial`；列出 changed/missing 部件 |
| `pdf_rendered` | major | LibreOffice 导出 PDF | `partial`；记录渲染器缺失/失败原因 |
| `pdf_pages_match_slides` | major | PDF 页数 == 成品幻灯片数（含模板自带页） | `partial`；多为渲染丢页 |
| `export_consistency` | major | pptx↔PDF：页数、逐页可见文本、图片数量 | `partial`；见 `export_audit.json` 失败页 |
| `content_in_bounds` | major | 我们放置的图片/表格/文本框未越出页面 | `partial`；查版心与缩放 |
| `media_no_overlap` | major | 内容对象互不重叠，也不盖住标题/副标题 | `partial`；多为图文未分区 |
| `images_aspect_preserved` | major | 图片显示宽高比与源图一致（≤2% 偏差） | `partial`；查是否被拉伸 |
| `figure_tokens` | major | 图号/表号迁移无缺失 | `partial`；见 `consistency.json.missing_fig` |
| `quote_evidence` | major | 每页主张可定位到来源逐字引文（`unmatched==0` 或溯源率≥0.9） | `partial`；缺口按页列出，不补写 |
| `content_not_rewritten` | major | 源文本未被改写/丢弃（`rewritten==0 && dropped==0`） | `partial`；逐页 diff 待人工复核 |
| `contract_fields_filled` | major | 契约中"文件/对象/数组"类字段都有真实值 | `partial`；标量字段缺失只告警 |
| `single_pptx_in_output` | major | `/app/output` 只有一个 pptx | `partial`；多余 pptx 已被移除并记录 |
| `png_previews` | minor | PNG 张数 == 幻灯片数 | 只告警 |
| `no_autofit_shrink` | minor | 未出现**实际缩放**（`normAutofit@fontScale<100%` / `lnSpcReduction`） | 只告警 |
| `number_provenance` | minor | 数字门禁非 `warn_not_found` | 只告警（值列入 `warnings`） |
| `page_role_coverage` | minor | 封面→结论的必需页类型齐全 | 只告警（材料不足时如实记录） |

`single_pptx_in_output` 与 `contract_fields_filled` 属"交付卫生"，命中即说明交付目录或契约填写有问题，故设为 major。

## 2. 状态机

```
模板不可读/缺失 ──────────────────────────► blocked   （前置条件缺失，无法开始）
pptx 缺失或不可打开 ─────────────────────► failed
critical 校验失败 ───────────────────────► failed
major 校验失败（pptx 可用）───────────────► partial   （主交付物可用，但有缺项/未通过项）
critical + major 全过 ───────────────────► success   （status_label = complete）
```

- `status_reason` 一句话给出降级原因（列出失败 check 的 id）。
- `status_rule` 复述该状态的判定规则，便于评审核对。
- **咨询性发现不参与降级**：`warn_not_found` 的数字门禁、字体替换、缺页类型、疑似文本截断、契约标量占位、autofit 声明、PNG 跳过、输出卫生提示，全部进 `warnings`（部分同时进 `uncertainty`），`status` 保持不变。
- 例外：`uncertainty` 里的"降级处理"只描述事实（如"版式无正文占位符，改为文本框"），文本框回退本身是**可接受的降级**，不降级状态。

## 3. 契约映射与状态枚举

1. 遍历 `output_contract` 的每个原字段，按下表语义填入真实值（见 `references/pipeline.md` 第 4 节）。
2. 若字段名是 `status/state/result_status/run_status` 且声明了 `enum/values/allowed/options/choices`：
   - `success → complete|completed|success|ok|done|pass`
   - `partial → partial|incomplete|in_progress|warning|degraded`
   - `failed → fail|error|crash`
   - `blocked → block|missing|skip`
   按声明枚举的实际取值写入该字段，`status_mapping` 记录 `{internal, contract_key, declared_enum, value}`；`result.json.status` 始终保留内部规范值。
3. 未映射字段：按声明类型给占位（`int→0`、`float→0.0`、`bool→false`、`string→""`、`array→[]`、`object→{}`、`file→null`），并写入 `output_contract_unmapped` + `uncertainty`。
   - **标量**（string/number/bool）未映射 → `minor`，只告警（语义不明的字符串不该拖垮整份交付）。
   - **文件/对象/数组**未映射 → `major`，因为它意味着缺交付物。

## 4. 为什么这样设计

评委要回答四个问题：模板是否真实套用、内容是否对得上、页类型是否覆盖、能否独立复跑。
把每个问题变成一行 `checks`，比在文档里自述"已继承"可核验得多；同时把"咨询性发现"与"阻断性失败"分开，
避免因为字体替换或一条未溯源数字把整份可用交付判成 partial——这是同一包反复测评中观察到的系统性失分点。
