// All calls go to the same origin. The session cookie is HttpOnly, so scripts can never read it.
// Every change carries the CSRF token in a header; the server also checks Origin.

let csrf: string | null = null
/** Remember the CSRF token. Call it with every answer that carries a new one. */
export function setCsrf(token: string | null | undefined) {
  csrf = token ?? null
}

let site: string | null = null
/** The site that the admin has chosen in the header. Sent with every call, and the server narrows its answers to it. */
export function setSiteHeader(name: string | null) {
  site = name
}

/** A failed call. The message comes from the server and can be shown to the user. */
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type Listener = () => void
const unauthorised = new Set<Listener>()
/** Run fn when a call answers 401, which means the session has ended. Returns a function that stops it. */
export function onUnauthorised(fn: Listener) {
  unauthorised.add(fn)
  return () => { unauthorised.delete(fn) }
}

/** One JSON call. Throws ApiError when the answer is not 2xx. */
async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" }
  if (body !== undefined) headers["Content-Type"] = "application/json"
  if (method !== "GET" && csrf) headers["X-CSRF-Token"] = csrf
  if (site) headers["X-Sisal-Site"] = encodeURIComponent(site)      // names may hold å, ä and ö, which a header may not
  const res = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/api/auth/")) unauthorised.forEach((fn) => fn())
    throw new ApiError(res.status, typeof data.detail === "string" ? data.detail : "Something went wrong")
  }
  return data as T
}

/** Use these for every call, so the CSRF header and the 401 handling are always there. */
export const api = {
  get: <T,>(path: string) => call<T>("GET", path),
  post: <T,>(path: string, body: unknown = {}) => call<T>("POST", path, body),
  del: <T,>(path: string) => call<T>("DELETE", path),
}
