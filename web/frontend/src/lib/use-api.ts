import { useCallback, useEffect, useState } from "react"
import { api } from "./api"

/** Load data from the API when the component appears and when path changes. A null path loads nothing.
 *  With a body it is a POST, for search words that must not be in the address.
 *  The old data stays while new data loads, so compare ids when path depends on what is selected. */
export function useApi<T>(path: string | null, body?: Record<string, string>) {
  const send = body && JSON.stringify(body)          // a new object with the same words is not a new search
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const reload = useCallback(async () => {
    if (!path) return
    setLoading(true)
    try {
      setData(send ? await api.post<T>(path, JSON.parse(send)) : await api.get<T>(path))
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [path, send])
  useEffect(() => {
    void reload()
  }, [reload])
  return { data, error, loading, reload }
}

/** A date as YYYY-MM-DD. */
export const fmtDate = (iso: string) => new Date(iso).toLocaleDateString("sv-SE")
/** A date and time, short Swedish form, in the time zone of the browser. */
export const fmtTime = (iso: string) =>
  new Date(iso).toLocaleString("sv-SE", { dateStyle: "short", timeStyle: "short" })
