/**
 * Copyright © 2026 深圳市深维智见教育科技有限公司 版权所有
 * 未经授权，禁止转售或仿制。
 */

import {
  Marked,
  Renderer,
  type TokenizerAndRendererExtension,
} from 'marked'

const EXPLICIT_SCHEME = /^[a-z][a-z0-9+.-]*:/i
const CANONICAL_LOCAL_CITATION =
  /^local:\/\/kb\/[A-Za-z0-9%._~-]+\/document\/[A-Za-z0-9%._~-]+\?chunk=[A-Za-z0-9%._~-]+(?:&page=[A-Za-z0-9%._~-]+)?$/
const REPORT_LOCAL_BASE = new URL('https://report.local/')

function hasControlCharacters(value: string): boolean {
  return [...value].some((character) => {
    const code = character.charCodeAt(0)
    return code <= 31 || (code >= 127 && code <= 159)
  })
}

export function escapeHtmlAttribute(value: string): string {
  return value.replace(
    /[&<>"']/g,
    (character) =>
      ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
      })[character] || character,
  )
}

/**
 * Permit canonical web citations and same-origin-style relative links only.
 * Explicit non-HTTP schemes, protocol-relative URLs, backslashes and control
 * character obfuscation are rejected before anything reaches an HTML href.
 */
export function isSafeMarkdownUrl(value: unknown): value is string {
  if (typeof value !== 'string') return false
  const href = value.trim()
  if (!href || hasControlCharacters(href) || href.includes('\\')) {
    return false
  }

  if (/^https?:\/\//i.test(href)) {
    try {
      const parsed = new URL(href)
      return (
        (parsed.protocol === 'http:' || parsed.protocol === 'https:') &&
        Boolean(parsed.hostname)
      )
    } catch {
      return false
    }
  }

  if (CANONICAL_LOCAL_CITATION.test(href)) return true

  if (EXPLICIT_SCHEME.test(href) || href.startsWith('//')) return false

  try {
    return new URL(href, REPORT_LOCAL_BASE).origin === REPORT_LOCAL_BASE.origin
  } catch {
    return false
  }
}

export function renderSafeCitationLink(label: string, href: unknown): string {
  const safeLabel = escapeHtmlAttribute(label)
  if (!isSafeMarkdownUrl(href)) {
    return `<span class="refrence-token">${safeLabel}</span>`
  }
  return `<a class="refrence-token" href="${escapeHtmlAttribute(href)}" target="_blank" rel="noopener noreferrer">${safeLabel}</a>`
}

export function renderMarkdownToHtml(
  value: string,
  extensions?: TokenizerAndRendererExtension[],
  secure = false,
): string {
  const renderer = new Renderer()

  renderer.image = ({ href, title, text }) => {
    if (secure) {
      if (!isSafeMarkdownUrl(href)) return ''
      const titleAttr = title
        ? ` title="${escapeHtmlAttribute(title)}"`
        : ''
      return `<img src="${escapeHtmlAttribute(href)}" alt="${escapeHtmlAttribute(text || '')}"${titleAttr} class="markdown-image" loading="lazy" />`
    }

    if (
      href &&
      (href.startsWith('data:image/') ||
        href.startsWith('http://') ||
        href.startsWith('https://'))
    ) {
      const titleAttr = title ? ` title="${title}"` : ''
      return `<img src="${href}" alt="${text || ''}"${titleAttr} class="markdown-image" loading="lazy" />`
    }
    return ''
  }

  if (secure) {
    // Report Markdown is untrusted generated text. Raw HTML has no valid role in
    // the report contract and is dropped instead of reaching innerHTML.
    renderer.html = () => ''
    renderer.link = ({ href, title, tokens }) => {
      const label = renderer.parser.parseInline(tokens)
      if (!isSafeMarkdownUrl(href)) return label
      const titleAttr = title
        ? ` title="${escapeHtmlAttribute(title)}"`
        : ''
      return `<a href="${escapeHtmlAttribute(href)}"${titleAttr}>${label}</a>`
    }
  }

  const marked = new Marked({ extensions })
  const html = marked.parse(value, {
    gfm: false,
    renderer,
  })
  return typeof html === 'string' ? html : ''
}
