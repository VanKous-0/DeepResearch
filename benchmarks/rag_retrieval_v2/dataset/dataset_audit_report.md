# Benchmark V2 Dataset Audit Report

- candidates: 307
- frozen: 239
- failed by audit: 28
- dropped for balance: 40
- per type: {"semantic_paraphrase": 49, "keyword_entity": 35, "numeric_factual": 47, "table_clause": 35, "context_dependent": 29, "hard_negative": 44}
- per domain: {"ai_digital": 71, "energy": 60, "manufacturing": 18, "automotive_mobility": 17, "medical_health": 12, "frontier_digital_economy": 61}
- shortfalls: ['ai_digital/semantic_paraphrase: 14/15', 'ai_digital/keyword_entity: 10/12', 'ai_digital/numeric_factual: 14/15', 'manufacturing/numeric_factual: 3/4', 'manufacturing/context_dependent: 1/2', 'automotive_mobility/keyword_entity: 3/4', 'medical_health/keyword_entity: 2/3', 'medical_health/numeric_factual: 2/3', 'medical_health/hard_negative: 0/1', 'frontier_digital_economy/keyword_entity: 7/8']
- sha256: `55de9b1dd9615193f18b796574e27b4a69436e289449987debe1dc84268cc2d4`

## Frozen samples

| sample_id | type | domain | doc | overlap | lcs | shared_numerics | query |
|---|---|---|---|---|---|---|---|
| bench-v2-0001 | semantic_paraphrase | ai_digital | 22.先进计算暨算力发展指数蓝皮书（2025 年）.pdf | 0.5517 | 10 | - | 我国先进计算产业生态覆盖了哪些层面，国产整机品牌市场占比如何？ |
| bench-v2-0002 | semantic_paraphrase | ai_digital | 1.云计算蓝皮书（2025年）.pdf | 0.4483 | 9 | - | 云与应用深度融合背景下，如何构建覆盖全链路的运行安全保障体系？ |
| bench-v2-0003 | semantic_paraphrase | ai_digital | hai_ai_index_report_2025.pdf | 0.0 | 0 | - | 2025年人工智能在科学与医学领域报告中涉及了哪些研究人员？ |
| bench-v2-0004 | semantic_paraphrase | ai_digital | 15.具身智能发展报告（2025 年）.pdf | 0.5185 | 9 | - | 具身智能领域中，算法模型、系统集成与数据服务的发展格局如何？ |
| bench-v2-0005 | semantic_paraphrase | ai_digital | 16.人工智能产业发展研究报告（2025 年）.pdf | 0.5862 | 7 | - | 在AI应用运营阶段，如何通过权限管理和监测预警保障模型合规可控？ |
| bench-v2-0006 | semantic_paraphrase | ai_digital | 11.综合算力指数蓝皮书（2025年）.pdf | 0.2439 | 5 | - | 哪些省份的算力设施上架率较高且使用效率突出，又有哪些地区虽有机架规模但利用率尚待提升？ |
| bench-v2-0007 | semantic_paraphrase | ai_digital | 21.人工智能赋能中小企业高质量发展研究报告（2025 年）.pdf | 0.55 | 7 | - | 劳动密集型产业在哪些环节的AI应用相对突出？ |
| bench-v2-0008 | semantic_paraphrase | ai_digital | 10.人工智能安全治理研究报告（2025年）.pdf | 0.5758 | 6 | - | 医疗大模型在临床应用中如何通过伦理审查和行业标准提升可靠性与安全性？ |
| bench-v2-0009 | semantic_paraphrase | ai_digital | wipo-pub-2007-en-generative-ai.pdf | 0.0 | 0 | - | 当前生成式人工智能技术在现实场景中有哪些主要应用领域？ |
| bench-v2-0010 | semantic_paraphrase | ai_digital | 22.先进计算暨算力发展指数蓝皮书（2025 年）.pdf | 0.1923 | 3 | - | 先进计算发展评估中所用的基础统计数据来自哪些官方渠道？ |
| bench-v2-0011 | semantic_paraphrase | ai_digital | ai_index_report_2026.pdf | 0.0333 | 4 | - | 自2013年以来获得超150万美元融资的人工智能企业，其投资分布情况如何？ |
| bench-v2-0012 | semantic_paraphrase | ai_digital | 15.具身智能发展报告（2025 年）.pdf | 0.3333 | 6 | - | 当前无人机和eVTOL在哪些实际场景中实现了高效协同与智能作业？ |
| bench-v2-0013 | semantic_paraphrase | ai_digital | 21.人工智能赋能中小企业高质量发展研究报告（2025 年）.pdf | 0.4483 | 4 | - | 欧盟和美国如何通过开放算力资源支持中小企业开发人工智能模型？ |
| bench-v2-0014 | semantic_paraphrase | ai_digital | 10.人工智能安全治理研究报告（2025年）.pdf | 0.3793 | 4 | - | 如何利用检索增强与深度推理技术提升安全知识服务的智能化水平？ |
| bench-v2-0015 | keyword_entity | ai_digital | 11.综合算力指数蓝皮书（2025年）.pdf | 0.4286 | 4 | - | 河北省在算力质效方面表现如何？ |
| bench-v2-0016 | keyword_entity | ai_digital | hai_ai_index_report_2025.pdf | 0.0 | 1 | - | 法国竞争管理局为何对谷歌处以2.5亿欧元罚款？ |
| bench-v2-0017 | keyword_entity | ai_digital | wipo-pub-2007-en-generative-ai.pdf | 0.0 | 0 | - | 用于挖掘非专利文献中软件和数据集提及的成熟文本挖掘工具具有哪些可扩展性特点？ |
| bench-v2-0018 | keyword_entity | ai_digital | 22.先进计算暨算力发展指数蓝皮书（2025 年）.pdf | 0.4783 | 7 | - | 互联网科技巨头在AI服务器采购方面有哪些具体动因？ |
| bench-v2-0019 | keyword_entity | ai_digital | 21.人工智能赋能中小企业高质量发展研究报告（2025 年）.pdf | 0.3077 | 5 | - | 智能体技术如何通过'秒哒'平台支持中小企业实现无代码开发？ |
| bench-v2-0020 | keyword_entity | ai_digital | 13.算力互联网体系架构研究报告（2025 年）.pdf | 0.3333 | 8 | 800 | DeepSeek大模型在推理场景中对H800芯片的依赖程度如何？ |
| bench-v2-0021 | keyword_entity | ai_digital | ai_index_report_2026.pdf | 0.0625 | 2 | - | AI解决千禧年大奖难题的概率有多大？ |
| bench-v2-0022 | keyword_entity | ai_digital | 11.综合算力指数蓝皮书（2025年）.pdf | 0.5 | 5 | - | 入算网络运力分指数排名前十的省级行政区有哪些？ |
| bench-v2-0023 | keyword_entity | ai_digital | wipo-pub-2007-en-generative-ai.pdf | 0.0 | 0 | - | 加州大学伯克利分校在人工智能领域拥有多少专利？ |
| bench-v2-0024 | keyword_entity | ai_digital | 10.人工智能安全治理研究报告（2025年）.pdf | 0.5455 | 7 | - | OpenAI的ChatGPT在深度对话中存在哪些安全防护失效的风险？ |
| bench-v2-0025 | numeric_factual | ai_digital | 21.人工智能赋能中小企业高质量发展研究报告（2025 年）.pdf | 0.3714 | 7 | - | 基于对六千余家中小企业的调研，发现其在人工智能应用方面呈现怎样的整体态势？ |
| bench-v2-0026 | numeric_factual | ai_digital | 10.人工智能安全治理研究报告（2025年）.pdf | 0.5238 | 7 | - | OpenAI推出的API组织验证功能是在哪一年正式宣布的？ |
| bench-v2-0027 | numeric_factual | ai_digital | ai_index_report_2026.pdf | 0.04 | 2 | - | AP考试参与人数在最近两年间的增长率发生了怎样的变化？ |
| bench-v2-0028 | numeric_factual | ai_digital | 1.云计算蓝皮书（2025年）.pdf | 0.4583 | 7 | - | 2024年中国公有云IaaS和PaaS市场份额排名前五的厂商有哪些？ |
| bench-v2-0029 | numeric_factual | ai_digital | 16.人工智能产业发展研究报告（2025 年）.pdf | 0.3462 | 8 | - | 当前具备自我复制能力的大语言模型在主流测评中占比多少？ |
| bench-v2-0030 | numeric_factual | ai_digital | 11.综合算力指数蓝皮书（2025年）.pdf | 0.4444 | 5 | - | 我国运力分指数排名前十的省级行政区中，东部地区占比是多少？ |
| bench-v2-0031 | numeric_factual | ai_digital | hai_ai_index_report_2025.pdf | 0.0323 | 2 | - | 2024年受访企业中，生成式AI在营销与销售职能中最常见的应用场景有哪些？ |
| bench-v2-0032 | numeric_factual | ai_digital | wipo-pub-2007-en-generative-ai.pdf | 0.0 | 1 | - | 2014至2023年间，生成式人工智能在地图学领域的相关指标情况如何？ |
| bench-v2-0033 | numeric_factual | ai_digital | 21.人工智能赋能中小企业高质量发展研究报告（2025 年）.pdf | 0.3939 | 6 | - | 2025年开展的中小企业AI应用调查覆盖了多少家样本企业及多少个省级行政区？ |
| bench-v2-0034 | numeric_factual | ai_digital | 13.算力互联网体系架构研究报告（2025 年）.pdf | 0.4667 | 8 | - | 长距RDMA技术依赖的高性能网络协议栈对底层网络有哪些关键能力要求？ |
| bench-v2-0035 | numeric_factual | ai_digital | 22.先进计算暨算力发展指数蓝皮书（2025 年）.pdf | 0.3448 | 8 | - | 全球服务器出货量在哪一年扭转了此前的下降趋势并实现显著增长？ |
| bench-v2-0036 | numeric_factual | ai_digital | 1.云计算蓝皮书（2025年）.pdf | 0.2857 | 8 | - | 根据最新统计数据，我国云计算市场在近年的规模和增速表现如何？ |
| bench-v2-0037 | numeric_factual | ai_digital | 15.具身智能发展报告（2025 年）.pdf | 0.375 | 11 | - | 英伟达Isaac Sim平台在近年更新频率如何？ |
| bench-v2-0038 | numeric_factual | ai_digital | 11.综合算力指数蓝皮书（2025年）.pdf | 0.4074 | 7 | - | 2025年我国省级行政区中，哪些地区在存力规模方面位居全国前十？ |
| bench-v2-0039 | table_clause | ai_digital | 21.人工智能赋能中小企业高质量发展研究报告（2025 年）.pdf | 0.5758 | 9 | - | 有哪些垂直行业平台在供应链和零售领域应用了大模型与小模型融合的技术？ |
| bench-v2-0040 | table_clause | ai_digital | 22.先进计算暨算力发展指数蓝皮书（2025 年）.pdf | 0.48 | 4 | - | 先进计算发展指数中，衡量智能算力规模的具体指标是什么？ |
| bench-v2-0041 | table_clause | ai_digital | 11.综合算力指数蓝皮书（2025年）.pdf | 0.4231 | 5 | - | 综合算力指数的标准化处理和权重确定采用了哪些具体方法？ |
| bench-v2-0042 | table_clause | ai_digital | hai_ai_index_report_2025.pdf | 0.0435 | 2 | - | 使用AI与未使用AI的客服人员在工作效率上有何差异？ |
| bench-v2-0043 | table_clause | ai_digital | wipo-pub-2007-en-generative-ai.pdf | 0.0 | 0 | - | 合成数据和真实数据在生成方式与获取限制上有何区别？ |
| bench-v2-0044 | table_clause | ai_digital | ai_index_report_2026.pdf | 0.0345 | 2 | - | AI指数报告2026中，地球科学领域涉及哪些类型的AI相关内容及其页码？ |
| bench-v2-0045 | table_clause | ai_digital | 1.云计算蓝皮书（2025年）.pdf | 0.4545 | 4 | - | 交通行业云智升级中，公路和民航领域分别有哪些核心系统的智能化改造方向？ |
| bench-v2-0046 | table_clause | ai_digital | 13.算力互联网体系架构研究报告（2025 年）.pdf | 0.5833 | 7 | - | 区域和行业算力平台如何实现异构算力接入及服务开放？ |
| bench-v2-0047 | table_clause | ai_digital | 16.人工智能产业发展研究报告（2025 年）.pdf | 0.4815 | 6 | - | 我国在人工智能安全监管方面出台了哪些主要法规和配套标准？ |
| bench-v2-0048 | table_clause | ai_digital | 10.人工智能安全治理研究报告（2025年）.pdf | 0.5882 | 6 | - | 人工智能安全风险呈现哪三个主要特点？ |
| bench-v2-0049 | context_dependent | ai_digital | wipo-pub-2007-en-generative-ai.pdf | 0.0 | 0 | - | 该领域近年来专利活动激增的原因及其与关键技术突破的时间关联是什么？ |
| bench-v2-0050 | context_dependent | ai_digital | hai_ai_index_report_2025.pdf | 0.0312 | 2 | - | 该报告如何体现AI已从可能性转变为现实，并反映人类共同塑造未来的进程？ |
| bench-v2-0051 | context_dependent | ai_digital | 22.先进计算暨算力发展指数蓝皮书（2025 年）.pdf | 0.1905 | 6 | 500 | 该板块中，哪些厂商在TOP500超算部署数量上位居前列？ |
| bench-v2-0052 | context_dependent | ai_digital | ai_index_report_2026.pdf | 0.0 | 0 | - | 该板块提到，训练数据质量对模型性能有何影响？ |
| bench-v2-0053 | context_dependent | ai_digital | 21.人工智能赋能中小企业高质量发展研究报告（2025 年）.pdf | 0.4545 | 8 | - | 该板块中劳动密集型制造业具体包含哪些细分行业？ |
| bench-v2-0054 | context_dependent | ai_digital | 11.综合算力指数蓝皮书（2025年）.pdf | 0.2333 | 7 | - | 采用上述方法计算出的指标得分范围是多少，且得分高低代表什么含义？ |
| bench-v2-0055 | context_dependent | ai_digital | 15.具身智能发展报告（2025 年）.pdf | 0.3929 | 8 | - | 该报告如何界定具身智能与传统‘人工智能+机器人’模式的本质区别？ |
| bench-v2-0056 | context_dependent | ai_digital | 1.云计算蓝皮书（2025年）.pdf | 0.5778 | 7 | - | 该国在推进云智能战略过程中，如何通过政策更新与科技巨头合作强化其云计算与AI融合的安全保障体系？ |
| bench-v2-0057 | context_dependent | ai_digital | 10.人工智能安全治理研究报告（2025年）.pdf | 0.381 | 4 | - | 该阶段可能带来哪些深层次安全风险及治理挑战？ |
| bench-v2-0058 | hard_negative | ai_digital | ai_index_report_2026.pdf | 0.0417 | 4 | - | 2025年用于统计全部人工智能领域论文的PubMed检索式是什么？ |
| bench-v2-0059 | hard_negative | ai_digital | 1.云计算蓝皮书（2025年）.pdf | 0.0 | 1 | - | 2024年中国公有云IaaS市场中各厂商的份额占比情况如何？ |
| bench-v2-0060 | hard_negative | ai_digital | 22.先进计算暨算力发展指数蓝皮书（2025 年）.pdf | 0.5152 | 10 | 2024年 | 2024年各省份算力发展指数与经济规模的相关性及对GDP的具体带动效应是多少？ |
| bench-v2-0061 | hard_negative | ai_digital | 15.具身智能发展报告（2025 年）.pdf | 0.5769 | 6 | 2024年 | 2024年工信部为推进具身智能标准体系建设设立了哪个工作组？ |
| bench-v2-0062 | hard_negative | ai_digital | 10.人工智能安全治理研究报告（2025年）.pdf | 0.3636 | 5 | 2025年 | 2025年英国提出的人工智能监管法案中计划设立什么机构以协调跨部门一致性？ |
| bench-v2-0063 | hard_negative | ai_digital | 11.综合算力指数蓝皮书（2025年）.pdf | 0.0 | 1 | - | 2025年发布的综合算力指数蓝皮书中‘模力’章节的核心指标是什么？ |
| bench-v2-0064 | hard_negative | ai_digital | wipo-pub-2007-en-generative-ai.pdf | 0.0 | 2 | - | 2007年WIPO报告中关于生成式AI在生命科学领域的应用涉及哪些关键技术方向？ |
| bench-v2-0065 | hard_negative | ai_digital | hai_ai_index_report_2025.pdf | 0.037 | 4 | - | 2025年3月版Epoch数据集收录的标志性模型论文依据哪些标准筛选？ |
| bench-v2-0066 | hard_negative | ai_digital | 16.人工智能产业发展研究报告（2025 年）.pdf | 0.2162 | 6 | - | 《人工智能产业发展研究报告（2025年）》中关于通用人工智能发展路径的短期技术重点是什么？ |
| bench-v2-0067 | hard_negative | ai_digital | 13.算力互联网体系架构研究报告（2025 年）.pdf | 0.0 | 1 | - | 2025年发布的算力互联网体系架构研究报告中，中国信通院对算力互联网的概念是如何定义的？ |
| bench-v2-0068 | hard_negative | ai_digital | 21.人工智能赋能中小企业高质量发展研究报告（2025 年）.pdf | 0.5517 | 6 | - | 2025年报告中提到的大模型一体机如何降低中小企业AI开发运维门槛？ |
| bench-v2-0069 | hard_negative | ai_digital | ai_index_report_2026.pdf | 0.0303 | 2 | - | 2026年报告中提到哪个国家计划将用于生成儿童性虐待图像的AI工具定为犯罪？ |
| bench-v2-0070 | hard_negative | ai_digital | 1.云计算蓝皮书（2025年）.pdf | 0.4 | 8 | - | 《云计算蓝皮书（2025年）》中提到的‘十五五’期间将成主流的智算云服务模式包括哪些类型？ |
| bench-v2-0071 | hard_negative | ai_digital | 22.先进计算暨算力发展指数蓝皮书（2025 年）.pdf | 0.5652 | 8 | 2024年 | 2024年全球AI服务器出货量及主要厂商市场份额是多少？ |
| bench-v2-0072 | semantic_paraphrase | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 中东冲突对全球高纯铝供应及主要进口国的影响如何？ |
| bench-v2-0073 | semantic_paraphrase | energy | Electricity_2026.pdf | 0.0 | 0 | - | 申请电网接入时需提供哪些土地权益和资金证明以体现项目商业可行性？ |
| bench-v2-0074 | semantic_paraphrase | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0312 | 4 | - | 2025年光热发电项目成本构成中，哪些部分占比下降，哪些因并网复杂性而上升？ |
| bench-v2-0075 | semantic_paraphrase | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 拉美哪些矿业公司正在通过可再生能源推动脱碳？ |
| bench-v2-0076 | semantic_paraphrase | energy | Electricity_2026.pdf | 0.0 | 0 | - | 中国光伏行业为应对内卷，头部企业如何通过联合行动整合多晶硅产能？ |
| bench-v2-0077 | semantic_paraphrase | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 0 | - | 生物质发电厂的容量因数受哪些因素影响，特别是原料供应稳定性与气候变化的作用？ |
| bench-v2-0078 | semantic_paraphrase | energy | Electricity_2026.pdf | 0.0 | 0 | - | 为何过度配置可再生能源发电设备虽减少总发电量，却能提升每度电的平均售电收益？ |
| bench-v2-0079 | semantic_paraphrase | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 0 | - | 大型水电项目除主体建设外，还有哪些因素会显著推高整体投资成本？ |
| bench-v2-0080 | semantic_paraphrase | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 为何现有加工中心在矿物精炼环节更具成本优势？ |
| bench-v2-0081 | semantic_paraphrase | energy | Electricity_2026.pdf | 0.0 | 0 | - | 加拿大已投运和在建的电池储能项目总容量及充放电时长分布情况如何？ |
| bench-v2-0082 | semantic_paraphrase | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 当前政策设定下，能源系统转型的基准情景是如何设定技术推广障碍的？ |
| bench-v2-0083 | semantic_paraphrase | energy | Electricity_2026.pdf | 0.0 | 0 | - | 俄罗斯未来几年电力需求预计会如何变化？ |
| bench-v2-0084 | keyword_entity | energy | Electricity_2026.pdf | 0.1111 | 4 | - | 2025年芬兰负电价小时数相比2024年有何变化？ |
| bench-v2-0085 | keyword_entity | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.05 | 4 | - | 中国2025年海上风电项目的加权平均水深是多少？ |
| bench-v2-0086 | keyword_entity | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0357 | 4 | - | 2025年全球镍市场供需情况如何，特别是印尼作为最大生产国的表现？ |
| bench-v2-0087 | keyword_entity | energy | Electricity_2026.pdf | 0.12 | 7 | 2 | Kursk-2核电站1号机组在2025年底并网时的初始输出功率是多少？ |
| bench-v2-0088 | keyword_entity | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 哪些国家具备关键矿产的生产基础设施可用于紧急储备？ |
| bench-v2-0089 | keyword_entity | energy | Electricity_2026.pdf | 0.0 | 0 | - | 煤电在电力结构中的占比将如何变化？ |
| bench-v2-0090 | keyword_entity | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0556 | 3 | - | MWh在可再生能源成本报告中代表什么单位？ |
| bench-v2-0091 | keyword_entity | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 4 | 2023 | 2023至2035年全球电池回收中预处理与材料回收产能的分布情况如何？ |
| bench-v2-0092 | keyword_entity | energy | Electricity_2026.pdf | 0.0455 | 4 | - | 马来西亚2025年电力需求增长的主要驱动因素有哪些？ |
| bench-v2-0093 | keyword_entity | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.1071 | 4 | 2010 | 2010到2025年间CSP项目的平均装机规模和平均储热时长变化情况如何？ |
| bench-v2-0094 | numeric_factual | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0294 | 8 | - | 澳大利亚Culcairn太阳能电站采用模块安装机器人后，安装时间和成本分别降低了多少？ |
| bench-v2-0095 | numeric_factual | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 核燃料包壳管所用的关键矿物在全球的开采和精炼主要集中在哪些国家？ |
| bench-v2-0096 | numeric_factual | energy | Electricity_2026.pdf | 0.05 | 4 | - | 2025年印度电力需求增速放缓的主要原因是什么？ |
| bench-v2-0097 | numeric_factual | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0278 | 4 | - | 2025年上半年中国以外地区陆上风机价格变动趋势及不同类别机组价格差异情况如何？ |
| bench-v2-0098 | numeric_factual | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.037 | 4 | - | 2025年石墨电极市场价格变动情况及背后的主要影响因素是什么？ |
| bench-v2-0099 | numeric_factual | energy | Electricity_2026.pdf | 0.0323 | 4 | - | 截至2024年底，哥斯达黎加在拉丁美洲的电动汽车市场占有率处于什么水平？ |
| bench-v2-0100 | numeric_factual | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 0 | - | 改造现有水电站加装可逆式水泵水轮机在技术上是否可行？ |
| bench-v2-0101 | numeric_factual | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 关键矿产价格在近年触底后反弹，哪些基础金属在此期间涨幅显著？ |
| bench-v2-0102 | numeric_factual | energy | Electricity_2026.pdf | 0.0 | 0 | - | 美国可再生能源发电的年均增长率预计是多少？ |
| bench-v2-0103 | numeric_factual | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 0 | - | 哪些机构在近年发布了关于风电运维成本的预测数据？ |
| bench-v2-0104 | numeric_factual | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0333 | 4 | - | 哪些国家已实施强迫劳动进口禁令，并计划在2026年或之后扩大相关措施？ |
| bench-v2-0105 | numeric_factual | energy | Electricity_2026.pdf | 0.0278 | 4 | - | 德国2025年出台的太阳能相关法案对新建分布式光伏并网容量设定了怎样的限制条件？ |
| bench-v2-0106 | table_clause | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 0 | - | 水电项目运维成本中人工工资占比的最低、平均和最高值分别是多少？ |
| bench-v2-0107 | table_clause | energy | Electricity_2026.pdf | 0.0385 | 4 | 2023 | 欧亚地区2023至2030年各类电源发电量及年均复合增长率是多少？ |
| bench-v2-0108 | table_clause | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0294 | 4 | - | 在不同政策情景下，2050年清洁能源领域对镍的需求量及其占总需求的比例是多少？ |
| bench-v2-0109 | table_clause | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0833 | 5 | - | 可再生能源领域常用缩写如LCOE、BESS、CAPEX等具体代表什么含义？ |
| bench-v2-0110 | table_clause | energy | Electricity_2026.pdf | 0.0 | 0 | - | 哪些国家采用了非固定并网协议来管理电网接入？ |
| bench-v2-0111 | table_clause | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0357 | 4 | - | 在不同政策情景下，2050年清洁能源领域对稀土元素的需求量是多少？ |
| bench-v2-0112 | table_clause | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0357 | 4 | - | 2025年东南亚三国可再生能源对化石燃料进口成本的节约效果如何？ |
| bench-v2-0113 | table_clause | energy | Electricity_2026.pdf | 0.1053 | 4 | 2024 | 2024到2025年各类电源发电量及其增长率是多少？ |
| bench-v2-0114 | context_dependent | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 0 | - | 其成本受哪些储层特性影响，且如何通过影响电厂类型和井数来体现？ |
| bench-v2-0115 | context_dependent | energy | Electricity_2026.pdf | 0.0 | 0 | - | 该计划要求电力零售商在其默认资费中提供哪些时段的免费用电，以引导用户调整用电行为？ |
| bench-v2-0116 | context_dependent | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 该板块中提到的公司通过何种标准提升了其环境与社会绩效的透明度？ |
| bench-v2-0117 | context_dependent | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 0 | - | 该板块中提到的化石燃料发电成本上升的主要原因是什么？ |
| bench-v2-0118 | context_dependent | energy | Electricity_2026.pdf | 0.0303 | 4 | - | 该板块在2025年增速放缓的原因是什么，尽管其仍是电力需求增长的主要驱动力？ |
| bench-v2-0119 | context_dependent | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 该框架下哪些矿产仍面临较大的供需缺口，且需在上下游新增大量冶炼加工能力？ |
| bench-v2-0120 | context_dependent | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0588 | 4 | - | 该板块在2025年的单位装机成本降至多少？ |
| bench-v2-0121 | hard_negative | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0333 | 4 | - | 2025年可再生能源在避免化石燃料支出和碳排放方面的具体贡献是多少？ |
| bench-v2-0122 | hard_negative | energy | Electricity_2026.pdf | 0.037 | 4 | - | 2026年版能源报告中，被归类为发达经济体的非OECD欧洲国家有哪些？ |
| bench-v2-0123 | hard_negative | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 1 | - | 2026年全球关键矿产展望报告中关于贸易和产业政策如何加剧市场不确定性的分析 |
| bench-v2-0124 | hard_negative | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 3 | - | 2025至2026年间，IRENA报告中提到哪些材料创新推动了风电技术的发展？ |
| bench-v2-0125 | hard_negative | energy | Electricity_2026.pdf | 0.0 | 0 | - | 2026年电力报告中关于以色列统计数据的法律声明涉及哪些地区？ |
| bench-v2-0126 | hard_negative | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 0 | - | 2026年全球关键矿产展望报告中，锂项目在结晶阶段因电池级规格未达预期导致投产延迟的原因是什么？ |
| bench-v2-0127 | hard_negative | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0 | 1 | - | 2025至2026年全球可再生能源发电总装机成本预测数据出自哪份IRENA报告？ |
| bench-v2-0128 | hard_negative | energy | Electricity_2026.pdf | 0.04 | 4 | - | 2025年法国为促进可再生能源消纳实施了哪些电价机制调整？ |
| bench-v2-0129 | hard_negative | energy | GlobalCriticalMineralsOutlook2026.pdf | 0.0 | 1 | - | 国际能源署2026年全球关键矿产展望报告中关于政策追踪工具覆盖的国家数量是多少？ |
| bench-v2-0130 | hard_negative | energy | IRENA_TEC_RPGC_in_2025_2026.pdf | 0.0357 | 4 | - | 2025年美国新建天然气联合循环电厂的单位千瓦资本支出约为多少？ |
| bench-v2-0131 | hard_negative | energy | Electricity_2026.pdf | 0.087 | 4 | - | 2025年哪些机构的数据被用于IEA关于电网级电池的分析？ |
| bench-v2-0132 | semantic_paraphrase | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.5 | 7 | - | 电子信息和装备制造领域因产品复杂性和供应链压力，如何推动其数字化向集成深化阶段发展？ |
| bench-v2-0133 | semantic_paraphrase | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.1724 | 4 | - | 我国智能工厂梯度培育体系包含哪四个层级，各自侧重什么发展方向？ |
| bench-v2-0134 | semantic_paraphrase | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.4091 | 8 | - | 制造业数字化转型为何强调分阶段推进并持续优化？ |
| bench-v2-0135 | semantic_paraphrase | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.5882 | 5 | - | 智能终端企业如何通过柔性产线与质量追溯体系提升生产灵活性和产品直通率？ |
| bench-v2-0136 | keyword_entity | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.3704 | 5 | - | PINNs在智能工厂中如何结合物理机理与数据驱动提升模型可靠性？ |
| bench-v2-0137 | keyword_entity | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.4333 | 6 | - | 制造业数字化转型中，'模块化'如何影响数字技术产品的复制与适配效率？ |
| bench-v2-0138 | keyword_entity | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.5143 | 10 | 49个 | 山东省建成的49个卓越级智能工厂在重化工业和消费品领域分别有哪些转型特点？ |
| bench-v2-0139 | numeric_factual | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.2963 | 2 | - | 智能工厂在仓储物流协同方面实现了哪些关键指标的全面提升？ |
| bench-v2-0140 | numeric_factual | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.5333 | 8 | - | 在卓越级智能工厂中，人工智能技术集群占关键技术总数的比例是多少？ |
| bench-v2-0141 | numeric_factual | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.45 | 5 | - | 制造业数字化转型各阶段的企业分布比例如何？ |
| bench-v2-0142 | table_clause | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.375 | 6 | - | 制造业数字化转型中，哪些企业在网络层和开放自动化层推出了代表性产品？ |
| bench-v2-0143 | table_clause | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.3939 | 8 | - | 智能工厂产线柔性升级中，硬件软件模块化与动态配置的具体演进方向是什么？ |
| bench-v2-0144 | table_clause | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.3571 | 6 | - | 我国在工业软件开源方面有哪些具体的组织举措和关键技术布局？ |
| bench-v2-0145 | context_dependent | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.3243 | 4 | - | 该板块在研发设计环节的数字化水平为何相对滞后，又如何通过数智技术突破创新瓶颈？ |
| bench-v2-0146 | hard_negative | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.2414 | 4 | - | 2025年智能工厂发展报告中提到的制造业竞争本质转变的核心是什么？ |
| bench-v2-0147 | hard_negative | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.56 | 10 | - | 2025年报告指出我国制造业数字化转型面临哪些深层次挑战？ |
| bench-v2-0148 | hard_negative | manufacturing | 9.智能工厂发展报告（2025年）.pdf | 0.4516 | 6 | - | 2025年智能工厂报告中，应用层为实现业务敏捷创新需具备哪两大关键能力？ |
| bench-v2-0149 | hard_negative | manufacturing | 17.制造业数字化转型发展报告（2025 年）.pdf | 0.2424 | 8 | - | 2025年制造业数字化转型报告中，关于工业数据基础制度建设的具体措施有哪些？ |
| bench-v2-0150 | semantic_paraphrase | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.3939 | 6 | - | 当前车企在全球化合作中如何通过技术共享与联合研发覆盖整车全生命周期？ |
| bench-v2-0151 | semantic_paraphrase | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.2692 | 4 | 2 | 当前L2级辅助驾驶市场主要由哪三类主体推动，各自有何特点？ |
| bench-v2-0152 | semantic_paraphrase | automotive_mobility | 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf | 0.3939 | 5 | 2027年 | 低空产业在2027年前的局部试点阶段，将重点推进哪些应用场景和基础设施建设？ |
| bench-v2-0153 | semantic_paraphrase | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.4138 | 8 | - | 当前辅助驾驶监管法规在责任界定与安全标准方面有哪些最新进展？ |
| bench-v2-0154 | keyword_entity | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.52 | 6 | - | 无服务器架构如何帮助车企应对智能网联业务的流量波动？ |
| bench-v2-0155 | keyword_entity | automotive_mobility | 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf | 0.5 | 8 | - | 低空共性平台在实现多源业务数据互联互通中起到什么关键作用？ |
| bench-v2-0156 | keyword_entity | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.45 | 10 | - | 首个自动驾驶国家标准规定了哪些方面的内容？ |
| bench-v2-0157 | numeric_factual | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.4167 | 10 | - | 露天煤矿无人驾驶矿卡在哪个年份达到了数千辆的规模？ |
| bench-v2-0158 | numeric_factual | automotive_mobility | 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf | 0.35 | 6 | - | 根据2025年低空产业研究报告，未来我国将重点突破哪些关键产业以构建自主可控的低空智联网？ |
| bench-v2-0159 | numeric_factual | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.3125 | 10 | - | C-NCAP管理规则最新版是在哪一年实施的？ |
| bench-v2-0160 | numeric_factual | automotive_mobility | 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf | 0.5676 | 10 | - | 低空应用从单机飞行向协同化高密度飞行转变后，飞行密度和起降频次预计提升多少倍？ |
| bench-v2-0161 | table_clause | automotive_mobility | 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf | 0.3448 | 5 | - | 低空产业中警务巡查和载物业务的发展阶段及典型应用场景有哪些？ |
| bench-v2-0162 | table_clause | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.5 | 7 | - | 云控基础平台的三级云架构具体包含哪些组成部分？ |
| bench-v2-0163 | table_clause | automotive_mobility | 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf | 0.4667 | 7 | 2025年 | 截至2025年底，中国实名登记的无人机总数和累计飞行小时数分别是多少？ |
| bench-v2-0164 | context_dependent | automotive_mobility | 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf | 0.125 | 2 | - | 该板块在低空产业应用方面与国外相比有哪些不同特点？ |
| bench-v2-0165 | context_dependent | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.5806 | 6 | - | 该板块如何通过政策、标准与产业协同构建智能网联汽车的全球支撑体系？ |
| bench-v2-0166 | hard_negative | automotive_mobility | 23.智能网联汽车（车联网）蓝皮书（2025 年）.pdf | 0.4773 | 7 | 2 | 2025年蓝皮书中提到的上海隧道股份与上汽通用联合推出的高快速路V2X应用服务，具体依托哪些数据来源？ |
| bench-v2-0167 | semantic_paraphrase | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.5517 | 7 | - | 国内自主研发的医学影像大模型如何提升染色体核型分析的准确率？ |
| bench-v2-0168 | semantic_paraphrase | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.24 | 3 | - | 当前医疗AI中实现多模态数据对齐的主要模型架构有哪些？ |
| bench-v2-0169 | semantic_paraphrase | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.5 | 6 | - | 国内团队为提升医学图像分割精度提出了哪些创新方法？ |
| bench-v2-0170 | keyword_entity | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.1667 | 3 | - | 《智能化医疗装备产业蓝皮书（2025年）》的版权归属于哪家机构？ |
| bench-v2-0171 | keyword_entity | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.5357 | 11 | - | 人工智能医疗装备中的“大模型”与“小模型”各自适用于哪些临床场景？ |
| bench-v2-0172 | numeric_factual | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.4615 | 5 | - | 医疗影像中微小病灶的像素占比在某些场景下达到何种量级？ |
| bench-v2-0173 | numeric_factual | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.5556 | 8 | - | 欧盟《人工智能法案》是在哪一年正式发布的？ |
| bench-v2-0174 | table_clause | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.5172 | 8 | - | 欧盟对人工智能医疗装备实施的双重监管具体包含哪些法规和法案？ |
| bench-v2-0175 | table_clause | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.5312 | 8 | - | 人工智能医疗装备中哪些应用属于非辅助决策类，其算法验证要求有何特点？ |
| bench-v2-0176 | table_clause | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.3214 | 6 | - | 我国在人工智能医疗装备发展方面还有哪些待完善的政策或措施？ |
| bench-v2-0177 | context_dependent | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.5152 | 8 | - | 该技术在实现立体化诊疗时，如何通过不同层级的融合克服单一数据源的不足？ |
| bench-v2-0178 | context_dependent | medical_health | 18.智能化医疗装备产业蓝皮书（2025 年）.pdf | 0.1071 | 3 | - | 该板块提到的胰腺癌筛查技术为何能显著降低成本并提升可及性？ |
| bench-v2-0179 | semantic_paraphrase | frontier_digital_economy | 7.科技创新和产业创新融合的路径与评价体系研究（2025年）.pdf | 0.4231 | 5 | - | 近年来我国制造业在高端化、智能化转型方面取得了哪些进展？ |
| bench-v2-0180 | semantic_paraphrase | frontier_digital_economy | 14.虚拟（增强）现实研究报告（2025 年）.pdf | 0.2692 | 6 | - | 如何通过多方协作建立可信机制以应对XR领域信息失真问题？ |
| bench-v2-0181 | semantic_paraphrase | frontier_digital_economy | 20.新一代智能终端蓝皮书（2025 年）.pdf | 0.45 | 7 | - | 新一代智能终端如何体现智能原生的发展趋势？ |
| bench-v2-0182 | semantic_paraphrase | frontier_digital_economy | 5.量子信息技术发展与应用研究报告（2025年）.pdf | 0.4583 | 4 | - | 量子惯性与引力测量技术如何拓展地球及太空观测能力？ |
| bench-v2-0183 | semantic_paraphrase | frontier_digital_economy | 4.无线经济发展研究报告（2025年）.pdf | 0.2 | 4 | 5 | 5G-A相比5G在性能和应用场景上有哪些关键提升？ |
| bench-v2-0184 | semantic_paraphrase | frontier_digital_economy | 8.数字消费蓝皮书（2025年）.pdf | 0.375 | 4 | - | 数字消费如何通过数据反馈与模式创新推动供给体系优化和供需高效匹配？ |
| bench-v2-0185 | semantic_paraphrase | frontier_digital_economy | 12.中国数字经济发展研究报告（2025 年）.pdf | 0.5588 | 10 | - | 国家数据基础设施建设如何通过标准体系与可信空间布局推动一体化市场发展？ |
| bench-v2-0186 | semantic_paraphrase | frontier_digital_economy | 2.脑机接口技术与应用研究报告（2025 年）.pdf | 0.5 | 8 | - | 国家药监局在脑机接口医疗器械监管方面出台了哪些新举措？ |
| bench-v2-0187 | semantic_paraphrase | frontier_digital_economy | 33892.pdf | 0.16 | 2 | - | 小型人工智能如何帮助教师减少日常负担并提升教学效率？ |
| bench-v2-0188 | semantic_paraphrase | frontier_digital_economy | 3.电信普遍服务发展状况蓝皮书.pdf | 0.3704 | 6 | - | 如何通过动态调整支持措施来确保全民共享数字技术发展红利？ |
| bench-v2-0189 | semantic_paraphrase | frontier_digital_economy | 19.全球数字治理蓝皮书（2025 年）.pdf | 0.4348 | 9 | - | 当前全球数字治理的讨论主要围绕哪些核心方向展开？ |
| bench-v2-0190 | semantic_paraphrase | frontier_digital_economy | 7.科技创新和产业创新融合的路径与评价体系研究（2025年）.pdf | 0.4545 | 7 | - | 各国如何通过政策与资金扶持人工智能企业的发展？ |
| bench-v2-0191 | keyword_entity | frontier_digital_economy | 33892.pdf | 0.5 | 8 | - | 韩国重点技术高中在弥合数字技能差距方面采取了哪些具体措施？ |
| bench-v2-0192 | keyword_entity | frontier_digital_economy | 14.虚拟（增强）现实研究报告（2025 年）.pdf | 0.4348 | 8 | - | Meta的LiveMaps如何通过众包采集和XR设备构建空间操作系统？ |
| bench-v2-0193 | keyword_entity | frontier_digital_economy | 8.数字消费蓝皮书（2025年）.pdf | 0.5909 | 9 | - | “数字经济促进法”被纳入了哪个立法规划或工作计划？ |
| bench-v2-0194 | keyword_entity | frontier_digital_economy | 12.中国数字经济发展研究报告（2025 年）.pdf | 0.0357 | 2 | - | 宁德时代在德国图林根州工厂部署的5G专网由哪家电信企业打造？ |
| bench-v2-0195 | keyword_entity | frontier_digital_economy | 19.全球数字治理蓝皮书（2025 年）.pdf | 0.3929 | 8 | - | 数字公共产品联盟在促进数字经济包容发展方面有哪些具体举措？ |
| bench-v2-0196 | keyword_entity | frontier_digital_economy | 20.新一代智能终端蓝皮书（2025 年）.pdf | 0.56 | 6 | - | AI如何通过任务调度和场景感知提升智能终端的能效平衡？ |
| bench-v2-0197 | keyword_entity | frontier_digital_economy | 7.科技创新和产业创新融合的路径与评价体系研究（2025年）.pdf | 0.4286 | 5 | - | 逐级等权法在指标权重设置中的稳健性表现如何？ |
| bench-v2-0198 | numeric_factual | frontier_digital_economy | 33892.pdf | 0.4545 | 8 | - | 高收入国家在全球AI初创企业中所占的比例是多少？ |
| bench-v2-0199 | numeric_factual | frontier_digital_economy | 7.科技创新和产业创新融合的路径与评价体系研究（2025年）.pdf | 0.5 | 8 | - | 在科技型中小企业培育政策中，对研发费用投入占比和营业收入规模有哪些具体门槛要求？ |
| bench-v2-0200 | numeric_factual | frontier_digital_economy | 20.新一代智能终端蓝皮书（2025 年）.pdf | 0.5938 | 11 | - | 我国针对生成式人工智能服务安全和AI生成内容标识出台了哪些国家标准？ |
| bench-v2-0201 | numeric_factual | frontier_digital_economy | 14.虚拟（增强）现实研究报告（2025 年）.pdf | 0.0 | 1 | - | 根据2025年虚拟现实研究报告，XR 3.0生态阶段的产业规模达到什么水平？ |
| bench-v2-0202 | numeric_factual | frontier_digital_economy | 4.无线经济发展研究报告（2025年）.pdf | 0.3659 | 8 | - | 2025年我国移动物联网在公共服务、车联网等主要领域的终端数量及三大运营商相关收入情况如何？ |
| bench-v2-0203 | numeric_factual | frontier_digital_economy | 19.全球数字治理蓝皮书（2025 年）.pdf | 0.5897 | 8 | - | 哪一年南非、巴西和卡塔尔分别主办了二十国集团峰会、联合国气候大会和社会发展世界峰会？ |
| bench-v2-0204 | numeric_factual | frontier_digital_economy | 8.数字消费蓝皮书（2025年）.pdf | 0.5833 | 11 | - | 中国信息通信研究院发布的ICT十大趋势报告是哪一年的？ |
| bench-v2-0205 | numeric_factual | frontier_digital_economy | 5.量子信息技术发展与应用研究报告（2025年）.pdf | 0.3226 | 7 | - | 近期有哪些关于量子密钥分发与大容量光通信系统共纤传输的实验进展？ |
| bench-v2-0206 | numeric_factual | frontier_digital_economy | 33892.pdf | 0.32 | 6 | - | 图O.13中关于城乡数字差距的统计覆盖了多少个高收入国家？ |
| bench-v2-0207 | numeric_factual | frontier_digital_economy | 7.科技创新和产业创新融合的路径与评价体系研究（2025年）.pdf | 0.3846 | 4 | - | 科技创新和产业创新融合效能指数在哪一年显示出小幅增长？ |
| bench-v2-0208 | numeric_factual | frontier_digital_economy | 20.新一代智能终端蓝皮书（2025 年）.pdf | 0.1429 | 2 | - | 2025年主流手机品牌中，哪些机型搭载了高容量电池？ |
| bench-v2-0209 | numeric_factual | frontier_digital_economy | 6.信息光子技术发展与应用研究报告（2025年）.pdf | 0.3448 | 7 | - | 当前CPO产品研发在可靠性测试方面达到了怎样的功耗与稳定性水平？ |
| bench-v2-0210 | table_clause | frontier_digital_economy | 8.数字消费蓝皮书（2025年）.pdf | 0.48 | 5 | - | 国家数据局和商务部对数字消费的定义分别侧重哪些方面？ |
| bench-v2-0211 | table_clause | frontier_digital_economy | 7.科技创新和产业创新融合的路径与评价体系研究（2025年）.pdf | 0.4722 | 6 | - | 科技创新与产业创新融合中，有哪些具体举措用于提升传统产业效能并培育未来产业？ |
| bench-v2-0212 | table_clause | frontier_digital_economy | 3.电信普遍服务发展状况蓝皮书.pdf | 0.48 | 8 | - | 中国广电参与电信普遍服务的起始年份及覆盖省份有哪些？ |
| bench-v2-0213 | table_clause | frontier_digital_economy | 12.中国数字经济发展研究报告（2025 年）.pdf | 0.2692 | 6 | 5 | 我国5G技术标准演进到哪个新阶段，将支持哪些新型通信需求？ |
| bench-v2-0214 | table_clause | frontier_digital_economy | 19.全球数字治理蓝皮书（2025 年）.pdf | 0.4194 | 8 | 95 | 欧盟《人工智能法》第95条对人工智能系统的环境影响提出了哪些具体要求？ |
| bench-v2-0215 | table_clause | frontier_digital_economy | 14.虚拟（增强）现实研究报告（2025 年）.pdf | 0.4615 | 6 | - | XR沉浸视听内容近中期发展的两类主要技术路径分别是什么？ |
| bench-v2-0216 | table_clause | frontier_digital_economy | 6.信息光子技术发展与应用研究报告（2025年）.pdf | 0.5312 | 9 | - | 高精度图像传感技术实现多维感知涉及哪些核心性能指标和关键技术路径？ |
| bench-v2-0217 | table_clause | frontier_digital_economy | 33892.pdf | 0.56 | 6 | - | 有哪些财政激励措施被用于支持中小企业获取AI训练数据？ |
| bench-v2-0218 | context_dependent | frontier_digital_economy | 6.信息光子技术发展与应用研究报告（2025年）.pdf | 0.4286 | 5 | - | 在人工智能等应用驱动下，该板块的全球市场规模已达到何种量级？ |
| bench-v2-0219 | context_dependent | frontier_digital_economy | 12.中国数字经济发展研究报告（2025 年）.pdf | 0.3043 | 9 | 2025年 | 该板块中，2025年上半年新晋独角兽主要分布在哪些国家？ |
| bench-v2-0220 | context_dependent | frontier_digital_economy | 2.脑机接口技术与应用研究报告（2025 年）.pdf | 0.4667 | 7 | - | 该板块中提到的企业在生活消费领域推出了哪些类型的脑机接口产品？ |
| bench-v2-0221 | context_dependent | frontier_digital_economy | 5.量子信息技术发展与应用研究报告（2025年）.pdf | 0.5333 | 6 | - | 该技术如何提升深部矿产勘探能力？ |
| bench-v2-0222 | context_dependent | frontier_digital_economy | 4.无线经济发展研究报告（2025年）.pdf | 0.1429 | 3 | - | 该板块中各类无线产品的出货量及增长情况如何？ |
| bench-v2-0223 | context_dependent | frontier_digital_economy | 19.全球数字治理蓝皮书（2025 年）.pdf | 0.5 | 5 | - | 该板块提到的国际组织中，哪些在信息技术和通信领域共同开展标准化工作？ |
| bench-v2-0224 | context_dependent | frontier_digital_economy | 20.新一代智能终端蓝皮书（2025 年）.pdf | 0.3143 | 5 | - | 该板块中提到的新型扬声器相比传统方案在响应速度和相位一致性方面有何优势？ |
| bench-v2-0225 | context_dependent | frontier_digital_economy | 14.虚拟（增强）现实研究报告（2025 年）.pdf | 0.3704 | 6 | - | 该板块当前面临哪些制约普及的用户体验痛点与生态治理难题？ |
| bench-v2-0226 | hard_negative | frontier_digital_economy | 4.无线经济发展研究报告（2025年）.pdf | 0.4074 | 9 | 6 | 2025年发布的6G近场技术白皮书最新版本聚焦哪些核心应用场景？ |
| bench-v2-0227 | hard_negative | frontier_digital_economy | 5.量子信息技术发展与应用研究报告（2025年）.pdf | 0.4054 | 5 | - | 2025年报告中提到的中电信量子在合肥至和林格尔开展的量子安全专线应用距离是多少？ |
| bench-v2-0228 | hard_negative | frontier_digital_economy | 8.数字消费蓝皮书（2025年）.pdf | 0.4074 | 5 | 5 | 截至哪一年底，全国5A级景区完成数字化改造的比例达到全覆盖？ |
| bench-v2-0229 | hard_negative | frontier_digital_economy | 20.新一代智能终端蓝皮书（2025 年）.pdf | 0.3636 | 5 | 2025年 | 2025年新一代智能终端蓝皮书中，硬件底座从哪五个维度支撑AI终端的‘四新’能力？ |
| bench-v2-0230 | hard_negative | frontier_digital_economy | 6.信息光子技术发展与应用研究报告（2025年）.pdf | 0.2857 | 5 | - | 2025年报告中，极大显示和极小显示分别在哪些具体场景应用，并各自朝什么方向发展？ |
| bench-v2-0231 | hard_negative | frontier_digital_economy | 14.虚拟（增强）现实研究报告（2025 年）.pdf | 0.5333 | 10 | - | 2025年报告中提到的XR多模态感知交互如何实现以人为中心的自然交互？ |
| bench-v2-0232 | hard_negative | frontier_digital_economy | 3.电信普遍服务发展状况蓝皮书.pdf | 0.0 | 1 | - | 2022年中国电信普遍服务中光纤宽带网络普及的具体进展如何？ |
| bench-v2-0233 | hard_negative | frontier_digital_economy | 19.全球数字治理蓝皮书（2025 年）.pdf | 0.1562 | 4 | - | 2025年《全球数字治理蓝皮书》中关于促进数字经济包容发展的核心关切是什么？ |
| bench-v2-0234 | hard_negative | frontier_digital_economy | 12.中国数字经济发展研究报告（2025 年）.pdf | 0.2273 | 6 | - | 2025年报告中提到的五类数据空间具体包括哪些类型？ |
| bench-v2-0235 | hard_negative | frontier_digital_economy | 33892.pdf | 0.1111 | 2 | - | 2024年全球初创企业数量中，美国、欧盟和中国各自占比分别是多少？ |
| bench-v2-0236 | hard_negative | frontier_digital_economy | 2.脑机接口技术与应用研究报告（2025 年）.pdf | 0.2222 | 3 | - | 2025年报告中提到的中国高校在高精度脑电采集电极方面采用了哪些材料与结构设计？ |
| bench-v2-0237 | hard_negative | frontier_digital_economy | 4.无线经济发展研究报告（2025年）.pdf | 0.4211 | 8 | 5 | 2025年无线经济报告中提到，工信部批复中国联通在亚冬会使用哪个频段进行5G毫米波试验？ |
| bench-v2-0238 | hard_negative | frontier_digital_economy | 5.量子信息技术发展与应用研究报告（2025年）.pdf | 0.44 | 9 | - | 2025年报告中提到的中国锶光晶格钟SrII系统不确定度是多少？ |
| bench-v2-0239 | hard_negative | frontier_digital_economy | 8.数字消费蓝皮书（2025年）.pdf | 0.3571 | 5 | 2025年 | 中国信通院在2025年暑期针对数字消费开展了哪项大规模网络调查？ |

## Failed candidates (reasons)

- cand-00002 [ai_digital/semantic_paraphrase] ai_index_report_2026.pdf: 存在 1 个他文档文本近重复 chunk（minhash≥0.5） — q: 有哪些国际组织在统计各国人工智能或计算机科学高等教育数据时采用了统一标准？
- cand-00010 [ai_digital/semantic_paraphrase] 13.算力互联网体系架构研究报告（2025 年）.pdf: 同文档存在 13 个文本近重复 chunk（minhash≥0.6） — q: 算力互联网在实际应用中面临哪些典型场景需求？
- cand-00015 [ai_digital/semantic_paraphrase] hai_ai_index_report_2025.pdf: 存在 1 个他文档文本近重复 chunk（minhash≥0.5） — q: 该分类器因哪些实际应用场景而受到广泛关注？
- cand-00017 [ai_digital/semantic_paraphrase] 16.人工智能产业发展研究报告（2025 年）.pdf: 同文档存在 23 个文本近重复 chunk（minhash≥0.6） — q: 当前人工智能产业集群的算力规模发展到了什么水平？
- cand-00018 [ai_digital/semantic_paraphrase] 11.综合算力指数蓝皮书（2025年）.pdf: 同文档存在 25 个文本近重复 chunk（minhash≥0.6） — q: 2025年综合算力指数蓝皮书中关于算力质效的核心观点是什么？
- cand-00022 [ai_digital/keyword_entity] 16.人工智能产业发展研究报告（2025 年）.pdf: 同文档存在 23 个文本近重复 chunk（minhash≥0.6） — q: Epoch AI在人工智能数据集建设方面有哪些具体实践或贡献？
- cand-00039 [ai_digital/numeric_factual] 13.算力互联网体系架构研究报告（2025 年）.pdf: 同文档存在 13 个文本近重复 chunk（minhash≥0.6） — q: 《算力互联网体系架构研究报告》的发布年份是哪一年？
- cand-00052 [ai_digital/numeric_factual] ai_index_report_2026.pdf: 同文档存在 443 个文本近重复 chunk（minhash≥0.6） — q: 2026年AI指数报告中关于蛋白质语言模型的序列基础模型部分提到了哪些关键性能指标？
- cand-00077 [ai_digital/context_dependent] 16.人工智能产业发展研究报告（2025 年）.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5） — q: 该报告的版权归属及使用规范是什么？
- cand-00078 [ai_digital/context_dependent] 13.算力互联网体系架构研究报告（2025 年）.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5） — q: 该报告的版权归属及使用规范是如何规定的？
- cand-00102 [energy/semantic_paraphrase] IRENA_TEC_RPGC_in_2025_2026.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5） — q: 2025至2026年间可再生能源发电技术的主要发展方向有哪些？
- cand-00109 [energy/semantic_paraphrase] GlobalCriticalMineralsOutlook2026.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5）；同文档存在 166 个文本近重复 chunk（minhash≥0.6） — q: 铜冶炼企业当前面临哪些日益加剧的战略性压力？
- cand-00114 [energy/semantic_paraphrase] IRENA_TEC_RPGC_in_2025_2026.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5） — q: 2025年全球海上风电容量因子的区域平均水平如何变化？
- cand-00118 [energy/keyword_entity] GlobalCriticalMineralsOutlook2026.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5）；同文档存在 166 个文本近重复 chunk（minhash≥0.6） — q: 中东冲突对关键矿产价值链中的IEA有何影响？
- cand-00123 [energy/keyword_entity] IRENA_TEC_RPGC_in_2025_2026.pdf: 同文档存在 2 个文本近重复 chunk（minhash≥0.6） — q: 2020至2025年各国海上风电的加权平均平准化度电成本（LCOE）是多少？
- cand-00144 [energy/numeric_factual] IRENA_TEC_RPGC_in_2025_2026.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5） — q: IRENA报告中提到的2025至2026年可再生能源相关指标有哪些？
- cand-00145 [energy/numeric_factual] GlobalCriticalMineralsOutlook2026.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5）；同文档存在 166 个文本近重复 chunk（minhash≥0.6） — q: 2026年全球关键矿产展望中，拉丁美洲锂生产成本在全球处于什么水平？
- cand-00147 [energy/numeric_factual] IRENA_TEC_RPGC_in_2025_2026.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5） — q: 2025至2026年期间，可再生能源发电的平准化度电成本有何变化趋势？
- cand-00191 [manufacturing/keyword_entity] 17.制造业数字化转型发展报告（2025 年）.pdf: 同文档存在 17 个文本近重复 chunk（minhash≥0.6） — q: 中国信息通信研究院在制造业数字化转型中提供了哪些核心技术支持？
- cand-00194 [manufacturing/numeric_factual] 17.制造业数字化转型发展报告（2025 年）.pdf: 同文档存在 17 个文本近重复 chunk（minhash≥0.6） — q: 2025年制造业数字化转型报告中提到的共性与集成服务商发展规模如何？
- cand-00210 [automotive_mobility/semantic_paraphrase] 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf: 同文档存在 11 个文本近重复 chunk（minhash≥0.6） — q: 低空经济如何实现高质量发展？有哪些可行的路径和策略？
- cand-00218 [automotive_mobility/keyword_entity] 24.低空产业高质量发展路径与策略研究报告（2025 年）.pdf: 存在 1 个他文档文本近重复 chunk（minhash≥0.5） — q: 中国信息通信研究院对《低空产业高质量发展路径与策略研究报告》的版权声明内容是什么？
- cand-00259 [frontier_digital_economy/semantic_paraphrase] 6.信息光子技术发展与应用研究报告（2025年）.pdf: 同文档存在 27 个文本近重复 chunk（minhash≥0.6） — q: 新型光纤在信息光子技术中的应用前景如何？
- cand-00282 [frontier_digital_economy/numeric_factual] 6.信息光子技术发展与应用研究报告（2025年）.pdf: 同文档存在 27 个文本近重复 chunk（minhash≥0.6） — q: 信息光子技术在光电融合应用中的关键性能指标有哪些？
- cand-00286 [frontier_digital_economy/numeric_factual] 12.中国数字经济发展研究报告（2025 年）.pdf: 同文档存在 8 个文本近重复 chunk（minhash≥0.6） — q: 2025年中国数字经济报告中提到的数字化改造对企业成本有何影响？
- cand-00287 [frontier_digital_economy/numeric_factual] 3.电信普遍服务发展状况蓝皮书.pdf: 同文档存在 7 个文本近重复 chunk（minhash≥0.6） — q: 近年来农村地区高速率宽带用户的占比变化趋势如何？
- cand-00308 [frontier_digital_economy/context_dependent] 7.科技创新和产业创新融合的路径与评价体系研究（2025年）.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5） — q: 该报告的版权归属及使用规范是怎样的？
- cand-00310 [frontier_digital_economy/context_dependent] 3.电信普遍服务发展状况蓝皮书.pdf: 存在 3 个他文档文本近重复 chunk（minhash≥0.5） — q: 该蓝皮书的版权归属及使用规范是什么？

## Notes

- All checks are deterministic; no retrieval result was used at any stage.
- `source_text` is stored for audit only and never participates in retrieval.
- Frozen dataset hash is enforced by run_benchmark_v2.py before any experiment.
- LLM inputs were limited to title + gold chunk + neighbour chunks + metadata.
