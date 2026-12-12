import { ApiError, api } from "./client";

export interface ReceiptFields {
  merchant?: string | null;
  payee?: string | null;
  date?: string | null;
  total?: string | null;
  category_id?: number;
  error?: string;
}

export interface Attachment {
  id: number;
  txn_id: number | null;
  filename: string;
  content_type: string;
  size: number;
  created_at: string | null;
  fields: ReceiptFields | null;
  has_text: boolean;
}

export interface ReceiptMatch {
  txn_id: number;
  date: string;
  payee: string | null;
  account: string | null;
  amount: string;
}

export const fileUrl = (id: number) => `/api/attachments/${id}/file`;

/** Uploads a file (multipart), with the header the CSRF guard expects. */
export async function uploadAttachment(file: Blob, filename: string, opts: { txnId?: number | null; read?: boolean } = {}) {
  const form = new FormData();
  form.append("file", file, filename);
  if (opts.txnId) form.append("txn_id", String(opts.txnId));
  form.append("read", opts.read === false ? "false" : "true");
  const res = await fetch("/api/attachments", {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-Requested-With": "fetch" },
    body: form,
  });
  if (!res.ok) {
    let message = res.statusText;
    try {
      const d = await res.json();
      if (typeof d.detail === "string") message = d.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as Attachment;
}

export const attachmentsApi = {
  forTxn: (txnId: number) => api<Attachment[]>(`/attachments?txn_id=${txnId}`),
  inbox: () => api<Attachment[]>("/attachments?inbox=true"),
  recent: () => api<Attachment[]>("/attachments"),
  status: () => api<{ ocr: boolean; max_bytes: number }>("/attachments/status"),
  text: (id: number) => api<{ text: string | null }>(`/attachments/${id}/text`),
  reread: (id: number) => api<Attachment>(`/attachments/${id}/read`, { method: "POST" }),
  matches: (id: number) => api<ReceiptMatch[]>(`/attachments/${id}/matches`),
  link: (id: number, txnId: number | null) => api<Attachment>(`/attachments/${id}`, { method: "PUT", body: { txn_id: txnId } }),
  remove: (id: number) => api<void>(`/attachments/${id}`, { method: "DELETE" }),
};
