import { Link } from 'react-router'

import { Breadcrumbs } from '../../components/ui/breadcrumbs'
import { PageHeader } from '../../components/ui/page-header'
import { focusRing } from '../../components/ui/styles'
import { cn } from '../../components/cn'

const link = cn('rounded-sm text-foreground underline underline-offset-4', focusRing)

/**
 * /privacy: how PathCreators handles your data, in plain words, from what the app does
 * (backend/src/pathcreators/privacy/README.md, CRT-09). The keep periods are the defaults until
 * FaithTech sets its own (launch checklist L-8.4); FaithTech's own privacy notice goes here
 * when it exists.
 */
export function PrivacyPage() {
  return (
    <article className="mx-auto max-w-content">
      <PageHeader
        breadcrumbs={<Breadcrumbs items={[{ label: 'Home', to: '/' }, { label: 'Privacy' }]} />}
        title="Your data in PathCreators"
        description="What we keep about you, for how long, and how to take it with you or delete it."
      />
      <div className="grid max-w-prose gap-8 text-[0.9375rem] leading-7 text-muted-foreground">
        <section className="grid gap-2" aria-labelledby="privacy-what">
          <h2 id="privacy-what" className="type-h2 text-foreground">
            What we keep
          </h2>
          <p>
            Your name and email address, the teams you are on, and your intake answers: your
            experience, your laptop, your GitHub username if you build, and any support needs you
            choose to share. Organisers use them to prepare the event and give your team access to
            its repository.
          </p>
          <p>
            When you use Claude Code through PathCreators, we count how much your team uses, to keep
            within its AI budget. Creator, the tool on your laptop, records only when a session
            started and stopped and its version, never your prompts or your code.
          </p>
        </section>
        <section className="grid gap-2" aria-labelledby="privacy-how-long">
          <h2 id="privacy-how-long" className="type-h2 text-foreground">
            How long we keep it
          </h2>
          <p>
            Support needs are deleted when the event ends. The rest of your intake is deleted 30
            days after the event ends. Your team’s app, database and repository are kept for a short
            time after the event so your team can take them with them; the event’s organisers can
            tell you the dates.
          </p>
        </section>
        <section className="grid gap-2" aria-labelledby="privacy-yours">
          <h2 id="privacy-yours" className="type-h2 text-foreground">
            Download or delete your data
          </h2>
          <p>
            Signed in, go to{' '}
            <Link to="/account" className={link}>
              your account
            </Link>
            . You can download everything we hold about you, or delete your account.
          </p>
        </section>
      </div>
    </article>
  )
}
