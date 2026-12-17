import fs from 'node:fs'
import path from 'node:path'

const frontendDir = path.resolve(import.meta.dirname, '..')
const srcDir = path.join(frontendDir, 'src')

const readLf = (p) => fs.readFileSync(p, 'utf8')
const styleCss = readLf(path.join(srcDir, 'style.css'))
const appearanceCss = readLf(path.join(srcDir, 'appearance.css'))
const appearanceTs = readLf(path.join(srcDir, 'appearance.ts'))
const plannerVue = readLf(path.join(srcDir, 'PlannerPage.vue'))

const parseVars = (block) => {
  const out = {}
  for (const m of block.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/g)) {
    out[m[1]] = m[2].trim()
  }
  return out
}

const extractBlock = (css, selector) => {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const m = css.match(new RegExp(`${esc}\\s*\\{([^}]*)\\}`, 's'))
  return m ? parseVars(m[1]) : null
}

const hexToRgb = (hex) => {
  const h = hex.trim().replace(/^#/, '')
  const norm = h.length === 3 ? h.split('').map((c) => c + c).join('') : h.slice(0, 6)
  if (!/^[0-9a-fA-F]{6}$/.test(norm)) return null
  return [0, 2, 4].map((i) => parseInt(norm.slice(i, i + 2), 16) / 255)
}

const luminance = (rgb) => {
  const ch = (c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
  const [r, g, b] = rgb.map(ch)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

const contrast = (c1, c2) => {
  const r1 = hexToRgb(c1)
  const r2 = hexToRgb(c2)
  if (!r1 || !r2) return null
  const [l1, l2] = [luminance(r1), luminance(r2)].sort((a, b) => b - a)
  return (l1 + 0.05) / (l2 + 0.05)
}

const resolveToken = (toks, key, depth = 0) => {
  if (depth > 5) return ''
  const v = toks[key] || ''
  const m = v.match(/^var\((--[a-z0-9-]+)\)$/)
  return m ? resolveToken(toks, m[1], depth + 1) : v
}

const errors = []
const baseLight = extractBlock(styleCss, ':root')
const baseDark = { ...baseLight, ...extractBlock(styleCss, ':root[data-theme=dark]') }
if (!baseLight) errors.push('Missing :root block in style.css')

const requiredTokens = [
  '--canvas', '--surface', '--surface-elevated', '--surface-nested',
  '--ink', '--muted', '--border', '--border-subtle', '--border-strong',
  '--field-bg', '--input-border', '--input-border-hover', '--input-border-focus',
  '--primary', '--button-text', '--sidebar', '--sidebar-text',
  '--positive', '--warning', '--error', '--info',
  '--tooltip-bg', '--tooltip-text', '--chart-primary', '--chart-secondary',
]

const paletteMap = { Default: { light: baseLight, dark: baseDark } }
for (const pal of ['Snow', 'Midnight', 'Graphite', 'Ocean', 'Emerald', 'Executive']) {
  const blk = extractBlock(appearanceCss, `:root[data-theme][data-palette="${pal}"]`)
  if (!blk) {
    errors.push(`Missing high-specificity selector for palette ${pal}`)
    continue
  }
  const base = pal === 'Snow' ? baseLight : baseDark
  paletteMap[pal] = { merged: { ...base, ...blk }, raw: blk }
}

const checkContrast = (label, toks) => {
  for (const key of requiredTokens) {
    if (!toks[key]) errors.push(`${label}: missing token ${key}`)
  }
  const checks = [
    ['--ink', '--canvas', 4.5],
    ['--ink', '--surface', 4.5],
    ['--muted', '--surface', 4.5],
    ['--button-text', '--primary', 4.5],
    ['--sidebar-text', '--sidebar', 4.5],
    ['--input-border', '--field-bg', 3.0],
    ['--input-border-hover', '--field-bg', 3.0],
  ]
  for (const [fgK, bgK, min] of checks) {
    const fg = resolveToken(toks, fgK)
    const bg = resolveToken(toks, bgK)
    const cr = contrast(fg, bg)
    if (cr === null || cr < min) {
      errors.push(`${label}: ${fgK}(${fg}) vs ${bgK}(${bg}) = ${cr?.toFixed(2) ?? 'N/A'} < ${min}`)
    }
  }
}

checkContrast('Default/light', baseLight)
checkContrast('Default/dark', baseDark)
for (const pal of ['Snow', 'Midnight', 'Graphite', 'Ocean', 'Emerald', 'Executive']) {
  if (paletteMap[pal]?.merged) checkContrast(pal, paletteMap[pal].merged)
}

// Verify distinct palette transitions
for (const [a, b] of [['Snow', 'Ocean'], ['Ocean', 'Emerald'], ['Executive', 'Graphite']]) {
  const ta = paletteMap[a]?.merged
  const tb = paletteMap[b]?.merged
  if (ta && tb && ta['--canvas'] === tb['--canvas'] && ta['--surface'] === tb['--surface']) {
    errors.push(`Palette transition ${a} -> ${b} produces identical canvas/surface`)
  }
}

// Verify theme engine behaviors in appearance.ts and App.vue
const appFiles = ['App.vue', 'ApplicationsPage.vue'].map((f) => readLf(path.join(srcDir, f))).join('\n')
if (!appearanceTs.includes('colorScheme')) errors.push('appearance.ts missing colorScheme sync')
if (!appFiles.includes('prefers-color-scheme: dark')) errors.push('App.vue missing System OS media query')
if (!appearanceTs.includes('erpi:applications:v1:')) errors.push('appearance.ts missing per-user localStorage isolation key')

// Verify PlannerPage no longer uses non-reactive isDark DOM check
if (plannerVue.includes('const isDark = computed(')) {
  errors.push('PlannerPage.vue still contains non-reactive isDark computed')
}

// Verify Escape preview cancellation exists in App/ApplicationsPage
if (!/Escape|esc/i.test(appFiles)) {
  errors.push('Missing Escape preview cancellation handler in App.vue / ApplicationsPage.vue')
}

if (errors.length) {
  console.error('Theme regression checks FAILED:')
  for (const e of errors) console.error(' -', e)
  process.exit(1)
}
console.log('Theme regression checks PASSED (7 palettes, WCAG AA text >= 4.5:1 & input borders >= 3.0:1).')
