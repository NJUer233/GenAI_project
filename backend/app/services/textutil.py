"""与语言 / 文本相关的小工具，供证据校验、Mock 模型和解析共用。"""

import re
import unicodedata

_CJK = re.compile(r"[一-鿿]")
_WS = re.compile(r"\s+")
_EN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9+#.\-]*[A-Za-z0-9+#]|[A-Za-z]")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*\s*(?:%|％|万|千|亿|k|K|w|W|x|X|倍)?")

# 常见技能词表：Mock 模型抽关键词用；真实模型不依赖它
SKILL_VOCAB = [
    "python", "java", "c++", "go", "javascript", "typescript", "sql", "mysql", "postgresql", "redis",
    "spark", "hadoop", "hive", "flink", "kafka", "pandas", "numpy", "pytorch", "tensorflow", "sklearn",
    "scikit-learn", "excel", "tableau", "power bi", "powerbi", "r", "matlab", "linux", "docker", "kubernetes",
    "git", "fastapi", "django", "flask", "vue", "react", "llm", "nlp", "cv", "机器学习", "深度学习",
    "数据分析", "数据挖掘", "统计", "建模", "a/b", "ab测试", "推荐", "搜索", "大模型", "prompt", "rag",
    "沟通", "团队", "协作", "领导", "英语", "雅思", "托福", "cet-6", "六级", "硕士", "本科", "博士",
    "实习", "项目管理", "产品", "运营", "可视化", "爬虫", "算法", "数据结构", "云计算", "aws",
]


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def normalize_for_match(text: str) -> str:
    """证据比对用：统一全半角、小写、去掉所有空白和常见标点。"""
    t = nfkc(text).lower()
    t = re.sub(r"[\s　]+", "", t)
    t = re.sub(r"[，。、；：！？“”‘’（）【】《》,.;:!?\"'()\[\]<>·•\-–—_/|*#~`]", "", t)
    return t


def collapse_ws(text: str) -> str:
    return _WS.sub(" ", text).strip()


def detect_language(text: str) -> str:
    cjk = len(_CJK.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "zh" if cjk >= max(20, latin * 0.15) else "en"


def extract_numbers(text: str) -> set[str]:
    out = set()
    for m in _NUMBER.finditer(nfkc(text)):
        raw = m.group(0).replace(" ", "").replace(",", "")
        digits = re.match(r"\d+(?:\.\d+)?", raw)
        if digits:
            out.add(raw.lower())
    return out


def bare_number(token: str) -> str:
    m = re.match(r"\d+(?:\.\d+)?", token)
    return m.group(0) if m else token


def keywords(text: str, limit: int = 8) -> list[str]:
    """抽取一段话的关键词：词表命中 + 英文词 + 中文二字片段。"""
    low = nfkc(text).lower()
    found: list[str] = []
    for w in SKILL_VOCAB:
        if len(w) == 1:
            if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z+#])", low):
                found.append(w)
        elif w in low:
            found.append(w)
    for w in _EN_WORD.findall(low):
        if len(w) >= 3 and w not in found and w not in _EN_STOP:
            found.append(w)
    if len(found) < 3:
        for seg in re.findall(r"[一-鿿]{2,}", low):
            for i in range(0, len(seg) - 1, 2):
                bg = seg[i : i + 2]
                if bg not in _ZH_STOP and bg not in found:
                    found.append(bg)
    return found[:limit]


def split_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"^[\s\-•*·●▪◦\d.、)）(（]+", "", raw).strip()
        if len(line) >= 4:
            lines.append(line)
    return lines


_EN_STOP = {
    "and", "the", "with", "for", "you", "our", "are", "will", "have", "has", "from", "that", "this", "your",
    "who", "can", "able", "work", "working", "years", "year", "experience", "strong", "good", "skills",
    "knowledge", "ability", "including", "etc", "such", "using", "use", "plus", "preferred", "required",
    "requirements", "responsibilities", "team", "role", "job", "candidate", "degree",
}
_ZH_STOP = {"熟悉", "掌握", "具备", "具有", "能够", "以上", "相关", "优先", "负责", "要求", "工作", "经验", "良好", "能力"}
