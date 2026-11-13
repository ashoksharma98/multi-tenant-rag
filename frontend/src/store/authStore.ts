import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { TokenResponse, UserResponse } from "@/api/types";

interface AuthState {
  accessToken: string | null;
  refreshToken: string | null;
  user: UserResponse | null;
  setSession: (tokens: TokenResponse) => void;
  setUser: (user: UserResponse) => void;
  clearSession: () => void;
  isAuthenticated: () => boolean;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      accessToken: null,
      refreshToken: null,
      user: null,

      setSession: (tokens) =>
        set({
          accessToken: tokens.access_token,
          refreshToken: tokens.refresh_token,
          user: tokens.user,
        }),

      setUser: (user) => set({ user }),

      clearSession: () => set({ accessToken: null, refreshToken: null, user: null }),

      isAuthenticated: () => get().accessToken !== null,
    }),
    {
      // Persisted so a page reload doesn't log the user out. Tokens are
      // Bearer tokens sent explicitly in the Authorization header (never as
      // cookies), so this carries the usual localStorage/XSS caveat -- same
      // tradeoff as most SPA-with-Bearer-token setups.
      name: "ai-engine-auth",
    }
  )
);
