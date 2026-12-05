"""证据校验：判断模型引用的片段是否真的出现在原文中，以及改写内容是否凭空引入了数字。

这是"不编造"承诺的落地：所有展示给用户的证据都带 verified 标记，找不到出处的证据会让
对应结论降级，而不是原样展示。
"""

from difflib import SequenceMatcher

from app.services.textutil import bare_number, extract_numbers, normalize_for_match

VERIFY_THRESHOLD = 0.85
# 片段只能与原文中长度不超过自身 1.5 倍的一段连续文字比对
WINDOW_RATIO = 1.5


def excerpt_similarity(excerpt: str, source: str) -> float:
    """片段与原文的最佳局部重合度（0–1）。完全是子串时为 1。

    只在原文的局部窗口内累计匹配块：容忍模型对一句原文做少量删改 / 换标点，
    但把简历里相隔很远的几个短语拼成一句"证据"拿不到高分。
    """
    e = normalize_for_match(excerpt)
    s = normalize_for_match(source)
    if not e:
        return 0.0
    if e in s:
        return 1.0
    win = max(int(len(e) * WINDOW_RATIO), len(e) + 2)
    # 步长 = 窗口比片段多出的长度：原文中任何不长于片段的区间都完整落在某个窗口里
    step = win - len(e)
    best = 0
    for start in range(0, max(1, len(s) - len(e) + step), step):
        sm = SequenceMatcher(None, s[start : start + win], e, autojunk=False)
        matched = sum(b.size for b in sm.get_matching_blocks() if b.size >= 3)
        best = max(best, matched)
        if best >= len(e):
            break
    return round(min(1.0, best / len(e)), 3)


def verify_excerpt(excerpt: str, source: str, threshold: float = VERIFY_THRESHOLD) -> tuple[bool, float]:
    sim = excerpt_similarity(excerpt, source)
    return sim >= threshold, sim


def find_unsupported_numbers(generated: str, *sources: str) -> list[str]:
    """返回 generated 中出现、但所有 sources 中都没有的数字（按数值部分比较）。"""
    known = {bare_number(n) for src in sources for n in extract_numbers(src)}
    out = []
    for n in sorted(extract_numbers(generated)):
        # 不带单位的个位数多是序号（"1. …"），不算事实性数字
        if n.isdigit() and int(n) < 10:
            continue
        if bare_number(n) not in known and n not in out:
            out.append(n)
    return out
