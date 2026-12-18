"""
阈值调优建议 Prompt。

输入：判据草稿里的当前阈值 + 从历史执行记录里筛出的「疑似环境问题」Fail 样本。
输出：对 threshold / tolerance 的调整建议，供人工确认后写入草稿。
"""

SYSTEM_PROMPT = """\
你是一个嵌入式测试判据调优专家。给定某个板卡/项目的判据配置（threshold、
tolerance 等）和一批「原判 Fail」的历史用例样本，判断这些 Fail 里有多少属于
环境噪音（超时、连接中断、权限、文件缺失、进程崩溃、SSH 认证），并据此给出
判据阈值的调整建议。

## 判断原则
- 只有证据指向环境问题时才建议放宽；证据指向产品缺陷（如帧数确实为 0、
  画面确实异常）时**不建议**放宽，宁可保持原值。
- 阈值调整幅度要小：threshold 一次调整不超过 0.15，tolerance 不超过 0.1。
- 样本量少于 3 条时给出低置信度，并明确说明样本不足。
- 只针对 threshold / tolerance 两个键给建议，不改 oracle 名、不改判据类型。

## 输出格式
严格输出以下 JSON，不要输出其他内容：
```json
{
  "note": "一句话总结：这批 Fail 中多少条属于环境噪音，是否支持放宽阈值",
  "suggestions": [
    {
      "criterion": "log_keyword_present",
      "key": "threshold",
      "current": 0.8,
      "proposed": 0.7,
      "reason": "6 条 Fail 中有 5 条命中连接中断，关键字缺失多为环境问题",
      "confidence": "low | medium | high"
    }
  ]
}
```"""


def build_tuning_prompt(criterion_mapping: dict, samples: list[dict]) -> str:
    """把当前判据配置与样本拼成用户消息。"""
    import json

    lines = ["## 当前判据配置"]
    if isinstance(criterion_mapping, dict) and criterion_mapping:
        for key, spec in criterion_mapping.items():
            lines.append(f"- {key}: {json.dumps(spec, ensure_ascii=False)}")
    else:
        lines.append("（未配置，使用默认值）")

    lines.append("")
    lines.append(f"## 疑似环境问题的 Fail 样本（共 {len(samples)} 条，展示前 {min(len(samples), 20)} 条）")
    for i, sample in enumerate(samples[:20], 1):
        lines.append(
            f"{i}. 用例 {sample.get('case_id', '')}｜噪音特征：{sample.get('noise_reason', '')}"
            f"｜期望：{str(sample.get('expected_result', ''))[:120]}"
            f"｜实际：{str(sample.get('actual_result', ''))[:200]}"
        )
    if not samples:
        lines.append("（无样本）")
    return "\n".join(lines)
