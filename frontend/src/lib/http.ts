/** Small fetch wrapper: JSON in, JSON out, and an error that says what failed. */

export class HttpError extends Error {
  readonly status: number

  constructor(status: number, url: string) {
    super(`Request to ${url} failed with status ${status}`)
    this.name = 'HttpError'
    this.status = status
  }
}

export async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  headers.set('Accept', 'application/json')
  const response = await fetch(url, { ...init, headers })
  if (!response.ok) {
    throw new HttpError(response.status, url)
  }
  return (await response.json()) as T
}
