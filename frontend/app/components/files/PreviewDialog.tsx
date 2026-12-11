"use client";

import { useEffect, useState } from "react";
import Dialog, { BusyLabel } from "../ui/Dialog";
import Icon from "../ui/Icon";
import { ErrorText, Loading } from "../ui/feedback";
import { useToast } from "../ui/Toast";
import { apiPost, downloadUrl, errorMessage, startDownload } from "../../lib/api";
import { fileKind, formatDate, formatSize, type FileItem } from "../../lib/files";

interface PreviewDialogProps {
  items: FileItem[];
  index: number;
  onIndexChange: (index: number) => void;
  onClose: () => void;
  onChanged?: () => void;
}

const MAX_TEXT_PREVIEW = 200_000;

function TextPreview({ item, onChanged }: { item: FileItem; onChanged?: () => void }) {
  const notify = useToast();
  const [state, setState] = useState<{ path: string; text?: string; error?: string } | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetch(downloadUrl(item.path, true), { credentials: "same-origin" })
      .then((res) => (res.ok ? res.text() : Promise.reject(new Error(`Fehler ${res.status}`))))
      .then((text) => {
        if (!cancelled) setState({ path: item.path, text });
      })
      .catch((err) => {
        if (!cancelled) setState({ path: item.path, error: errorMessage(err) });
      });
    return () => {
      cancelled = true;
    };
  }, [item.path]);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await apiPost("/api/write", { path: item.path, content: draft });
      setState({ path: item.path, text: draft });
      setEditing(false);
      notify("success", "Gespeichert – die alte Version liegt im Papierkorb.");
      onChanged?.();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (!state || state.path !== item.path) return <Loading>Lade …</Loading>;
  if (state.error) return <ErrorText>{state.error}</ErrorText>;
  const text = state.text ?? "";

  if (editing) {
    return (
      <div>
        <textarea value={draft} onChange={(e) => setDraft(e.target.value)} className="textarea max-h-[60vh]" aria-label="Text bearbeiten" autoFocus />
        {error && <ErrorText className="mt-2">{error}</ErrorText>}
        <div className="mt-3 flex justify-end gap-2">
          <button type="button" onClick={() => setEditing(false)} className="btn btn-secondary btn-sm" disabled={busy}>
            Abbrechen
          </button>
          <button type="button" onClick={save} className="btn btn-primary btn-sm" disabled={busy}>
            <BusyLabel busy={busy} label="Speichern" />
          </button>
        </div>
      </div>
    );
  }

  return (
    <div>
      <pre className="max-h-[70vh] overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-surface-2 p-4 font-mono text-[13px] leading-relaxed">
      {text.length > MAX_TEXT_PREVIEW ? `${text.slice(0, MAX_TEXT_PREVIEW)}\n\n… (gekürzt)` : text}
      </pre>
      <div className="mt-3 flex justify-end">
        <button
          type="button"
          onClick={() => {
            setDraft(text);
            setEditing(true);
          }}
          className="btn btn-secondary btn-sm"
        >
          <Icon name="pencil" />
          Bearbeiten
        </button>
      </div>
    </div>
  );
}

/** Vorschau für Bilder, Videos, Musik, PDFs und Textdateien – mit Blättern (← →). */
export default function PreviewDialog({ items, index, onIndexChange, onClose, onChanged }: PreviewDialogProps) {
  const item = items[index];
  const hasPrev = index > 0;
  const hasNext = index < items.length - 1;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLElement && ["INPUT", "TEXTAREA", "VIDEO", "AUDIO"].includes(event.target.tagName)) return;
      if (event.key === "ArrowLeft" && hasPrev) onIndexChange(index - 1);
      if (event.key === "ArrowRight" && hasNext) onIndexChange(index + 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [index, hasPrev, hasNext, onIndexChange]);

  if (!item) return null;
  const kind = fileKind(item);
  const src = downloadUrl(item.path, true);

  return (
    <Dialog title={item.name} onClose={onClose} wide>
      <div className="relative flex min-h-[40vh] items-center justify-center rounded-xl bg-surface-2">
        {kind === "image" && (
          // eslint-disable-next-line @next/next/no-img-element -- Bilder kommen vom eigenen Server, next/image geht im statischen Export nicht
          <img key={item.path} src={src} alt={item.name} className="max-h-[70vh] max-w-full rounded-lg object-contain" />
        )}
        {kind === "video" && (
          <video key={item.path} src={src} controls autoPlay className="max-h-[70vh] max-w-full rounded-lg" />
        )}
        {kind === "audio" && <audio key={item.path} src={src} controls autoPlay className="w-full" />}
        {kind === "pdf" && <iframe key={item.path} src={src} title={item.name} className="h-[70vh] w-full rounded-lg bg-white" />}
        {kind === "text" && (
          <div className="w-full">
            <TextPreview key={item.path} item={item} onChanged={onChanged} />
          </div>
        )}
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={() => onIndexChange(index - 1)}
            disabled={!hasPrev}
            className="btn btn-secondary btn-sm"
            aria-label="Vorherige Datei"
          >
            <Icon name="chevron-left" />
            <span className="hidden sm:inline">Zurück</span>
          </button>
          <button
            type="button"
            onClick={() => onIndexChange(index + 1)}
            disabled={!hasNext}
            className="btn btn-secondary btn-sm"
            aria-label="Nächste Datei"
          >
            <span className="hidden sm:inline">Weiter</span>
            <Icon name="chevron-right" />
          </button>
        </div>
        <div className="order-last w-full text-center text-xs tabular-nums text-subtle sm:order-none sm:w-auto">
          {formatSize(item.size)} · {formatDate(item.modified)}
          {items.length > 1 && ` · ${index + 1} von ${items.length}`}
        </div>
        <button type="button" onClick={() => startDownload(downloadUrl(item.path))} className="btn btn-primary btn-sm">
          <Icon name="download" />
          Herunterladen
        </button>
      </div>
    </Dialog>
  );
}
