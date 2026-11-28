import { Link } from 'react-router'

import { cn } from '../components/cn'
import { focusRing } from '../components/ui/styles'

export function NotFound() {
  return (
    <section className="space-y-2">
      <h1 className="text-2xl">Page not found</h1>
      <p>
        We could not find that page.{' '}
        <Link to="/" className={cn('rounded-sm text-link underline underline-offset-4', focusRing)}>
          Go back to the start
        </Link>
        .
      </p>
    </section>
  )
}
