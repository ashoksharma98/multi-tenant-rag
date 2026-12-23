import { api } from "./client";
import type { DocumentDetailResponse, DocumentResponse, DocumentUploadResponse } from "./types";

export const documentsApi = {
  list: () => api.get<DocumentResponse[]>("/documents"),
  status: (id: string) => api.get<DocumentResponse>(`/documents/${id}/status`),
  detail: (id: string) => api.get<DocumentDetailResponse>(`/documents/${id}`),
  /** Admins only. */
  remove: (id: string) => api.delete<void>(`/documents/${id}`),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return api.postForm<DocumentUploadResponse>("/documents/upload", form);
  },
};

/** Backend's DocumentExtractor only understands these (see app/services/extractor.py). */
export const ACCEPTED_DOCUMENT_TYPES = [".pdf", ".txt", ".md"];
export const MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024; // must match settings.MAX_UPLOAD_SIZE_BYTES
