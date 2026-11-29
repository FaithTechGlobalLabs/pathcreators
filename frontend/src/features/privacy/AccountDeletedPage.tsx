import { Link } from 'react-router'

import { linkClass } from './styles'

/** Where the browser lands after "Delete my account" succeeds. Needs no sign-in. */
export function AccountDeletedPage() {
  return (
    <section className="max-w-xl space-y-4">
      <h1 className="text-2xl">Your account is deleted</h1>
      <p>
        We&apos;ve deleted your account and your personal data, and taken you off your teams. Thank
        you for building with PathCreators.
      </p>
      <p>
        You can sign up again with the same email address at any time. It will be a new account.
      </p>
      <Link to="/" className={linkClass}>
        Back to the start
      </Link>
    </section>
  )
}
