/** The picture for the card: take it with a camera on this computer or import a file, frame it, and say OK or take a new one.
 *  Then choose between it and the stored picture, and let someone else approve it. */

import { useCallback, useEffect, useRef, useState } from "react"
import { Camera, Check, ImageUp, RefreshCw, X } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api } from "@/lib/api"
import { cameraProblem, cut, keepInside, largeEnough, maxZoom, PHOTO, rememberCamera, rememberedCamera, startCamera, stopCamera, WHOLE, type Frame } from "@/lib/camera"
import { fmtDate, useApi } from "@/lib/use-api"
import { ErrorNote, Section } from "@/shared/bits"

/** A picture from _photo() in views/admin.py. may_review only decides which buttons show; the server checks again. */
export type Photo = { id: number; status: "new" | "approved"; source: "camera" | "import"; taken_at: string; taken_by: string | null; may_review: boolean }
type FullPhoto = Photo & { image: string }
type PersonPhotos = { stored: FullPhoto | null; pending: FullPhoto | null; may_take: boolean }

const TOO_SMALL = "The picture is too small for a card. Use one that is at least 240 × 320 pixels."
/** When a picture was taken, and by whom when that is known. */
const takenText = (p: Photo) => `${p.source === "camera" ? "Taken" : "Imported"} ${fmtDate(p.taken_at)}${p.taken_by ? ` by ${p.taken_by}` : ""}`

/** One picture in the shape it has on the card, with a text below. */
function Picture({ src, alt, caption, small }: { src: string | null; alt: string; caption?: string; small?: boolean }) {
  const size = small ? "h-[96px] w-[72px] shrink-0" : "h-[160px] w-[120px] shrink-0"
  return (
    <figure className="grid shrink-0 justify-items-center gap-1">
      {src ? <img src={src} alt={alt} className={`${size} rounded object-cover`} />
        : <div className={`${size} bg-muted text-muted-foreground flex items-center justify-center rounded p-1 text-center text-xs`}>No picture</div>}
      {caption && <figcaption className="text-muted-foreground text-xs">{caption}</figcaption>}
    </figure>
  )
}

/** The live picture from the camera. onTake gets one still, in full size. The camera is on only while this is on the page. */
function LiveCamera({ onTake }: { onTake: (still: HTMLCanvasElement) => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const [cameras, setCameras] = useState<MediaDeviceInfo[]>([])
  const [wanted, setWanted] = useState(rememberedCamera)
  const [current, setCurrent] = useState("")
  const [state, setState] = useState<"starting" | "on" | "failed">("starting")
  const [problem, setProblem] = useState("")
  const [attempt, setAttempt] = useState(0)
  const failed = state === "failed"

  useEffect(() => {
    let gone = false, stream: MediaStream | null = null
    const fail = (text: string) => { if (!gone) { setProblem(text); setState("failed") } }
    startCamera(wanted).then(async (s) => {
      if (gone) return stopCamera(s)
      stream = s
      const track = s.getVideoTracks()[0]
      track.onended = () => fail("The camera stopped. Check that it is plugged in, and try again.")
      if (video.current) video.current.srcObject = s
      const list = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput")    // names show only once allowed
      if (!gone) { setCameras(list); setCurrent(track.getSettings().deviceId ?? "") }
    }).catch((e) => fail(cameraProblem(e)))
    return () => { gone = true; stopCamera(stream) }
  }, [wanted, attempt])

  const again = useCallback(() => { setState("starting"); setAttempt((n) => n + 1) }, [])
  useEffect(() => {              // a camera was plugged in or out
    const changed = () => {
      if (failed) again()
      else void navigator.mediaDevices.enumerateDevices().then((l) => setCameras(l.filter((d) => d.kind === "videoinput")))
    }
    navigator.mediaDevices?.addEventListener("devicechange", changed)
    return () => navigator.mediaDevices?.removeEventListener("devicechange", changed)
  }, [failed, again])

  function take() {
    const v = video.current
    if (!v?.videoWidth) return
    const still = document.createElement("canvas")
    still.width = v.videoWidth; still.height = v.videoHeight
    still.getContext("2d")!.drawImage(v, 0, 0)
    onTake(still)
  }
  return (
    <div className="grid justify-items-center gap-3">
      <div className="bg-muted relative aspect-[3/4] w-[300px] overflow-hidden rounded-lg">
        <video ref={video} autoPlay muted playsInline onPlaying={() => setState("on")} aria-label="Live picture from the camera"
          className={`size-full object-cover ${state === "on" ? "" : "invisible"}`} />
        {state === "on" && (                                       // where the face should be
          <svg viewBox="0 0 300 400" className="pointer-events-none absolute inset-0" aria-hidden>
            <ellipse cx="150" cy="175" rx="82" ry="112" fill="none" stroke="#fff" strokeOpacity=".85" strokeWidth="2" strokeDasharray="8 7" />
          </svg>
        )}
        {state !== "on" && (
          <div role="status" className="absolute inset-0 grid content-center gap-3 p-5 text-center text-sm">
            {failed ? <><span>{problem}</span><Button variant="outline" size="sm" className="mx-auto" onClick={again}><RefreshCw /> Try again</Button></>
              : <span className="text-muted-foreground">Starting the camera. Choose Allow if the browser asks.</span>}
          </div>
        )}
      </div>
      {cameras.length > 1 && (
        <div className="grid w-[300px] gap-2">
          <Label>Camera</Label>
          <Select value={current} onValueChange={(id) => { rememberCamera(id); setState("starting"); setCurrent(id); setWanted(id) }}>
            <SelectTrigger className="w-full" aria-label="Camera"><SelectValue placeholder="Choose" /></SelectTrigger>
            <SelectContent>{cameras.filter((c) => c.deviceId).map((c, i) => <SelectItem key={c.deviceId} value={c.deviceId}>{c.label || `Camera ${i + 1}`}</SelectItem>)}</SelectContent>
          </Select>
        </div>
      )}
      <Button size="lg" disabled={state !== "on"} onClick={take}><Camera /> Take picture</Button>
    </div>
  )
}

type Still = { picture: HTMLCanvasElement | ImageBitmap; source: Photo["source"] }

/** Draws the framed part of a picture on a canvas of any size. */
function draw(to: HTMLCanvasElement, picture: Still["picture"], frame: Frame) {
  const c = to.getContext("2d")!, p = cut(picture, frame)
  c.fillStyle = "#fff"                          // behind a transparent PNG
  c.fillRect(0, 0, to.width, to.height)
  c.imageSmoothingQuality = "high"
  c.drawImage(picture, p.x, p.y, p.width, p.height, 0, 0, to.width, to.height)
}

/** The picture as it will be on the card. Drag it, or use the arrow keys, to move it, and the slider to come closer. */
function Framing({ picture, frame, onFrame }: { picture: Still["picture"]; frame: Frame; onFrame: (f: Frame) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const drag = useRef<{ x: number; y: number } | null>(null)
  const most = maxZoom(picture)
  useEffect(() => { if (canvas.current) draw(canvas.current, picture, frame) }, [picture, frame])
  /** Moves the picture by a number of pixels on the screen, where the frame is 300 wide. */
  function move(dx: number, dy: number) {
    const k = cut(picture, frame).width / 300
    onFrame(keepInside(picture, { ...frame, x: frame.x - (dx * k) / picture.width, y: frame.y - (dy * k) / picture.height }))
  }
  return (
    <div className="grid justify-items-center gap-3">
      <canvas ref={canvas} width={600} height={800} tabIndex={0} role="img" aria-label="The picture for the card. Move it with the arrow keys."
        className="focus-visible:ring-ring h-[400px] w-[300px] cursor-move touch-none rounded-lg focus-visible:ring-2 focus-visible:outline-none"
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); drag.current = { x: e.clientX, y: e.clientY } }}
        onPointerMove={(e) => { if (drag.current) { move(e.clientX - drag.current.x, e.clientY - drag.current.y); drag.current = { x: e.clientX, y: e.clientY } } }}
        onPointerUp={() => { drag.current = null }} onPointerCancel={() => { drag.current = null }}
        onKeyDown={(e) => {
          const d = ({ ArrowLeft: [-10, 0], ArrowRight: [10, 0], ArrowUp: [0, -10], ArrowDown: [0, 10] } as Record<string, [number, number]>)[e.key]
          if (d) { e.preventDefault(); move(...d) }
        }} />
      {most > 1.05 && (
        <label className="grid w-[300px] gap-1.5 text-sm font-medium">Closer
          <input type="range" min={1} max={most} step={0.02} value={frame.zoom} className="accent-primary w-full"
            onChange={(e) => onFrame(keepInside(picture, { ...frame, zoom: Number(e.target.value) }))} />
        </label>
      )}
    </div>
  )
}

/** Take or import a picture, look at it, and store it with OK. Nothing leaves the browser before that. */
export function PhotoDialog({ personId, name, cardId, onClose, onDone }: {
  personId: number; name: string; cardId?: number; onClose: () => void; onDone: (p: FullPhoto) => void
}) {
  const [still, setStill] = useState<Still | null>(null)
  const [frame, setFrame] = useState<Frame>(WHOLE)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)

  function look(picture: Still["picture"], source: Photo["source"]) {
    if (!largeEnough(picture)) { setErr(TOO_SMALL); return }
    setErr(null); setFrame(WHOLE); setStill({ picture, source })
  }
  async function importFile(f: File | undefined) {
    if (!f) return
    let picture: ImageBitmap
    try { picture = await createImageBitmap(f) }         // also turns a phone picture the right way up
    catch { setErr("The browser cannot open that file. Save the picture as JPEG or PNG and try again."); return }
    look(picture, "import")
  }
  async function store() {
    if (!still) return
    setErr(null); setBusy(true)
    const out = document.createElement("canvas")
    out.width = Math.round(Math.max(PHOTO.minWidth, Math.min(PHOTO.width, cut(still.picture, frame).width)))
    out.height = Math.round(out.width / PHOTO.ratio)
    draw(out, still.picture, frame)
    try {
      onDone(await api.post<FullPhoto>("/api/admin/photos", { person_id: personId, card_id: cardId, source: still.source, image: out.toDataURL("image/jpeg", 0.92) }))
    } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[96vh] overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{still ? "Is the picture OK?" : `Picture of ${name}`}</DialogTitle>
          <DialogDescription>{still ? "Eyes open, face sharp and lit from the front, nobody else in view. Drag to move it."
            : "Face in the oval, looking straight at the camera, against a plain wall."}</DialogDescription>
        </DialogHeader>
        <ErrorNote message={err} />
        {still ? <Framing picture={still.picture} frame={frame} onFrame={setFrame} /> : <LiveCamera onTake={(p) => look(p, "camera")} />}
        <input ref={file} type="file" accept="image/jpeg,image/png,image/webp" aria-label="Picture file" className="hidden"
          onChange={(e) => { void importFile(e.target.files?.[0]); e.target.value = "" }} />
        <DialogFooter className="flex-wrap gap-2 sm:justify-center">
          {still ? (
            <>
              <Button variant="outline" disabled={busy} onClick={() => { setErr(null); setStill(null) }}><RefreshCw /> Take a new one</Button>
              {still.source === "import" && <Button variant="outline" disabled={busy} onClick={() => file.current?.click()}><ImageUp /> Other file</Button>}
              <Button disabled={busy} onClick={() => void store()}><Check /> OK, use it</Button>
            </>
          ) : <Button variant="outline" onClick={() => file.current?.click()}><ImageUp /> Import a file instead</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** In the form for a card: the stored picture, or a new one. onPick gets the id of the choice, or null while there is none. */
export function PhotoChoice({ personId, name, onPick }: { personId: number; name: string; onPick: (id: number | null) => void }) {
  const { data, error, reload } = useApi<PersonPhotos>(`/api/admin/people/${personId}/photos`)
  const [choice, setChoice] = useState<"stored" | "new" | null>(null)     // null = nothing chosen yet
  const [taken, setTaken] = useState<FullPhoto | null>(null)              // in this form
  const [open, setOpen] = useState(false)
  const fresh = taken ?? data?.pending ?? null
  const stored = data?.stored && data.stored.id !== taken?.id ? data.stored : null      // without a second approver, a new one is stored at once
  const use = choice ?? (fresh || !stored ? "new" : "stored")
  const id = (use === "new" ? fresh : stored)?.id ?? null
  useEffect(() => { onPick(id) }, [id, onPick])
  if (error) return <ErrorNote message={error} />
  if (!data) return <p className="text-muted-foreground text-sm">Loading the picture…</p>
  const option = (value: "stored" | "new", title: string, text: string, p: FullPhoto | null) => (
    <label className={`flex flex-1 basis-60 items-start gap-3 rounded-md border p-3 text-sm ${use === value ? "border-primary bg-primary/5" : ""}`}>
      <input type="radio" name="picture" className="accent-primary mt-1 size-4" checked={use === value}
        onChange={() => { setChoice(value); if (value === "new" && !fresh) setOpen(true) }} />
      <Picture small src={p?.image ?? null} alt={`${title}: ${name}`} />
      <span className="grid gap-1.5"><span className="font-medium">{title}</span><span className="text-muted-foreground">{text}</span>
        {value === "new" && <Button type="button" variant="outline" size="sm" className="w-fit" onClick={() => { setChoice("new"); setOpen(true) }}><Camera /> {fresh ? "Take another" : "Take or import"}</Button>}
      </span>
    </label>
  )
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-2 text-sm leading-none font-medium">Picture on the card</legend>
      <div className="flex flex-wrap gap-3">
        {stored && option("stored", "Use the stored picture", takenText(stored), stored)}
        {option("new", stored ? "Use a new picture" : "New picture", fresh ? takenText(fresh) + (fresh.status === "new" ? ". Someone else must approve it." : "") : stored ? "If the person has changed, or the picture is old." : "There is no stored picture.", fresh)}
      </div>
      {open && <PhotoDialog personId={personId} name={name} onClose={() => setOpen(false)} onDone={(p) => { setTaken(p); setChoice("new"); setOpen(false); void reload() }} />}
    </fieldset>
  )
}

/** A new picture next to the stored one, with the buttons for someone who may approve it. */
function Compare({ photo, image, stored, name, approve = true, onChanged }: {
  photo: Photo; image: string | null; stored: string | null; name: string; approve?: boolean; onChanged: () => void | Promise<void>
}) {
  const [err, setErr] = useState<string | null>(null)
  async function review(ok: boolean) {
    setErr(null)
    try { await api.post(`/api/admin/photos/${photo.id}/review`, { ok }); await onChanged() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <div className="grid gap-3">
      <ErrorNote message={err} />
      <div className="flex flex-wrap items-start gap-4">
        <Picture src={stored} alt={`Stored picture of ${name}`} caption="Stored" />
        <Picture src={image} alt={`New picture of ${name}`} caption="New" />
        <div className="grid flex-1 basis-52 content-start gap-2 text-sm">
          <strong>{stored ? "Is this the same person?" : "First picture of this person"}</strong>
          <span className="text-muted-foreground">{takenText(photo)}.
            {photo.may_review ? (approve ? "" : " Approving the order also approves the picture.") : " Someone else must approve it."}</span>
          {photo.may_review && <div className="flex flex-wrap gap-2">
            {approve && <Button size="sm" onClick={() => void review(true)}><Check /> Approve picture</Button>}
            <Button size="sm" variant="outline" onClick={() => void review(false)}><X /> Reject picture</Button>
          </div>}
        </div>
      </div>
    </div>
  )
}

/** The picture on a card that is not printed yet: compare a new one with the stored one, or change it. */
export function CardPicture({ card: c, onChanged }: {
  card: { id: number; person: string; person_id: number; status: string; layout: { photo: string | null }; photo: Photo | null; stored_photo: string | null
    may_change_photo: boolean; may_approve: boolean }
  onChanged: () => void | Promise<void>
}) {
  const [open, setOpen] = useState(false)
  if (!c.may_change_photo && c.photo?.status !== "new") return null
  return (
    <section aria-label="Picture" className="grid gap-3 rounded-lg border p-3">
      {c.photo?.status === "new" && <Compare photo={c.photo} image={c.layout.photo} stored={c.stored_photo} name={c.person} approve={!c.may_approve} onChanged={onChanged} />}
      {!c.photo && <Alert><Camera /><AlertDescription>There is no picture of {c.person}. The card cannot be printed without one.</AlertDescription></Alert>}
      {c.may_change_photo && <Button variant={c.photo ? "outline" : "default"} size="sm" className="w-fit" onClick={() => setOpen(true)}><Camera /> {c.photo ? "New picture for this card" : "Take or import a picture"}</Button>}
      {open && <PhotoDialog personId={c.person_id} name={c.person} cardId={c.id} onClose={() => setOpen(false)} onDone={() => { setOpen(false); void onChanged() }} />}
    </section>
  )
}

/** In a person's panel: the stored picture, and a new one. version changes when their cards do, which can approve a picture. */
export function PersonPicture({ personId, name, version, onChanged }: { personId: number; name: string; version: string; onChanged: () => void }) {
  const { data, error, reload } = useApi<PersonPhotos>(`/api/admin/people/${personId}/photos`)
  const [open, setOpen] = useState(false)
  useEffect(() => { void reload() }, [version, reload])
  if (error) return <ErrorNote message={error} />
  if (!data) return null
  const changed = async () => { await reload(); onChanged() }
  return (
    <section aria-label="Picture" className="grid gap-3">
      {data.pending ? <Compare photo={data.pending} image={data.pending.image} stored={data.stored?.image ?? null} name={name} onChanged={changed} />
        : <div className="flex items-start gap-4"><Picture small src={data.stored?.image ?? null} alt={`Stored picture of ${name}`} />
            <p className="text-muted-foreground text-sm">{data.stored ? takenText(data.stored) : "No picture yet. A card needs one."}</p></div>}
      {data.may_take && <Button variant="outline" size="sm" className="w-fit" onClick={() => setOpen(true)}><Camera /> New picture</Button>}
      {open && <PhotoDialog personId={personId} name={name} onClose={() => setOpen(false)} onDone={() => { setOpen(false); void changed() }} />}
    </section>
  )
}

/** New pictures that wait for approval on their own, without a card order. Shown above the card queue, and only when there are any. */
export function PicturesToReview({ onChanged }: { onChanged: () => void }) {
  const { data, reload } = useApi<(FullPhoto & { person: string; person_id: number; stored: string | null })[]>("/api/admin/photos")
  if (!data?.length) return null
  return (
    <div className="mb-6">
      <Section title="New pictures" description="Compare each one with the stored picture. The stored one is used until the new one is approved.">
        <div className="grid gap-6">
          {data.map((p) => (
            <div key={p.id} className="grid gap-2"><h3 className="font-medium">{p.person}</h3>
              <Compare photo={p} image={p.image} stored={p.stored} name={p.person} onChanged={async () => { await reload(); onChanged() }} /></div>
          ))}
        </div>
      </Section>
    </div>
  )
}
