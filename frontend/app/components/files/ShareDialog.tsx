"use client";

import { useCallback, useEffect, useState } from "react";
import Dialog, { BusyLabel, DialogActions } from "../ui/Dialog";
import Icon from "../ui/Icon";
import { ErrorText, Loading } from "../ui/feedback";
import { useToast } from "../ui/Toast";
import { apiGet, apiPost, errorMessage } from "../../lib/api";
import { formatDate, type FileItem } from "../../lib/files";

interface ShareEntry {
  token: string;
  url: string;
  name: string;
  path: string;
  created: number;
  expires: number;
}

interface ShareDialogProps {
  item: FileItem;
  onClose: () => void;
}

const DURATIONS = [
  { days: 1, label: "1 Tag" },
  { days: 7, label: "7 Tage" },
  { days: 30, label: "30 Tage" },
  { days: 0, label: "Unbegrenzt" },
];

/** Freigabe-Link für eine Datei oder einen Ordner erstellen und bestehende verwalten. */
export default function ShareDialog({ item, onClose }: ShareDialogProps) {
  const notify = useToast();
  const [shares, setShares] = useState<ShareEntry[] | null>(null);
  const [days, setDays] = useState(30);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const reload = useCallback(() => {
    apiGet<{ items: ShareEntry[] }>("/api/shares")
      .then((res) => setShares(res.items))
      .catch((err) => setError(errorMessage(err)));
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  const create = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await apiPost<{ token: string }>("/api/share", { path: item.path, days });
      notify("success", "Freigabe-Link erstellt");
      reload();
      await copy(`${window.location.origin}/s/${res.token}`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(url);
      setTimeout(() => setCopied((c) => (c === url ? null : c)), 2000);
    } catch {
      notify("info", `Link: ${url}`);
    }
  };

  const remove = async (token: string) => {
    try {
      await apiPost("/api/share/delete", { token });
      notify("success", "Freigabe gelöscht");
      reload();
    } catch (err) {
      notify("error", errorMessage(err));
    }
  };

  const existingForItem = shares?.filter((s) => s.path === item.path) ?? [];

  return (
    <Dialog title={`„${item.name}“ teilen`} onClose={onClose}>
      <p className="text-sm text-muted">
        Der Link ist <strong className="font-semibold text-fg">ohne Anmeldung</strong> erreichbar – jede Person mit dem Link kann{" "}
        {item.type === "directory" ? "den Ordner als ZIP herunterladen" : "die Datei ansehen/herunterladen"}.
      </p>

      <div className="mt-4 flex gap-2">
        <div className="relative flex-1">
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="input" aria-label="Laufzeit">
            {DURATIONS.map((d) => (
              <option key={d.days} value={d.days}>
                {d.label}
              </option>
            ))}
          </select>
          <Icon name="chevron-down" className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-subtle" />
        </div>
        <button type="button" onClick={create} className="btn btn-primary" disabled={busy}>
          <BusyLabel busy={busy} label="Link erstellen" />
        </button>
      </div>

      {existingForItem.length > 0 && (
        <div className="mt-4 rounded-xl border border-line bg-surface-2/60 p-3">
          <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-subtle">Aktive Links für „{item.name}“</p>
          <ul className="flex flex-col gap-1.5">
            {existingForItem.map((s) => (
              <li key={s.token} className="flex items-center gap-2 text-sm">
                <button
                  type="button"
                  onClick={() => copy(`${window.location.origin}${s.url}`)}
                  className="flex min-w-0 flex-1 items-center gap-1.5 rounded-lg px-2 py-1 text-left hover:bg-fg/5"
                  title="Link kopieren"
                >
                  <Icon name={copied === `${window.location.origin}${s.url}` ? "check" : "link"} className="size-4 shrink-0 text-accent-text" />
                  <span className="truncate font-mono text-xs">{s.url}</span>
                </button>
                <span className="shrink-0 text-xs text-subtle">
                  {s.expires ? `bis ${formatDate(s.expires)}` : "unbegrenzt"}
                </span>
                <button type="button" onClick={() => remove(s.token)} className="icon-btn size-7" aria-label="Freigabe löschen" title="Freigabe löschen">
                  <Icon name="trash" />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-4">
        <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-subtle">Alle Freigaben ({shares?.length ?? "…"})</p>
        {!shares ? (
          <Loading className="py-2">Lade …</Loading>
        ) : shares.length === 0 ? (
          <p className="text-sm text-subtle">Es gibt noch keine Freigaben.</p>
        ) : (
          <ul className="flex max-h-48 flex-col gap-1 overflow-auto">
            {shares.map((s) => (
              <li key={s.token} className="flex items-center gap-2 rounded-lg px-2 py-1 text-sm hover:bg-fg/4">
                <span className="min-w-0 flex-1 truncate" title={s.path}>
                  {s.name}
                </span>
                <span className="shrink-0 text-xs text-subtle">{s.expires ? `bis ${formatDate(s.expires)}` : "unbegrenzt"}</span>
                <button type="button" onClick={() => copy(`${window.location.origin}${s.url}`)} className="icon-btn size-7" aria-label={`Link für ${s.name} kopieren`}>
                  <Icon name="link" />
                </button>
                <button type="button" onClick={() => remove(s.token)} className="icon-btn size-7" aria-label={`Freigabe für ${s.name} löschen`}>
                  <Icon name="trash" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {error && <ErrorText className="mt-3">{error}</ErrorText>}
      <DialogActions>
        <button type="button" onClick={onClose} className="btn btn-secondary">
          Schließen
        </button>
      </DialogActions>
    </Dialog>
  );
}
