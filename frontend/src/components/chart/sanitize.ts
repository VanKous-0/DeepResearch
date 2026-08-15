import type { EChartsOption } from './types'

const TOP_LEVEL_KEYS = new Set([
  'animation',
  'animationDuration',
  'animationEasing',
  'aria',
  'backgroundColor',
  'color',
  'dataZoom',
  'dataset',
  'grid',
  'legend',
  'radar',
  'series',
  'textStyle',
  'title',
  'tooltip',
  'visualMap',
  'xAxis',
  'yAxis',
])

const FORBIDDEN_KEYS = new Set([
  '__proto__',
  'constructor',
  'formatter',
  'graphic',
  'href',
  'image',
  'link',
  'prototype',
  'toolbox',
  'url',
])

const UNSAFE_STRING =
  /[<>]|(?:javascript|vbscript|data|file):|(?:https?:)?\/\//i
const DROP = Symbol('drop-echarts-value')
const MAX_DEPTH = 14
const MAX_NODES = 6000
const MAX_ARRAY_ITEMS = 2500
const MAX_STRING_CHARS = 4000

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const prototype = Object.getPrototypeOf(value)
  return prototype === Object.prototype || prototype === null
}

function hasUnsafeControlCharacter(value: string): boolean {
  return [...value].some((character) => {
    const code = character.charCodeAt(0)
    return code <= 8 || code === 11 || code === 12 || (code >= 14 && code <= 31)
  })
}

/**
 * Treat every API/checkpoint ECharts option as untrusted data.
 *
 * The clone has a bounded JSON shape, a small top-level allowlist, no HTML/URL
 * execution surfaces, and rich-text tooltips that never reach a DOM innerHTML
 * sink. Unknown fields degrade the chart; they never gain execution authority.
 */
export function sanitizeEChartsOption(value: unknown): EChartsOption | null {
  if (!isPlainObject(value)) return null
  let nodes = 0

  const clean = (
    item: unknown,
    depth: number,
    topLevel = false,
  ): unknown | typeof DROP => {
    nodes += 1
    if (nodes > MAX_NODES || depth > MAX_DEPTH) return DROP
    if (item === null || typeof item === 'boolean') return item
    if (typeof item === 'number') return Number.isFinite(item) ? item : DROP
    if (typeof item === 'string') {
      if (
        item.length > MAX_STRING_CHARS ||
        hasUnsafeControlCharacter(item) ||
        UNSAFE_STRING.test(item)
      )
        return DROP
      return item
    }
    if (Array.isArray(item)) {
      if (item.length > MAX_ARRAY_ITEMS) return DROP
      return item
        .map((child) => clean(child, depth + 1))
        .filter((child) => child !== DROP)
    }
    if (!isPlainObject(item)) return DROP

    const result: Record<string, unknown> = Object.create(null)
    Object.entries(item).forEach(([rawKey, child]) => {
      const key = rawKey.trim()
      const lowered = key.toLowerCase()
      if (!key || (topLevel && !TOP_LEVEL_KEYS.has(key))) return
      if (FORBIDDEN_KEYS.has(lowered) || lowered.startsWith('on')) return
      const safeChild = clean(child, depth + 1)
      if (safeChild === DROP) return
      if (lowered === 'tooltip' && isPlainObject(safeChild)) {
        result[key] = {
          ...safeChild,
          renderMode: 'richText',
          enterable: false,
          appendToBody: false,
        }
        return
      }
      result[key] = safeChild
    })
    return result
  }

  const sanitized = clean(value, 0, true)
  return isPlainObject(sanitized) ? (sanitized as EChartsOption) : null
}
