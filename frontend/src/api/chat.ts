import { api } from "./client";
import type { ChatMessageResultResponse, ChatSessionDetailResponse, ChatSessionResponse } from "./types";

export const chatApi = {
  listSessions: () => api.get<ChatSessionResponse[]>("/chat/sessions"),
  createSession: (title?: string) => api.post<ChatSessionResponse>("/chat/sessions", { title }),
  getSession: (sessionId: string) => api.get<ChatSessionDetailResponse>(`/chat/sessions/${sessionId}`),
  deleteSession: (sessionId: string) => api.delete<void>(`/chat/sessions/${sessionId}`),
  sendMessage: (sessionId: string, message: string, topK = 5) =>
    api.post<ChatMessageResultResponse>(`/chat/sessions/${sessionId}/messages`, {
      message,
      top_k: topK,
    }),
};
