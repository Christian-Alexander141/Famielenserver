// Zugriff auf das Flask-Backend. Frontend und API laufen unter derselben Adresse,
// daher reichen relative URLs – egal ob am PC, Handy oder Tablet.

import type { FileItem } from "./files";

/** Ohne diesen Header lehnt das Backend ändernde Anfragen ab (Schutz vor fremden Webseiten). */
const CSRF_HEADER = { "X-Familienserver": "1" };

/** Wird ausgelöst, wenn die Sitzung abgelaufen ist – die Seite zeigt dann wieder die Anmeldung. */
export const UNAUTHORIZED_EVENT = "familienserver:unauthorized";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Unbekannter Fehler";
}

function handleFailure(status: number, data: unknown): never {
  if (status === 401) {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  const message =
    data && typeof data === "object" && "error" in data && typeof data.error === "string"
      ? data.error
      : `Serverfehler (${status})`;
  throw new ApiError(message, status);
}

async function request<T>(url: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError("Server nicht erreichbar", 0);
  }
  const text = await response.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    // keine JSON-Antwort
  }
  if (!response.ok) {
    handleFailure(response.status, data);
  }
  return data as T;
}

export function apiGet<T>(path: string, params?: Record<string, string>): Promise<T> {
  const query = params ? `?${new URLSearchParams(params)}` : "";
  return request<T>(`${path}${query}`, { cache: "no-store" });
}

export function apiPost<T>(path: string, body: unknown = {}): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { ...CSRF_HEADER, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// ------------------------------------------------------------------ URLs

export function downloadUrl(path: string, inline = false): string {
  const params = new URLSearchParams({ path });
  if (inline) params.set("inline", "1");
  return `/api/download?${params}`;
}

export function zipUrl(paths: string[]): string {
  const params = new URLSearchParams();
  paths.forEach((p) => params.append("path", p));
  return `/api/zip?${params}`;
}

export function thumbnailUrl(item: FileItem): string {
  return `/api/thumbnail?${new URLSearchParams({ path: item.path, v: String(item.modified) })}`;
}

/** Startet einen Download, ohne die Seite zu verlassen. */
export function startDownload(url: string): void {
  const link = document.createElement("a");
  link.href = url;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

// ---------------------------------------------------------------- Upload

export interface UploadResult {
  path: string;
  name: string;
  renamed: boolean;
  duplicate?: boolean;
}

/** SHA-256 einer Datei als Hex – für die Duplikat-Erkennung am Server.
 *  Gibt null zurück, wenn zu groß oder kein Krypto-Modul verfügbar (dann ohne Hash). */
export async function sha256Hex(file: File, maxBytes = 100 * 1024 * 1024): Promise<string | null> {
  if (file.size > maxBytes || !crypto.subtle) return null;
  const buffer = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Lädt eine Datei hoch. XMLHttpRequest statt fetch, weil nur so echter Fortschritt messbar ist. */
export function uploadFile(
  file: File,
  name: string,
  dir: string,
  onProgress: (loadedBytes: number) => void,
  hash?: string | null,
): Promise<UploadResult> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const params: Record<string, string> = { dir, name };
    if (hash) params.hash = hash;
    xhr.open("POST", `/api/upload?${new URLSearchParams(params)}`);
    xhr.setRequestHeader("X-Familienserver", "1");
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (event) => onProgress(event.loaded);
    xhr.onload = () => {
      let data: unknown = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        // keine JSON-Antwort
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data as UploadResult);
      } else {
        try {
          handleFailure(xhr.status, data);
        } catch (error) {
          reject(error);
        }
      }
    };
    xhr.onerror = () => reject(new ApiError("Verbindung zum Server unterbrochen", 0));
    xhr.send(file);
  });
}

// ------------------------------------------------------- Chunked Upload

export interface UploadSession {
  session: string;
  chunk_size: number;
  chunks: number;
}

/** Session für einen Chunked Upload anlegen (große Dateien). */
export function createUploadSession(dir: string, name: string, size: number, hash?: string | null): Promise<UploadSession> {
  return apiPost("/api/upload/session", { dir, name, size, hash: hash ?? undefined });
}

/** Einen Chunk senden – idempotent, darf bei Netzwerkfehler erneut gesendet werden. */
export function uploadChunk(
  session: string,
  index: number,
  blob: Blob,
  onProgress: (loadedBytes: number) => void,
): Promise<{ index: number; bytes: number }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/upload/chunk?${new URLSearchParams({ session, index: String(index) })}`);
    xhr.setRequestHeader("X-Familienserver", "1");
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (event) => onProgress(event.loaded);
    xhr.onload = () => {
      let data: unknown = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        // keine JSON-Antwort
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data as { index: number; bytes: number });
      } else {
        try {
          handleFailure(xhr.status, data);
        } catch (error) {
          reject(error);
        }
      }
    };
    xhr.onerror = () => reject(new ApiError("Verbindung zum Server unterbrochen", 0));
    xhr.send(blob);
  });
}

/** Alle Chunks zusammensetzen lassen – verifiziert Größe/Prüfsumme serverseitig. */
export function completeUpload(session: string): Promise<UploadResult> {
  return apiPost("/api/upload/complete", { session });
}

/** Session verwerfen (Abbruch). */
export function abortUpload(session: string): Promise<void> {
  return apiPost("/api/upload/abort", { session }).then(() => undefined);
}
