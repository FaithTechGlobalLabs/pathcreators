import { CircleCheckIcon } from 'lucide-react'
import { Link } from 'react-router'

import { Button } from '../../components/ui/button'
import { AuthHeading, AuthLayout } from '../auth/AuthLayout'

/** Where the browser lands after "Delete my account" succeeds: an end screen. Needs no sign-in. */
export function AccountDeletedPage() {
  return (
    <AuthLayout>
      <AuthHeading icon={<CircleCheckIcon />} title="Your account is deleted" />
      <div className="grid gap-3 text-[0.9375rem] leading-6 text-muted-foreground">
        <p>
          We&apos;ve deleted your account and your personal data, and taken you off your teams.
          Thank you for building with PathCreators.
        </p>
        <p>
          You can sign up again with the same email address at any time. It will be a new account.
        </p>
      </div>
      <Button asChild size="lg" className="w-full">
        <Link to="/">Back to the start</Link>
      </Button>
    </AuthLayout>
  )
}
