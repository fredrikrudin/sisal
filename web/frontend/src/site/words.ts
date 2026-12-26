/** What the codes from the site's database mean, in words. */

/** Each answer of check_card(). An unknown one is shown as it is, and is never "Opened". */
const ANSWERS: Record<string, string> = {
  allow: "Opened", not_genuine: "Card not genuine", card_blocked: "Card stopped here", card_not_valid: "Card not in use", card_expired: "Card expired",
  blocked: "Person stopped here", no_right: "No access", data_too_old: "Offline too long", more_factors: "PIN or biometrics needed", clock_wrong: "Clock is wrong",
}
export const doorAnswer = (result: string) => ANSWERS[result] ?? result

/** Hours in words: 0.5 is "30 minutes". */
export function hours(h: number) {
  if (h < 1) return `${Math.round(h * 60)} minutes`
  return `${Number(h.toFixed(1))} ${h === 1 ? "hour" : "hours"}`
}
