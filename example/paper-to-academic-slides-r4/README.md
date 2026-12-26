# 学术 PPT 模板与格式适配 — source-bound-slide-template (MIT R4 derivative)

> 本提交基于 Li Huicong（hcl274）MIT 许可的公开作品 R4 做文档/调用入口改编，原始 LICENSE 与作者署名保留；详见 UPSTREAM.md。

对应赛题：**P2-09 学术 PPT 模板与格式适配**（`ppt-710fbc72`）。安装根即本目录（`SKILL.md` 在顶层）。

## 一句话

把论文/起始稿迁到**指定模板**上，母版/版式/主题**真实继承**（`slides.add_slide(真实版式)`，不是截图背景），
内容不改写、数字可溯源，并留下逐页可复核的机器证据（继承链、模板部件完整性、导出一致性、引文映射、量化增益、复跑清单）。

## 快速开始（一条命令，可在任意目录运行）

```bash
python3 /skills/weekly-skill/run.py --input /input --task /input/task.md \
    --work /app/work --out /app/output --deadline-seconds 800
```

- 安装目录不是 `/skills/weekly-skill` 时：`ls /skills/*/SKILL.md`，把命令中的目录换成实际路径。
- 等价写法（在安装目录内）：`python3 -m slidefit.run --input /input ...`。
- 可选预检（约 2 秒，不跑管线）：`python3 /skills/weekly-skill/run.py --selfcheck`
  输出模块/依赖/渲染器在位情况；渲染器缺失只是提示，不影响自检结论。

### 输入

```
/input/case.json      # case_id + output_contract（状态枚举可选）
/input/task.md        # 任务说明（可选）
/input/template.pptx  # 目标模板（.pptx 或 .potx）
/input/paper.pdf|.md  # 论文（可选）
/input/start.pptx     # 起始演示稿（可选）
```

模板/起始稿的归类**只看文件名**并按优先级判定（`.potx` → `template.*` 精确 → 前缀 → 含子串兜底），
路径里的 `template` 子串不会造成误判；也可用 `--template/--paper/--deck` 显式指定。

### 输出（`/app/output`）

| 类别 | 文件 |
|---|---|
| 交付 | `presentation.pptx`（**唯一** pptx）、`presentation.pdf`、`slide-*.png`、`speaker_notes.md`、`deviations.md`、`result.json` |
| 继承证据 | `verification.json`、`template_integrity.json`、`template_catalog.json` |
| 内容证据 | `consistency.json`、`content_diff.json`、`page_evidence_mapping.json` |
| 版式与导出 | `audit_evidence.json`、`export_audit.json`、`bounds_report.json`、`coverage.json` |
| 增益与复跑 | `gain.json`、`baseline_evidence.json`、`run_manifest.json`、`render_record.json`、`page_plan.json` |

`result.json` 镜像 `output_contract` 的**每个原字段**，并带 `case_id`、`status`（`success/partial/failed/blocked`）、
`status_label`（`complete` 等）、`status_reason`、`checks`（18 项 pass/fail 表）、`warnings`（咨询性发现）、
`uncertainty`（限制）、`change_log`（修改记录）、`sources`。

## 依赖与回退

| 依赖 | 用途 | 缺失时 |
|---|---|---|
| python3 + python-pptx + lxml | 建页/占位符/OOXML 校验 | 无法运行（`--selfcheck` 会指出缺哪个模块） |
| Pillow | 读取图片原始尺寸以等比缩放 | 图片按声明尺寸放置，`degradations` 记录 |
| LibreOffice（`soffice`/`libreoffice`） | 导出 PDF 预览 | 保留可编辑 pptx，`pdf_rendered` 失败 → `partial`，原因写入 `uncertainty` |
| poppler（`pdftoppm`/`pdftotext`/`pdfimages`/`pdfinfo`/`pdffonts`） | PNG 预览、导出一致性审计、字体审计、PDF 页数 | 对应检查记 `unknown`/跳过，不影响 pptx |
| pypdf / PyMuPDF | PDF 页数（多级回退的最后选择） | 自动改用 `pdfinfo` 或 `pdftotext` 换页符计数 |

不安装 pip 包、不访问网络；所有降级都写入 `result.json`，不静默。

## 目录

```
submission/
├── SKILL.md                  # Skill 本体（执行协议/硬规则/校验与状态/异常表/产物）
├── run.py                    # 绝对路径入口（任意 cwd 可运行）
├── README.md                 # 本文档
├── SUBMISSION.md             # 好任务/好作品/好效果 + 量规→证据索引
├── checklist.md              # 交付前逐页目检清单
├── GITHUB_URL.txt            # 作品公开链接（两行：URL + SKILL.md）
├── LICENSE                   # MIT
├── references/               # 按需读的细节（不要全读）
│   ├── pipeline.md           # 9 步管线 + 产物字段字典 + 版式匹配 + 契约映射
│   ├── checks.md             # 18 项校验语义 + 状态机 + 枚举映射
│   └── evidence_rules.md     # 引文/数字取证 + 基线对照 + 复跑方法
├── examples/EXAMPLE_NOTE.md  # 最小调用示例（示意，非正式案例结果）
└── slidefit/                 # 实现包
    ├── run.py                # 编排 + 预算守卫 + 契约镜像 + 状态判定
    ├── template.py           # 模板解析（母版/版式/主题/占位符/指纹）
    ├── content.py            # 内容抽取（论文含 PDF 页码 / 起始稿按段落）
    ├── apply.py              # 角色识别、版式匹配、真实继承、页脚页码恢复
    ├── verify.py             # OOXML 关系链与占位符/媒体校验
    ├── consistency.py        # 图号/数值门禁（四态）
    ├── evidence.py           # 逐页格式对账（字体/几何/图片比例/effective_level）
    ├── baseline.py           # 无模板基线对照（写 /app/work）+ 五维增益
    ├── audit.py              # 模板完整性/导出一致性/覆盖/引文/diff/越界/环境/清单
    ├── render.py             # LibreOffice PDF/PNG + 字体替换审计
    ├── selfcheck.py          # 交付包自检
    └── utils.py              # 单位/字体/折行估算/输入发现/确定性 zip
```

## 本地自测（开发用，不属于安装包）

```bash
cd <题目录>
python3 tests/run_tests.py            # 12 项：继承/尺寸/占位符/备注/确定性
python3 tests/run_tests_extended.py   # 58 项：CJK/长标题/多图/宽表/溢出/门禁/增益/预算/文档
python3 tests/run_tests_audit.py      # 42 项：完整性/导出一致性/覆盖/引文/diff/状态机/清单/入口
python3 tests/e2e_fixture.py /tmp/e2e-ppt-710fbc72   # 生成端到端合成案例
```

测试用临时目录中生成的合成夹具（不提交二进制），断言 `verification.json.ok`、页面尺寸来自目标模板、
图号/数值无缺失、降级有记录、状态不被咨询性发现降级。

## 已知限制

- 不重算统计与显著性；不重绘原始图表（仅等比迁移）；不迁移 SmartArt/OLE/音频（遇到时记录限制）。
- 文本溢出是保守估算，最终以 `export_audit.json` 与 PNG 目检为准。
- 扫描版 PDF 无文本层时，引文映射会如实报告大量 `unmatched`（不做 OCR）。
- 基线对照是同输入、同环境的**自测对照**，不代表平台评分。
