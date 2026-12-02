import { useSession } from '../../app/auth/session'
import { Skeleton } from '../../components/ui/skeleton'
import { Dashboard } from './Dashboard'
import { Landing } from './Landing'

/** `/`: a landing page for visitors, a dashboard for signed-in people. */
export function HomePage() {
  const session = useSession()
  if (session.isPending) {
    return (
      <div
        aria-busy="true"
        className="mx-auto grid w-full max-w-page gap-6 px-4 py-16 sm:px-(--page-padding)"
      >
        <span className="sr-only" role="status">
          Loading
        </span>
        <Skeleton className="h-12 w-2/3" />
        <Skeleton className="h-5 w-1/2" />
        <Skeleton className="h-40" />
      </div>
    )
  }
  const user = session.data?.user
  return user ? <Dashboard user={user} /> : <Landing />
}
