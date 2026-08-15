/**
 * Copyright © 2026 深圳市深维智见教育科技有限公司 版权所有
 * 未经授权，禁止转售或仿制。
 */

export type ReportContentBlock =
  | { type: 'markdown'; content: string }
  | { type: 'chart'; chartId: string }

const CHART_MARKER = /^ {0,3}\[\[chart:([A-Za-z0-9][A-Za-z0-9_.:-]{0,127})\]\][ \t]*$/
const FENCE = /^ {0,3}(`{3,}|~{3,})/

/**
 * Split only standalone chart markers outside fenced code blocks. All other
 * content remains ordinary Markdown, including malformed/inline markers.
 */
export function parseReportContent(content: string): ReportContentBlock[] {
  const blocks: ReportContentBlock[] = []
  const markdownLines: string[] = []
  let fenceCharacter = ''
  let fenceLength = 0

  const flushMarkdown = () => {
    if (markdownLines.length > 0) {
      blocks.push({ type: 'markdown', content: markdownLines.join('') })
      markdownLines.length = 0
    }
  }

  const lines = content.match(/[^\n]*(?:\n|$)/g) || []
  for (const line of lines) {
    if (!line) continue

    const text = line.replace(/\r?\n$/, '')
    const fenceMatch = FENCE.exec(text)
    const markerMatch = fenceCharacter ? null : CHART_MARKER.exec(text)

    if (markerMatch) {
      flushMarkdown()
      blocks.push({ type: 'chart', chartId: markerMatch[1] })
      continue
    }

    markdownLines.push(line)

    if (!fenceMatch) continue
    const marker = fenceMatch[1]
    if (!fenceCharacter) {
      fenceCharacter = marker[0]
      fenceLength = marker.length
    } else if (
      marker[0] === fenceCharacter &&
      marker.length >= fenceLength &&
      text.slice(fenceMatch[0].length).trim() === ''
    ) {
      fenceCharacter = ''
      fenceLength = 0
    }
  }

  flushMarkdown()
  return blocks
}
