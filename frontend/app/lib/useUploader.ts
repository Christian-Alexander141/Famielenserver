"use client";

import { useCallback, useRef, useState } from "react";
import {
  abortUpload,
  ApiError,
  completeUpload,
  createUploadSession,
  errorMessage,
  sha256Hex,
  uploadChunk,
  uploadFile,
  type UploadResult,
} from "./api";
import { formatSize } from "./files";

/** Ab dieser Dateigröße wird in Chunks hochgeladen (dann ist ein Resume nach Abbruch möglich). */
const CHUNK_THRESHOLD = 32 * 1024 * 1024;
const MAX_CHUNK_RETRIES = 3;

/** Große Datei in Chunks übertragen. Chunks sind serverseitig idempotent – bei einem
 *  Netzwerkfehler wird der Chunk (bis zu 3×) erneut gesendet, dann die Session sauber beendet. */
async function uploadChunked(
  file: File,
  name: string,
  dir: string,
  onProgress: (loadedBytes: number) => void,
): Promise<UploadResult> {
  const hash = await sha256Hex(file); // null bei > 100 MB – dann prüft der Server nur die Größe
  const session = await createUploadSession(dir, name, file.size, hash);
  try {
    for (let i = 0; i < session.chunks; i++) {
      const start = i * session.chunk_size;
      const blob = file.slice(start, Math.min(start + session.chunk_size, file.size));
      let done = false;
      let lastError: unknown = null;
      for (let attempt = 0; attempt <= MAX_CHUNK_RETRIES && !done; attempt++) {
        try {
          await uploadChunk(session.session, i, blob, onProgress);
          done = true;
        } catch (err) {
          lastError = err;
          // Nur Netzwerkfehler (status 0) und Serverfehler (5xx) werden wiederholt
          if (err instanceof ApiError && err.status !== 0 && err.status < 500) throw err;
          await new Promise((r) => setTimeout(r, 1000 * (attempt + 1)));
        }
      }
      if (!done) throw lastError;
    }
    return await completeUpload(session.session);
  } catch (err) {
    await abortUpload(session.session).catch(() => {});
    throw err;
  }
}

export interface UploadEntry {
  file: File;
  /** Relativer Pfad inkl. Unterordnern bei Ordner-Uploads, z. B. "Urlaub/Tag 1/foto.jpg" */
  name: string;
}

export interface UploadState {
  running: boolean;
  total: number;
  done: number;
  bytesTotal: number;
  bytesDone: number;
  current: string | null;
  failed: { name: string; error: string }[];
  renamed: string[];
  duplicates: string[];
}

type Notify = (kind: "success" | "error" | "info", text: string) => void;

const isHiddenPath = (name: string) => name.split("/").some((part) => part.startsWith("."));

/** Dateien aus einem Drop-Ereignis holen – inklusive kompletter Ordner. */
export async function entriesFromDataTransfer(dataTransfer: DataTransfer): Promise<UploadEntry[]> {
  // Muss synchron passieren: nach dem ersten await ist das DataTransfer-Objekt leer.
  const roots = Array.from(dataTransfer.items)
    .map((item) => item.webkitGetAsEntry?.())
    .filter((entry): entry is FileSystemEntry => !!entry);
  const plainFiles = Array.from(dataTransfer.files);

  if (roots.length === 0) {
    return plainFiles.map((file) => ({ file, name: file.name }));
  }

  const result: UploadEntry[] = [];
  const walk = async (entry: FileSystemEntry, prefix: string): Promise<void> => {
    if (entry.isFile) {
      const file = await new Promise<File>((resolve, reject) => (entry as FileSystemFileEntry).file(resolve, reject));
      result.push({ file, name: prefix + file.name });
    } else if (entry.isDirectory) {
      const reader = (entry as FileSystemDirectoryEntry).createReader();
      // readEntries liefert große Ordner in Portionen
      for (;;) {
        const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
        if (batch.length === 0) break;
        for (const child of batch) {
          await walk(child, `${prefix}${entry.name}/`);
        }
      }
    }
  };
  for (const root of roots) {
    await walk(root, "");
  }
  return result;
}

export function entriesFromFileList(files: FileList): UploadEntry[] {
  return Array.from(files).map((file) => ({ file, name: file.webkitRelativePath || file.name }));
}

/** Lädt Dateien nacheinander hoch (schont den Raspberry Pi und ergibt einen ehrlichen
 *  Fortschrittsbalken). Weitere Aufrufe während eines Laufs reihen sich in eine Warteschlange. */
export function useUploader(maxBytes: number, onUploaded: () => void, notify: Notify) {
  const [state, setState] = useState<UploadState | null>(null);
  const running = useRef(false);
  const queue = useRef<{ entries: UploadEntry[]; dir: string }[]>([]);

  const run = useCallback(
    async (entries: UploadEntry[], dir: string) => {
      const visible = entries.filter((e) => !isHiddenPath(e.name));
      if (visible.length === 0) return;

      running.current = true;
      const failed: UploadState["failed"] = [];
      const renamed: string[] = [];
      const duplicates: string[] = [];
      const bytesTotal = visible.reduce((sum, e) => sum + e.file.size, 0);
      let bytesDone = 0;
      setState({ running: true, total: visible.length, done: 0, bytesTotal, bytesDone: 0, current: null, failed, renamed, duplicates });

      for (const [index, entry] of visible.entries()) {
        setState((s) => s && { ...s, current: entry.name });
        let fileLoaded = 0;
        const onProgress = (loaded: number) => {
          fileLoaded = loaded;
          setState((s) => s && { ...s, bytesDone: Math.min(s.bytesTotal, bytesDone + fileLoaded) });
        };
        try {
          if (entry.file.size > maxBytes) {
            throw new ApiError(`Datei ist zu groß (maximal ${formatSize(maxBytes)})`, 413);
          }
          const result =
            entry.file.size > CHUNK_THRESHOLD
              ? await uploadChunked(entry.file, entry.name, dir, onProgress)
              : await uploadFile(entry.file, entry.name, dir, onProgress, await sha256Hex(entry.file));
          if (result.duplicate) duplicates.push(`${entry.name} – bereits vorhanden als „${result.path}“`);
          else if (result.renamed) renamed.push(`${entry.name} → ${result.name}`);
        } catch (error) {
          failed.push({ name: entry.name, error: errorMessage(error) });
          if (error instanceof ApiError && (error.status === 401 || error.status === 0)) break;
        }
        bytesDone += entry.file.size;
        setState((s) => s && { ...s, done: index + 1, bytesDone: Math.min(s.bytesTotal, bytesDone), failed: [...failed], renamed: [...renamed], duplicates: [...duplicates] });
      }

      running.current = false;
      setState((s) => s && { ...s, running: false, current: null });
      onUploaded();
      const ok = visible.length - failed.length - duplicates.length;
      const parts: string[] = [];
      if (ok > 0) parts.push(ok === 1 ? "1 Datei hochgeladen" : `${ok} Dateien hochgeladen`);
      if (duplicates.length > 0) parts.push(`${duplicates.length} bereits vorhanden`);
      if (failed.length === 0) {
        notify("success", parts.join(", ") || "Nichts Neues hochgeladen");
      } else {
        notify("error", `${failed.length} von ${visible.length} Dateien konnten nicht hochgeladen werden`);
      }
    },
    [maxBytes, onUploaded, notify],
  );

  const upload = useCallback(
    (entries: UploadEntry[], dir: string) => {
      if (running.current) {
        queue.current.push({ entries, dir });
        notify("info", `In die Warteschlange eingereiht (${entries.length} ${entries.length === 1 ? "Datei" : "Dateien"}).`);
        return;
      }
      void (async () => {
        await run(entries, dir);
        // Warteschlange abarbeiten
        while (queue.current.length > 0) {
          const next = queue.current.shift();
          if (next) await run(next.entries, next.dir);
        }
      })();
    },
    [run, notify],
  );

  const dismiss = useCallback(() => setState(null), []);

  return { state, upload, dismiss };
}

export type Uploader = ReturnType<typeof useUploader>;
