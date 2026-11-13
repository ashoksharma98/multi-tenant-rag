import { api } from "./client";
import type { SearchResponse } from "./types";

export const searchApi = {
  search: (query: string, topK = 5) => api.post<SearchResponse>("/search", { query, top_k: topK }),
};
