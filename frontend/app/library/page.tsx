"use client";

import { Film, ImageIcon, Music, Upload } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, Empty, Field, Input, Modal, PageHeader, Select, Skeleton, StatusBadge, Tabs, toast } from "@/components/ui";
import { api, fmt, useData } from "@/lib/api";

export default function Library() {
  const [tab, setTab] = useState("videos");
  const { data: videos } = useData<any[]>("/api/videos");
  const kind = tab === "videos" ? null : tab;
  const { data: assets, reload } = useData<any[]>(kind ? `/api/assets?kind=${kind}` : null);
  const [upload, setUpload] = useState(false);
  return (
    <>
      <PageHeader eyebrow="Assets & outputs" title="Content Library"
        subtitle="Every video, generated image, voice line and licensed track — with provider, cost and licence recorded. Generated assets are cached and reused."
        actions={<Button variant="primary" onClick={() => setUpload(true)}><Upload className="h-4 w-4" />Upload licensed audio/image</Button>} />
      <div className="mb-4"><Tabs value={tab} onChange={setTab} tabs={[
        { id: "videos", label: `Videos (${videos?.length ?? 0})` }, { id: "image", label: "Images" }, { id: "voice", label: "Voice" }, { id: "music", label: "Music" }, { id: "video", label: "AI clips" },
      ]} /></div>
      {tab === "videos" ? (
        !videos ? <Skeleton className="h-60" /> : !videos.length ? <Empty title="No videos yet" icon={<Film className="h-6 w-6" />} /> : (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
            {videos.map((v) => (
              <Link key={v.id} href={`/editor?video=${v.id}`} className="glass rounded-xl p-2 transition hover:border-violet/30">
                {v.thumbnail_url ? <img src={v.thumbnail_url} alt="" className="aspect-[9/16] w-full rounded-lg object-cover" /> : <div className="aspect-[9/16] rounded-lg bg-white/5" />}
                <div className="mt-1.5 truncate text-xs">{v.title}</div>
                <div className="mt-1 flex items-center justify-between"><StatusBadge status={v.status} /><span className="text-[10px] text-muted">{v.variant} · {fmt.dur(v.duration_s)}</span></div>
              </Link>
            ))}
          </div>
        )
      ) : !assets ? <Skeleton className="h-60" /> : !assets.length ? <Empty title="Nothing here yet" icon={tab === "music" ? <Music className="h-6 w-6" /> : <ImageIcon className="h-6 w-6" />} /> : (
        <Card pad={false}>
          <div className="divide-y divide-line">
            {assets.map((a) => (
              <div key={a.id} className="flex items-center gap-4 px-5 py-3 text-sm">
                {a.kind === "image" ? <img src={a.url} alt="" className="h-16 w-9 rounded object-cover" /> : a.kind === "video" ? <video src={a.url} className="h-16 w-9 rounded object-cover" muted /> : <audio src={a.url} controls className="h-8 w-56" />}
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs text-soft">{a.meta?.filename || a.prompt}</div>
                  <div className="mt-1 flex flex-wrap gap-1.5 text-[10px]"><Badge>{a.provider}</Badge><Badge tone={a.is_placeholder ? "amber" : "gray"}>{a.license}</Badge>{a.cost_usd > 0 && <Badge>{fmt.usd(a.cost_usd, 3)}</Badge>}{a.script_id && <Badge tone="violet">script {a.script_id} · scene {a.scene_index}</Badge>}</div>
                </div>
                <span className="text-[11px] text-muted">{fmt.ago(a.created_at)}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
      <UploadModal open={upload} onClose={() => { setUpload(false); reload(); }} />
    </>
  );
}

function UploadModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [kind, setKind] = useState("music");
  const [license, setLicense] = useState("");
  const [notes, setNotes] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Modal open={open} onClose={onClose} title="Upload a licensed asset">
      <div className="space-y-3">
        <Field label="Type"><Select value={kind} onChange={(e) => setKind(e.target.value)}><option value="music">Music</option><option value="sfx">Sound effect</option><option value="image">Image</option></Select></Field>
        <Field label="Licence (required)" hint="Where it came from and what it allows — e.g. ‘Epidemic Sound personal plan (social use)’, ‘CC0 from freesound.org’, ‘my own recording’. Commercially generated music isn’t automatically cleared for every use."><Input value={license} onChange={(e) => setLicense(e.target.value)} /></Field>
        <Field label="Notes"><Input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Licence URL, attribution text…" /></Field>
        <input type="file" accept={kind === "image" ? "image/*" : "audio/*"} onChange={(e) => setFile(e.target.files?.[0] || null)} className="block w-full text-xs text-muted file:mr-3 file:rounded-lg file:border-0 file:bg-white/10 file:px-3 file:py-2 file:text-cream" />
        <div className="flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={busy} disabled={!file || license.trim().length < 3} onClick={async () => {
            setBusy(true);
            const f = new FormData();
            f.append("kind", kind); f.append("license", license); f.append("license_notes", notes); f.append("file", file!);
            try { await api("/api/assets/upload", { form: f, method: "POST" }); toast.ok("Uploaded"); onClose(); } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
          }}>Upload</Button></div>
      </div>
    </Modal>
  );
}
