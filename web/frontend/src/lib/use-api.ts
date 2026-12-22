import { useCallback, useEffect, useState } from "react"
import { api } from "./api"

/** Load data from the API when the component appears and when path changes. A null path loads nothing.
 *  The old data stays while new data loads, so compare ids when path depends on what is selected. */
export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const reload = useCallback(async () => {
    if (!path) return
    setLoading(true)
    try {
      setData(await api.get<T>(path))
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [path])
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
