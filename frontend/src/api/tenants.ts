import { api } from "./client";
import type {
  CreditStatusResponse,
  InviteResponse,
  PendingInviteResponse,
  TenantResponse,
  UserRole,
} from "./types";

export const tenantsApi = {
  me: () => api.get<TenantResponse>("/tenants/me"),
  credits: () => api.get<CreditStatusResponse>("/tenants/me/credits"),
  listInvites: () => api.get<PendingInviteResponse[]>("/tenants/invites"),
  createInvite: (payload: { email: string; role: UserRole }) =>
    api.post<InviteResponse>("/tenants/invites", payload),
};
