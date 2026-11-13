import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuthStore } from "@/store/authStore";

/** Renders child routes only for signed-in users; otherwise sends them to /login. */
export function ProtectedRoute() {
  const isAuthenticated = useAuthStore((s) => s.accessToken !== null);
  const location = useLocation();
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <Outlet />;
}

/** Login/signup are pointless once signed in, so bounce those users to the app. */
export function PublicOnlyRoute() {
  const isAuthenticated = useAuthStore((s) => s.accessToken !== null);
  if (isAuthenticated) return <Navigate to="/" replace />;
  return <Outlet />;
}
