import { Skeleton, SkeletonText } from '../../../components/ui/skeleton'

/**
 * The team page while the team loads: shaped like the page (header, tabs, the next step and the
 * status cards) so nothing jumps. The h1 says what page this is; the loading is said once.
 */
export function TeamPageSkeleton() {
  return (
    <div className="grid gap-6" aria-busy="true">
      <div className="grid gap-3">
        <Skeleton className="h-4 w-40" />
        <h1 className="type-h1 text-foreground">Your team page</h1>
        <p role="status" className="sr-only">
          Loading your team…
        </p>
        <Skeleton className="h-4 w-64" />
      </div>
      <div className="flex gap-2 border-b pb-2">
        {[20, 14, 14, 14, 12].map((w, i) => (
          <Skeleton key={i} className="h-7" style={{ width: `${String(w * 4)}px` }} />
        ))}
      </div>
      <div className="grid gap-3 rounded-xl border bg-card p-6">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-7 w-2/3" />
        <SkeletonText lines={2} className="max-w-xl" />
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="grid gap-3 rounded-lg border bg-card p-4">
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-6 w-32" />
            <Skeleton className="h-4 w-full" />
          </div>
        ))}
      </div>
    </div>
  )
}
