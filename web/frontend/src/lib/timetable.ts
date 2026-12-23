/** The rows of one day in the issuing schedule: booked people, breaks, and the times that are free. */

export type Break = { kind: "break" | "lunch"; start: string; end: string }
type Booked = { start: string; minutes: number }
export type Row<B> = { start: string; end: string } & ({ is: "free" } | { is: "booked"; booking: B } | { is: Break["kind"] })

/** Minutes since midnight. */
export const toMinutes = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))
/** And back, as HH:MM. */
export const toTime = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`

/** The day in order. Free times are `minutes` long and start where the row before ends. A gap that is too short is left out, so
 *  5 minutes can show a time that 15 does not. The server checks every booking again (schedule.py). */
export function dayRows<B extends Booked>(hours: { opens: string; closes: string; breaks: Break[] }, bookings: B[], minutes: number): Row<B>[] {
  const taken: Row<B>[] = [
    ...hours.breaks.map((b) => ({ start: b.start, end: b.end, is: b.kind })),
    ...bookings.map((b) => ({ start: b.start, end: toTime(toMinutes(b.start) + b.minutes), is: "booked" as const, booking: b })),
  ].sort((a, b) => toMinutes(a.start) - toMinutes(b.start))
  const rows: Row<B>[] = []
  let at = toMinutes(hours.opens)
  const fill = (until: number) => {
    for (; at + minutes <= until; at += minutes) rows.push({ start: toTime(at), end: toTime(at + minutes), is: "free" })
  }
  for (const t of taken) {
    fill(toMinutes(t.start))
    rows.push(t)
    at = toMinutes(t.end)
  }
  fill(toMinutes(hours.closes))
  return rows
}

/** Is the desk open all that time, with no break and nobody else in it? */
export function isFree(hours: { opens: string; closes: string; breaks: Break[] }, bookings: Booked[], start: string, minutes: number): boolean {
  const a = toMinutes(start), z = a + minutes
  const clear = (from: number, to: number) => z <= from || to <= a
  return toMinutes(hours.opens) <= a && z <= toMinutes(hours.closes) && hours.breaks.every((b) => clear(toMinutes(b.start), toMinutes(b.end)))
    && bookings.every((b) => clear(toMinutes(b.start), toMinutes(b.start) + b.minutes))
}

/** Every day from the first to the last that is one of the weekdays (0 = Sunday), as YYYY-MM-DD. At most a year is looked at. */
export function daysBetween(first: string, last: string, weekdays: number[]): string[] {
  const out: string[] = []
  const d = new Date(first + "T00:00:00Z"), end = new Date(last + "T00:00:00Z")
  for (let i = 0; d <= end && i < 370; i++, d.setUTCDate(d.getUTCDate() + 1))
    if (weekdays.includes(d.getUTCDay())) out.push(d.toISOString().slice(0, 10))
  return out
}

/** The first day of the week, chosen by an admin under Security policy. */
export type WeekStart = "monday" | "saturday" | "sunday"
const START: Record<WeekStart, number> = { monday: 1, saturday: 6, sunday: 0 }

/** The seven weekdays (0 = Sunday) in the order of the week. */
export const weekdaysFrom = (first: WeekStart) => [0, 1, 2, 3, 4, 5, 6].map((n) => (START[first] + n) % 7)

/** The day a number of days later, or earlier. */
export function addDays(day: string, n: number): string {
  const d = new Date(day + "T00:00:00Z")
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

/** The first day of the week that the day is in. */
export const weekOf = (day: string, first: WeekStart) => addDays(day, -((new Date(day + "T00:00:00Z").getUTCDay() - START[first] + 7) % 7))

/** The number of the week. Week 1 is the first with at least four days in the new year, so the fourth day of a week decides which
 *  year it belongs to. From Monday this is the Swedish number (ISO 8601). week_number() in schedule.py has the same rule. */
export function weekNumber(day: string, first: WeekStart): number {
  const fourth = addDays(weekOf(day, first), 3)
  return Math.floor((Date.parse(fourth) - Date.parse(fourth.slice(0, 4) + "-01-01")) / 86400000 / 7) + 1
}

/** Has the time ended, by the clock at the desk? */
export function isOver(day: string, end: string): boolean {
  const here = new Date().toLocaleString("sv-SE", { timeZone: "Europe/Stockholm" })       // YYYY-MM-DD HH:MM:SS
  return `${day} ${end}` <= here.slice(0, 16)
}
