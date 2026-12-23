/** USB scanners in keyboard mode (HID): they type what they read, very fast, and then press Enter.
 *  This file finds a scan among ordinary typing, reads it, and explains a wrongly set scanner.
 *  No React here, so that scripts/check-scanner.mjs can test it with Node. */

/** What a scanner typed in one go. */
export type Burst = {
  text: string
  end: "Enter" | "Tab" | "none"          // the key after the text; "none" = the scanner stopped without one
  keypad: boolean                        // characters came as Alt + digits on the numeric keypad
}

/** A code SISAL knows: the QR code on a card, or the ticket in a guest's e-mail. */
export type Code = { kind: "card" | "ticket"; ref: string }

/** The back of a Swedish driving licence: a Data Matrix with only the personnummer or samordningsnummer, without a hyphen
 *  (TSFS 2012:60, 7 §). Ten digits on the licences seen so far; twelve are accepted too. */
export const readLicence = (text: string) => /^\s*((?:\d{2})?\d{10})\s*$/.exec(text)?.[1] ?? null

/** The code on an ID document: a driving licence, or both machine-readable lines of a passport without a break. */
export type IdScan = { kind: "driving_licence" | "passport"; code: string }

/** Another keyboard layout changes the filler "<" (US to Swedish gives ";"), so every other sign counts as one.
 *  Neither line has any other sign in it (ICAO Doc 9303 part 4). */
const passportText = (text: string) => text.trim().toUpperCase().replace(/[^0-9A-Z]/g, "<")
const FIRST_LINE = /^P[A-Z<]{4}[A-Z<]*<<[A-Z<]*$/
const SECOND_LINE = /^[A-Z0-9<]{9}\d[A-Z<]{3}[0-9<]{6}\d[A-Z<]\d{7}[A-Z0-9<]{14}[0-9<]\d$/
const isFirstLine = (t: string) => t.length === 44 && FIRST_LINE.test(t)

/** The two lines under the photo in a passport, 88 characters. passport.py on the server checks what they say. */
export function readPassport(text: string): string | null {
  const t = passportText(text)
  return t.length === 88 && isFirstLine(t.slice(0, 44)) ? t : null
}

/** A passport that was not read in full: one line, or a line and a piece. It must not stay in a field either. */
export function isPassportPart(text: string) {
  const t = passportText(text)
  return t.length >= 40 && t.length < 100 && (FIRST_LINE.test(t.slice(0, 40)) || SECOND_LINE.test(t.slice(0, 44)))
}

/** The longest pause between two keys from a scanner, in milliseconds. Nobody types a whole code this fast. */
const GAP = 100
/** How long to wait for Enter before the scan counts as finished without it. */
const IDLE = 150

/** Reads a code. The signs between the parts may be wrong, because a scanner set to another keyboard layout than the
 *  computer changes them (US to Swedish turns "/" into "-"). Letters and digits must be right. That is safe:
 *  a card code is 96 random bits, and the server looks it up. */
export function readCode(text: string): Code | null {
  const t = text.trim()
  const card = /(?:^|scan[^0-9A-Za-z]{1,3})([0-9A-F]{24})$/i.exec(t)
  if (card) return { kind: "card", ref: card[1].toUpperCase() }
  const ticket = /^([2-9A-HJKMNP-TV-Z]{4})[^0-9A-Za-z]([2-9A-HJKMNP-TV-Z]{4})$/i.exec(t)      // new_ticket_code()
  return ticket ? { kind: "ticket", ref: `${ticket[1]}-${ticket[2]}`.toUpperCase() } : null
}

/** A field as it was before a scan was typed into it. caret is empty for fields without one, such as a date. */
type Field = { el: HTMLInputElement | HTMLTextAreaElement; value: string; caret: number | null }

/** Puts the field back, so that React notices it too. */
function restore(field: Field) {
  if (field.el.value === field.value) return
  const proto = field.el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(field.el, field.value)
  field.el.dispatchEvent(new Event("input", { bubbles: true }))
  if (field.caret !== null) field.el.setSelectionRange(field.caret, field.caret)
}

/** Calls onBurst for every fast run of keys, wherever the focus is. A passport can come as two lines with Enter after
 *  each; they are one run. When it answers true, the run was a scan: its Enter
 *  is stopped, so it presses no button and sends no form, and its text is taken out of the field it landed in.
 *  Returns a function that stops listening. */
export function listenForScans(onBurst: (b: Burst) => boolean) {
  let text = "", keypad = false, last = 0, fields: Field[] = []       // more than one when the focus moves during a scan
  let timer: ReturnType<typeof setTimeout> | undefined

  function reset() {
    clearTimeout(timer)
    text = ""; keypad = false; fields = []
  }
  function finish(end: Burst["end"], e?: KeyboardEvent) {
    const burst = { text, end, keypad }, was = fields
    reset()
    if (!onBurst(burst)) return
    e?.preventDefault()
    e?.stopImmediatePropagation()
    was.forEach(restore)
  }
  function onKey(e: KeyboardEvent) {
    if (e.repeat || e.isComposing) return
    const inTime = e.timeStamp - last <= GAP
    last = e.timeStamp                                       // Shift counts too: a scanner sends it as its own key
    if (["Shift", "Control", "Alt", "AltGraph", "CapsLock", "NumLock"].includes(e.key)) return
    if (!inTime) reset()
    const onKeypad = e.altKey && /^Numpad\d$/.test(e.code)
    if (onKeypad) keypad = true
    else if ((e.key === "Enter" || e.key === "Tab") && !e.ctrlKey && !e.altKey && !e.metaKey) {
      if (isFirstLine(passportText(text))) {
        e.preventDefault()
        e.stopImmediatePropagation()
        clearTimeout(timer)
        timer = setTimeout(() => finish("none"), IDLE)
      } else if (text || keypad) finish(e.key, e)
      return
    } else if ((e.key.length !== 1 && e.key !== "Dead") || ((e.ctrlKey || e.altKey) && !e.getModifierState("AltGraph")) || e.metaKey) return reset()
    const el = document.activeElement
    if ((el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) && !fields.some((f) => f.el === el))
      fields.push({ el, value: el.value, caret: el.selectionStart })
    if (!onKeypad) text += e.key === "Dead" ? "\ufffd" : e.key
    clearTimeout(timer)
    timer = setTimeout(() => finish("none"), IDLE)
  }
  window.addEventListener("keydown", onKey, true)            // before any other handler on the page
  return () => { reset(); window.removeEventListener("keydown", onKey, true) }
}

/** The outcome of the scanner test. "works" = cards can be scanned although a setting should be changed. */
export type Diagnosis = { level: "pass" | "works" | "fail"; title: string; todo: string }

/** Does it look like the test code, also when some signs or letters arrived wrong? A passport can belong to a Mr Test. */
export const isTestCode = (t: string) => /sis.l.test/i.test(t)
const plain = (t: string) => t.replace(/[^0-9A-Za-z]/g, "")
const swapCase = (t: string) => [...t].map((c) => (c === c.toLowerCase() ? c.toUpperCase() : c.toLowerCase())).join("")

/** Compares what arrived with what the test code says, and names the setting to change. */
export function diagnose(expected: string, b: Burst): Diagnosis {
  if (b.keypad) return { level: "fail", title: "The scanner types with the numeric keypad", todo: "Turn off keypad emulation (Zebra) or numeric keypad mode (Honeywell)." }
  if (b.text === expected) {
    if (b.end === "Enter") return { level: "pass", title: "The scanner is set up correctly", todo: "" }
    return { level: "works", title: b.end === "Tab" ? "The scanner presses Tab after the code, not Enter" : "The scanner does not press Enter after the code",
      todo: "Add an Enter key (Zebra) or a CR suffix (Honeywell)." }
  }
  if (swapCase(b.text) === expected) return { level: "works", title: "Capital and small letters are swapped", todo: "Turn off Caps Lock on the computer." }
  if (b.text.includes(expected)) return { level: "fail", title: "The scanner adds extra characters", todo: "Remove the prefix, the code ID and any suffix other than Enter." }
  if (b.text.length >= 3 && expected.includes(b.text)) return { level: "fail", title: "Only a part of the code arrived", todo: "Scan again. If it keeps happening, set a longer delay between keystrokes in the scanner." }
  if (plain(b.text).toLowerCase() === plain(expected).toLowerCase())
    return { level: "works", title: "The scanner and the computer have different keyboard layouts", todo: "Set the scanner's keyboard country to the computer's layout, for example Swedish." }
  if (!isTestCode(b.text)) return { level: "fail", title: "That was another code", todo: "Scan the test code on this page." }
  return { level: "fail", title: "Letters or digits arrive wrong", todo: "Set the scanner's keyboard country to the computer's layout, for example Swedish." }
}
