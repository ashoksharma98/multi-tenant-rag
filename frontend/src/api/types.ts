// Mirrors app/schemas/*.py field-for-field (snake_case kept as-is -- this is
// an internal tool, not a public SDK, so matching the wire format exactly
// makes it trivial to cross-check against the backend when something looks
// wrong, instead of hunting through a camelCase transform layer).

export type UserRole = "admin" | "member";

export interface UserResponse {
  id: string;
  email: string;
  full_name: string | null;
  role: UserRole;
  tenant_id: string;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: UserResponse;
}

export interface TenantResponse {
  id: string;
  name: string;
  slug: string;
  is_active: boolean;
}

export interface CreditStatusResponse {
  plan_code: string;
  plan_name: string;
  credit_balance: number;
  trial_ends_at: string | null;
  next_refill_at: string | null;
}

export interface InviteResponse {
  id: string;
  email: string;
  role: UserRole;
  invite_token: string;
  expires_at: string;
  created_at: string;
}

export interface PendingInviteResponse {
  id: string;
  email: string;
  role: UserRole;
  expires_at: string;
  created_at: string;
  accepted_at: string | null;
  already_registered: boolean;
}

export type DocumentStatus = "pending" | "processing" | "completed" | "failed";

export interface DocumentResponse {
  id: string;
  title: string;
  file_type: string;
  file_size_bytes: number;
  status: DocumentStatus;
  tenant_id: string;
  error_message: string | null;
  /** PDF pages left out for having little or no text; `warning` says so in words. */
  skipped_pages: number[];
  warning: string | null;
  created_at: string;
}

export interface DocumentUploadResponse extends DocumentResponse {
  is_duplicate: boolean;
}

export interface DocumentChunkResponse {
  id: string;
  chunk_index: number;
  page_number: number | null;
  section: string | null;
  content: string;
  created_at: string;
}

export interface DocumentDetailResponse extends DocumentResponse {
  chunks: DocumentChunkResponse[];
}

export interface SearchResultChunk {
  chunk_id: string;
  document_id: string;
  content: string;
  chunk_index: number;
  page_number: number | null;
  section: string | null;
  score: number;
}

/** A [Chunk N] reference in an answer, verified against the retrieved chunks. */
export interface Citation {
  number: number;
  chunk_id: string;
  document_id: string;
  page_number: number | null;
  section: string | null;
  quote: string;
}

export interface CitationCheck {
  citations: Citation[];
  /** Cited chunk numbers that were never retrieved. */
  invalid_citations: number[];
}

export interface SearchResponse {
  query: string;
  total_results: number;
  results: SearchResultChunk[];
}

export interface RAGQueryResponse extends CitationCheck {
  /** Nothing relevant was found, so the LLM was not called. */
  refused: boolean;
  query: string;
  answer: string;
  sources: SearchResultChunk[];
}

export type ChatRole = "user" | "assistant";

export interface ChatSessionResponse {
  id: string;
  title: string;
  tenant_id: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessageResponse {
  id: string;
  role: ChatRole;
  content: string;
  created_at: string;
}

export interface ChatSessionDetailResponse extends ChatSessionResponse {
  messages: ChatMessageResponse[];
}

export interface ChatMessageResultResponse extends CitationCheck {
  refused: boolean;
  session_id: string;
  user_message: string;
  assistant_response: string;
  sources: SearchResultChunk[];
}

export interface UsageLogResponse {
  id: string;
  tenant_id: string;
  user_id: string | null;
  endpoint: string;
  query_text: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  credits_charged: number;
  latency_ms: number;
  chunks_retrieved: number;
  created_at: string;
}

export interface TenantUsageSummary {
  tenant_id: string;
  total_queries: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_tokens_consumed: number;
  total_credits_charged: number;
  avg_latency_ms: number;
}

export interface ApiErrorBody {
  detail?: string | { msg: string }[] | unknown;
  /** Sent with unexpected errors (500). */
  request_id?: string;
}
