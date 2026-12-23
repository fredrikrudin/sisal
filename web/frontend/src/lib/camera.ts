/** Cameras attached to the computer, and the part of a picture that goes on the card. No React here, so that
 *  scripts/check-camera.mjs can test it. */

/** The shape and size of the picture sent to the server, which has the same limits in sisal_web/photos.py. */
export const PHOTO = { ratio: 3 / 4, width: 600, minWidth: 240 }

export type Size = { width: number; height: number }
/** Which part of a picture to use: the middle, from 0 to 1 in each direction, and how much closer than the whole picture. */
export type Frame = { x: number; y: number; zoom: number }
export const WHOLE: Frame = { x: 0.5, y: 0.5, zoom: 1 }

/** The width of the largest 3 × 4 part of a picture. */
const widest = (s: Size) => Math.min(s.width, s.height * PHOTO.ratio)

/** Is there enough in the picture for a sharp card? */
export const largeEnough = (s: Size) => widest(s) >= PHOTO.minWidth

/** How far one can zoom before the picture gets blurred on the card. Never more than 4 times. */
export const maxZoom = (s: Size) => Math.max(1, Math.min(4, widest(s) / PHOTO.minWidth))

/** Moves the frame so that it stays inside the picture. */
export function keepInside(s: Size, f: Frame): Frame {
  const zoom = Math.min(Math.max(f.zoom, 1), maxZoom(s))
  const w = widest(s) / zoom / s.width / 2, h = widest(s) / PHOTO.ratio / zoom / s.height / 2      // half the frame, 0 to 1
  const clamp = (v: number, half: number) => Math.min(Math.max(v, half), 1 - half)
  return { x: clamp(f.x, w), y: clamp(f.y, h), zoom }
}

/** The frame in pixels of the picture. */
export function cut(s: Size, f: Frame) {
  const k = keepInside(s, f)
  const width = widest(s) / k.zoom, height = width / PHOTO.ratio
  return { x: k.x * s.width - width / 2, y: k.y * s.height - height / 2, width, height }
}

/** What went wrong with the camera, and what to do about it. */
export function cameraProblem(e: unknown): string {
  const name = e instanceof Error || (typeof DOMException !== "undefined" && e instanceof DOMException) ? e.name : ""
  return {
    NotAllowedError: "The browser does not allow the camera. Click the camera icon in the address bar, allow it for this page, and try again.",
    NotFoundError: "No camera found. Check that it is plugged in.",
    NotReadableError: "The camera is in use by another program, such as Teams or Zoom. Close that program and try again.",
    AbortError: "The camera did not start. Unplug it, plug it in again, and try again.",
    InsecureContext: "The browser allows the camera only on a secure page (https). Ask whoever runs SISAL to check the address.",
  }[name] ?? "The camera did not start. Check that it is plugged in, and try again."
}

/** Starts a camera: the chosen one, or any when it is not attached any more. The picture is as large as the camera can. */
export async function startCamera(deviceId: string | null): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) throw Object.assign(new Error("no camera API"), { name: "InsecureContext" })
  const size = { width: { ideal: 1920 }, height: { ideal: 1080 } }
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: false, video: deviceId ? { ...size, deviceId: { exact: deviceId } } : size })
  } catch (e) {
    if (!deviceId || !["OverconstrainedError", "NotFoundError"].includes((e as Error).name)) throw e
    return navigator.mediaDevices.getUserMedia({ audio: false, video: size })
  }
}

/** Turns the camera, and its light, off. */
export const stopCamera = (s: MediaStream | null) => s?.getTracks().forEach((t) => t.stop())

const KEY = "sisal.camera"
/** The camera chosen last on this computer. It is the browser's own random id, not personal data. */
export function rememberedCamera(): string | null {
  try { return localStorage.getItem(KEY) } catch { return null }
}
export function rememberCamera(id: string) {
  try { localStorage.setItem(KEY, id) } catch { /* the choice is only a convenience */ }
}
