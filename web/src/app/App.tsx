import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { ApiError } from "../api/client";
import { AuthProvider, useAuth } from "../auth/AuthContext";
import { ResetPasswordPage } from "../auth/PasswordPages";
import { SignInPage } from "../auth/SignInPage";
import { I18nProvider } from "../i18n";
import { CoursesPage } from "../features/courses/CoursesPage";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { OfflinePage } from "../features/offline/OfflinePage";
import { AppShell } from "./AppShell";
import { quietly } from "./entry";
import { ErrorBoundary } from "./ErrorBoundary";
import { UpdateGate } from "./update";

// The dashboard ships with the app. These pages are where people go from there: fetched as soon as
// the first screen is up (preloadPages), so opening one doesn't wait for its code.
const often = {
  StudyPage: () => import("../features/study/StudyPage"),
  CourseLayout: () => import("../features/curriculum/CourseLayout"),
  CourseOverview: () => import("../features/curriculum/CourseOverview"),
  ChapterPage: () => import("../features/curriculum/ChapterPage"),
  TopicPage: () => import("../features/curriculum/TopicPage"),
  ConceptPage: () => import("../features/curriculum/ConceptPage"),
  CourseMaterialPage: () => import("../features/material/MaterialPanel"),
  ReviewHubPage: () => import("../features/home/HomePage"),
  ReviewQueuePage: () => import("../features/home/ReviewQueuePage"),
  ProgressPage: () => import("../features/progress/ProgressPage"),
};
const StudyPage = lazy(() => often.StudyPage().then((m) => ({ default: m.StudyPage })));
const CourseLayout = lazy(() => often.CourseLayout().then((m) => ({ default: m.CourseLayout })));
const CourseOverview = lazy(() => often.CourseOverview().then((m) => ({ default: m.CourseOverview })));
const ChapterPage = lazy(() => often.ChapterPage().then((m) => ({ default: m.ChapterPage })));
const TopicPage = lazy(() => often.TopicPage().then((m) => ({ default: m.TopicPage })));
const ConceptPage = lazy(() => often.ConceptPage().then((m) => ({ default: m.ConceptPage })));
const CourseMaterialPage = lazy(() => often.CourseMaterialPage().then((m) => ({ default: m.CourseMaterialPage })));
const ReviewHubPage = lazy(() => often.ReviewHubPage().then((m) => ({ default: m.ReviewHubPage })));
const ReviewQueuePage = lazy(() => often.ReviewQueuePage().then((m) => ({ default: m.ReviewQueuePage })));
const ProgressPage = lazy(() => often.ProgressPage().then((m) => ({ default: m.ProgressPage })));

// Pages most visits never open are fetched when first opened.
const AdminPage = lazy(() => import("../features/admin/AdminPage").then((m) => ({ default: m.AdminPage })));
const ProposalPage = lazy(() => import("../features/curriculum/ProposalPage").then((m) => ({ default: m.ProposalPage })));
const QuestionsPage = lazy(() => import("../features/curriculum/QuestionsPage").then((m) => ({ default: m.QuestionsPage })));
const ChatThreadPage = lazy(() => import("../features/community/ChatPage").then((m) => ({ default: m.ChatThreadPage })));
const CourseLeaderboardPage = lazy(() => import("../features/community/CourseLeaderboardPage").then((m) => ({ default: m.CourseLeaderboardPage })));
const CommunityPage = lazy(() => import("../features/community/CommunityPage").then((m) => ({ default: m.CommunityPage })));
const ProfilePage = lazy(() => import("../features/community/CommunityPage").then((m) => ({ default: m.ProfilePage })));
const NotificationsPage = lazy(() => import("../features/notifications/NotificationsPage").then((m) => ({ default: m.NotificationsPage })));
const GuidePage = lazy(() => import("../features/guide/GuidePage").then((m) => ({ default: m.GuidePage })));
const ListingPage = lazy(() => import("../features/marketplace/ListingPage").then((m) => ({ default: m.ListingPage })));
const MarketplacePage = lazy(() => import("../features/marketplace/MarketplacePage").then((m) => ({ default: m.MarketplacePage })));
const SalesPage = lazy(() => import("../features/marketplace/SalesPage").then((m) => ({ default: m.SalesPage })));
const SettingsPage = lazy(() => import("../features/settings/SettingsPage").then((m) => ({ default: m.SettingsPage })));
const ActivityPage = lazy(() => import("../features/dashboard/ActivityPage").then((m) => ({ default: m.ActivityPage })));
const PrivacyPage = lazy(() => import("../features/privacy/PrivacyPage").then((m) => ({ default: m.PrivacyPage })));
const WeakSpotsPage = lazy(() => import("../features/curriculum/WeakSpotsPage").then((m) => ({ default: m.WeakSpotsPage })));

/** Fetches the pages people open most, once the browser has nothing better to do. */
export function preloadPages(): void {
  const load = () => Object.values(often).forEach((page) => void quietly(page));
  if ("requestIdleCallback" in window) window.requestIdleCallback(load, { timeout: 4000 });
  else setTimeout(load, 1500); // Safari
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        // Retrying a 4xx can't help; a network blip can.
        retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
        refetchOnWindowFocus: true,
      },
    },
  });
}

function CourseMaterialRoute() {
  const { courseId = "" } = useParams();
  return <CourseMaterialPage courseId={courseId} />;
}

export function AppRoutes() {
  return (
    <I18nProvider>
      <UpdateGate>
      {(pathname) => (
      <ErrorBoundary resetKey={pathname}>
      <Suspense fallback={<div className="state" role="status" aria-busy="true" />}>
      <Routes>
        {/* A reset link must open whether or not this browser is signed in. */}
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="*" element={<SignedInRoutes />} />
      </Routes>
      </Suspense>
      </ErrorBoundary>
      )}
      </UpdateGate>
    </I18nProvider>
  );
}

/** Signing in always leads to the dashboard, whatever page was asked for or open before. */
function SignInRoute() {
  const { pathname, search } = useLocation();
  // The query stays: an invitation link carries its code there.
  return pathname === "/" ? <SignInPage /> : <Navigate to={{ pathname: "/", search }} replace />;
}

function SignedInRoutes() {
  const { isSignedIn } = useAuth();
  if (!isSignedIn) {
    return (
      <Routes>
        <Route path="/privacy" element={<PrivacyPage signedIn={false} />} />
        <Route path="*" element={<SignInRoute />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/study/:courseId" element={<StudyPage />} />
      {/* Outside the shell, whose data needs the network; loaded with the app, so it opens offline. */}
      <Route path="/offline/:courseId" element={<OfflinePage />} />
      <Route element={<AppShell />}>
        <Route index element={<DashboardPage />} />
        <Route path="courses" element={<CoursesPage />} />
        <Route path="courses/:courseId" element={<CourseLayout />}>
          <Route index element={<CourseOverview />} />
          <Route path="chapters/:chapterId" element={<ChapterPage />} />
          <Route path="topics/:topicId" element={<TopicPage />} />
          <Route path="concepts/:conceptId" element={<ConceptPage />} />
          <Route path="proposals/:proposalId" element={<ProposalPage />} />
          <Route path="material" element={<CourseMaterialRoute />} />
          <Route path="questions" element={<QuestionsPage />} />
          <Route path="weak-spots" element={<WeakSpotsPage />} />
          <Route path="leaderboard" element={<CourseLeaderboardPage />} />
        </Route>
        <Route path="review" element={<ReviewHubPage />} />
        <Route path="review/:courseId" element={<ReviewQueuePage />} />
        <Route path="progress" element={<ProgressPage />} />
        <Route path="activity" element={<ActivityPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="admin" element={<AdminPage />} />
        <Route path="guide" element={<GuidePage />} />
        <Route path="privacy" element={<PrivacyPage />} />
        <Route path="community" element={<CommunityPage />} />
        <Route path="community/friends" element={<CommunityPage tab="friends" />} />
        <Route path="community/messages" element={<CommunityPage tab="messages" />} />
        <Route path="community/messages/:userId" element={<ChatThreadPage />} />
        <Route path="community/users/:userId" element={<ProfilePage />} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="marketplace" element={<MarketplacePage />} />
        <Route path="marketplace/sales" element={<SalesPage />} />
        <Route path="marketplace/:listingId" element={<ListingPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export function App({ queryClient }: { queryClient?: QueryClient }) {
  const [client] = useState(() => queryClient ?? createQueryClient());
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
