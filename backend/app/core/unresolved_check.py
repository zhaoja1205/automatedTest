"""用例可执行性预检：识别「本身无法执行」的用例，返回 Unresolved 原因（Phase 2.4）。

与 NA 的区别：
- NA（CommandParser.should_mark_na）：用例写了「待补充 / TBD」，属于用例本身暂不做；
- Unresolved：用例应当执行，但当前用例内容不足以形成可执行命令（步骤里是
  ``<待补充>`` 占位、没有任何命令、故障用例没写故障名），强行跑只会产生
  无意义的日志和无结论的状态。

两者都在执行前判定，都不下发测试步骤。
"""
import re
from typing import List, Optional, Tuple

# 步骤里明确写出的占位符。整段为空反而可能是「本用例只观察日志」，不算未决；
# 但既然写了占位符，就说明用例还没写完。
_PLACEHOLDER_PATTERNS = (
    r'<待补充>',
    r'【待补充】',
    r'<待填写>',
    r'<待确认>',
    r'<TODO>',
    r'\{\{.*?\}\}',          # 模板变量没被替换
    r'\$\{.*?\}',
)

# 故障注入用例：预期结果提到故障名（如 SENSOR_FAULT / IMX728_CLKMON_ERROR），
# 但合并文本里找不到任何具体名字时判为未决。
_FAULT_INTENT_PATTERNS = (
    r'故障注入', r'注入.*故障', r'故障报出', r'观察.*故障', r'查看.*故障',
    r'fault\s*inject', r'inject.*fault',
)
# 故障名是英文大写标识符；中文与标识符紧挨着写法很常见（如「查看到SENSOR_FAULT故障报出」），
# 不能用 \b —— Python 里中文也属于 \w，紧邻中文时 \b 不成立会漏判。
_FAULT_NAME_RE = re.compile(
    r'(?<![A-Za-z0-9_])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![A-Za-z0-9_])')

# 步骤里提取命令时跳过纯说明行
_STEP_PREFIX_RE = re.compile(r'^\s*\d+[、.．]\s*')


def _step_texts(test_steps: str) -> List[str]:
    from app.core.command_parser import CommandParser

    if not test_steps:
        return []
    numbered = CommandParser.parse_steps_numbered(test_steps)
    if numbered:
        return [text for _, text in numbered]
    return [s for s in CommandParser.parse_steps(test_steps) if s]


def _find_placeholder(text: str) -> Optional[str]:
    for pattern in _PLACEHOLDER_PATTERNS:
        match = re.search(pattern, text or "")
        if match:
            return match.group(0)
    return None


def _looks_like_prose_command(step: str) -> bool:
    """步骤里没有可执行命令，只有中文说明（例如「确认系统正常」）。"""
    body = _STEP_PREFIX_RE.sub("", step or "").strip()
    if not body:
        return True
    # 含 ASCII 字母/数字/斜杠/点/连字符 → 当成可能在描述命令
    return not re.search(r'[A-Za-z0-9/._\-]', body)


def check_unresolved(case: dict) -> Tuple[bool, str]:
    """判断用例当前是否「不可执行」。

    返回 ``(unresolved, reason)``；``reason`` 为空表示可以执行。
    ``case`` 支持 dict，字段与 ``TestCase`` 一致：test_steps /
    expected_result / prerequisites / description。
    """
    steps = str(case.get("test_steps") or "")
    expected = str(case.get("expected_result") or "")
    prereq = str(case.get("prerequisites") or "")
    desc = str(case.get("description") or "")
    fields = (steps, expected, prereq, desc)
    combined = "\n".join(fields)

    # 1) 占位符未替换：用例还没写完
    for field_name, text in zip(("测试步骤", "预期结果", "前置条件", "用例描述"), fields):
        token = _find_placeholder(text)
        if token:
            return True, f"{field_name}里还有未替换的占位符 {token}"

    # 2) 测试步骤为空或只是说明文字 → 无从执行
    texts = _step_texts(steps)
    if not texts:
        return True, "测试步骤为空，没有可执行内容"
    executable = [t for t in texts if not _looks_like_prose_command(t)]
    if not executable:
        return True, "测试步骤里没有可执行命令，只有文字说明"

    # 3) 故障注入用例：没说清注入哪个故障
    wants_fault = any(re.search(p, combined, re.IGNORECASE) for p in _FAULT_INTENT_PATTERNS)
    if wants_fault:
        names = [
            n for n in _FAULT_NAME_RE.findall(combined)
            # 排除通用状态词
            if not n.startswith(("TODO", "TBD", "NA"))
        ]
        if not names:
            return True, "故障注入用例没有写明故障名（如 SENSOR_FAULT），无法确定注入目标"

    return False, ""
