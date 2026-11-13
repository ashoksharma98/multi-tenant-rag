import { api } from "./client";
import type { TenantUsageSummary, UsageLogResponse } from "./types";

export const analyticsApi = {
  summary: () => api.get<TenantUsageSummary>("/analytics/summary"),
  logs: (limit = 50) => api.get<UsageLogResponse[]>(`/analytics/logs?limit=${limit}`),
};
