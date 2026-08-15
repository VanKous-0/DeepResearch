/**
 * Copyright © 2026 深圳市深维智见教育科技有限公司 版权所有
 * 未经授权，禁止转售或仿制。
 */

import Chart, {
  type ChartConfig,
  type FigureManifestItem,
  type ReportChart,
} from '@/components/chart'
import Markdown from '@/components/markdown'
import classNames from 'classnames'
import type { TokenizerAndRendererExtension } from 'marked'
import { useMemo } from 'react'
import styles from './index.module.scss'
import { parseReportContent } from './parser'

function isRenderableChart(
  chart: ReportChart | undefined,
): chart is ReportChart {
  if (!chart) return false
  const hasOption =
    !!chart.echarts_option &&
    typeof chart.echarts_option === 'object' &&
    !Array.isArray(chart.echarts_option)
  const hasImage =
    typeof chart.image_base64 === 'string' && chart.image_base64.length > 0
  return hasOption || hasImage
}

interface ApprovedFigure {
  figure: FigureManifestItem
  chart: ReportChart
}

export interface ReportContentProps {
  content?: string
  charts?: ReportChart[]
  figureManifest?: FigureManifestItem[]
  className?: string
  markdownClassName?: string
  extensions?: TokenizerAndRendererExtension[]
}

export default function ReportContent({
  content = '',
  charts = [],
  figureManifest = [],
  className,
  markdownClassName,
  extensions,
}: ReportContentProps) {
  const blocks = useMemo(() => parseReportContent(content), [content])

  const approvedFigures = useMemo(() => {
    const chartById = new Map(charts.map((chart) => [chart.id, chart]))
    const byChartId = new Map<string, ApprovedFigure>()
    const sortedFigures = [...figureManifest].sort(
      (left, right) =>
        left.order - right.order ||
        left.figure_id.localeCompare(right.figure_id),
    )

    sortedFigures.forEach((figure) => {
      if (!figure.eligible_for_report || byChartId.has(figure.chart_id)) return
      const chart = chartById.get(figure.chart_id)
      if (isRenderableChart(chart)) {
        byChartId.set(figure.chart_id, { figure, chart })
      }
    })

    return byChartId
  }, [charts, figureManifest])

  const renderedChartIds = new Set<string>()

  return (
    <div className={classNames(styles.reportContent, className)}>
      {blocks.map((block, index) => {
        if (block.type === 'markdown') {
          return (
            <Markdown
              key={`markdown-${index}`}
              className={markdownClassName}
              value={block.content}
              extensions={extensions}
              secure
            />
          )
        }

        if (renderedChartIds.has(block.chartId)) return null
        renderedChartIds.add(block.chartId)
        const approved = approvedFigures.get(block.chartId)
        if (!approved) {
          return (
            <div
              key={`missing-chart-${block.chartId}-${index}`}
              className={styles.missingFigure}
              role="note"
            >
              图表暂不可用
            </div>
          )
        }

        const { chart, figure } = approved
        const config: ChartConfig & { image_base64?: string } = {
          ...chart,
          title: figure.title || chart.title,
        }

        return (
          <figure
            key={`figure-${figure.figure_id}`}
            className={styles.figure}
            data-chart-id={chart.id}
          >
            <Chart config={config} height={320} />
            {figure.caption && (
              <figcaption className={styles.caption}>
                {figure.caption}
              </figcaption>
            )}
          </figure>
        )
      })}
    </div>
  )
}
