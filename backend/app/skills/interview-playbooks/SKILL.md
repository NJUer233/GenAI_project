---
name: interview-playbooks
description: 按岗位类型整理的面试手册——各类岗位的考察重点、高频技术方向、简历深挖关注点、追问方式、好坏回答信号。出题、模拟面试时系统会按岗位自动选用对应手册；对话中回答"某类岗位面试考什么 / 怎么准备"时也可阅读。
applies_to: [copilot]
inject:
  questions: "@role"
  regenerate_question: "@role"
  interviewer_turn: "@role"
version: 1
---

# 岗位面试手册

系统会根据岗位名称和 JD 自动从 `references/` 中选出最匹配的一份手册，注入到出题和模拟面试的提示词中；
没有匹配的岗位类型时使用 `general.md`。对话中可以按需读取任意一份：
- `references/data-analyst.md`：数据分析、商业分析、数据运营、BI
- `references/data-science-ml.md`：数据科学、机器学习、算法、大模型应用
- `references/software-engineering.md`：后端、前端、全栈、测试开发
- `references/product-manager.md`：产品经理、产品运营
- `references/business-finance.md`：咨询、投研、金融分析、财务、战略
- `references/general.md`：其他岗位的通用手册

## 所有岗位通用的出题与追问原则
- **由浅入深**：概念（是什么）→ 应用（怎么用）→ 取舍（为什么这样做、还有什么方案）→ 结合简历深挖。
- **简历深挖的标准追问链**：背景与目标 → 你本人做了什么 → 为什么这样做 → 结果怎么衡量 → 最大的困难 → 重来会怎么改。
- **难度按候选人阶段调整**：校招 / 实习重基础和潜力，原理讲清楚、思路对就算合格；有工作经验的候选人才重点考规模、复杂度和影响力。
- **示例题只是方向**：根据 JD 和简历改写，不要照抄原题。
