"""个人敏感信息脱敏：发给模型之前把手机号、邮箱、身份证号、详细地址替换成占位符。

姓名不脱敏——简历证据里经常需要姓名上下文，且单靠规则无法可靠识别。
"""

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ID_CARD", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?86[\s\-]?)?1[3-9]\d[\s\-]?\d{4}[\s\-]?\d{4}(?!\d)")),
    ("PHONE", re.compile(r"(?<!\d)\+?\d{1,3}[\s\-]\(?\d{2,4}\)?[\s\-]\d{3,4}[\s\-]\d{3,4}(?!\d)")),
    ("WECHAT", re.compile(r"(?:微信|wechat|WeChat|vx|VX)\s*[:：]?\s*[A-Za-z][\w\-]{5,19}")),
    ("ADDRESS", re.compile(r"[一-鿿]{2,}(?:省|市)[一-鿿]{1,}(?:区|县)[一-鿿\d]{2,}(?:路|街|道|号|弄|村)[\d一-鿿号室栋楼\-]*")),
]


def redact(text: str) -> tuple[str, dict[str, int]]:
    """返回 (脱敏后文本, 各类型替换次数)。"""
    counts: dict[str, int] = {}
    for label, pat in _PATTERNS:
        text, n = pat.subn(f"[{label}]", text)
        if n:
            counts[label] = counts.get(label, 0) + n
    return text, counts
