/* The vehicle symbols on a driver permit. Drawn for SISAL, so no licence comes with them. One colour, seen from the side
 * and facing left like the vehicles on Swedish road signs, so that they stay readable at 8 mm on a printed card.
 * The same names are in VEHICLES in repo.py and in permit_level in db/driver_permit.sql: a new one goes in all three. */

import type { ReactNode } from "react"

/** A wheel with a hole for the hub. */
const Wheel = ({ x, y = 26, r = 4 }: { x: number; y?: number; r?: number }) =>
  <circle cx={x} cy={y} r={r * 0.68} fill="none" stroke="currentColor" strokeWidth={r * 0.64} />
/** A filled shape. A path inside another one becomes a hole, such as a window. */
const Shape = ({ d }: { d: string }) => <path fill="currentColor" fillRule="evenodd" d={d} />
/** An arm, a mast or a rail. */
const Line = ({ d, w = 2.2 }: { d: string; w?: number }) =>
  <path fill="none" stroke="currentColor" strokeWidth={w} strokeLinejoin="round" d={d} />

/** Every symbol, in the order of the list in Settings. The drawing area is 48 × 32. */
export const VEHICLES: Record<string, { label: string; art: ReactNode }> = {
  car: { label: "Car", art: <>
    <Shape d="M2 24V19C2 16.5 3.5 15 6 14.5L14 13L20 6.5C21 5.5 22.2 5 23.7 5H33C34.5 5 35.6 5.5 36.6 6.6L42 13C45 13.6 46 15 46 17.5V24C46 25.2 45.3 26 44 26H41.5A5.5 5.5 0 0 0 30.5 26H17.5A5.5 5.5 0 0 0 6.5 26H4C2.8 26 2 25.2 2 24ZM18.5 13H26.5V8H24C23.2 8 22.6 8.3 22 8.9ZM29.5 13H38L34.4 8.8C33.9 8.2 33.3 8 32.6 8H29.5Z" />
    <Wheel x={12} /><Wheel x={36} /></> },
  van: { label: "Van", art: <>
    <Shape d="M2 24V17C2 15 3 14 4.5 13.5L6 13L11 5.4C12 3.8 13 3 15 3H43C45 3 46 4 46 6V24C46 25.2 45.3 26 44 26H42.5A5.5 5.5 0 0 0 31.5 26H17.5A5.5 5.5 0 0 0 6.5 26H4C2.8 26 2 25.2 2 24ZM10 13H19V6.5H14.8C14 6.5 13.6 6.8 13.2 7.4Z" />
    <Wheel x={12} /><Wheel x={37} /></> },
  lorry: { label: "Lorry", art: <>
    <Shape d="M1.5 26V15L4.5 7.5C5 6 6 5.5 7.4 5.5H15.5V26A5.5 5.5 0 0 0 4.5 26ZM4.8 14.5H12V8.5H7.9C7.4 8.5 7.1 8.7 6.9 9.2ZM17.5 2H46.5V20.5H17.5ZM17.5 22.2H34A5.5 5.5 0 0 0 32.5 26H17.5ZM42 22.2H46.5V26H43.5A5.5 5.5 0 0 0 42 22.2Z" />
    <Wheel x={10} /><Wheel x={38} /></> },
  bus: { label: "Bus", art: <>
    <Shape d="M2 24V7C2 4.5 3.5 3 6 3H43C45 3 46 4 46 6V26H42.5A5.5 5.5 0 0 0 31.5 26H17.5A5.5 5.5 0 0 0 6.5 26H4C2.8 26 2 25.2 2 24ZM5 7H11.5V15H5ZM14 7H21V15H14ZM23.5 7H30.5V15H23.5ZM33 7H43V15H33Z" />
    <Wheel x={12} /><Wheel x={37} /></> },
  tractor: { label: "Tractor", art: <>
    <Shape d="M4 19V13C4 11.8 4.8 11 6 11H20L21.5 4H20V1.5H39V4H37L37.6 9.3A11.3 11.3 0 0 0 22.9 22H14.5A6.3 6.3 0 0 0 5 20.1ZM24.3 4.3H34.3V6.8C29.8 6.9 26 8.8 23.4 12ZM11 4H13.2V11H11Z" />
    <Wheel x={34} y={20} r={10} /><Wheel x={9} y={25} r={5} /></> },
  forklift: { label: "Forklift truck", art: <>
    <Shape d="M12.5 1.5H15.5V27H12.5ZM1 26.5H12.5V29H1ZM17 26V14H22.5V19.5H29.5L31.5 14.5H42C44.5 14.5 46 16 46 18.5V26H43.5A5.5 5.5 0 0 0 32.5 26H28A5.5 5.5 0 0 0 17 26Z" />
    <Line d="M19 15L21 3.5H36L40 15" /><Line d="M12.5 18H9.5V28" />
    <Wheel x={22.5} /><Wheel x={38} /></> },
  pallet_truck: { label: "Pallet truck", art: <>
    <Shape d="M1 22.5H28V11.5C28 10 29 9 30.5 9H36C37.5 9 38.5 10 38.5 11.5V26H37A4.5 4.5 0 0 0 28.5 26H28V25.5H1Z" />
    <Line d="M36 11L42.5 3.5M39 2.2L46 6.5" w={2.4} />
    <Wheel x={32.8} y={27} r={3.4} /><Wheel x={7} y={28} r={2.4} /></> },
  wheel_loader: { label: "Wheel loader", art: <>
    <Shape d="M21 3H33.5L34.5 12H43C45 12 46 13 46 15V22H44A7.3 7.3 0 0 0 30 22H24A7.3 7.3 0 0 0 17 15.7V13H21ZM24 6H31L31.7 12H24ZM1 28.5H9.5V15L7 14.5C5.5 18 5 21 5 23.5L1 26.5Z" />
    <Line d="M21.5 13.4L8 20" w={2.8} />
    <Wheel x={17} y={24} r={6} /><Wheel x={37} y={24} r={6} /></> },
  excavator: { label: "Excavator", art: <>
    <Shape d="M26 4H36V11.5H44C45.5 11.5 46.5 12.5 46.5 14V20.5H26ZM28.8 6.8H33.2V13H28.8ZM22 22.5H43.5A3.75 3.75 0 0 1 43.5 30H22A3.75 3.75 0 0 1 22 22.5ZM23 25H42.5V27.5H23ZM3 14L8.5 15.5C9.8 19 8.5 22.5 5 24.5L1 21.5C3 20 3.8 17.5 3 14Z" />
    <Line d="M27 17.5L16 4L6 15.5" w={3.2} /></> },
  mobile_crane: { label: "Mobile crane", art: <>
    <Shape d="M1.5 26V18L4 12H13V19.5H46.5V26H44A4.9 4.9 0 0 0 34.3 25A4.9 4.9 0 0 0 24.6 26H13.9A4.9 4.9 0 0 0 4.1 26ZM4.8 18H10V14.5H6.1ZM27 12.5H42V18H27Z" />
    <Line d="M37 14.2L7 2.6" w={3.4} /><Line d="M6.5 2V9.5" w={1.5} />
    <Wheel x={9} r={3.7} /><Wheel x={29.5} r={3.7} /><Wheel x={39.2} r={3.7} /></> },
  telehandler: { label: "Telehandler", art: <>
    <Shape d="M9 23V18H19V9H31V17H44C45.5 17 46 17.6 46 19V24H44.2A6.3 6.3 0 0 0 31.8 24H22.2A6.3 6.3 0 0 0 9.8 23ZM21.8 13H28V18H21.8Z" />
    <Line d="M43 17.5L8 3.5" w={3.6} /><Line d="M7.5 1.5V10.5H0.5" w={2} />
    <Wheel x={16} y={25} r={5} /><Wheel x={38} y={25} r={5} /></> },
  lift: { label: "Lift platform", art: <>
    <Shape d="M6 10.5H42V13H6ZM7 22.5H41V26.5H38A4.3 4.3 0 0 0 30 26.5H18A4.3 4.3 0 0 0 10 26.5H7Z" />
    <Line d="M7 10.5V2.5H41V10.5M18.3 2.5V10.5M29.7 2.5V10.5M7 6.5H41" w={1.6} />
    <Line d="M10 13L38 22.5M38 13L10 22.5" w={2.4} />
    <Wheel x={14} y={27.2} r={3.3} /><Wheel x={34} y={27.2} r={3.3} /></> },
}

/** One symbol in the colour of the text around it, or nothing for a level without a symbol. */
export function VehicleSymbol({ vehicle, width }: { vehicle?: string; width: number }) {
  const v = VEHICLES[vehicle ?? ""]
  if (!v) return null
  return <svg role="img" aria-label={v.label} viewBox="0 0 48 32"
    style={{ display: "block", flex: "none", width, height: (width * 2) / 3 }}>{v.art}</svg>
}
