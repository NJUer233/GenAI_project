# CareerPilot 后端 v2

FastAPI + SQLAlchemy + SiliconFlow（DeepSeek-V4.1-Flash，OpenAI 兼容接口）。实现了项目计划书中的三大功能（F1 匹配、F2 出题、F3 反馈），
并补齐了真正上线需要的工程能力。

## 快速开始

```sh
cd backend
pip install -r requirements.txt
cp .env.example .env                 # 填入 SiliconFlow 的 API Key
uvicorn app.main:app --reload --port 8000
# 打开 http://localhost:8000/docs 查看交互式接口文档
python -m pytest -q                  # 125 个测试，固定使用 mock 模型与假工具，不消耗额度
```

模型默认使用 **SiliconFlow** 上的 `deepseek-ai/DeepSeek-V4.1-Flash`（OpenAI 兼容接口），`.env` 里配置：

```sh
CP_LLM_BASE_URL=https://api.siliconflow.cn/v1
CP_LLM_API_KEY=sk-...
CP_LLM_MODEL=deepseek-ai/DeepSeek-V4.1-Flash
CP_LLM_VISION_MODEL=                 # 需要图片上传时填一个视觉模型
CP_OUTBOUND_PROXY=                   # 内网服务器访问外网时填代理（模型、GitHub、网页都走它）
```

没有 Key 时设置 `CP_LLM_PROVIDER=mock`，即可离线跑通全流程。

真实模型端到端冒烟：`python -m scripts.smoke_e2e`（主流程）、`CP_JOBS_INLINE=true python -m scripts.smoke_upskill owner/repo`（能力提升 + 仓库核验）、`CP_JOBS_INLINE=true python -m scripts.smoke_features 公司名`（体检、故事库、文书、模拟面试、公司调研、助手对话）。

## 功能总览（v2）

整体是一个"诊断 → 补强 → 练习 → 投递跟踪"的闭环，所有模块都可以通过 HTTP 接口直接调用，也可以通过**求职助手对话**用自然语言调用。

| 阶段 | 功能 | 要点 |
|---|---|---|
| 输入 | 文档上传 / 解析 | PDF、DOCX、TXT、MD、图片（需视觉模型）、JD 链接；简历档案与 JD 要求清单可由用户修正；"A 或 B"类可替代要求保持为一条 |
| 诊断 | **F1 简历–JD 匹配** | 逐条要求找证据，证据在简历的局部窗口内逐字回查（拼接多处短语不算数），查不到就降级；分数由代码按权重计算；保留历史版本 |
| 诊断 | **简历体检** | 规则打分（结构、篇幅、量化比例、弱动词、第一人称、JD 关键词按要求覆盖）+ 模型补充时间线冲突、贡献不清等定性问题 |
| 补强 | 简历润色 | 面向 JD 改写条目，禁止新增事实，缺的数据用占位，无出处数字会被标出 |
| 补强 | **能力提升计划（Agent）** | 联网调研（GitHub、网页搜索、技能指南、MCP），产出学习资源和练手项目；链接必须来自工具真实返回 |
| 补强 | **练手项目闭环** | 采纳项目 → 提交 GitHub 仓库 → 读 README 逐项核验交付物 → 依据仓库生成简历条目 → 写入简历 → 重新匹配 |
| 准备 | **公司与岗位调研（Agent）** | 公司概况、近期新闻、文化、面试流程与面经、同类岗位的市场技能需求（标出简历缺的）、可以问面试官的问题；全部带来源 |
| 准备 | **STAR 故事库** | 从简历提炼行为面试故事（缺的细节标为待补充），统计 12 类能力覆盖，指出缺少哪类常考故事；为每道题推荐可用故事；支持手动新增 / 编辑 |
| 准备 | **求职文书** | 求职信、自我介绍（按时长控制，超时自动压缩）、感谢信、内推私信、电梯演讲；每条事实回查简历 |
| 练习 | **F2 面试题** | 5 种题型，可指定题型、单题换题、跨批次去重 |
| 练习 | **F3 回答反馈** | 4 维评分、引用回查、示范提纲防编造、模拟追问、多次重答看提升 |
| 练习 | **多轮模拟面试** | 三种面试官风格（友好 / 标准 / 压力面）；根据回答自动追问（次数由代码限制）或换题；结束后生成整场复盘：逐题得分、题型得分、准备程度、改进优先级 |
| 跟踪 | **投递跟踪** | 7 个状态（带合法流转校验）、优先级、截止日期、面试时间、备注、时间线（状态变更与系统事件自动记录） |
| 跟踪 | **仪表盘 + 下一步推荐** | 状态漏斗、14 天日程、**跨岗位共性缺口**、各题型平均分与最弱题型、模拟面试成绩；按规则推荐下一步（截止临近、面试前未模拟、低分题重答、面试后发感谢信……） |
| 全局 | **技能指南（Skills）** | 9 份求职方法论 + 10 份参考资料；Agent 按任务看到不同目录、按需读取参考资料；匹配 / 出题 / 反馈 / 模拟面试 / 故事库 / 润色 / 体检 / 文书自动注入对应标准（见下文） |
| 全局 | **求职助手对话（Agent）** | 14 个内部工具（读匹配报告 / 题目得分 / 故事库 / 仪表盘，生成题目 / 文书 / 体检 / 故事库，发起后台调研）+ 外部工具；可绑定某个投递；支持 SSE 流式展示工具调用过程；每条回答保留工具调用记录 |
| 隐私 | 同意 / 脱敏 / 删除 / 导出 | 必须同意隐私说明；手机、邮箱、身份证等发给模型前脱敏；24 小时自动清理；一键删除；**一键导出全部数据**（JSON） |
| 安全 | 防护 | **提示词注入防护**（材料中的指令一律视为数据；求职助手读过外部网页 / 仓库后，本轮只执行用户原话明确要求的只新增操作（如“先搜面经再出题”），用户没要求的写操作和后台调研由代码拦截；读过 JD 原文 / 调研结果后只允许出题、写文书等只新增记录的操作，同一写操作每轮限一次，后台调研不重复发起，故事库不会被助手覆盖）；按 IP 限流（默认忽略可伪造的 `X-Forwarded-For`，见部署）；会话每日 token 预算；令牌只存哈希；链接抓取防 SSRF（每一跳先解析并拒绝内网地址；直连时固定连接已校验的 IP 防 DNS 重绑定，走出站代理时按域名请求、由代理解析，防重绑定需在代理侧限制，见部署） |
| 成本 | 缓存与统计 | 确定性任务结果缓存（按会话隔离，删除会话一并删除）；每次调用记录 token、延迟、是否命中缓存；估算成本 |
| 评测（F） | 批量评测工具 | `eval_run`：系统与基线跑同一批案例，算 JD 要求提取 P/R/F1、证据核验率，生成**随机 A/B 盲评表**；`eval_score`：揭盲汇总、≥4 分占比、胜率、二次加权 Kappa、分歧条目 |
| 工程 | 运维 | JSON 结构化日志 + 请求 ID；统一错误格式；后台任务执行器（进度与业务写入分开提交，失败时业务写入整体回滚；重启后中断任务自动标记）；轻量自动迁移（新增列）；离线 mock 模式 |
| 分工 | 组员模块接入 | B/C/E 的函数配置即可替换内置实现，见 [docs/module_contract.md](docs/module_contract.md) |

### 实测结果（DeepSeek-V4.1-Flash，3 个示例案例）

| 指标 | 计划书目标 | 实测 |
|---|---|---|
| JD 要求提取 F1 | ≥ 0.85 | 0.919 |
| 匹配结论的证据支撑率 | ≥ 90% | 100% |

人工评分类指标（题目相关性、反馈可操作性、满意度）需要用 `eval_run` 生成的盲评表由组员打分后用 `eval_score` 汇总。

## 接口一览（前缀 `/api/v1`，共 72 个操作，完整文档见 `/docs`）

鉴权：先 `POST /sessions` 拿到 `token`，之后所有请求带 `Authorization: Bearer <token>`。

| 模块 | 接口 |
|---|---|
| 基础 | `GET /health`、`GET /meta`、`POST/GET/DELETE /sessions[/me]`、`GET /sessions/me/export` |
| 文档 | `POST /documents/{text,upload,url}`、`GET/PATCH/DELETE /documents/{id}`、`POST /documents/{id}/parse` |
| 简历体检 | `POST /documents/{id}/health` |
| 故事库 | `POST/GET /documents/{id}/stories`、`POST /documents/{id}/stories/manual`、`PUT/DELETE /stories/{id}`、`GET /questions/{id}/stories` |
| 投递与跟踪 | `POST/GET /applications`、`GET/PATCH/DELETE /applications/{id}`、`GET/POST /applications/{id}/events`、`GET /dashboard` |
| 匹配 | `POST/GET /applications/{id}/match`、`GET /applications/{id}/match/history` |
| 面试题与反馈 | `POST/GET /applications/{id}/questions`、`POST /questions/{id}/regenerate`、`POST/GET /questions/{id}/answers` |
| 模拟面试 | `POST/GET /applications/{id}/interviews`、`GET /interviews/{id}`、`POST /interviews/{id}/reply`、`POST /interviews/{id}/finish` |
| 文书 / 润色 | `POST/GET /applications/{id}/writings`、`DELETE /writings/{id}`、`POST /applications/{id}/polish` |
| 调研（后台任务） | `POST/GET /applications/{id}/upskill-plans`、`POST/GET /applications/{id}/company-research`、`GET /jobs/{id}`、`GET /jobs/{id}/events`（SSE） |
| 练手项目 | `POST/GET /applications/{id}/projects`、`PATCH/DELETE /projects/{id}`、`POST /projects/{id}/verify`、`POST /projects/{id}/apply-to-resume` |
| 求职助手 | `POST/GET /conversations`、`GET/DELETE /conversations/{id}`、`POST /conversations/{id}/messages`（`stream=true` 为 SSE） |
| 导出 / 评价 | `GET /applications/{id}/report?format=markdown\|html`、`POST /ratings`、`GET /tools` |
| 技能指南 | `GET /skills`、`GET /skills/{name}?reference=references/xxx.md` |
| 管理（`X-Admin-Key`） | `GET /admin/usage`、`GET /admin/metrics`、`POST /admin/baseline`、`POST /admin/purge` |

错误格式统一为 `{"error": {"code", "message", "request_id", "details?"}}`。

## 技能指南（Skills）

`app/skills/` 下是团队维护的求职方法论，格式与 Agent Skills 约定一致：`<name>/SKILL.md`（元数据 + 正文）加上
`references/*.md`（较长的参考资料，需要时再读）。指南有两种用法：

1. **Agent 按需阅读**（`applies_to`）：能力提升、公司调研、求职助手三个 Agent 各自只看到适用的指南目录；
   先读正文，需要细节时再读具体参考资料（渐进式披露，不占多余上下文）。
2. **固定流程注入**（`inject`）：匹配、出题、回答反馈、模拟面试、故事库、面试复盘、简历润色、简历体检、求职文书在调用模型前，
   把指定小节注入提示词。
   `"@role"` 表示按岗位名称从 references 里挑一份岗位手册（数据分析 / 算法 / 开发 / 产品 / 咨询金融 / 通用）；
   行为面试的评分锚点只用于讲亲身经历的题目，技术题不套用 STAR 标准。

| 指南 | 内容 | Agent 可读 | 注入到 |
|---|---|---|---|
| resume-project-design | 缺口分类、选题打包、工时估算、可核验交付物、推荐前自检、烂大街题目及升级、简历模板；参考资料：按岗位的 19 个项目原型、按场景的公开数据集 | upskill、copilot | — |
| learning-resource-selection | 按缺口类型配置资源组合、GitHub / 网页搜索写法、仓库排除与加分标准、网页可信度分级、推荐理由写法 | upskill、copilot | — |
| company-research | 调研要回答的 4 个问题、来源 A–E 分级、查询写法、同名公司与时效等易错点、工具预算、转化为面试素材 | company_research、copilot | — |
| interview-playbooks | 6 类岗位手册：考察权重、高频方向与示例、简历深挖关注点、典型追问、好坏回答信号 | copilot | 出题、换题、模拟面试（按岗位） |
| behavioral-interview | 评分边界（只看本次回答、无数字不自动扣分、团队成果不算个人贡献）、STAR 四维评分锚点、常见问题、追问策略、故事提炼标准；参考资料：12 类能力高频题 | copilot | 反馈（行为题）、模拟面试追问、故事库、面试复盘 |
| jd-matching | 证据强弱分级、按求职阶段看证据、硬门槛与"没写≠不会"、同义要求、建议排序（先补事实再补能力）、岗位风险信号、要不要投 | copilot | 匹配 |
| resume-writing | 改写句式与事实保真（数字、职责范围词、团队成果、熟练程度、结果阶段）、体检要点、文书取材与自我介绍结构、项目四行写法 | copilot | 润色、体检、文书 |
| offer-decision-cn | offer 各阶段约束力与三方协议、总收入换算（薪数、年终、五险一金基数、股票）、非薪资因素加权、谈薪时机与话术、拒 offer | copilot | — |
| campus-recruiting-cn | 校招时间线、倒推准备节奏、网申 / 测评 / 笔试 / 群面 / HR 面准备、投递梯度、offer 选择 | copilot | — |

- **借鉴的开源技能**：jd-matching、resume-writing、offer-decision-cn 和 behavioral-interview v2 借鉴了 GitHub 上 MIT 许可的求职技能
  （JobOK、ouba-classmate、OfferHunter、ResumeSkills），按本系统的流程和国内校招情况改写，来源写在各指南的 `credits` 中，
  许可声明见 `THIRD_PARTY_NOTICES.md`。
- **可追溯**：每次注入的指南及版本记录在 `llm_calls.skills`，`GET /admin/metrics` 的 `skills` 汇总了注入次数和 Agent 阅读次数。
- **可校验**：`python -m scripts.check_skills --preview 数据分析师` 检查格式（名称、描述、引用的参考资料是否存在、注入的小节是否存在）并预览注入内容；测试中也会运行这项检查。
- **可消融**：`CP_SKILLS_INJECT=false` 或 `eval_run --no-skills` 关闭注入，用盲评对比指南带来的效果。
- **实测**（DeepSeek）：注入数据分析岗手册后，技术题从泛泛的"描述处理链路"变成"手写 SQL 算各业务线次日留存 + 环比 + 一对多关联陷阱"，
  简历深挖题会追问"12% 是怎么算出来的"；行为题反馈能点出"全部用'我们'表述、个人贡献模糊"。

## 评测流程（给 F）

```sh
# 1. 在 eval/cases/ 放案例（简历、JD、人工标注的要求清单、待评价的回答），格式见示例
python -m scripts.eval_run --cases eval/cases --out eval/runs/round1
# 2. 把 eval/runs/round1/rating_sheet.csv 发给两位评分者，各自独立填写 1–5 分（看不到哪份是系统输出）
# 3. 揭盲汇总
python -m scripts.eval_score --key eval/runs/round1/rating_key.json r1.csv r2.csv --out summary.json
```

## 目录结构

```
app/
  main.py              应用入口：中间件、路由、定时清理
  core/                配置、错误、日志、限流、令牌
  db/                  SQLAlchemy 模型与会话
  schemas/domain.py    模型输出与最终结果的数据结构
  schemas/features.py  扩展功能的数据结构
  schemas/api.py       HTTP 请求 / 响应
  llm/client.py        OpenAI 兼容客户端（JSON 校验 + 失败自修复重试）
  llm/mock.py          离线规则模型
  llm/prompts.py       核心提示词、版本号、防注入规则
  llm/prompts_ext.py   扩展功能提示词
  services/            业务逻辑：parsing / documents / matching / questions / feedback / polish /
                       grounding（证据回查）/ pii / jd_fetch / report / usage / retention / plugins /
                       upskill（提升计划、项目核验）/ jobs（后台任务）/ actions（路由与助手共用的动作）/
                       health（简历体检）/ stories（故事库）/ writings（文书）/ interviews（多轮模拟面试）/
                       company（公司调研）/ tracker（投递跟踪、仪表盘、下一步推荐）
  agent/runner.py      通用函数调用循环（工具预算、事件流、来源白名单、对话历史、强制作答）
  agent/copilot.py     求职助手：14 个内部工具 + 对话流程
  agent/tools/         工具：github / web（fetch_url、Tavily）/ skills / mcp 适配器 / 注册表与缓存
  skills/              技能指南：9 份方法论 + 10 份参考资料（见下文「技能指南」）
  api/routes/          路由
tests/                 125 个测试（mock 模型 + 假工具 + 本地 MCP 服务）
scripts/smoke_*.py     真实模型冒烟：主流程 / 能力提升 / 扩展功能
scripts/eval_*.py      批量评测与盲评汇总（`--no-skills` 做技能指南消融）
scripts/check_skills.py  技能指南格式校验与注入预览
eval/cases/            评测案例（含人工标注）
```

## 部署

```sh
docker build -t careerpilot-api .
docker run -p 8000:8000 --env-file .env careerpilot-api
```

Render / HF Spaces 直接用这个 Dockerfile（会读取 `$PORT`）。上生产时：

- `CP_DATABASE_URL` 换成 PostgreSQL（`postgresql+psycopg://...`，需额外装 `psycopg[binary]`）；
- `CP_CORS_ORIGINS` 改成前端域名；
- 设置 `CP_ADMIN_KEY`；
- 部署在反向代理 / 平台网关后面时设置 `CP_TRUSTED_PROXY_HOPS`（通常为 1），否则限流会把所有请求算成代理的地址；直接对外暴露时保持 0；
- 配置了 `CP_OUTBOUND_PROXY` 时，网页抓取由代理解析域名，本地只能拦住明显指向内网的链接。若代理能访问内网，请在代理侧禁止访问内网网段，否则 DNS 重绑定仍可能绕过校验。

多实例部署时，限流需换成 Redis 实现（`core/ratelimit.py` 接口不变）。

## 扩展 Agent 的能力

- **加技能指南**：在 `app/skills/<name>/SKILL.md` 写元数据（`name`、`description`、`applies_to`、`inject`、`version`，借鉴外部内容时加 `credits`）和正文，
  长内容放 `references/`；加一个岗位类型只需在 `interview-playbooks/references/` 新增一份带 `match` 正则的手册。
  改完运行 `python -m scripts.check_skills`，内容改动后把 `version` 加一。
- **接 MCP 服务**：在 `CP_MCP_SERVERS` 里加一项，HTTP 服务写 `url`（可带 `headers`），本地进程写 `command` / `args`；
  可用 `tools` 字段只启用其中部分工具。服务不可用时会被跳过，不影响其他工具。
- **加内置工具**：在 `app/agent/tools/` 写一个返回 `Tool` 列表的函数，并在 `build_registry` 中注册。

多实例部署时，后台任务执行器可换成 Celery / RQ（`services/jobs.py` 的 `submit` 接口不变）。
