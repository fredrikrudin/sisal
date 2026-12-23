// Tests src/lib/timetable.ts: the rows of a day in the issuing schedule. Run: npm run test:timetable
// (Node 22.18+ reads the TypeScript file directly; it has types only, no other TS features.)
import assert from "node:assert/strict"
import { dayRows, daysBetween, isFree, isOver, weekdaysFrom, weekNumber, weekOf } from "../src/lib/timetable.ts"

const hours = { opens: "08:00", closes: "10:00", breaks: [{ kind: "break", start: "09:00", end: "09:15" }] }
const text = (bookings, minutes) => dayRows(hours, bookings, minutes).map((r) => `${r.start} ${r.is}`).join(", ")

assert.equal(text([], 15), "08:00 free, 08:15 free, 08:30 free, 08:45 free, 09:00 break, 09:15 free, 09:30 free, 09:45 free")
// Free times start again after a booking, and a gap that is too short is left out
assert.equal(text([{ start: "08:10", minutes: 5 }], 15), "08:10 booked, 08:15 free, 08:30 free, 08:45 free, 09:00 break, 09:15 free, 09:30 free, 09:45 free")
assert.equal(text([{ start: "08:10", minutes: 5 }], 10).slice(0, 46), "08:00 free, 08:10 booked, 08:15 free, 08:25 fr")
for (const minutes of [5, 10, 15]) {
  const booked = [{ start: "08:20", minutes: 10 }, { start: "09:40", minutes: 15 }], rows = dayRows(hours, booked, minutes)
  assert.ok(rows.every((r, i) => !i || rows[i - 1].end <= r.start))
  for (const r of rows.filter((r) => r.is === "free")) assert.ok(isFree(hours, booked, r.start, minutes), r.start)
}

assert.ok(isFree(hours, [{ start: "08:20", minutes: 10 }], "08:30", 15))
for (const [start, minutes] of [["07:55", 10], ["08:15", 10], ["08:55", 10], ["09:10", 5], ["09:50", 15]]) assert.ok(!isFree(hours, [{ start: "08:20", minutes: 10 }], start, minutes), start)

assert.deepEqual(daysBetween("2026-12-28", "2027-01-05", [1, 2, 5]), ["2026-12-28", "2026-12-29", "2027-01-01", "2027-01-04", "2027-01-05"])

// Weeks. The same cases are in tests/test_schedule.py
assert.equal(weekOf("2027-01-03", "monday"), "2026-12-28")
assert.equal(weekOf("2027-01-03", "sunday"), "2027-01-03")
assert.deepEqual(weekdaysFrom("monday"), [1, 2, 3, 4, 5, 6, 0])
for (const [day, first, n] of [["2026-12-23", "monday", 52], ["2027-01-03", "monday", 53], ["2027-01-04", "monday", 1], ["2024-12-30", "monday", 1], ["2023-01-01", "monday", 52],
  ["2027-01-03", "sunday", 1], ["2027-01-02", "sunday", 52], ["2027-01-02", "saturday", 1]]) assert.equal(weekNumber(day, first), n, `${day} ${first}`)

assert.ok(isOver("2020-01-01", "10:00") && !isOver("2999-01-01", "10:00"))
console.log("timetable: ok")
