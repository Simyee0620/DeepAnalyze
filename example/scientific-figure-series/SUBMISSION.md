# 科研绘图·系列图的素材与风格统一 — 提交说明

- **作品**：`scientific-figure-series`（可复用的系列科研插图风格锁定与素材复用 Skill）
- **版本**：`1.0.1`
- **入口**：`SKILL.md`
- **GitHub**：`https://github.com/Simyee0620/DeepAnalyze/tree/main/example/scientific-figure-series`
- **提交包类型**：纯文本文件（`.md`、`.json`、`.py`、`.txt`）；不含 PNG/PDF/PPTX 等二进制文件。运行时生成的图和资源在 ` /app/output`，不进入本提交包。

## 好任务

本 Skill 面向**系列科研插图的“素材复用 + 风格统一”**：同一对象在不同图稿中本来可能有不同的画法、颜色或字体，新增/替换一张图时又不应该重新定义一套视觉语言。适用对象包括：

- 论文、组会或答辩中的多张流程图、机制图、材料/器件/生物过程示意图；
- 同一对象反复出现、需要保持一致对象画法的系列图；
- 已有图稿中某一张被新增或替换，但要求沿用既定素材映射和样式规则的情况。

典型输入：图稿/对象说明、可用图片素材或参考图、明确样式要求、输出契约。期望产出：统一后的系列图（可编辑 SVG + PNG preview）、可继续复用的对象→素材映射、可继续复用的样式配置、满足 `output_contract` 的 `result.json`。

它明确**不处理**：从零发明科学结论、编造实验数据、重新设计实验方案、重绘精确数据曲线而不使用原始数据、替用户完成论文写作、或用“新画风”覆盖案例明确要求的素材/数量/颜色规则。

为什么值得做：这张图最难的不是“生图”，而是跨图保持一致。让模型直接重绘整张图会改动标签、节点数、箭头和面板；而给每张图单独写提示词又会造成字体、对象画法和配色漂移。把“对象素材”和“版式/文字”拆开，才能同时做到风格统一、科学内容可保留、后续可复用。

## 好作品

入口是 `SKILL.md`。包内分工：

- `SKILL.md`：给 AI 的完整作业流程、不可违反的规则、命令和失败处理；
- `scripts/figureseries.py`：样式/字体解析、场景布局、SVG 与 PNG 的核心渲染；
- `scripts/intake_case.py`：不对未知 case schema 做武断解释，而是输出结构、文件、图像和 `output_contract` 摘要，迫使 AI 显式映射；
- `scripts/asset_prompt_pack.py`：为缺失对象生成固定风格前缀/后缀、调色板、负面提示、参考图与种子的提示包；
- `scripts/normalize_asset.py`：对生成/提供对象做去背景、裁切、统一尺寸与颜色提示；
- `scripts/audit_content.py`：把源图标签（SVG `<text>`、可选栅格 OCR、labels sidecar）与输出标签对比，报告 missing/extra；缺失的 SVG/sidecar 标签会阻止通过，OCR 缺失只作为警告；
- `scripts/build_series.py`：从 `series_plan.json` 渲染真实 SVG/PNG，并把样式、映射、素材和计划复制成可移植输出；
- `scripts/validate_series.py`：核验图稿、内容覆盖、对象映射、风格锁、PNG/SVG 与输出契约；
- `scripts/build_result.py`：根据 case 的 `output_contract` 组装 `result.json`，对未知字段显式列 unresolved（不假装完成）。

核心设计：

1. **只让生图模型画对象素材，不让它画整张图**。`SKILL.md` 明确规定一张图只生成一个孤立对象；标签、节点、箭头、面板、计数和版式由可编辑矢量场景产生。这样既利用生图模型的画法/质感能力，又避免其破坏科学内容。
2. **一个逻辑对象只有一个 canonical 素材**。`asset_map.json` 绑定 logical object → canonical file/vector，并记录 provided variants、使用图、来源。不同图不各自生成/选择同类对象的变体。
3. **先冻结样式再作图**。`style_config.json` 锁定画布、调色板角色、唯一字体家族/字号层级、描边、节点/面板/连线、布局和生成 prompt。优先级为 case 明确规则 > 已有批准配置 > 参考图 > 默认 fallback。
4. **先做内容清单再做图**。每张图在 `content_check` 中记录必需标签、节点/边/面板数量、方向、对象计数；`validate_series.py` 与实际场景对比。旧图→新图不能少一个节点、改一个标签或把 LR 变成 TB。
5. **用图结构统一版式**。支持卡片/无框图标/纯文字/徽标节点、准确标签、重复对象计数（`count`）、箭头/虚线/双向/抑制边、多面板、标题/子标题、自动分层/网格布局与手工坐标。边标签按可用间隙换行，自动布局为标签预留空间；`panel_layout`/`panel_cols`/`panel_rows` 控制多面板排布；legend/node 重叠会变成警告。相同对象节点在视觉上共用同一图标和相同节点框架，边/箭头/字体/颜色由同一配置驱动。
6. **可继续复用**。新增/替换图保持同一 `style_config.json` 和 `asset_map.json`；已有对象沿用原 `asset_id`；只有新对象才新增 canonical asset。`mode`、`replaces`、`source_figure` 和 `revision` 记录变更。
7. **真实输出与诚实降级**。生成物是真实 SVG/PNG；缺失图像工具/字体/素材/OCR/输出契约字段时记录限制，不用假图或未检查的断言替代。

## 好效果

以下都是本地合成回归，不是官方固定案例得分，也不是基础 Agent 对比。

### 已做验证

| 验证 | 结果 |
|---|---|
| 合成电池回收系列（`examples/min_example`） | 3/3 张图真实生成 SVG+PNG；11 个节点、8 条边、7 个 canonical 矢量素材；`validate_series.py` 最终 `pass`，0 error / 0 warning；0 标签溢出 |
| 内容核验 | 3 张图的 required node/edge count、方向、required labels、required object counts 全部通过；同一逻辑对象跨 3 图只用同一个 asset id |
| 源图标签核对 | 3 个源 SVG 提取 32 个标签，输出 32/32 覆盖，missing/extra 均为 0；故意把 `Pyrometallurgy` 改为 `Pyro processing` 后审计返回 `fail`，报 1 个 missing、1 个 extra |
| 替换图 | `fig-03` 标为 `mode: replaced`，原始/所需标签、对象计数与同一 `spent_cell`/`cathode_powder` 复用通过 |
| 新增图复用 | 添加 `fig-04`（`mode: added`），不修改 style config 和 asset map，仅复用已有对象；4/4 图渲染成功，15 节点/11 边，内容验证通过 |
| 图像/字体/布局 | 实际查看生成的 SVG/PNG；同一字体家族、调色板、卡片几何、箭头与标签样式跨图一致；无节点/标签遮挡（示例配置下） |
| 长边标签布局 | 4 节点、3 条长边标签的自动布局测试：为标签扩展间隙并换行，渲染无 warning、无标签溢出 |
| 栅格素材路径 | 600×400、白底对象经 `normalize_asset.py` 变为 357×297 RGBA，背景连通区移除；嵌入图后 SVG/PNG 渲染成功 |
| 提示包 | 一个缺失对象得到 1 条固定风格 prompt（palette/负面词/aspect/seed） |
| 输入适配 | `intake_case.py` 对合成 case 输出结构报告并识别图像；最终映射由 agent 显式写入，不让脚本猜 |

### 已知限制

- **没有拿到本题固定测试案例**。本机存在 Wenyon/bohr 相关程序，但 Wenyon 数据需要登录，且本机应用控制策略阻止未签名的 Bohrium 二进制；无法下载 4 个公开测试输入。以上均为自备合成回归，不是官方得分或案例覆盖结果。
- **无法在本地运行生图模型**。prompt pack、背景去除、尺寸统一和把生成素材嵌入 SVG/PNG 的链已实测；实际图像模型对不同风格的还原质量和对象语义正确性未能在本地验证，这部分由平台运行时和图像评测判断。
- 场景模型最适合**结构化科研示意图**（节点、面板、连线、标签、计数）。若输入是任意数据坐标图、复杂自由插画或带大量任意曲线的图，需要扩展场景原语或使用整幅 raster asset；当前 vector fallback 仅支持简单形状。
- SVG 布局/文字/形状可编辑，对象插图是嵌在 SVG 中的 canonical 图像；不是把生图对象重新矢量化。
- 若运行时只能提供 SVG 资产而没有可选 `cairosvg`/其他栅格器，PNG 组合会明确失败并要求先转换；不会假造 PNG。
- 案例 schema 未知性仍需要 AI 按 `references/case_adapter.md` 做显式映射；Skill 不自带测试案例，也不假定所有案例字段名相同。
- 源图标签审计依赖 SVG 文本、可选 OCR 或 AI vision 提供的 labels 文件；若源图是栅格且运行时没有 OCR/vision，审计状态会是 `unavailable`，此时仍要人工核对，不能把 unavailable 当 pass。
- 这里没有声称达到某个官方分数；不编造 benchmark 打分。

GitHub 公开链接见 `GITHUB_URL.txt` 第一行。提交包本身包含全部 Skill 源文件，不依赖 GitHub 才能运行。
