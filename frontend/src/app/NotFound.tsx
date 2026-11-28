import { Link } from 'react-router'

export function NotFound() {
  return (
    <section>
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="mt-2">
        We could not find that page.{' '}
        <Link to="/" className="underline">
          Go back to the start
        </Link>
        .
      </p>
    </section>
  )
}
