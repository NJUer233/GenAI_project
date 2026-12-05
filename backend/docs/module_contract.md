# 组员模块接入约定（B / C / E）

后端已内置三个功能的实现。组员交付自己的 `match.py` / `questions.py` / `feedback.py` 后，
**不需要改后端代码**，只要在 `.env` 里指向你的函数：

```sh
CP_EXTERNAL_MATCH_FN=team.match:run        # C
CP_EXTERNAL_QUESTIONS_FN=team.questions:run  # B
CP_EXTERNAL_FEEDBACK_FN=team.feedback:run    # E
```

把文件放到 `backend/team/` 下（建一个空的 `__init__.py`）即可。Prompt 怎么写、内部怎么处理，各自决定；
只要求**参数名和返回字段**与下面一致。返回值会经过与内置实现相同的校验：

- 字段缺失或取值不在枚举内 → 接口返回 502，日志里写明哪个字段有问题；
- 引用的简历 / 回答片段会被逐字回查，查不到的证据会作废并下调结论；
- 分数由后端统一按规则计算，模块不需要、也不应该自己算总分。

所有函数都以关键字参数调用，`language` 取值 `"zh"` 或 `"en"`。

---

## C：`run(resume_text, jd_requirements, language) -> dict`

`jd_requirements` 已由后端从 JD 中拆好，用户也可能手动改过：

```json
[{"id": "R1", "text": "熟练使用 SQL", "category": "hard_skill", "priority": "must", "keywords": ["SQL"]}]
```

返回：

```json
{
  "items": [
    {"requirement_id": "R1", "status": "matched",
     "evidence": [{"excerpt": "简历原文逐字片段", "note": "如何支持该要求"}],
     "reasoning": "判定理由"}
  ],
  "strengths": ["..."],
  "suggestions": [{"priority": "high", "requirement_ids": ["R2"], "action": "具体建议"}],
  "summary": "总体评价"
}
```

- `status` ∈ `matched` / `partial` / `not_evidenced`
- `priority` ∈ `high` / `medium` / `low`
- 漏掉的要求会被自动补成 `not_evidenced`

## B：`run(resume_text, jd_requirements, match_report, count, language) -> dict`

`match_report` 可能为 `None`（用户跳过了匹配），否则为：

```json
{"overall_score": 72.5,
 "items": [{"requirement_id": "R1", "requirement": "熟练使用 SQL", "status": "matched"}],
 "gaps": ["有 Spark 经验"]}
```

返回：

```json
{
  "questions": [
    {"question": "...", "type": "gap_probe", "why_asked": "...",
     "answer_points": ["...", "..."], "linked_requirement_ids": ["R7"],
     "linked_resume_excerpt": "", "difficulty": "medium"}
  ]
}
```

- `type` ∈ `technical` / `behavioral` / `resume_deep_dive` / `gap_probe` / `situational`
- `difficulty` ∈ `easy` / `medium` / `hard`
- 重复题会被去掉，最多保留 `count` 道

## E：`run(resume_text, jd_requirements, question, answer, language) -> dict`

`question` 就是 B 返回的一道题（同上结构）。返回：

```json
{
  "dimensions": [
    {"name": "relevance",   "score": 4, "comment": "...", "answer_excerpt": "回答原文片段"},
    {"name": "specificity", "score": 3, "comment": "...", "answer_excerpt": ""},
    {"name": "structure",   "score": 4, "comment": "...", "answer_excerpt": ""},
    {"name": "evidence",    "score": 3, "comment": "...", "answer_excerpt": ""}
  ],
  "strengths": ["..."], "weaknesses": ["..."],
  "covered_answer_points": ["..."], "missed_answer_points": ["..."],
  "revision_steps": [{"priority": "high", "requirement_ids": [], "action": "..."}],
  "improved_answer_outline": "...（缺的事实用 [请补充：…] 占位）",
  "follow_up_question": "..."
}
```

- 4 个维度必须都有，`score` 为 1–5 的整数
- 总分由后端按 4 维平均 × 20 计算

---

## 自测方法

```sh
cd backend
CP_EXTERNAL_MATCH_FN=team.match:run python -m pytest tests/test_api.py -k full_flow
```

能通过即说明接口形状正确。
