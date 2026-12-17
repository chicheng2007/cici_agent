/**
 * 图标：把 icons.ts 的 SVG body 包成 DOM 元素。
 *
 * 设计约束（照图标库规格）：
 *   - 24×24 viewBox，线性描边，stroke-width 1.8，颜色走 currentColor
 *   - 尺寸由 size 控制，颜色/线宽由外层 CSS 决定
 */
import { ICON_BODIES, type IconName } from '../icons/icons'

export type { IconName }

export interface IconOptions {
  /** 像素尺寸，默认 16 */
  size?: number
  /** 描边宽度，默认 1.8 */
  strokeWidth?: number
  /** 额外的 class */
  className?: string
}

/** 创建 <svg> 元素。name 不存在时不渲染（返回空 SVG，静默降级）。 */
export function icon(name: IconName | string, opts: IconOptions = {}): SVGSVGElement {
  const size = opts.size ?? 16
  const sw = opts.strokeWidth ?? 1.8
  const ns = 'http://www.w3.org/2000/svg'

  const svg = document.createElementNS(ns, 'svg')
  svg.setAttribute('width', String(size))
  svg.setAttribute('height', String(size))
  svg.setAttribute('viewBox', '0 0 24 24')
  svg.setAttribute('fill', 'none')
  svg.setAttribute('stroke', 'currentColor')
  svg.setAttribute('stroke-width', String(sw))
  svg.setAttribute('stroke-linecap', 'round')
  svg.setAttribute('stroke-linejoin', 'round')
  svg.setAttribute('aria-hidden', 'true')
  svg.setAttribute('class', opts.className ? `icon ${opts.className}` : 'icon')

  const body = ICON_BODIES[name as IconName]
  if (body) svg.innerHTML = body
  return svg
}

