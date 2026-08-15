"""
DeepResearch V2.0 - 生成式多智能体协作网络

核心特点：
1. 6个专家 Agent 协作：架构、搜索、数据、代码、写作、审核
2. 动态状态机：Plan -> Research -> Analyze -> Write -> Review -> Revise
3. 对抗式质检：毒舌评论家确保报告质量
4. 代码解释器：支持Python数据分析和可视化
5. LangGraph实现：支持循环和条件分支

生产入口：
    service = get_deep_research_runtime().service

执行状态由 LangGraph ResearchState 与 PostgreSQL Checkpointer 持久化。
"""

from .state import (
    ResearchState,
    ResearchPhase,
    Section,
    Fact,
    DataPoint,
    Chart,
    CriticFeedback,
    create_initial_state
)

from .graph import DeepResearchGraph

from .agents import (
    ChiefArchitect,
    DeepScout,
    CodeWizard,
    CriticMaster,
    LeadWriter
)

__all__ = [
    # State
    'ResearchState',
    'ResearchPhase',
    'Section',
    'Fact',
    'DataPoint',
    'Chart',
    'CriticFeedback',
    'create_initial_state',

    # Graph
    'DeepResearchGraph',

    # Agents
    'ChiefArchitect',
    'DeepScout',
    'CodeWizard',
    'CriticMaster',
    'LeadWriter',
]
