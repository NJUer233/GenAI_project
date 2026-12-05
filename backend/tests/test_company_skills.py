"""公司调研：市场技能与简历的比对。用例来自真实模型（DeepSeek）的原始输出。"""

import pytest

from app.samples import SAMPLE_RESUME
from app.services.company import skill_mentioned


@pytest.mark.parametrize("skill", [
    # 修复前这些都被误报为"简历缺"：整条短语做子串匹配，简历里不可能出现
    "SQL 数据处理（有 Spark 经验优先）",
    "Python 数据处理",
    "A/B 测试实验设计与评估",
    "Tableau / Power BI 等可视化工具",
    "沟通与团队协作能力",
    "熟练使用 SQL",
    "SQL", "Python", "Tableau", "A/B 测试",
])
def test_skill_in_resume(skill):
    assert skill_mentioned(skill, SAMPLE_RESUME), skill


@pytest.mark.parametrize("skill", [
    "异动归因与数据体系、自动化流程建设",
    "Spark", "Spark 大数据处理", "Hive", "Power BI", "Flink 实时计算",
    "数据处理",  # 只剩泛泛的词，不能算命中
])
def test_skill_not_in_resume(skill):
    assert not skill_mentioned(skill, SAMPLE_RESUME), skill


def test_english_terms_match_on_word_boundary():
    assert not skill_mentioned("AB 测试", "熟悉 Tableau")  # "ab" 不能命中 "tableau"
    assert skill_mentioned("AB 测试", "做过 A/B 实验")
    assert skill_mentioned("Power BI", "使用 PowerBI 搭建看板")
    assert not skill_mentioned("Go", "Google 实习")
    assert skill_mentioned("C++", "熟悉 C++ 与 Python")
