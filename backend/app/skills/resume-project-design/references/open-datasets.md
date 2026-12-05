---
title: 公开数据集清单（按场景）
---

# 公开数据集

这里只写数据集的名称和平台。**链接必须通过 web_search 或 GitHub 工具查到后再引用**，不要凭记忆写网址。
使用前核对：许可证（部分 Kaggle 数据只允许非商业使用，学生作品可以用，但要在 README 中注明来源和许可）、是否含个人信息、数据规模。

## 找数据的入口
- Kaggle Datasets：数量最多，带社区 notebook，可以先看别人做到了什么程度
- UCI Machine Learning Repository：经典数据集，许可证清楚
- 阿里天池：中文电商、本地生活等场景的数据
- Hugging Face Datasets：NLP、多模态、大模型评测数据
- Google Dataset Search：跨平台检索
- 政府开放数据：国家统计局"国家数据"、World Bank Open Data（宏观、行业）

## 电商 / 零售
| 数据集 | 平台 | 特点 | 适合 |
|---|---|---|---|
| Olist Brazilian E-Commerce | Kaggle | 约 10 万订单，订单、商品、评价、物流等多张表 | SQL 多表关联、留存、物流体验分析 |
| 淘宝用户行为 UserBehavior | 天池 | 约 1 亿条浏览、收藏、加购、购买行为 | 漏斗、用户行为路径、大数据处理（需抽样或用 Spark） |
| Online Retail II | UCI | 英国线上零售交易，2009–2011 年 | RFM、同期群分析、归因 |
| Instacart Market Basket | Kaggle | 300 万以上订单 | 购物篮分析、复购预测 |
| Sample Superstore | Tableau 示例数据 | 数据小、用的人太多 | 只适合练习工具，不建议作为简历项目 |

## 用户增长 / 实验
| 数据集 | 平台 | 特点 | 适合 |
|---|---|---|---|
| Cookie Cats | Kaggle | 约 9 万名手游玩家，关卡门槛位置的 A/B 实验 | 留存实验分析 |
| ab_data（落地页实验） | Kaggle | 新旧页面的转化数据 | A/B 测试入门、SRM 检查 |
| GA4 示例电商数据（ga4_obfuscated_sample_ecommerce） | BigQuery 公共数据集 | Google 官方商城的真实埋点数据（已混淆） | 埋点分析、漏斗、SQL |

## 金融 / 风控
| 数据集 | 平台 | 特点 | 适合 |
|---|---|---|---|
| Give Me Some Credit | Kaggle | 信用评分数据 | 评分卡、模型解释 |
| Credit Card Fraud Detection | Kaggle | 欺诈样本约占 0.17%，特征已做 PCA 处理 | 不平衡分类（但特征没有业务含义，不适合讲业务洞察） |
| Lending Club 贷款数据 | Kaggle 镜像 | 贷款申请与还款记录 | 违约预测、按时间切分验证 |
| AkShare / Tushare | 开源 Python 库 | A 股行情、财务、宏观数据 | 因子回测、财务分析 |
| 巨潮资讯网 / SEC EDGAR | 官方披露平台 | 年报、招股书 | 财务分析与估值 |

## 推荐 / 内容
| 数据集 | 平台 | 特点 | 适合 |
|---|---|---|---|
| MovieLens | GroupLens | 有 100K、1M、25M 等多个规模 | 推荐系统 |
| Amazon Reviews | McAuley Lab（UCSD） | 评论与评分，按品类划分 | 推荐、情感分析 |
| Yelp Open Dataset | Yelp | 商户、评论、用户 | 本地生活、文本分析 |

## 出行 / 时序 / 大数据
| 数据集 | 平台 | 特点 | 适合 |
|---|---|---|---|
| NYC TLC Trip Record Data | 纽约市出租车与豪华轿车委员会 | 按月发布的 Parquet 文件，单月就有数百万行 | Spark、数据仓库、时空分析 |
| M5 Forecasting | Kaggle | Walmart 分层级的销量数据 | 时间序列预测、回测 |

## 中文 NLP
- ChnSentiCorp（中文情感分类）、CLUE 系列基准（中文理解任务）：可以在 Hugging Face 上搜索名称找到
- 做大模型应用项目时，优先用公开文档自建问答评测集，比直接使用现成数据集更能体现个人工作
