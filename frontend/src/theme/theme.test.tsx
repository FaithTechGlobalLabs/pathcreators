import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import brandTokensCss from '../../../docs/brand/tokens.css?raw'
import brandTokensJson from '../../../docs/brand/tokens.json?raw'
import indexHtml from '../../index.html?raw'
import favicon from '../../public/favicon.svg?raw'
import { generateTheme, OUTPUTS } from './generate'
import { applyTheme, readStoredTheme, storeTheme, THEME_STORAGE_KEY } from './theme'
import themeCss from './theme.css?raw'
import { ThemeProvider } from './ThemeProvider'
import { ThemeScope } from './ThemeScope'
import tokensCss from './tokens.css?raw'
import { useTheme } from './useTheme'

const tokens = JSON.parse(brandTokensJson) as unknown

describe('theme generated from docs/brand/tokens.json', () => {
  const outputs = generateTheme(tokens, brandTokensCss)

  it('committed theme files are current (run `pnpm theme` if this fails)', () => {
    expect(tokensCss).toBe(outputs[OUTPUTS.tokensCss])
    expect(themeCss).toBe(outputs[OUTPUTS.themeCss])
    expect(favicon).toBe(outputs[OUTPUTS.favicon])
  })

  it('maps every token colour, and only token colours, into Tailwind', () => {
    const doc = tokens as { color: { dark: Record<string, unknown> } }
    const names = Object.keys(doc.color.dark).filter((n) => !n.startsWith('$'))
    for (const name of names) {
      expect(themeCss).toContain(`--color-${name}: hsl(var(--${name}));`)
    }
    expect(themeCss).toContain('--color-*: initial;')
    // No colour literal anywhere in the Tailwind theme except token shadows.
    const withoutShadows = themeCss.replace(/--shadow-[^;]+;/g, '')
    expect(withoutShadows).not.toMatch(/#[0-9a-f]{3,8}\b|rgb\(|oklch\(|hsl\(\s*\d/i)
  })

  it('keeps dark as the default and light as the class theme', () => {
    expect(tokensCss).toMatch(/:root,\s*\.dark\s*\{\s*color-scheme: dark;/)
    expect(tokensCss).toMatch(/\.light\s*\{\s*color-scheme: light;/)
  })

  it('rejects tokens.css that lacks a colour from tokens.json', () => {
    expect(() => generateTheme(tokens, brandTokensCss.replace(/--link:[^;]+;/g, ''))).toThrow(
      /missing link/,
    )
  })

  it('has the foundation roles in both themes (neutral, subtle status, scrim)', () => {
    for (const block of [/:root,\s*\.dark\s*\{([^}]*)\}/, /\.light\s*\{([^}]*)\}/]) {
      const body = block.exec(tokensCss)?.[1] ?? ''
      for (const name of [
        'surface',
        'surface-raised',
        'hover',
        'subtle',
        'border-strong',
        'scrim',
      ]) {
        expect(body).toContain(`--${name}:`)
      }
      for (const status of ['success', 'warning', 'info', 'destructive']) {
        for (const role of ['subtle', 'subtle-foreground', 'border']) {
          expect(body).toContain(`--${status}-${role}:`)
        }
      }
    }
  })

  it('keeps light highlights and links on brand: ink, never orange or brown', () => {
    const light = /\.light\s*\{([^}]*)\}/.exec(tokensCss)?.[1] ?? ''
    expect(light).toMatch(/--primary: [^;]+; \/\* #141414 \*\//)
    expect(light).toMatch(/--link: [^;]+; \/\* #141414 \*\//)
    expect(light).not.toMatch(/#EB6600|#A84300/)
    // The yellow CTA is the same in both themes.
    expect(light).toMatch(/--accent: [^;]+; \/\* #FFD900 \*\//)
  })

  it('generates themed elevation and the type scale', () => {
    expect(themeCss).toMatch(/--shadow-e1: [^;]*hsl\(var\(--shadow-color\)\)/)
    for (const role of ['display', 'h1', 'h2', 'h3', 'h4', 'body', 'small', 'caption', 'mono']) {
      expect(themeCss).toContain(`--text-${role}:`)
      expect(themeCss).toContain(`@utility type-${role} {`)
    }
    expect(themeCss).toContain('--spacing-section:')
    expect(themeCss).toContain('--container-narrow:')
  })

  it('draws the favicon in the accent colours from the tokens', () => {
    expect(favicon).toContain('fill="#FFD900"')
    expect(favicon).toContain('<title>PathCreators</title>')
  })
})

describe('no hand-typed colours in the app', () => {
  const sources = import.meta.glob<string>(
    [
      '../app/**/*.{ts,tsx,css}',
      '../components/**/*.{ts,tsx,css}',
      '../features/**/*.{ts,tsx,css}',
      './**/*.{ts,tsx,css}',
    ],
    { query: '?raw', import: 'default', eager: true },
  )
  const generated = ['./tokens.css', './theme.css']
  const literal = /#[0-9a-f]{6}\b|#[0-9a-f]{3}\b(?![\w-])|\brgba?\(|\boklch\(|\bhsla?\(\s*\d/i
  const tailwindPalette =
    /\b(?:bg|text|border|ring|fill|stroke|from|to|via|outline|decoration)-(?:white|black|slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)\b/

  it.each(
    Object.entries(sources).filter(
      ([file]) =>
        !generated.includes(file) && !file.endsWith('.test.tsx') && !file.endsWith('.test.ts'),
    ),
  )('%s uses tokens only', (_file, source) => {
    expect(source).not.toMatch(literal)
    expect(source).not.toMatch(tailwindPalette)
  })
})

describe('theme state', () => {
  it('defaults to dark and ignores junk in storage', () => {
    expect(readStoredTheme()).toBe('dark')
    localStorage.setItem(THEME_STORAGE_KEY, 'purple')
    expect(readStoredTheme()).toBe('dark')
    storeTheme('light')
    expect(readStoredTheme()).toBe('light')
  })

  it('survives storage that throws (private mode)', () => {
    const broken = {
      getItem: () => {
        throw new Error('blocked')
      },
      setItem: () => {
        throw new Error('blocked')
      },
    }
    expect(readStoredTheme(broken)).toBe('dark')
    expect(() => {
      storeTheme('light', broken)
    }).not.toThrow()
  })

  it('puts exactly one theme class on <html>', () => {
    applyTheme('light')
    applyTheme('dark')
    expect(document.documentElement.className).toBe('dark')
  })

  it('index.html applies the saved theme before first paint, using the same key', () => {
    expect(indexHtml).toContain('<html lang="en" class="dark">')
    expect(indexHtml).toContain(`localStorage.getItem('${THEME_STORAGE_KEY}')`)
  })
})

function Probe() {
  const { theme, toggleTheme, setTheme } = useTheme()
  return (
    <>
      <p>theme: {theme}</p>
      <button onClick={toggleTheme}>toggle</button>
      <button
        onClick={() => {
          setTheme('dark')
        }}
      >
        dark
      </button>
    </>
  )
}

describe('<ThemeProvider>', () => {
  it('starts from the saved theme, toggles, and saves the choice', async () => {
    localStorage.setItem(THEME_STORAGE_KEY, 'light')
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    )
    expect(screen.getByText('theme: light')).toBeInTheDocument()
    expect(document.documentElement).toHaveClass('light')

    await userEvent.click(screen.getByRole('button', { name: 'toggle' }))
    expect(screen.getByText('theme: dark')).toBeInTheDocument()
    expect(document.documentElement).toHaveClass('dark')
    expect(document.documentElement).not.toHaveClass('light')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
  })

  it('accepts a fixed starting theme', () => {
    render(
      <ThemeProvider defaultTheme="light">
        <Probe />
      </ThemeProvider>,
    )
    act(() => {
      screen.getByRole('button', { name: 'dark' }).click()
    })
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
  })

  it('useTheme outside a provider says what is wrong', () => {
    expect(() => render(<Probe />)).toThrow(/inside <ThemeProvider>/)
  })
})

describe('<ThemeScope>', () => {
  it('renders its children in a fixed theme', () => {
    render(<ThemeScope theme="light">inside</ThemeScope>)
    const scope = screen.getByText('inside')
    expect(scope).toHaveClass('light', 'bg-background', 'text-foreground')
    expect(scope).toHaveAttribute('data-theme-scope', 'light')
  })
})
