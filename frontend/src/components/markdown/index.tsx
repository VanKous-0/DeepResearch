/**
 * Copyright © 2026 深圳市深维智见教育科技有限公司 版权所有
 * 未经授权，禁止转售或仿制。
 */

import classNames from 'classnames'
import type { TokenizerAndRendererExtension } from 'marked'
import { useMemo } from 'react'
import './index.scss'
import { renderMarkdownToHtml } from './renderer'

export default function Markdown(props: {
  className?: string
  value?: string
  extensions?: TokenizerAndRendererExtension[]
  secure?: boolean
}) {
  const { value, extensions, className, secure = false, ...otherProps } = props

  const html = useMemo(
    () => renderMarkdownToHtml(value ?? '', extensions, secure),
    [value, extensions, secure],
  )

  return (
    <div
      className={classNames('com-markdown', className)}
      {...otherProps}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}
