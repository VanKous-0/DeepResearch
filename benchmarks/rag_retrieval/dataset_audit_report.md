# Dataset Audit Report

- corpus: 320 chunks / 4 documents
- generated: 38 accepted samples, 2 excluded
- per type: {"semantic_paraphrase": 10, "keyword_entity": 8, "numeric_factual": 10, "context_dependent": 10}
- thresholds: {"overlap_reject": 0.6, "overlap_warn": 0.4, "lcs_reject": 12, "lcs_warn": 8, "near_dup_reject": 0.75}
- dataset sha256: `35a259c4a2c2e385f319ad9b2fd858ad493cfc14c28afe2f69fac28bb9e3b2ba`

## Accepted samples

| sample_id | type | doc | overlap | lcs | shared_numerics | rounds | query |
|---|---|---|---|---|---|---|---|
| bench-001 | semantic_paraphrase | 华电科工.pdf | 0.0769 | 2 | - | 1 | 华电科工项目中各类设备合同的金额及涵盖内容分别是什么？ |
| bench-002 | semantic_paraphrase | 华鑫证券.pdf | 0.1538 | 2 | - | 1 | 公司靠哪些业务拉动增长？传统板块和新兴方向分别表现如何？ |
| bench-003 | semantic_paraphrase | 中邮证券.pdf | 0.3 | 4 | - | 1 | 中邮证券的股票或行业评级具体代表什么含义？ |
| bench-004 | semantic_paraphrase | 民银国际.pdf | 0.4091 | 5 | - | 1 | 哪些欧洲国家联合宣布组建多国部队以支持乌克兰？ |
| bench-005 | semantic_paraphrase | 华电科工.pdf | 0.4737 | 11 | 2025年 | 1 | 2025年前三季度公司营收和利润增长情况如何？ |
| bench-006 | semantic_paraphrase | 华鑫证券.pdf | 0.4286 | 5 | - | 1 | 不同证券市场分别参考哪些代表性指数作为基准？ |
| bench-007 | semantic_paraphrase | 中邮证券.pdf | 0.2941 | 4 | - | 1 | 这份报告对非签约客户有什么使用限制？ |
| bench-008 | semantic_paraphrase | 民银国际.pdf | 0.3333 | 3 | - | 1 | 特朗普签署的最新国防法案涉及哪些重大军事调整和开支变化？ |
| bench-009 | semantic_paraphrase | 华电科工.pdf | 0.2105 | 4 | - | 1 | 华电科工未来三年盈利预期和估值如何调整？ |
| bench-010 | semantic_paraphrase | 华鑫证券.pdf | 0.3462 | 4 | - | 1 | 华鑫证券对报告中引用的公开信息是否承担准确性担保责任？ |
| bench-011 | keyword_entity | 民银国际.pdf | 0.4615 | 9 | - | 2 | 美国劳工部发布的哪项数据表明工资—通胀螺旋压力有所减轻？ |
| bench-012 | keyword_entity | 华鑫证券.pdf | 0.2 | 2 | - | 1 | 华鑫证券的'买入'评级对应个股涨幅要求是多少？ |
| bench-013 | keyword_entity | 华电科工.pdf | 0.5263 | 6 | - | 2 | 华电金源在储罐设备合同中提供了哪些装置？ |
| bench-014 | keyword_entity | 民银国际.pdf | 0.4167 | 5 | 11月 | 1 | 英国11月CPI同比涨幅是多少？ |
| bench-015 | keyword_entity | 华鑫证券.pdf | 0.4783 | 4 | - | 1 | 华鑫证券是否承诺对研究报告中的观点进行及时更新？ |
| bench-016 | keyword_entity | 华电科工.pdf | 0.1111 | 2 | - | 1 | 华电科工对报告摘要的法律效力有何声明？ |
| bench-017 | keyword_entity | 中邮证券.pdf | 0.3478 | 8 | - | 1 | 中邮证券提到的超薄夹胶车窗玻璃目前处于什么阶段？ |
| bench-018 | keyword_entity | 华鑫证券.pdf | 0.45 | 8 | 2025年 | 1 | 华鑫证券2025年上半年新签海外订单金额是多少？ |
| bench-019 | numeric_factual | 民银国际.pdf | 0.2778 | 4 | - | 2 | 日本央行在2025年最后一次加息是在哪一天？ |
| bench-020 | numeric_factual | 华电科工.pdf | 0.4375 | 4 | - | 2 | 该公司前三季度营收同比增长了多少？ |
| bench-021 | numeric_factual | 中邮证券.pdf | 0.4375 | 4 | - | 2 | 该公司前三季度营收同比增速是多少？ |
| bench-022 | numeric_factual | 华鑫证券.pdf | 0.3529 | 5 | - | 1 | 2025年预计归母净利润同比增长率是多少？ |
| bench-023 | numeric_factual | 民银国际.pdf | 0.5 | 5 | - | 1 | 美国三季度GDP数据在哪一页？ |
| bench-024 | numeric_factual | 华电科工.pdf | 0.5238 | 8 | - | 2 | 我国绿色甲醇产能预计在哪一年达到千万吨规模？ |
| bench-025 | numeric_factual | 中邮证券.pdf | 0.4211 | 9 | - | 1 | 2025年预计的归属于母公司净利润增速是多少 |
| bench-026 | numeric_factual | 华鑫证券.pdf | 0.25 | 2 | - | 2 | 公司未来三年的收入预测分别对应哪几个财年？ |
| bench-027 | numeric_factual | 民银国际.pdf | 0.5 | 4 | - | 2 | 日本央行计划每年出售多少规模的ETF？ |
| bench-028 | numeric_factual | 华电科工.pdf | 0.4211 | 6 | - | 1 | 华电科工2025年归母净利润预计同比增长多少？ |
| bench-029 | context_dependent | 华电科工.pdf | 0.2632 | 6 | - | 1 | 上述公司在2025年预计的流动资产合计是多少？ |
| bench-030 | context_dependent | 华鑫证券.pdf | 0.2632 | 6 | - | 1 | 该板块未来几年的流动资产合计将如何变化？ |
| bench-031 | context_dependent | 中邮证券.pdf | 0.1667 | 2 | - | 1 | 上述公司是否可能与该券商存在利益关联？ |
| bench-032 | context_dependent | 民银国际.pdf | 0.0741 | 2 | - | 1 | 该表格中所列的各类交易情景下，商品市场通常呈现怎样的走势？ |
| bench-033 | context_dependent | 华电科工.pdf | 0.2 | 4 | - | 1 | 该板块的预测是否可能随时间调整？ |
| bench-034 | context_dependent | 华鑫证券.pdf | 0.45 | 4 | - | 1 | 该分析师是否因报告中的推荐意见获得过补偿？ |
| bench-035 | context_dependent | 中邮证券.pdf | 0.1579 | 3 | - | 1 | 该报告的版权归属及使用限制是如何规定的？ |
| bench-036 | context_dependent | 民银国际.pdf | 0.2857 | 6 | 2026年 | 1 | 此前提到的救市举措中，哪项措施被延长至2026年底？ |
| bench-037 | context_dependent | 华电科工.pdf | 0.4583 | 6 | - | 1 | 上述公司在绿色甲醇设备领域有哪些布局使其有望受益？ |
| bench-038 | context_dependent | 华鑫证券.pdf | 0.5556 | 10 | - | 1 | 上述公司是否具备证券投资咨询业务资格？ |

## Excluded samples (kept for audit trail)

- excluded-014 [keyword_entity] 中邮证券.pdf: query 与 gold chunk 词面重合过高 (overlap=0.7083) — query: 中邮证券有限责任公司是否具备证券投资咨询业务资格？
- excluded-019 [keyword_entity] 民银国际.pdf: query 包含 gold 中的数值，疑似答案泄漏: ['2024年', '4日', '9月'] — query: 民银证券在2024年9月4日发布的研报中提出了什么交易框架？

## Denylisted chunks (manual gold-validity review)

- `18a86cf6-03ba-548f-a642-979eda135a08` — 问个股评级但 chunk 是行业指数评级表（查询与 chunk 语义错配）
- `474d01d7-cf5d-5b68-a32e-7e9ec3e2cd7e` — 宽表被解析打乱且答案歧义（多个顺差月份）
- `5ec2e8b5-911d-5530-bc12-02e6c928dcb7` — 资产负债表缺少年份表头，无法独立回答
- `70896ddc-3475-5d02-a872-d9179013c7a5` — 仅含分析师联系方式，不含问题所问的合同金额
- `7cb8d73a-a90d-5e95-b847-d9609c90c3d9` — 现金流表格缺少年份表头，无法独立回答
- `99bb5742-48ce-52f3-a5cc-7632e1210c6f` — 仅为文献引用行，且问题非数值/事实型（类型错配）

## Notes

- `source_text` is stored in the dataset for audit only and never participates in retrieval.
- Gold labels were fixed before any retrieval run; the dataset hash is verified by run_benchmark.py.
- context_dependent samples carry `context_chunk_ids` (informational only); retrieval recall is computed against `gold_chunk_ids`.
- Query generation is LLM-assisted (see dataset_meta.json); all quality gates are deterministic.
