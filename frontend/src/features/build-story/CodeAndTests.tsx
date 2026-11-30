import type { CSSProperties, ReactNode } from 'react'

import { Bar } from './Bar'
import { CountUp } from './CountUp'
import { formatCount, type BuildStats } from './data'
import { scrub } from './scenes'

function Swatch({ className }: { className: string }) {
  return <span aria-hidden="true" className={`inline-block size-3 ${className}`} />
}

/** A section's heading and lead-in, rising in as it scrolls into view. */
function SectionIntro({ children }: { children: ReactNode }) {
  return (
    <div
      data-scene="cover"
      className="bs-scrub bs-a-rise max-w-2xl space-y-3"
      style={scrub(0, 0.3)}
    >
      {children}
    </div>
  )
}

/**
 * Lines of code per language, product and tests, as a table with bars drawn to scale.
 *
 * Each row is a scene of its own: as it scrolls in, its name slides in, then the product part
 * of its bar fills, then the test part.
 */
export function CodeByLanguage({ code }: { code: BuildStats['code'] }) {
  const largest = Math.max(1, ...code.languages.map((lang) => lang.product + lang.test))
  return (
    <section aria-labelledby="code-title" className="space-y-8">
      <SectionIntro>
        <h2 id="code-title" className="text-3xl sm:text-4xl">
          What was built
        </h2>
        <p className="text-lg text-muted-foreground">
          {formatCount(code.total_lines)} lines of code in {code.languages.length} languages:{' '}
          {formatCount(code.product_lines)} for the product and {formatCount(code.test_lines)} for
          the tests that check it. Blank lines, comments, documentation and generated code are left
          out.
        </p>
      </SectionIntro>

      <p className="flex flex-wrap gap-x-6 gap-y-2 text-sm" aria-hidden="true">
        <span className="inline-flex items-center gap-2">
          <Swatch className="bg-chart-1" /> Product code
        </span>
        <span className="inline-flex items-center gap-2">
          <Swatch className="bg-chart-2" /> Test code
        </span>
      </p>

      {/* No scrolling box around the table: its rows' scenes follow the page's own scroll. */}
      <table className="w-full border-collapse text-left">
        <caption className="sr-only">Lines of code by language, product and test</caption>
        <thead>
          <tr className="border-b text-sm text-muted-foreground">
            <th scope="col" className="py-2 pr-3 font-medium">
              Language
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              Product
            </th>
            <th scope="col" className="py-2 pl-3 text-right font-medium">
              Tests
            </th>
          </tr>
        </thead>
        <tbody>
          {code.languages.map((lang) => (
            <tr key={lang.name} data-scene="cover" className="border-b">
              <th scope="row" className="w-full py-3 pr-3 font-normal">
                <span className="bs-scrub bs-a-slide block font-medium" style={scrub(0, 0.22)}>
                  {lang.name}
                </span>
                <div className="mt-2 flex w-full" aria-hidden="true">
                  <div style={{ flexGrow: lang.product, flexBasis: 0 }} className="min-w-0">
                    <Bar
                      value={lang.product}
                      max={lang.product}
                      className="bg-chart-1"
                      size="h-2"
                      motion={{ from: 0.04, to: 0.28 }}
                    />
                  </div>
                  <div style={{ flexGrow: lang.test, flexBasis: 0 }} className="min-w-0">
                    {lang.test > 0 && (
                      <Bar
                        value={lang.test}
                        max={lang.test}
                        className="bg-chart-2"
                        size="h-2"
                        motion={{ from: 0.2, to: 0.38 }}
                      />
                    )}
                  </div>
                  <div
                    style={{
                      flexGrow: largest - lang.product - lang.test,
                      flexBasis: 0,
                    }}
                  />
                </div>
              </th>
              <td className="px-3 py-3 text-right whitespace-nowrap tabular-nums">
                {formatCount(lang.product)}
              </td>
              <td className="py-3 pl-3 text-right whitespace-nowrap tabular-nums">
                {formatCount(lang.test)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

/**
 * Automated tests per suite, counted by collecting each suite (never by running it).
 *
 * With motion the four suites are cards that stick and stack as the page scrolls, each
 * leaving its number in view above the next; otherwise they are a plain grid.
 */
export function TestsPanel({ tests }: { tests: BuildStats['tests'] }) {
  return (
    <section aria-labelledby="tests-title" className="bs-tests space-y-8">
      <SectionIntro>
        <h2 id="tests-title" className="text-3xl sm:text-4xl">
          How it's tested
        </h2>
        <p className="text-lg text-muted-foreground">
          {formatCount(tests.total)} automated tests in {formatCount(tests.test_files)} test files,
          from the server to the browser to the command-line tool teams install.
        </p>
      </SectionIntro>
      <dl
        className="bs-stack grid gap-px border bg-border sm:grid-cols-2 lg:grid-cols-4"
        style={{ '--n': tests.suites.length } as CSSProperties}
      >
        {tests.suites.map((suite, index) => (
          <div
            key={suite.id}
            data-testid={`suite-${suite.id}`}
            className="bs-stack-card flex flex-col gap-1 bg-background p-5"
            style={{ '--i': index } as CSSProperties}
          >
            <dt className="order-2 font-medium">{suite.name}</dt>
            <dd className="order-1 font-display text-4xl">
              <CountUp value={suite.count} delay={index * 90} />
            </dd>
            <dd className="order-3 text-sm text-muted-foreground">{suite.tool}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
