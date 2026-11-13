import { api } from "./client";
import type { TokenResponse, UserResponse } from "./types";

export interface SignupPayload {
  tenant_name: string;
  full_name: string;
  email: string;
  password: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface AcceptInvitePayload {
  invite_token: string;
  full_name: string;
  password: string;
}

export const authApi = {
  signup: (payload: SignupPayload) => api.post<TokenResponse>("/auth/signup", payload),
  login: (payload: LoginPayload) => api.post<TokenResponse>("/auth/login", payload),
  acceptInvite: (payload: AcceptInvitePayload) =>
    api.post<TokenResponse>("/auth/invites/accept", payload),
  logout: (refreshToken: string) => api.post<void>("/auth/logout", { refresh_token: refreshToken }),
  me: () => api.get<UserResponse>("/auth/me"),
};
