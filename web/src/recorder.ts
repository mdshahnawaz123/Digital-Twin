/**
 * Shared video recorder for cinematic modes (F1 flight, W2 tours): copies every rendered frame, with letterbox bars and
 * a title card burnt in, onto a 2D canvas and records it with MediaRecorder (MP4 / H.264 where the browser can, else
 * WebM). The file is downloaded on this computer; nothing is uploaded.
 */
import type { MasterplanViewer } from "./viewer";

export interface Title { main: string; sub: string }

export class CinemaRecorder {
  public framesDrawn = 0;
  private comp: HTMLCanvasElement | null = null;
  private ctx: CanvasRenderingContext2D | null = null;
  private rec: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private afterRender: (() => void) | null = null;

  constructor(private viewer: MasterplanViewer, private title: () => Title, private titleAlpha: () => number) {}

  public get active(): boolean {
    return !!this.rec;
  }

  public start(): void {
    const src = this.viewer.canvas;
    const w = Math.min(src.width, 1920);
    const h = Math.round((src.height / src.width) * w);
    this.comp = document.createElement("canvas");
    this.comp.width = w;
    this.comp.height = h;
    this.ctx = this.comp.getContext("2d");
    this.framesDrawn = 0;
    // copy each rendered frame right after it is drawn (the WebGL buffer is only readable in the same task)
    this.afterRender = () => this.draw();
    (this.viewer.world.renderer as any).onAfterUpdate.add(this.afterRender);
    const mime = ["video/mp4;codecs=avc1.42E01E", "video/mp4", "video/webm;codecs=vp9", "video/webm"]
      .find((m) => (window as any).MediaRecorder?.isTypeSupported?.(m)) || "video/webm";
    this.chunks = [];
    this.rec = new MediaRecorder(this.comp.captureStream(30), { mimeType: mime, videoBitsPerSecond: 8_000_000 });
    this.rec.ondataavailable = (e) => { if (e.data.size) this.chunks.push(e.data); };
    this.rec.start(500);
  }

  private draw(): void {
    const ctx = this.ctx, c = this.comp;
    if (!ctx || !c) return;
    ctx.drawImage(this.viewer.canvas, 0, 0, c.width, c.height);
    const bar = Math.round(c.height * 0.1);
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, c.width, bar);
    ctx.fillRect(0, c.height - bar, c.width, bar);
    const a = this.titleAlpha();
    if (a > 0) {
      const t = this.title();
      ctx.globalAlpha = a;
      ctx.fillStyle = "#fff";
      ctx.font = `600 ${Math.round(c.height * 0.055)}px system-ui, sans-serif`;
      ctx.fillText(t.main, Math.round(c.width * 0.05), c.height - bar - Math.round(c.height * 0.07));
      ctx.fillStyle = "#fde68a";
      ctx.font = `400 ${Math.round(c.height * 0.026)}px system-ui, sans-serif`;
      ctx.fillText(t.sub, Math.round(c.width * 0.05), c.height - bar - Math.round(c.height * 0.03));
      ctx.globalAlpha = 1;
    }
    this.framesDrawn++;
  }

  /** Stops, downloads `<baseName>.mp4|webm` and returns what was saved. */
  public async stop(baseName: string): Promise<{ mime: string; bytes: number; name: string } | null> {
    const rec = this.rec;
    if (!rec) return null;
    await new Promise<void>((res) => { rec.onstop = () => res(); rec.stop(); });
    if (this.afterRender) (this.viewer.world.renderer as any).onAfterUpdate.remove(this.afterRender);
    this.afterRender = null;
    const mime = rec.mimeType || "video/webm";
    const blob = new Blob(this.chunks, { type: mime });
    const safe = baseName.replace(/[^\w\-.]+/g, "_").replace(/^_+|_+$/g, "");
    const name = `${safe}.${mime.includes("mp4") ? "mp4" : "webm"}`;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    this.rec = null;
    this.chunks = [];
    return { mime, bytes: blob.size, name };
  }
}
