import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { ProtectedRoute, PublicOnlyRoute } from "@/components/layout/ProtectedRoute";
import { LoginPage } from "@/routes/auth/LoginPage";
import { SignupPage } from "@/routes/auth/SignupPage";
import { AcceptInvitePage } from "@/routes/auth/AcceptInvitePage";
import { DashboardPage } from "@/routes/DashboardPage";
import { DocumentsPage } from "@/routes/documents/DocumentsPage";
import { DocumentDetailPage } from "@/routes/documents/DocumentDetailPage";
import { ChatLayout } from "@/routes/chat/ChatLayout";
import { ChatEmptyState } from "@/routes/chat/ChatEmptyState";
import { ChatSessionView } from "@/routes/chat/ChatSessionView";
import { ExplorePage } from "@/routes/explore/ExplorePage";
import { TeamPage } from "@/routes/team/TeamPage";
import { UsageLogsPage } from "@/routes/analytics/UsageLogsPage";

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
