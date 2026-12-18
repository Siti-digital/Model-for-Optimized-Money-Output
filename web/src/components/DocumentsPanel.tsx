import { FileSpreadsheet, FileText, ImageIcon, Loader2, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { askCopilot, onCopilotDone } from "../lib/copilotBus";
import { getDocument, listDocuments, removeDocument, uploadAttachment, type DocumentRow } from "../lib/firm";
import { AskCopilot } from "./AskCopilot";
import { Pager, usePaged } from "./Pager";
import { when } from "./RunHistory";
import { Button, Callout, Card, CardTitle, EmptyState, IconButton } from "./ui";

/* The client's documents: statements, spreadsheets, notes and images, kept with the client. The copilot reads them
   (to fill in holdings or the profile, with your approval). Files attached in the copilot while this client is open
   are kept here too. */

const icon = (k: string) => (k === "sheet" ? <FileSpreadsheet size={15} /> : k === "image" ? <ImageIcon size={15} /> : <FileText size={15} />);

export function DocumentsPanel({ clientId, clientName }: { clientId: string; clientName: string }) {
  const [rows, setRows] = useState<DocumentRow[] | null>(null);
  const paged = usePaged(rows, { size: 10, reset: clientId });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string[]>([]);
  const [open, setOpen] = useState<{ id: string; text: string } | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const load = useCallback(() => {
    listDocuments(clientId)
      .then((r) => {
        setRows(r);
        setError(null);
      })
      .catch((e) => setError((e as Error).message));
  }, [clientId]);
  useEffect(load, [load]);
  useEffect(() => onCopilotDone(load), [load]);
  const add = async (files: FileList | File[]) => {
    for (const f of Array.from(files).slice(0, 8)) {
      setBusy((b) => [...b, f.name]);
      try {
        await uploadAttachment(f, clientId);
      } catch (e) {
        setError(`${f.name}: ${(e as Error).message}`);
      } finally {
        setBusy((b) => b.filter((x) => x !== f.name));
      }
    }
    load();
  };
  return (
    <Card>
      <CardTitle
        icon={<FileText size={16} />}
        title="Documents"
        hint={`Statements, spreadsheets and notes kept with ${clientName}. The copilot can read one and fill in the holdings or the profile; you approve each change.`}
        right={
          <Button size="sm" variant="secondary" onClick={() => input.current?.click()}>
            <Upload size={14} /> Add files
          </Button>
        }
      />
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept=".pdf,.csv,.tsv,.txt,.md,.json,.xlsx,.xls,.docx,image/*"
        onChange={(e) => {
          if (e.target.files) void add(e.target.files);
          e.target.value = "";
        }}
      />
      <div
        onDragOver={(e) => {
          if (e.dataTransfer.types.includes("Files")) {
            e.preventDefault();
            setDrag(true);
          }
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          if (e.dataTransfer.files.length) void add(e.dataTransfer.files);
        }}
        className={drag ? "rounded-xl ring-2 ring-accent/40" : undefined}
      >
        {error && (
          <Callout tone="bad" className="mb-3">
            {error}
          </Callout>
        )}
        {busy.map((b) => (
          <p key={b} className="mb-2 flex items-center gap-2 text-xs text-ink-400">
            <Loader2 size={12} className="animate-spin" /> Reading {b}…
          </p>
        ))}
        {!rows && !error && <div className="h-24 animate-pulse rounded-xl bg-line/[0.04]" />}
        {rows && rows.length === 0 && (
          <EmptyState icon={<Upload size={20} />} title="No documents yet">
            Drop a brokerage statement, a spreadsheet of holdings or meeting notes here.
          </EmptyState>
        )}
        {rows && rows.length > 0 && (
          <ul className="divide-y divide-line/[0.05]">
            {(paged.pageItems ?? []).map((d) => (
              <li key={d.id} className="py-2.5">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="text-ink-400">{icon(d.kind)}</span>
                  <button
                    type="button"
                    className="min-w-0 flex-1 truncate text-left text-[13px] font-medium text-ink-100 hover:text-accent"
                    onClick={() =>
                      open?.id === d.id
                        ? setOpen(null)
                        : getDocument(clientId, d.id)
                            .then((x) => setOpen({ id: d.id, text: x.text ?? "" }))
                            .catch((e) => setError((e as Error).message))
                    }
                  >
                    {d.name}
                  </button>
                  <span className="text-xs text-ink-400">
                    {d.chars ? `${d.chars.toLocaleString()} characters read · ` : ""}
                    {when(d.created_at)}
                  </span>
                  <AskCopilot prompt={`Read the document "${d.name}" (id ${d.id}) and propose updates to ${clientName}'s holdings and profile from it`}>Use it to update the client</AskCopilot>
                  {confirm === d.id ? (
                    <span className="flex items-center gap-1 text-xs">
                      <Button size="sm" variant="danger" onClick={() => void removeDocument(clientId, d.id).then(() => { setConfirm(null); load(); })}>
                        Remove
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setConfirm(null)}>
                        Cancel
                      </Button>
                    </span>
                  ) : (
                    <IconButton label="Remove from the client" onClick={() => setConfirm(d.id)}>
                      <Trash2 size={15} />
                    </IconButton>
                  )}
                </div>
                {d.note && <p className="mt-1 pl-7 text-xs text-ink-400">{d.note}</p>}
                {open?.id === d.id && (
                  <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-ink-850 p-3 text-[12px] leading-relaxed text-ink-300">{open.text || "No text could be read from this file."}</pre>
                )}
              </li>
            ))}
          </ul>
        )}
        <Pager page={paged.page} pageSize={paged.pageSize} total={paged.total} onPage={paged.setPage} noun="documents" />
      </div>
      <p className="mt-3 text-xs text-ink-400">
        Or paste a statement into the copilot:{" "}
        <button type="button" className="font-medium text-accent hover:underline" onClick={() => askCopilot(`Here is ${clientName}'s statement; propose their holdings from it:\n\n`, { send: false })}>
          open the copilot
        </button>
        .
      </p>
    </Card>
  );
}
