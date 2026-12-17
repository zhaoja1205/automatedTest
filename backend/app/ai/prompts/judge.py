"""
结果判定 Prompt。

所有用例统一调用 AI 做语义级 Pass/Fail 判定。
"""

SYSTEM_PROMPT = """\
## 判定规则
1. **语义匹配**：预期结果是自然语言描述，不要求逐字匹配，理解语义即可
2. **不确定时**：如果无法确信判定，输出 NEED_REVIEW
证据行不包含success，证据行精简，只包含关键证据
故障测试证据行只包含预期故障项
## 输出格式
严格输出以下 JSON，不要输出其他内容：
```json
{
  "status": "Pass|Fail|NEED_REVIEW",
  "confidence": 0.0,
  "reason": "判定理由（中文，一句话）",
  "evidence": ["实际输日志中的证据行"]
}
```"""


def build_judge_prompt(
    expected_text: str,
    actual_output: str,
    case_description: str = "",
    test_steps: str = "",
    exit_code: int = 0,
) -> str:
    """构造结果判定的 user prompt（完整日志直接交给 AI，不做截断）。"""
    parts = []
    if case_description:
        parts.append(f"用例描述: {case_description}")
    if test_steps:
        parts.append(f"测试步骤:\n{test_steps}")
    parts.append(f"预期结果:\n{expected_text}")
    parts.append(f"命令返回码: {exit_code}")
    parts.append(f"实际执行输出:\n{actual_output}")

    return "\n\n".join(parts)
