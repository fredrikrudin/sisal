/** Tests the framing of the picture for the card, and what is said when a camera fails (src/lib/camera.ts).
 *  Run with: npm run test:camera */
import { cameraProblem, cut, keepInside, largeEnough, maxZoom, WHOLE } from "../src/lib/camera.ts"

let failed = 0
function same(what, got, want) {
  if (JSON.stringify(got) !== JSON.stringify(want)) { failed++; console.error(`FAILED ${what}: got ${JSON.stringify(got)}, expected ${JSON.stringify(want)}`) }
}
const hd = { width: 1920, height: 1080 }, vga = { width: 640, height: 480 }, tall = { width: 1000, height: 3000 }
same("a wide camera picture gives its middle", cut(hd, WHOLE), { x: 555, y: 0, width: 810, height: 1080 })
same("a tall file gives its middle", cut(tall, WHOLE), { x: 0, y: 1000 - 1000 / 6, width: 1000, height: 4000 / 3 })
same("the frame stops at the left edge", cut(hd, { x: 0, y: 0, zoom: 1 }), { x: 0, y: 0, width: 810, height: 1080 })
same("the frame stops at the right edge", cut(hd, { x: 1, y: 1, zoom: 2 }), { x: 1515, y: 540, width: 405, height: 540 })
same("zoom stops before the picture is blurred", maxZoom(vga), 1.5)
same("zoom is never more than 4", maxZoom({ width: 8000, height: 8000 }), 4)
same("a zoom that is too large is made smaller", keepInside(vga, { x: 0.5, y: 0.5, zoom: 9 }).zoom, 1.5)
same("an old webcam is good enough", largeEnough(vga), true)
same("a thumbnail is too small", largeEnough({ width: 300, height: 200 }), false)
const err = (name) => cameraProblem(Object.assign(new Error("x"), { name }))
same("a refused camera says how to allow it", /address bar/.test(err("NotAllowedError")), true)
same("a busy camera names the likely program", /Teams/.test(err("NotReadableError")), true)
same("an unknown error still says something", err("Strange").length > 20, true)
if (failed) process.exit(1)
console.log("Camera tests passed")
