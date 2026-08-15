/**
 * Copyright © 2026 深圳市深维智见教育科技有限公司 版权所有
 * 未经授权，禁止转售或仿制。
 */

/**
 * Chart Types - 图表类型定义
 */

import type { EChartsOption as NativeEChartsOption } from 'echarts'

// 图表类型枚举
export type ChartType =
  | 'line'
  | 'bar'
  | 'pie'
  | 'scatter'
  | 'table'
  | 'horizontal_bar'
  | 'radar'
  | 'sankey'
  | 'wordcloud'
  | 'graph'

// 系列数据
export interface SeriesData {
  name: string
  data: (number | { name: string; value: number })[]
}

// 图表数据
export interface ChartData {
  xAxis?: string[]
  series?: SeriesData[]
}

// ECharts 配置选项
export type EChartsOption = NativeEChartsOption

// Structured chart payload received from DeepResearch. The report renderer only
// accepts these objects from the API/SSE payload; report Markdown supplies an ID.
export interface ReportChart extends ChartConfig {
  id: string
  subtitle?: string
  image_base64?: string
  section_id?: string
  input_evidence_ids?: string[]
}

export interface FigureManifestItem {
  figure_id: string
  chart_id: string
  section_id: string
  order: number
  title: string
  caption: string
  purpose: string
  input_evidence_ids: string[]
  chart_type: string
  eligible_for_report: boolean
}

// 图表配置
export interface ChartConfig {
  type: ChartType
  title: string
  data?: ChartData
  echarts_option?: EChartsOption
  columns?: Array<{ key: string; label: string }>
  pagination?: boolean
  pageSize?: number
}

// 数据洞察
export interface DataInsight {
  insights: string[]
  statistics?: Record<string, unknown>
  visualization_hint?: ChartType
}
