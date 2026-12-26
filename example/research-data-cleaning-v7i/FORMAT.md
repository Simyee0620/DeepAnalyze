# 清洗执行示例与适用边界

安装只需 Python 3.11 标准库。在本地从 Skill 根目录运行 `python -B scripts/example.py`。脚本只使用临时目录。下方为脱敏示例，所有值均为教学构造。

| sample | v | unit |
|---|---|---|
| X | 12555 | µg/L |
| Y | ND | mg/L |
| Z | 0 | mg/L |

规则 U1 将 µg/L 乘 0.001，mg/L 保持不变，目标 mg/L。先按原始标记分流，再换算，按未舍入的目标值判上限 12.554，最后十进制四舍五入两位。输出示例为 X 的 12.56（high）、Y 的空值（nd）、Z 的 0.00（ok）。3 条保留，1 次转换，1 条非数值，1 条超限。包含来源和原值的日志可逐条核对。

## 根据实际数据替换

- scripts/example.py 可直接改为读取实际路径和规则。原始文件指纹可用 fingerprint(paths)。rows 支持 CSV、TSV、JSON 记录或 columns/rows、JSONL、SQLite 指定表。可用 source= 显式区分同名文件。数据库不保证原始数值文本精度，不能恢复数据库已丢失的尾零。原始数值文本与 JSON 数字均可按字符串计算，Token 子类区分 JSON 数字，kind 标识来源。
- marks 使用去掉两端空白后的原文字符串，缺键与空值可分别以 ABSENT 和 None 为键，字典逐列设置。默认不认定任何数值哨兵。未知单位、无法解释的字符串、区间等保留原文，按工单分流。单位不同但换算因子为 1 可传 converted=True。小数逗号用 decimal=','，舍入模式可传 rounding='ROUND_HALF_EVEN'。无明确单位依据不执行换算。
- products(events,drops=drops,ties=ties) 生成宽表、逐格溯源、按字段统计。rows 的 ref 是文件名:数据行序号（首条为 1），数据库为 文件名/表:序号。排序前绑定来源。主表以 key 聚合，重复 key 和指标须先确定处理方式。非数值率包括所有非数值，缺失率只统计字典明确的缺失类别。报告按工单决定分母，另计未决与剔除。缺少修订规则时不得自行删近似重复。记录胜者、原键、决策规则与所在文件。
- 在 result.json 中按 output_contract 填真实业务字段、case_id 与规定状态。若无明确命名，主表、台账、报告可用 cleaned_table、change_log、quality_report 指向同目录相对路径。按题保留证据来源和限制，分清未报告与运行失败。封闭契约只写允许的字段。check 只核对传入的事实，不能证明科学结论正确。旧 inspect/audit CLI 供历史兼容。
