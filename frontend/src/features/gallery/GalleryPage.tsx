import { PageHeader } from '../../components/ui/page-header'
import { ThemeScope } from '../../theme/ThemeScope'
import { THEMES } from '../../theme/theme'
import { Showcase } from './Showcase'
import { ShowcaseFoundations } from './ShowcaseFoundations'

const themeName = { dark: 'Dark theme (default)', light: 'Light theme' } as const

/**
 * The component gallery (E03.S2.T2, X-10): every shared component in both themes, one theme
 * after the other, so designers and reviewers can check the brand and accessibility in one place.
 */
export function GalleryPage() {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-card">
      <PageHeader
        title="Component gallery"
        description="Every shared PathCreators component, in the dark and the light theme. Colours, type and shapes come from the Pathfinder brand tokens."
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-8">
        {THEMES.map((theme) => (
          <ThemeScope
            key={theme}
            theme={theme}
            className="rounded-xl border p-4 sm:p-8"
            role="region"
            aria-labelledby={`gallery-${theme}`}
          >
            <h2 id={`gallery-${theme}`} className="type-h2 mb-8">
              {themeName[theme]}
            </h2>
            <div className="grid grid-cols-[minmax(0,1fr)] gap-section">
              <Showcase />
              <ShowcaseFoundations theme={theme} />
            </div>
          </ThemeScope>
        ))}
      </div>
    </div>
  )
}
