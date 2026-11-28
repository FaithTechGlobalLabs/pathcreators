import { ThemeScope } from '../../theme/ThemeScope'
import { THEMES } from '../../theme/theme'
import { Showcase } from './Showcase'

const themeName = { dark: 'Dark theme (default)', light: 'Light theme' } as const

/**
 * The component gallery (E03.S2.T2): every shared component in both themes, side by side, so
 * designers and reviewers can check the brand and accessibility in one place.
 */
export function GalleryPage() {
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <p className="text-xs font-bold text-link">Design system</p>
        <h1 className="text-3xl">Component gallery</h1>
        <p className="max-w-2xl text-muted-foreground">
          Every shared PathCreators component, in the dark and the light theme. Colours, type and
          shapes come from the Pathfinder brand tokens.
        </p>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        {THEMES.map((theme) => (
          <ThemeScope
            key={theme}
            theme={theme}
            className="rounded-lg border p-4 sm:p-6"
            role="region"
            aria-labelledby={`gallery-${theme}`}
          >
            <h2 id={`gallery-${theme}`} className="mb-6 text-2xl">
              {themeName[theme]}
            </h2>
            <Showcase />
          </ThemeScope>
        ))}
      </div>
    </div>
  )
}
