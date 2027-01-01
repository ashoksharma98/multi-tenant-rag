import { lazy } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { ProtectedRoute, PublicOnlyRoute } from "@/components/layout/ProtectedRoute";
import { LoginPage } from "@/routes/auth/LoginPage";
import { SignupPage } from "@/routes/auth/SignupPage";
import { AcceptInvitePage } from "@/routes/auth/AcceptInvitePage";

// Each screen is loaded when it is first opened.
const DashboardPage = lazy(() => import("@/routes/DashboardPage").then((m) => ({ default: m.DashboardPage })));
const DocumentsPage = lazy(() => import("@/routes/documents/DocumentsPage").then((m) => ({ default: m.DocumentsPage })));
const DocumentDetailPage = lazy(() => import("@/routes/documents/DocumentDetailPage").then((m) => ({ default: m.DocumentDetailPage })));
const ChatLayout = lazy(() => import("@/routes/chat/ChatLayout").then((m) => ({ default: m.ChatLayout })));
const ChatEmptyState = lazy(() => import("@/routes/chat/ChatEmptyState").then((m) => ({ default: m.ChatEmptyState })));
const ChatSessionView = lazy(() => import("@/routes/chat/ChatSessionView").then((m) => ({ default: m.ChatSessionView })));
const ExplorePage = lazy(() => import("@/routes/explore/ExplorePage").then((m) => ({ default: m.ExplorePage })));
const TeamPage = lazy(() => import("@/routes/team/TeamPage").then((m) => ({ default: m.TeamPage })));
const UsageLogsPage = lazy(() => import("@/routes/analytics/UsageLogsPage").then((m) => ({ default: m.UsageLogsPage })));

export default function App() {
  return (
    <Routes>
      <Route element={<PublicOnlyRoute />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/signup" element={<SignupPage />} />
      </Route>
      {/* Reachable even while authenticated as a different user -- it's a
          one-time action tied to the invite token, not a general auth page. */}
      <Route path="/accept-invite" element={<AcceptInvitePage />} />

      <Route element={<ProtectedRoute />}>
        <Route element={<AppShell />}>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/documents/:id" element={<DocumentDetailPage />} />
          <Route path="/chat" element={<ChatLayout />}>
            <Route index element={<ChatEmptyState />} />
            <Route path=":sessionId" element={<ChatSessionView />} />
          </Route>
          <Route path="/explore" element={<ExplorePage />} />
          <Route path="/analytics/logs" element={<UsageLogsPage />} />
          <Route path="/team" element={<TeamPage />} />
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
