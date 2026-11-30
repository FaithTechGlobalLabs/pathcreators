import { Bar } from './Bar'
import { formatCount, type BuildStats } from './data'

function Swatch({ className }: { className: string }) {
  return <span aria-hidden="true" className={`inline-block size-3 ${className}`} />
}

/** Lines of code per language, product and tests, as a table with bars drawn to scale. */
export function CodeByLanguage({ code }: { code: BuildStats['code'] }) {
  const largest = Math.max(1, ...code.languages.map((lang) => lang.product + lang.test))
  return (
    <section aria-labelledby="code-title" className="space-y-8">
      <div className="max-w-2xl space-y-3">
        <h2 id="code-title" className="text-3xl sm:text-4xl">
          What was built
        </h2>
        <p className="text-lg text-muted-foreground">
          {formatCount(code.total_lines)} lines of code in {code.languages.length} languages:{' '}
          {formatCount(code.product_lines)} for the product and {formatCount(code.test_lines)} for
          the tests that check it. Blank lines, comments, documentation and generated code are left
          out.
        </p>
      </div>

      <p className="flex flex-wrap gap-x-6 gap-y-2 text-sm" aria-hidden="true">
        <span className="inline-flex items-center gap-2">
          <Swatch className="bg-chart-1" /> Product code
        </span>
        <span className="inline-flex items-center gap-2">
          <Swatch className="bg-chart-2" /> Test code
        </span>
      </p>

      <div className="overflow-x-auto">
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
            {code.languages.map((lang, index) => (
              <tr key={lang.name} className="border-b">
                <th scope="row" className="w-full py-3 pr-3 font-normal">
                  <span className="block font-medium">{lang.name}</span>
                  <div className="mt-2 flex w-full" aria-hidden="true">
                    <div style={{ flexGrow: lang.product, flexBasis: 0 }} className="min-w-0">
                      <Bar
                        value={lang.product}
                        max={lang.product}
                        className="bg-chart-1"
                        size="h-2"
                        delay={index * 40}
                      />
                    </div>
                    <div style={{ flexGrow: lang.test, flexBasis: 0 }} className="min-w-0">
                      {lang.test > 0 && (
                        <Bar
                          value={lang.test}
                          max={lang.test}
                          className="bg-chart-2"
                          size="h-2"
                          delay={index * 40}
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
      </div>
    </section>
  )
}

/** Automated tests per suite, counted by collecting each suite (never by running it). */
export function TestsPanel({ tests }: { tests: BuildStats['tests'] }) {
  return (
    <section aria-labelledby="tests-title" className="space-y-8">
      <div className="max-w-2xl space-y-3">
        <h2 id="tests-title" className="text-3xl sm:text-4xl">
          How it's tested
        </h2>
        <p className="text-lg text-muted-foreground">
          {formatCount(tests.total)} automated tests in {formatCount(tests.test_files)} test files,
          from the server to the browser to the command-line tool teams install.
        </p>
      </div>
      <dl className="grid gap-px border bg-border sm:grid-cols-2 lg:grid-cols-4">
        {tests.suites.map((suite) => (
          <div
            key={suite.id}
            data-testid={`suite-${suite.id}`}
            className="flex flex-col gap-1 bg-background p-5"
          >
            <dt className="order-2 font-medium">{suite.name}</dt>
            <dd className="order-1 font-display text-4xl">{formatCount(suite.count)}</dd>
            <dd className="order-3 text-sm text-muted-foreground">{suite.tool}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
