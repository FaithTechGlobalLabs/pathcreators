import { SectionLink } from '../team-page/layout/SectionLink'
import { quickStart, type QuickStartContent } from './content'

/**
 * The quick-start (E11.S1, TBX-03): one short card per tool, each saying what it is, why your
 * team uses it and what to do now. The words live in `content.ts`, for FaithTech to edit.
 */
export function QuickStart({
  isBuilder,
  isLeader = false,
  content = quickStart,
}: {
  isBuilder: boolean
  isLeader?: boolean
  content?: QuickStartContent
}) {
  return (
    <div className="space-y-4">
      <p>{content.intro}</p>
      <ul className="grid gap-4 md:grid-cols-2" aria-label="Your tools">
        {content.tools.map((tool) => (
          <li key={tool.id} className="space-y-2 rounded-lg border bg-card p-4">
            <h3 className="font-semibold">{tool.name}</h3>
            <dl className="space-y-2 text-sm">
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
                  {(isLeader ? tool.doNowLeader : undefined) ??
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
