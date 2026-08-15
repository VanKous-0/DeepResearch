"""
DeepResearch V2.0 - 数据极客 Agent (CodeWizard)

职责：
1. 数据清洗 - 统一不同来源的数据口径
2. 统计分析 - 计算关键指标（CAGR、同比等）
3. 定量分析 - CAGR、同比、比例、排名和必要的趋势拟合
4. 安全执行 - Python执行与失败自修复
"""

import uuid
import json
from decimal import Decimal, InvalidOperation
from typing import Dict, Any, List, Optional
from datetime import datetime

from .base import BaseAgent
from ..state import ResearchState, ResearchPhase
from ..execution import SandboxRunner


class CodeWizard(BaseAgent):
    """
    数据极客 - 代码与数据分析专家

    特点：
    - 唯一有权执行Python代码的Agent
    - 安全的沙箱执行环境
    - 专业的数据清洗、统计计算和定量分析
    """

    ANALYSIS_PROMPT = """你是一位资深的数据分析师，擅长用Python进行数据清洗、统计计算和定量分析。

## 研究问题
{query}

## 可用结构化数据（JSON）
{analysis_data}

输入包含：
- data_points：独立数据点及其来源、年份、单位、置信度等信息
- time_series：同一指标的连续时间观测
- distributions：分类、份额或分布数据

## 任务
根据证据质量和数据结构自动选择有意义的计算：
1. 清洗并标准化数值、年份、单位和缺失值
2. 在数据支持时计算 CAGR、同比、增长率、均值、中位数、排名、占比、集中度和趋势
3. 必要时进行简单趋势拟合，但不得伪造预测或外推缺乏依据的结论
4. 使用 print() 输出清晰、带指标名称和单位的结果，供后续 Writer 消费

## 定量分析原则
- 不为了执行代码而强行进行无意义计算
- 数据不足时，只做能够被现有证据支持的计算
- 不混合口径、单位、年份或来源明显不兼容的数据
- 不生成图表
- 不调用 plt 或 sns
- 不保存 chart.png

## 代码要求
1. 禁止 import 语句；执行环境已预定义 pd 和 np
2. 严禁使用反斜杠进行代码续行；请使用括号内自然换行
3. 仅使用输入 JSON 中提供的数据，不读取文件、网络或外部数据
4. 代码保持简洁，总长度不超过 60 行
5. 对参与计算的列使用 pd.to_numeric(..., errors='coerce') 并处理缺失值
6. 所有关键计算结果必须通过 print() 输出

## 输出格式（严格 JSON，code 字段用 \\n 表示换行）
{{
    "analysis_plan": "说明选择了哪些有证据支持的计算",
    "code": "values = [100, 120, 150]\\nseries = pd.Series(values, dtype='float64')\\ngrowth = series.pct_change() * 100\\nprint('均值:', round(series.mean(), 2))\\nprint('同比增长率(%):', growth.dropna().round(2).tolist())",
    "expected_outputs": ["均值", "同比增长率"]
}}

注意：code 字段中的换行使用 \\n 字符表示，不要使用反斜杠续行。"""

    CODE_FIX_PROMPT = """你是一位Python专家，需要修复执行失败的代码。

## 错误类型诊断

请根据错误信息判断错误类型并采取对应修复方法：

1. **如果错误是 `could not convert string to float`**：
   说明你试图将包含中文或特殊字符的列作为数值列处理。
   **修复方法**：在绘图或计算前，使用 `pd.to_numeric(df['col'], errors='coerce')` 清洗该列，并删除 NaN 值。
   不要试图直接画包含中文内容的列（除非是作为标签）。

2. **如果错误是 `SyntaxError`**：
   检查是否有多余的反斜杠或未闭合的括号。

3. **如果错误是 `KeyError`**：
   检查 DataFrame 列名是否正确，确保使用的列名与数据定义一致。

4. **如果错误是类型相关 (`TypeError`)**：
   检查数据类型是否匹配，必要时使用 `.astype()` 或 `pd.to_numeric()` 转换。

## 原始代码
{code}

## 错误信息
{error}

## 输出
{stdout}

## 要求
1. **不要写import语句**，已预导入: pd, np, plt, sns
2. 中文字体已预设
3. 使用"列字典"格式定义数据: `data = {{"col1": [...], "col2": [...]}}`
4. 创建 DataFrame 后立即转换数值列

## 输出格式
```json
{{
    "error_analysis": "错误原因分析",
    "fix_description": "具体修复说明",
    "fixed_code": "data = {{'Year': [2020, 2021], 'Value': [100, 200]}}\\ndf = pd.DataFrame(data)\\ndf['Value'] = pd.to_numeric(df['Value'], errors='coerce')\\nprint('done')"
}}
```"""

    # 禁止的操作（使用正则表达式匹配）
    FORBIDDEN_PATTERNS = [
        r'\bimport\s+os\b',           # import os
        r'\bimport\s+sys\b',          # import sys
        r'\bimport\s+subprocess\b',   # import subprocess
        r'\bos\.',                    # os.xxx
        r'\bsys\.',                   # sys.xxx
        r'\bsubprocess\.',            # subprocess.xxx
        r'\bopen\s*\(',               # open(
        r'\bexec\s*\(',               # exec(
        r'\beval\s*\(',               # eval(
        r'__import__',                # __import__
        r'\bimport\s+requests\b',     # import requests
        r'\brequests\.',              # requests.xxx
        r'\bimport\s+urllib\b',       # import urllib
        r'\burllib\.',                # urllib.xxx
        r'\bimport\s+socket\b',       # import socket
        r'\bsocket\.',                # socket.xxx
        r'\bimport\s+shutil\b',       # import shutil
        r'\bshutil\.',                # shutil.xxx
        r'\bimport\s+pathlib\b',      # import pathlib
        r'\bpathlib\.',               # pathlib.xxx
        r'\bimport\s+pickle\b',       # import pickle
        r'\bpickle\.',                # pickle.xxx
        r'\bimport\s+glob\b',         # import glob
        r'\bglob\.',                  # glob.xxx
        r'\bcompile\s*\(',            # compile(
        r'\b__builtins__\b',          # __builtins__
        r'\b__globals__\b',           # __globals__
        r'\b__code__\b',              # __code__
    ]

    def __init__(
        self,
        llm_api_key: str,
        llm_base_url: str,
        model: str = "qwen-max",
        sandbox_runner: Optional[SandboxRunner] = None,
    ) -> None:
        super().__init__(
            name="CodeWizard",
            role="数据极客",
            llm_api_key=llm_api_key,
            llm_base_url=llm_base_url,
            model=model
        )
        self.sandbox_runner = sandbox_runner or SandboxRunner()

    async def process(self, state: ResearchState) -> ResearchState:
        """处理入口；工作流 phase 由 LangGraph 节点统一管理。"""
        analysis_input = self._prepare_analysis_input(state)
        self.logger.info(
            "[CodeWizard] process: phase=%s, data_points=%s, "
            "time_series=%s, distributions=%s",
            state.get("phase"),
            len(analysis_input["data_points"]),
            len(analysis_input["time_series"]),
            len(analysis_input["distributions"]),
        )

        if state.get("phase") != ResearchPhase.ANALYZING.value:
            self.logger.warning(
                "[CodeWizard] Wrong phase %s; expected %s, skipping analysis",
                state.get("phase"),
                ResearchPhase.ANALYZING.value,
            )
            return state

        if not self._has_analyzable_data(state):
            self.logger.info(
                "[CodeWizard] 没有足够的有效结构化定量数据，跳过代码分析"
            )
            return state

        self.add_message(state, "thought", {
            "agent": self.name,
            "content": (
                "开始定量分析："
                f"{len(analysis_input['data_points'])} 个数据点，"
                f"{len(analysis_input['time_series'])} 组时间序列，"
                f"{len(analysis_input['distributions'])} 组分布数据"
            ),
        })

        await self._analyze_data(state)
        return state

    @staticmethod
    def _prepare_analysis_input(
        state: ResearchState,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """保留三类结构化数据的完整字段，并过滤明显错误的条目类型。"""
        def dict_items(field: str) -> List[Dict[str, Any]]:
            value = state.get(field, [])
            if not isinstance(value, list):
                return []
            return [item for item in value if isinstance(item, dict)]

        return {
            "data_points": dict_items("data_points"),
            "time_series": dict_items("time_series"),
            "distributions": dict_items("distributions"),
        }

    @staticmethod
    def _is_numeric_value(value: Any) -> bool:
        """判断一个值能否作为有限数值参与定量计算。"""
        if value is None or isinstance(value, bool):
            return False

        text_value = str(value).strip().replace(",", "").replace("，", "")
        if text_value.endswith("%"):
            text_value = text_value[:-1].strip()
        if not text_value:
            return False

        try:
            return Decimal(text_value).is_finite()
        except (InvalidOperation, ValueError):
            return False

    @classmethod
    def _valid_observation_count(cls, data: Any) -> int:
        if not isinstance(data, list):
            return 0
        return sum(
            1
            for item in data
            if isinstance(item, dict)
            and cls._is_numeric_value(item.get("value"))
        )

    @classmethod
    def _has_analyzable_data(cls, state: ResearchState) -> bool:
        """按数据结构判断是否存在值得执行代码的定量数据。"""
        analysis_input = cls._prepare_analysis_input(state)

        valid_data_points = sum(
            1
            for item in analysis_input["data_points"]
            if cls._is_numeric_value(item.get("value"))
        )
        if valid_data_points >= 2:
            return True

        if any(
            cls._valid_observation_count(series.get("data")) >= 2
            for series in analysis_input["time_series"]
        ):
            return True

        return any(
            cls._valid_observation_count(distribution.get("data")) >= 2
            for distribution in analysis_input["distributions"]
        )

    async def _analyze_data(self, state: ResearchState) -> None:
        """基于完整结构化数据生成并执行定量分析代码。"""
        if not self._has_analyzable_data(state):
            self.logger.info(
                "[CodeWizard] 没有足够的有效结构化定量数据，跳过分析"
            )
            return

        analysis_input = self._prepare_analysis_input(state)
        prompt = self.ANALYSIS_PROMPT.format(
            query=state["query"],
            analysis_data=json.dumps(
                analysis_input,
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
        )

        self.logger.info(
            "[CodeWizard] 调用LLM生成定量分析代码: data_points=%s, "
            "time_series=%s, distributions=%s",
            len(analysis_input["data_points"]),
            len(analysis_input["time_series"]),
            len(analysis_input["distributions"]),
        )

        response = await self.call_llm(
            system_prompt="你是专业的数据分析师，擅长Python数据清洗、统计计算和定量分析。",
            user_prompt=prompt,
            json_mode=True
        )

        self._save_debug_log("1_llm_response", response)
        self.logger.info(
            "[CodeWizard] LLM响应长度: %s, 前200字符: %s",
            len(response),
            response[:200],
        )

        result = self.parse_json_response(response)
        self._save_debug_log("2_json_parsed", str(result))
        self.logger.info(
            "[CodeWizard] JSON解析结果: %s, keys: %s",
            type(result),
            result.keys() if isinstance(result, dict) else "N/A",
        )

        if not isinstance(result, dict) or not result.get("code"):
            self.logger.warning("[CodeWizard] LLM没有返回可执行的定量分析代码")
            return

        code = result["code"]
        self._save_debug_log(
            "3_code_raw",
            repr(code) if isinstance(code, str) else str(code),
        )
        self.logger.info(
            "[CodeWizard] 原始code类型: %s, 长度: %s",
            type(code),
            len(str(code)),
        )

        if isinstance(code, list):
            code = "\n".join(str(item) for item in code)
            self.logger.info("[CodeWizard] code是list，已转换为字符串")
        elif not isinstance(code, str):
            code = str(code)
            self.logger.info("[CodeWizard] code不是字符串，已转换")

        self._save_debug_log("4_code_before_clean", code)
        cleaned_code = self._clean_code(code)
        self._save_debug_log("5_code_after_clean", cleaned_code)
        self.logger.info(
            "[CodeWizard] 清理后code行数: %s",
            cleaned_code.count(chr(10)) + 1,
        )

        try:
            compile(cleaned_code, "<string>", "exec")
            self.logger.info("[CodeWizard] ✅ 语法检查通过")
            self._save_debug_log("6_syntax_check", "PASSED")
        except SyntaxError as exc:
            self.logger.error("[CodeWizard] ❌ 语法检查失败: %s", exc)
            self._save_debug_log(
                "6_syntax_check",
                f"FAILED: {exc}\n\nCode:\n{cleaned_code}",
            )

        if (
            len(cleaned_code) < 50
            or '">\\' in cleaned_code
            or cleaned_code.count("\n") < 3
        ):
            self.logger.warning(
                "[CodeWizard] 检测到无效代码，跳过执行: %s...",
                cleaned_code[:100],
            )
            self._save_debug_log(
                "7_validation",
                "INVALID: too short or bad format",
            )
            return

        code = cleaned_code
        self.add_message(state, "code", {
            "agent": self.name,
            "language": "python",
            "code": code,
            "purpose": result.get("analysis_plan", "定量分析"),
        })

        execution_result = await self._execute_with_self_correction(code, state)
        self._save_debug_log("8_execution_result", str(execution_result))

        execution_id = f"exec_{uuid.uuid4().hex[:8]}"
        state.setdefault("code_executions", []).append({
            "id": execution_id,
            "code": execution_result.get("final_code", result["code"]),
            "output": execution_result.get("output", ""),
            "error": execution_result.get("error"),
            "charts": [],
            "retries": execution_result.get("retries", 0),
            "timestamp": datetime.now().isoformat(),
        })
        if execution_result.get("success"):
            input_records = [
                item
                for field in ("data_points", "time_series", "distributions")
                for item in analysis_input[field]
            ]
            # A derived artifact is not a new external source. Prefer the
            # canonical evidence lineage carried by structured inputs over
            # their transient dp_/ts_/dist_ identifiers so CitationResolver
            # can always walk back to a real source.
            input_evidence_ids = list(dict.fromkeys(
                str(parent_id)
                for item in input_records
                for parent_id in (
                    item.get("input_evidence_ids")
                    or ([item.get("id")] if item.get("id") else [])
                )
                if parent_id
            ))
            related_sections = list(dict.fromkeys(
                section_id
                for item in input_records
                for section_id in item.get("related_sections", [])
            ))
            state.setdefault("derived_artifacts", []).append({
                "id": f"derived_{execution_id}",
                "artifact_type": "quantitative_analysis_output",
                "output": execution_result.get("output", ""),
                "input_evidence_ids": input_evidence_ids,
                "code_execution_id": execution_id,
                "formula_provenance": {
                    "analysis_plan": result.get("analysis_plan", ""),
                    "code": execution_result.get("final_code", result["code"]),
                },
                "execution_success": True,
                # Successful sandbox execution proves reproducibility, not
                # semantic correctness or external truth. Keep the artifact
                # unavailable to Writer until a separate semantic validator
                # explicitly promotes it; its canonical lineage is retained
                # so that promotion can remain citation-safe.
                "semantic_validation": "not_performed",
                "eligible_for_report": False,
                "related_sections": related_sections,
                "created_at": datetime.now().isoformat(),

            })
        if execution_result.get("charts"):
            self.logger.warning(
                "[CodeWizard] 忽略定量分析代码意外产生的图表输出"
            )

        self.add_message(state, "code_result", {
            "agent": self.name,
            "success": execution_result.get("success", False),
            "output": execution_result.get("output", "")[:500],
            "has_chart": False,
            "retries": execution_result.get("retries", 0),
        })

    async def _execute_with_self_correction(
        self,
        code: str,
        state: ResearchState,
        max_retries: int = 3
    ) -> Dict[str, Any]:
        """
        带自愈能力的代码执行

        特点：
        - 首次执行失败后，将错误信息反馈给LLM修复
        - 最多重试 max_retries 次
        - 记录所有尝试和修复过程
        """
        current_code = code
        retries = 0

        while retries <= max_retries:
            # 执行代码
            result = await self._execute_code(current_code)

            if result.get("success"):
                # 执行成功
                return {
                    "success": True,
                    "output": result.get("output", ""),
                    "charts": result.get("charts", []),
                    "retries": retries,
                    "final_code": current_code
                }

            # 执行失败，尝试修复
            error = result.get("error", "Unknown error")
            stdout = result.get("output", "")

            if retries >= max_retries:
                self.logger.warning(f"Code execution failed after {max_retries} retries: {error}")
                return {
                    "success": False,
                    "error": error,
                    "output": stdout,
                    "charts": [],
                    "retries": retries,
                    "final_code": current_code
                }

            # 发送修复尝试消息
            self.add_message(state, "thought", {
                "agent": self.name,
                "content": f"代码执行失败（第{retries + 1}次），正在自动修复: {error[:100]}..."
            })

            self.logger.info(f"Attempting code self-correction (retry {retries + 1}/{max_retries})")

            # 调用LLM修复代码
            fixed_result = await self._fix_code(current_code, error, stdout)

            if fixed_result and isinstance(fixed_result, dict) and fixed_result.get("fixed_code"):
                fixed_code = fixed_result["fixed_code"]
                # 确保是字符串
                if isinstance(fixed_code, list):
                    fixed_code = '\n'.join(str(c) for c in fixed_code)
                elif not isinstance(fixed_code, str):
                    fixed_code = str(fixed_code)
                current_code = fixed_code
                self.logger.info(f"Code fixed: {fixed_result.get('fix_description', 'N/A')}")

                # 发送修复后的代码
                self.add_message(state, "code_fix", {
                    "agent": self.name,
                    "error_analysis": fixed_result.get("error_analysis", ""),
                    "fix_description": fixed_result.get("fix_description", ""),
                    "retry": retries + 1
                })
            else:
                self.logger.warning("Failed to get fixed code from LLM")
                break

            retries += 1

        return {
            "success": False,
            "error": "Max retries exceeded",
            "output": "",
            "charts": [],
            "retries": retries,
            "final_code": current_code
        }

    async def _fix_code(self, code: str, error: str, stdout: str) -> Optional[Dict]:
        """调用LLM修复代码"""
        prompt = self.CODE_FIX_PROMPT.format(
            code=code,
            error=error,
            stdout=stdout[:1000]  # 限制输出长度
        )

        try:
            response = await self.call_llm(
                system_prompt="你是Python代码调试专家，擅长分析错误并修复代码。",
                user_prompt=prompt,
                json_mode=True,
                temperature=0.2
            )
            return self.parse_json_response(response)
        except Exception as e:
            self.logger.error(f"Code fix LLM call failed: {e}")
            return None

    def _clean_code(self, code: str) -> str:
        """
        清理LLM生成的代码，修复常见格式问题

        完全重写版本：使用字符级处理来正确区分行分隔符和字符串内的 \\n
        这解决了 "unexpected character after line continuation character" 错误
        """
        import re

        # 移除markdown代码块标记
        code = re.sub(r'^```python\s*', '', code, flags=re.MULTILINE)
        code = re.sub(r'^```\s*$', '', code, flags=re.MULTILINE)
        code = re.sub(r'^```json\s*', '', code, flags=re.MULTILINE)
        # 移除行末的 ``` (有时 LLM 会把结束标记粘在最后一行代码后面)
        code = re.sub(r'```\s*$', '', code)

        # 如果代码已经是正常的多行格式（有真正的换行符，没有转义的 \n）
        if '\n' in code and '\\n' not in code:
            lines = code.split('\n')
            cleaned_lines = [line.rstrip() for line in lines]
            return '\n'.join(cleaned_lines).strip()

        # 处理 JSON 编码导致的转义问题
        # 先处理 JSON 转义的引号 \" -> "
        code = code.replace('\\"', '"')

        # 用一个不太可能出现的占位符
        placeholder = "___NL_PLACEHOLDER___"

        # 保护字符串字面量内的 \n
        def protect_strings(text):
            result = []
            i = 0
            while i < len(text):
                # 检测 f-string, r-string 等前缀
                if i < len(text) - 1 and text[i] in 'fFrRbBuU' and text[i+1] in '"\'':
                    quote = text[i+1]
                    result.append(text[i])
                    result.append(quote)
                    i += 2
                    # 读取直到结束引号
                    while i < len(text):
                        if text[i] == '\\' and i + 1 < len(text):
                            if text[i+1] == 'n':
                                result.append(placeholder)
                                i += 2
                            elif text[i+1] == quote:
                                result.append(text[i:i+2])
                                i += 2
                            elif text[i+1] == '\\':
                                # 双反斜杠
                                result.append(text[i:i+2])
                                i += 2
                            else:
                                result.append(text[i])
                                i += 1
                        elif text[i] == quote:
                            result.append(text[i])
                            i += 1
                            break
                        else:
                            result.append(text[i])
                            i += 1
                elif text[i] in '"\'':
                    quote = text[i]
                    result.append(quote)
                    i += 1
                    # 读取直到结束引号
                    while i < len(text):
                        if text[i] == '\\' and i + 1 < len(text):
                            if text[i+1] == 'n':
                                result.append(placeholder)
                                i += 2
                            elif text[i+1] == quote:
                                result.append(text[i:i+2])
                                i += 2
                            elif text[i+1] == '\\':
                                # 双反斜杠
                                result.append(text[i:i+2])
                                i += 2
                            else:
                                result.append(text[i])
                                i += 1
                        elif text[i] == quote:
                            result.append(text[i])
                            i += 1
                            break
                        else:
                            result.append(text[i])
                            i += 1
                else:
                    result.append(text[i])
                    i += 1
            return ''.join(result)

        protected = protect_strings(code)

        # 现在处理行分隔符
        # 先处理各种异常格式（LLM 可能产生的非标准换行标记）
        import re as re_module

        # 1. LaTeX 风格: \[10pt], \\[10pt], \[12pt] 等
        protected = re_module.sub(r'\\\\?\[\d+pt\]\s*', '\n', protected)

        # 2. 中文标记: \[换行], \\[换行], [换行] 等
        protected = re_module.sub(r'\\\\?\[换行\]\s*', '\n', protected)
        protected = protected.replace('[换行]', '\n')

        # 3. \[n] 或 \\[n] 格式
        protected = protected.replace('\\\\[n]', '\n')
        protected = protected.replace('\\[n]', '\n')

        # 4. 修复注释后面粘连代码的问题
        # 例如: "# 数据准备 data = [" 应该变成 "# 数据准备\ndata = ["
        # 检测模式: # 注释文字 后面跟着 Python 关键字/变量赋值
        protected = re_module.sub(
            r'(#[^\n]*?)\s+(import |from |def |class |if |for |while |data\s*=|df\s*=|plt\.|fig\s*=|ax\s*=)',
            r'\1\n\2',
            protected
        )

        # 5. 修复多个语句粘连在一行的问题
        # 例如: "...] plt.rcParams" 应该变成 "...]\nplt.rcParams"
        # 只在特定结束符后分割，避免破坏 "fig, ax =" 这种模式
        # 匹配: ) 或 ] 或 ' 或 " 或 True/False/None 后面跟空格和新语句
        protected = re_module.sub(
            r"([\]\)'\"]|True|False|None)\s+(plt\.|fig\s*,|fig\s*=|ax\.|df\s*=|data\s*=|global_data|china_data|line\d)",
            r'\1\n\2',
            protected
        )

        # \\\\n -> \n (四重转义)
        # \\n -> \n (双重转义)
        # \n -> 换行 (单重转义 - 这是行分隔符)
        protected = protected.replace('\\\\\\\\n', '\n')
        protected = protected.replace('\\\\n', '\n')
        protected = protected.replace('\\n', '\n')

        # 6. 修复 LLM 输出 \\n\\xxx 的问题（换行后多加了反斜杠）
        # 例如: "False\\n\\data = [" 经过上面处理后变成 "False\n\data = ["
        # 需要去掉行首的反斜杠（不是转义序列的情况）
        # 匹配: 行首的反斜杠后跟变量名赋值，如 \data = [
        protected = re_module.sub(r'^\\([a-zA-Z_])', r'\1', protected, flags=re_module.MULTILINE)
        # 也处理不在行首但在空格后的情况
        protected = re_module.sub(r'(\s)\\([a-zA-Z_][a-zA-Z0-9_]*\s*=)', r'\1\2', protected)

        # 恢复字符串内的 \n
        protected = protected.replace(placeholder, '\\n')

        # 修复方括号转义
        protected = protected.replace('\\[', '[')
        protected = protected.replace('\\]', ']')

        # 修复行末的反斜杠问题和移除不需要的语句
        lines = protected.split('\n')
        cleaned_lines = []
        for line in lines:
            stripped = line.strip()
            # 移除 plt.rcParams 设置（沙箱已预设）
            if 'plt.rcParams' in stripped:
                continue
            # 移除行末的 ```
            line = re.sub(r'```\s*$', '', line)

            # ========== 核心修复：移除所有行尾的续行符（反斜杠） ==========
            # 这是"手术刀式"修复，直接把行尾的 \ 及其后的空白删掉
            # 对于 Python 字典 `data = {` 来说，后面没有 \ 也完全合法
            # （Python 支持括号内的自然换行），所以这不会破坏代码逻辑
            # 但能完美解决 "unexpected character after line continuation" 错误
            line = re.sub(r'\\\s*$', '', line)

            line = line.rstrip()
            cleaned_lines.append(line)

        result = '\n'.join(cleaned_lines).strip()
        # 最终清理：移除开头和结尾可能残留的代码块标记
        result = re.sub(r'^```\w*\s*', '', result)
        result = re.sub(r'```\s*$', '', result)
        return result.strip()

    def _save_debug_info(self, raw_code: str, cleaned_code: str, error: Exception = None):
        """保存调试信息到文件，方便排查问题"""
        import os
        from datetime import datetime

        debug_dir = "/tmp/codewizard_debug"
        os.makedirs(debug_dir, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # 保存原始代码
        has_escaped_n = '\\n' in raw_code
        has_real_newline = '\n' in raw_code
        with open(f"{debug_dir}/raw_code_{timestamp}.txt", "w") as f:
            f.write("=" * 60 + "\n")
            f.write("原始代码分析\n")
            f.write("=" * 60 + "\n")
            f.write(f"长度: {len(raw_code)} 字符\n")
            f.write(f"包含 \\n 字面量: {has_escaped_n}\n")
            f.write(f"包含真正换行: {has_real_newline}\n")
            f.write("\n--- 原始代码 (repr) ---\n")
            f.write(repr(raw_code))
            f.write("\n\n--- 原始代码 (raw) ---\n")
            f.write(raw_code)

        # 保存清理后代码
        with open(f"{debug_dir}/cleaned_code_{timestamp}.txt", "w") as f:
            f.write("=" * 60 + "\n")
            f.write("清理后代码\n")
            f.write("=" * 60 + "\n")
            f.write(f"长度: {len(cleaned_code)} 字符\n")
            f.write("\n--- 清理后代码 ---\n")
            f.write(cleaned_code)

            if error:
                f.write("\n\n" + "=" * 60 + "\n")
                f.write(f"语法错误: {error}\n")
                if hasattr(error, 'lineno') and error.lineno:
                    lines = cleaned_code.split('\n')
                    f.write(f"错误行号: {error.lineno}\n")
                    f.write("\n--- 问题代码上下文 ---\n")
                    start = max(0, error.lineno - 3)
                    end = min(len(lines), error.lineno + 2)
                    for i in range(start, end):
                        marker = ">>> " if i == error.lineno - 1 else "    "
                        f.write(f"{marker}Line {i+1}: {repr(lines[i])}\n")

        # 保存最新的调试文件路径（方便快速访问）
        with open(f"{debug_dir}/latest.txt", "w") as f:
            f.write(f"raw: {debug_dir}/raw_code_{timestamp}.txt\n")
            f.write(f"cleaned: {debug_dir}/cleaned_code_{timestamp}.txt\n")
            f.write(f"timestamp: {timestamp}\n")

        self.logger.info(f"[CodeWizard] 调试信息已保存到 {debug_dir}/")

    def _save_debug_log(self, step_name: str, content: str):
        """
        保存单步调试日志，便于追踪代码执行流程

        每次运行会创建一个带时间戳的目录，所有步骤保存在同一目录下
        """
        import os
        from datetime import datetime

        # 使用实例变量保存当前调试会话的目录
        if not hasattr(self, '_debug_session_dir'):
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self._debug_session_dir = f"/tmp/codewizard_debug/session_{timestamp}"
            os.makedirs(self._debug_session_dir, exist_ok=True)
            self.logger.info(f"[CodeWizard] 调试会话目录: {self._debug_session_dir}")

        # 保存步骤日志
        file_path = f"{self._debug_session_dir}/{step_name}.txt"
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(f"=== {step_name} ===\n")
            f.write(f"时间: {datetime.now().isoformat()}\n")
            f.write(f"长度: {len(content)} 字符\n")
            f.write("=" * 60 + "\n\n")
            f.write(content)

        self.logger.debug(f"[CodeWizard] 已保存: {file_path}")

    async def _execute_code(self, code: str) -> Dict[str, Any]:
        """
        安全执行Python代码

        特点：
        - 代码清理和格式修复
        - 代码安全检查
        - 隔离执行环境
        - 捕获有界文本输出（图表职责保持关闭）
        """
        self.logger.info(f"[CodeWizard] _execute_code 开始，输入类型: {type(code)}")

        # 确保 code 是字符串类型
        if isinstance(code, list):
            code = '\n'.join(str(c) for c in code)
            self.logger.info(f"[CodeWizard] 输入是list，已转换为字符串")
        elif not isinstance(code, str):
            code = str(code)
            self.logger.info(f"[CodeWizard] 输入非字符串，已转换")

        raw_code = code  # 保存原始代码用于调试
        self._save_debug_log("exec_1_input_raw", repr(raw_code))

        # 清理代码
        code = self._clean_code(code)
        self._save_debug_log("exec_2_after_clean", code)
        self.logger.info(f"[CodeWizard] 清理后代码行数: {code.count(chr(10)) + 1}, 长度: {len(code)}")

        # 语法预检查
        try:
            compile(code, '<string>', 'exec')
            self.logger.info(f"[CodeWizard] ✅ 语法预检查: 通过")
            self._save_debug_log("exec_3_syntax", "PASSED")
        except SyntaxError as e:
            self.logger.error(f"[CodeWizard] ❌ 语法预检查失败: {e}")
            self._save_debug_log("exec_3_syntax", f"FAILED: {e}\n\n错误行: {e.lineno}\n\n代码:\n{code}")
            # Keep going: self-correction consumes the worker SyntaxError.
            self._save_debug_info(raw_code, code, e)

        # 安全检查
        if not self._is_code_safe(code):
            self.logger.warning("[CodeWizard] static reject before sandbox execution")
            return {
                "success": False,
                "error": "Code contains forbidden operations",
                "output": "",
                "charts": []
            }

        try:
            return await self.sandbox_runner.execute(code)
        except Exception:
            self.logger.exception("[CodeWizard] sandbox runner failure")
            return {
                "success": False,
                "error": "Sandbox execution failed",
                "output": "",
                "charts": []
            }

    def _is_code_safe(self, code: str) -> bool:
        """检查代码安全性（使用正则表达式）"""
        import re

        for pattern in self.FORBIDDEN_PATTERNS:
            if re.search(pattern, code, re.IGNORECASE):
                self.logger.warning(f"Forbidden pattern detected: {pattern}")
                return False

        return True
