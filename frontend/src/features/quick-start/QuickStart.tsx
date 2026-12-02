import { SectionLink } from '../team-page/layout/SectionLink'
import { quickStart, type QuickStartContent } from './content'

/**
 * The quick-start (E11.S1, TBX-03): one short card per tool, each saying what it is, why your
 * team uses it and what to do now. The words live in `content.ts`, for FaithTech to edit.
 */
export function QuickStart({
  isBuilder,
  isLeader = false,
  unavailable = [],
  content = quickStart,
}: {
  isBuilder: boolean
  isLeader?: boolean
  /** Tools (by id) that aren't switched on for this team right now. */
  unavailable?: readonly string[]
  content?: QuickStartContent
}) {
  return (
    <div className="grid gap-4">
      <p className="max-w-prose">{content.intro}</p>
      <ul className="grid gap-3 md:grid-cols-2 2xl:grid-cols-4" aria-label="Your tools">
        {content.tools.map((tool) => (
          <li key={tool.id} className="grid content-start gap-2 rounded-lg border bg-card p-4">
            <h3 className="type-h4">{tool.name}</h3>
            <dl className="grid gap-2 text-sm text-muted-foreground [&_dt]:text-foreground">
              <div>
                <dt className="sr-only">{content.whatLabel}</dt>
                <dd>{tool.what}</dd>
              </div>
              <div>
                <dt className="inline font-medium">{content.whyLabel}: </dt>
                <dd className="inline">{tool.why}</dd>
              </div>
              <div>
                <dt className="inline font-medium">{content.doNowLabel}: </dt>
                <dd className="inline">
                  {(unavailable.includes(tool.id) ? tool.doNowUnavailable : undefined) ??
                    (isLeader ? tool.doNowLeader : undefined) ??
                    (isBuilder ? tool.doNow : (tool.doNowParticipant ?? tool.doNow))}
                </dd>
              </div>
            </dl>
            {tool.section && <SectionLink to={tool.section} wrapper="text-sm" />}
          </li>
        ))}
      </ul>
      <p className="text-sm text-muted-foreground">{content.closing}</p>
    </div>
  )
}
