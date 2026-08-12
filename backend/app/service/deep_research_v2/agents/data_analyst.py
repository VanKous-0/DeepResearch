
"""
DeepResearch V2.0 - 数据分析师 Agent (DataAnalyst)

职责：
1. 从搜索结果中提取结构化数据
2. 构建知识图谱(实体+关系)
3. 生成可视化图表配置(ECharts)
4. 识别数据趋势和洞察
"""

import hashlib
import json
import uuid
from decimal import Decimal, InvalidOperation
from typing import Dict, Any, List
from datetime import datetime

from .base import BaseAgent
from ..state import ResearchState, ResearchPhase


class DataAnalyst(BaseAgent):
    """
    数据分析师 - 专注于数据提取、知识图谱和可视化

    特点：
    - 从文本中提取结构化数据点
    - 构建实体关系知识图谱
    - 生成ECharts可视化配置
    - 识别趋势和洞察
    """

    # 数据提取 Prompt
    DATA_EXTRACTION_PROMPT = """你是专业的数据分析师，擅长从文本中提取结构化数据。

## 研究主题
{query}

## 搜索结果
{search_results}

## 任务
从以上搜索结果中提取所有可量化的数据点，包括：
1. 市场规模数据（金额、单位、年份）
2. 增长率数据（百分比、时间段）
3. 市场份额数据（企业/领域、占比）
4. 排名数据（企业、产品、技术）
5. 时间序列数据（同一指标在不同年份的值）

## 输出要求
请输出JSON格式：
```json
{{
    "data_points": [
        {{
            "id": "dp_001",
            "name": "中国AI市场规模",
            "value": 5000,
            "unit": "亿元",
            "year": 2024,
            "source": "艾瑞咨询",
            "category": "market_size",
            "confidence": 0.9
        }}
    ],
    "time_series": [
        {{
            "id": "ts_001",
            "metric": "AI市场规模",
            "unit": "亿元",
            "data": [
                {{"year": 2020, "value": 3200}},
                {{"year": 2021, "value": 4100}},
                {{"year": 2024, "value": 8500}}
            ],
            "source": "艾瑞咨询"
        }}
    ],
    "distributions": [
        {{
            "id": "dist_001",
            "name": "细分领域市场份额",
            "year": 2024,
            "data": [
                {{"category": "计算机视觉", "value": 32, "unit": "%"}},
                {{"category": "自然语言处理", "value": 28, "unit": "%"}}
            ],
            "source": "IDC"
        }}
    ],
    "insights": [
        "中国AI市场规模在2024年突破5000亿元",
        "计算机视觉是最大的细分领域，占比32%"
    ]
}}
```

注意：
- 只提取有明确来源的数据
- confidence表示数据可信度(0-1)
- 如果没有找到相关数据，返回空数组"""

    # 知识图谱构建 Prompt
    KNOWLEDGE_GRAPH_PROMPT = """你是知识图谱专家，擅长从文本中提取实体和关系。

## 研究主题
{query}

## 文本内容
{content}

## 任务
从以上文本中提取实体和关系，构建知识图谱。

## 实体类型定义
- core: 核心概念（如：人工智能、大模型）
- tech: 技术（如：深度学习、计算机视觉、NLP）
- company: 企业（如：百度、阿里巴巴、华为）
- policy: 政策（如：AI发展规划、数据安全法）
- product: 产品（如：ChatGPT、文心一言）
- person: 人物（如：创始人、CEO）

## 输出要求
请输出JSON格式：
```json
{{
    "nodes": [
        {{"id": "ai", "name": "人工智能", "type": "core", "importance": 10}},
        {{"id": "baidu", "name": "百度", "type": "company", "importance": 8}},
        {{"id": "cv", "name": "计算机视觉", "type": "tech", "importance": 7}}
    ],
    "edges": [
        {{"source": "baidu", "target": "ai", "relation": "布局"}},
        {{"source": "cv", "target": "ai", "relation": "属于"}},
        {{"source": "baidu", "target": "cv", "relation": "研发"}}
    ]
}}
```

注意：
- importance范围1-10，表示节点重要性
- 核心概念(core)的importance最高
- 提取5-15个最重要的实体
- 关系要简洁，2-4个字"""

    # 图表生成 Prompt
    CHART_GENERATION_PROMPT = """你是数据可视化专家，擅长生成ECharts图表配置。

## 研究主题
{query}

## 可用数据（JSON）
{data}

输入字段语义：
- data_points：本轮最新提取的数据点
- time_series：本轮提取的时间序列
- distributions：本轮提取的分布数据
- existing_data_points：全局已有的补充数据，仅在本轮数据不足时作为参考

## 任务
根据数据生成合适的ECharts图表配置，选择最能展示数据特点的图表类型。
1. 优先使用 time_series、distributions 和本轮 data_points 生成图表
2. existing_data_points 仅作补充参考，不要与本轮数据机械合并或重复统计
3. 如果本轮数据和 existing_data_points 中存在同一业务数据，不要将其视为两份独立证据
4. 输出 1-3 个最有价值的图表，不要为了凑数生成无意义图表

## 图表类型选择规则
- 时间序列数据 → line (折线图)
- 分类比较数据 → bar (柱状图)
- 占比分布数据 → pie (饼图)
- 进度/百分比 → horizontal_bar (横向进度条)
- 多维对比 → radar (雷达图)

## 设计要求
1. 配色使用简约专业色系：
   - 主色：#1677ff (蓝)
   - 辅助色：#52c41a (绿), #722ed1 (紫), #fa8c16 (橙), #eb2f96 (粉)
2. 标题简洁明了
3. 不要过多装饰，保持简约

## 输出要求
请输出JSON格式：
```json
{{
    "charts": [
        {{
            "id": "chart_001",
            "title": "中国AI市场规模",
            "subtitle": "2020-2024年市场规模（亿元）",
            "type": "line",
            "echarts_option": {{
                "grid": {{"left": "3%", "right": "4%", "bottom": "3%", "containLabel": true}},
                "xAxis": {{
                    "type": "category",
                    "data": ["2020", "2021", "2022", "2023", "2024"],
                    "axisLine": {{"lineStyle": {{"color": "#e8e8e8"}}}},
                    "axisLabel": {{"color": "#666"}}
                }},
                "yAxis": {{
                    "type": "value",
                    "axisLine": {{"show": false}},
                    "splitLine": {{"lineStyle": {{"color": "#f0f0f0"}}}}
                }},
                "series": [{{
                    "type": "line",
                    "data": [3200, 4100, 5200, 6800, 8500],
                    "smooth": true,
                    "symbol": "circle",
                    "symbolSize": 8,
                    "itemStyle": {{"color": "#1677ff"}},
                    "lineStyle": {{"width": 3}},
                    "areaStyle": {{"color": {{"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1, "colorStops": [{{"offset": 0, "color": "rgba(22,119,255,0.2)"}}, {{"offset": 1, "color": "rgba(22,119,255,0)"}}]}}}}
                }}]
            }}
        }},
        {{
            "id": "chart_002",
            "title": "细分领域市场份额",
            "subtitle": "2024年各技术领域占比",
            "type": "horizontal_bar",
            "echarts_option": {{
                "grid": {{"left": "25%", "right": "15%", "top": "5%", "bottom": "5%"}},
                "xAxis": {{"type": "value", "show": false, "max": 100}},
                "yAxis": {{
                    "type": "category",
                    "data": ["计算机视觉", "自然语言处理", "机器学习平台", "智能语音", "其他"],
                    "axisLine": {{"show": false}},
                    "axisTick": {{"show": false}},
                    "axisLabel": {{"color": "#333", "fontSize": 13}}
                }},
                "series": [{{
                    "type": "bar",
                    "data": [
                        {{"value": 32, "itemStyle": {{"color": "#1677ff"}}}},
                        {{"value": 28, "itemStyle": {{"color": "#722ed1"}}}},
                        {{"value": 24, "itemStyle": {{"color": "#1677ff"}}}},
                        {{"value": 10, "itemStyle": {{"color": "#52c41a"}}}},
                        {{"value": 6, "itemStyle": {{"color": "#fa8c16"}}}}
                    ],
                    "barWidth": 12,
                    "label": {{
                        "show": true,
                        "position": "right",
                        "formatter": "{{c}}%",
                        "color": "#666"
                    }},
                    "backgroundStyle": {{"color": "#f5f5f5"}},
                    "showBackground": true
                }}]
            }}
        }}
    ]
}}
```"""

    def __init__(self, llm_api_key: str, llm_base_url: str, model: str = "qwen-max"):
        super().__init__(
            name="DataAnalyst",
            role="数据分析师",
            llm_api_key=llm_api_key,
            llm_base_url=llm_base_url,
            model=model
        )

    async def process(self, state: ResearchState) -> ResearchState:
        """处理入口"""
        if state["phase"] == ResearchPhase.ANALYZING.value:
            return await self._analyze_data(state)
        return state

    async def _analyze_data(self, state: ResearchState) -> ResearchState:
        """执行数据分析"""
        self.logger.info("Starting data analysis...")

        # 发送开始事件
        self.add_message(state, "research_step", {
            "step_id": f"step_analyze_{uuid.uuid4().hex[:8]}",
            "step_type": "analyzing",
            "title": "数据分析",
            "subtitle": "生成可视化",
            "status": "running",
            "stats": {"results_count": 0, "charts_count": 0, "entities_count": 0}
        })

        # 1. 提取结构化数据
        extracted_data = await self._extract_data(state)

        # 2. 统一合并结构化数据到全局状态
        self._merge_extracted_data(state, extracted_data)

        # 3. 构建知识图谱
        knowledge_graph = await self._build_knowledge_graph(state)

        # 4. 生成可视化图表
        charts = await self._generate_charts(state, extracted_data)

        # 更新状态
        if knowledge_graph:
            state["knowledge_graph"] = knowledge_graph
            # 发送知识图谱事件
            self.add_message(state, "knowledge_graph", {
                "graph": knowledge_graph,
                "stats": {
                    "entities_count": len(knowledge_graph.get("nodes", [])),
                    "relations_count": len(knowledge_graph.get("edges", []))
                }
            })

        if charts:
            state["charts"].extend(charts)
            self.logger.info(f"[DataAnalyst] 生成了 {len(charts)} 个 ECharts 图表，准备发送 charts 事件")
            for i, chart in enumerate(charts):
                self.logger.info(f"[DataAnalyst] 图表 {i+1}: id={chart.get('id')}, title={chart.get('title')}, has_echarts_option={bool(chart.get('echarts_option'))}")
            # 发送图表事件
            self.add_message(state, "charts", {
                "charts": charts
            })
            self.logger.info(f"[DataAnalyst] ✅ charts 事件已发送")

        # 发送完成事件
        self.add_message(state, "research_step", {
            "step_type": "analyzing",
            "title": "数据分析",
            "subtitle": "生成可视化",
            "status": "completed",
            "stats": {
                "results_count": len(state.get("facts", [])),
                "charts_count": len(charts) if charts else 0,
                "entities_count": len(knowledge_graph.get("nodes", [])) if knowledge_graph else 0
            }
        })

        return state

    async def _extract_data(self, state: ResearchState) -> Dict[str, Any]:
        """从搜索结果中提取结构化数据"""
        self.logger.info("Extracting structured data...")

        # 收集搜索结果
        search_results_text = []
        for fact in state.get("facts", [])[:20]:
            search_results_text.append(f"- {fact.get('content', '')} (来源: {fact.get('source_name', '未知')})")

        if not search_results_text:
            self.logger.info("No facts to extract data from")
            return {"data_points": [], "time_series": [], "distributions": [], "insights": []}

        prompt = self.DATA_EXTRACTION_PROMPT.format(
            query=state["query"],
            search_results="\n".join(search_results_text)
        )

        response = await self.call_llm(
            system_prompt="你是专业的数据分析师，擅长从文本中提取结构化数据。请输出JSON格式。",
            user_prompt=prompt,
            json_mode=True,
            temperature=0.2
        )

        result = self.parse_json_response(response)
        if not isinstance(result, dict):
            self.logger.warning(
                "Data extraction returned %s instead of an object",
                type(result).__name__,
            )
            return {"data_points": [], "time_series": [], "distributions": [], "insights": []}

        data_points = result.get("data_points")
        time_series = result.get("time_series")
        self.logger.info(
            "Extracted %s data points, %s time series",
            len(data_points) if isinstance(data_points, list) else 0,
            len(time_series) if isinstance(time_series, list) else 0,
        )

        return result

    @staticmethod
    def _normalize_text(value: Any) -> str:
        """对指纹中的字符串做基础归一化。"""
        if value is None:
            return ""
        return " ".join(str(value).strip().casefold().split())

    @classmethod
    def _normalize_number(cls, value: Any) -> str | None:
        """将数值及数值字符串归一化为相同的十进制表示。"""
        if isinstance(value, bool) or value is None:
            return None

        text_value = str(value).strip()
        if not text_value:
            return None

        try:
            number = Decimal(text_value)
        except (InvalidOperation, ValueError):
            return None

        if not number.is_finite():
            return None
        if number == 0:
            return "0"
        return format(number.normalize(), "f")

    @classmethod
    def _normalize_payload(cls, value: Any) -> Any:
        """递归构造可稳定 JSON 序列化的业务数据。"""
        if value is None or isinstance(value, bool):
            return value

        normalized_number = cls._normalize_number(value)
        if normalized_number is not None:
            return normalized_number

        if isinstance(value, str):
            return cls._normalize_text(value)
        if isinstance(value, dict):
            return {
                cls._normalize_text(key): cls._normalize_payload(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [cls._normalize_payload(item) for item in value]
        if isinstance(value, (set, frozenset)):
            normalized_items = [cls._normalize_payload(item) for item in value]
            return sorted(
                normalized_items,
                key=lambda item: json.dumps(
                    item,
                    sort_keys=True,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )

        return cls._normalize_text(value)

    @classmethod
    def _fingerprint(cls, payload: Dict[str, Any]) -> str:
        canonical_json = json.dumps(
            cls._normalize_payload(payload),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    @classmethod
    def _data_point_fingerprint(cls, data_point: Dict[str, Any]) -> str:
        return cls._fingerprint({
            field: data_point.get(field)
            for field in ("name", "value", "unit", "year", "source")
        })

    @classmethod
    def _time_series_fingerprint(cls, time_series: Dict[str, Any]) -> str:
        return cls._fingerprint({
            field: time_series.get(field)
            for field in ("metric", "unit", "source", "data")
        })

    @classmethod
    def _distribution_fingerprint(cls, distribution: Dict[str, Any]) -> str:
        return cls._fingerprint({
            field: distribution.get(field)
            for field in ("name", "year", "source", "data")
        })

    def _state_list(self, state: ResearchState, field: str) -> List[Any]:
        """获取可写状态列表，并兼容旧 checkpoint 中缺失的字段。"""
        current = state.get(field)
        if current is None:
            state[field] = []
        elif not isinstance(current, list):
            self.logger.warning(
                "ResearchState.%s should be a list, got %s; resetting it",
                field,
                type(current).__name__,
            )
            state[field] = []
        return state[field]

    def _merge_dict_items(
        self,
        state: ResearchState,
        extracted_data: Dict[str, Any],
        field: str,
        fingerprint_fn: Any,
    ) -> None:
        target = self._state_list(state, field)
        existing_fingerprints = set()

        for index, item in enumerate(target):
            if not isinstance(item, dict):
                self.logger.warning(
                    "Ignoring malformed existing %s[%s] while deduplicating: "
                    "expected object, got %s",
                    field,
                    index,
                    type(item).__name__,
                )
                continue
            try:
                existing_fingerprints.add(fingerprint_fn(item))
            except (TypeError, ValueError, RecursionError) as exc:
                self.logger.warning(
                    "Could not fingerprint existing %s[%s]: %s",
                    field,
                    index,
                    exc,
                )

        incoming = extracted_data.get(field, [])
        if incoming is None:
            return
        if not isinstance(incoming, list):
            self.logger.warning(
                "Extracted %s should be a list, got %s; ignoring it",
                field,
                type(incoming).__name__,
            )
            return

        for index, item in enumerate(incoming):
            if not isinstance(item, dict):
                self.logger.warning(
                    "Ignoring malformed extracted %s[%s]: expected object, got %s",
                    field,
                    index,
                    type(item).__name__,
                )
                continue
            try:
                fingerprint = fingerprint_fn(item)
            except (TypeError, ValueError, RecursionError) as exc:
                self.logger.warning(
                    "Could not fingerprint extracted %s[%s]: %s",
                    field,
                    index,
                    exc,
                )
                continue
            if fingerprint in existing_fingerprints:
                continue
            target.append(item)
            existing_fingerprints.add(fingerprint)

    def _merge_extracted_data(
        self,
        state: ResearchState,
        extracted_data: Dict[str, Any],
    ) -> None:
        """将 LLM 提取结果统一、幂等地合并到 ResearchState。"""
        for field in ("data_points", "time_series", "distributions", "insights"):
            self._state_list(state, field)

        if not isinstance(extracted_data, dict):
            self.logger.warning(
                "Extracted data should be an object, got %s; nothing to merge",
                type(extracted_data).__name__,
            )
            return

        self._merge_dict_items(
            state, extracted_data, "data_points", self._data_point_fingerprint
        )
        self._merge_dict_items(
            state, extracted_data, "time_series", self._time_series_fingerprint
        )
        self._merge_dict_items(
            state, extracted_data, "distributions", self._distribution_fingerprint
        )

        insights = self._state_list(state, "insights")
        insight_fingerprints = {
            " ".join(insight.strip().split())
            for insight in insights
            if isinstance(insight, str) and insight.strip()
        }
        incoming_insights = extracted_data.get("insights", [])
        if incoming_insights is None:
            return
        if not isinstance(incoming_insights, list):
            self.logger.warning(
                "Extracted insights should be a list, got %s; ignoring it",
                type(incoming_insights).__name__,
            )
            return

        for index, insight in enumerate(incoming_insights):
            if not isinstance(insight, str):
                self.logger.warning(
                    "Ignoring malformed extracted insights[%s]: "
                    "expected string, got %s",
                    index,
                    type(insight).__name__,
                )
                continue
            normalized = " ".join(insight.strip().split())
            if not normalized or normalized in insight_fingerprints:
                continue
            insights.append(insight)
            insight_fingerprints.add(normalized)

    async def _build_knowledge_graph(self, state: ResearchState) -> Dict[str, Any]:
        """构建知识图谱"""
        self.logger.info("Building knowledge graph...")

        # 收集内容
        content_parts = []
        for fact in state.get("facts", [])[:15]:
            content_parts.append(fact.get("content", ""))

        if not content_parts:
            self.logger.info("No content for knowledge graph")
            return {"nodes": [], "edges": []}

        prompt = self.KNOWLEDGE_GRAPH_PROMPT.format(
            query=state["query"],
            content="\n".join(content_parts)
        )

        response = await self.call_llm(
            system_prompt="你是知识图谱专家，擅长从文本中提取实体和关系。请输出JSON格式。",
            user_prompt=prompt,
            json_mode=True,
            temperature=0.2
        )

        result = self.parse_json_response(response)

        # 添加节点大小（基于importance）
        if result.get("nodes"):
            for node in result["nodes"]:
                importance = node.get("importance", 5)
                node["size"] = 20 + importance * 3  # 20-50 range

        self.logger.info(f"Built knowledge graph with {len(result.get('nodes', []))} nodes, {len(result.get('edges', []))} edges")

        return result

    @staticmethod
    def _chart_dict_items(value: Any) -> List[Dict[str, Any]]:
        """只保留可用于图表 Prompt 的对象项。"""
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, dict)]

    def _collect_chart_fallback_data_points(
        self,
        state: ResearchState,
        extracted_data_points: List[Dict[str, Any]],
        target_count: int = 10,
    ) -> List[Dict[str, Any]]:
        """从全局状态补足本轮数据点，并排除业务上重复的数据。"""
        remaining_slots = max(target_count - len(extracted_data_points), 0)
        if remaining_slots == 0:
            return []

        existing_data_points = state.get("data_points", [])
        if not isinstance(existing_data_points, list):
            return []

        fingerprints = set()
        for index, data_point in enumerate(extracted_data_points):
            try:
                fingerprints.add(self._data_point_fingerprint(data_point))
            except (TypeError, ValueError, RecursionError) as exc:
                self.logger.warning(
                    "Could not fingerprint chart data_points[%s]: %s",
                    index,
                    exc,
                )

        fallback_data_points = []
        for index, data_point in enumerate(existing_data_points):
            if not isinstance(data_point, dict):
                self.logger.warning(
                    "Ignoring malformed state data_points[%s] for chart fallback: "
                    "expected object, got %s",
                    index,
                    type(data_point).__name__,
                )
                continue
            try:
                fingerprint = self._data_point_fingerprint(data_point)
            except (TypeError, ValueError, RecursionError) as exc:
                self.logger.warning(
                    "Could not fingerprint chart fallback data_points[%s]: %s",
                    index,
                    exc,
                )
                continue
            if fingerprint in fingerprints:
                continue

            fallback_data_points.append(data_point)
            fingerprints.add(fingerprint)
            if len(fallback_data_points) >= remaining_slots:
                break

        return fallback_data_points

    def _prepare_chart_input(
        self,
        state: ResearchState,
        extracted_data: Dict[str, Any],
    ) -> Dict[str, List[Dict[str, Any]]]:
        """组织本轮优先数据与去重后的全局补充数据。"""
        if not isinstance(extracted_data, dict):
            extracted_data = {}

        data_points = self._chart_dict_items(extracted_data.get("data_points"))
        time_series = self._chart_dict_items(extracted_data.get("time_series"))
        distributions = self._chart_dict_items(
            extracted_data.get("distributions")
        )

        return {
            "data_points": data_points,
            "time_series": time_series,
            "distributions": distributions,
            "existing_data_points": self._collect_chart_fallback_data_points(
                state,
                data_points,
            ),
        }

    def _validate_generated_charts(self, charts: Any) -> List[Dict[str, Any]]:
        """对 LLM 图表结果做轻量结构校验并补齐 ID。"""
        if not isinstance(charts, list):
            self.logger.warning(
                "Generated charts should be a list, got %s",
                type(charts).__name__,
            )
            return []

        valid_charts = []
        for index, chart in enumerate(charts):
            if not isinstance(chart, dict):
                self.logger.warning(
                    "Ignoring generated charts[%s]: expected object, got %s",
                    index,
                    type(chart).__name__,
                )
                continue

            title = chart.get("title")
            if not isinstance(title, str) or not title.strip():
                self.logger.warning(
                    "Ignoring generated charts[%s]: missing non-empty title",
                    index,
                )
                continue

            chart_type = chart.get("type")
            if not isinstance(chart_type, str) or not chart_type.strip():
                self.logger.warning(
                    "Ignoring generated charts[%s]: missing non-empty type",
                    index,
                )
                continue

            if not isinstance(chart.get("echarts_option"), dict):
                self.logger.warning(
                    "Ignoring generated charts[%s]: echarts_option must be an object",
                    index,
                )
                continue

            if not chart.get("id"):
                chart["id"] = f"chart_{uuid.uuid4().hex[:8]}"
            valid_charts.append(chart)

        return valid_charts

    async def _generate_charts(self, state: ResearchState, extracted_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """生成可视化图表"""
        self.logger.info("[DataAnalyst] ========== 开始生成 ECharts 可视化图表 ==========")

        data_for_charts = self._prepare_chart_input(state, extracted_data)
        total_data = sum(len(items) for items in data_for_charts.values())

        self.logger.info(
            "[DataAnalyst] 图表数据统计: data_points=%s, time_series=%s, "
            "distributions=%s, existing_data_points=%s, total=%s",
            len(data_for_charts["data_points"]),
            len(data_for_charts["time_series"]),
            len(data_for_charts["distributions"]),
            len(data_for_charts["existing_data_points"]),
            total_data,
        )

        if total_data == 0:
            self.logger.warning("[DataAnalyst] ⚠️ 没有足够数据生成图表，跳过")
            return []

        prompt = self.CHART_GENERATION_PROMPT.format(
            query=state["query"],
            data=json.dumps(
                data_for_charts,
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
        )

        response = await self.call_llm(
            system_prompt="你是数据可视化专家，擅长生成ECharts图表配置。请输出JSON格式。",
            user_prompt=prompt,
            json_mode=True,
            temperature=0.3
        )

        result = self.parse_json_response(response)
        if not isinstance(result, dict):
            self.logger.warning(
                "Chart generation returned %s instead of an object",
                type(result).__name__,
            )
            charts = []
        else:
            charts = self._validate_generated_charts(result.get("charts"))

        self.logger.info(f"Generated {len(charts)} charts")

        return charts

    async def analyze_for_section(self, state: ResearchState, section_title: str) -> Dict[str, Any]:
        """为特定章节分析数据（可被其他Agent调用）"""
        self.logger.info(f"Analyzing data for section: {section_title}")

        # 收集与该章节相关的事实
        related_facts = [f for f in state.get("facts", [])
                        if section_title in str(f.get("related_sections", []))]

        if not related_facts:
            related_facts = state.get("facts", [])[:10]

        # 简化的数据提取
        search_results_text = [f"- {f.get('content', '')}" for f in related_facts]

        prompt = f"""分析以下内容，提取与"{section_title}"相关的关键数据：

{chr(10).join(search_results_text)}

输出JSON格式：
{{
    "key_metrics": [
        {{"name": "指标名", "value": "值", "unit": "单位"}}
    ],
    "trend": "上升/下降/稳定",
    "summary": "一句话总结"
}}"""

        response = await self.call_llm(
            system_prompt="你是数据分析师，提取关键数据。",
            user_prompt=prompt,
            json_mode=True,
            temperature=0.2
        )

        return self.parse_json_response(response)
