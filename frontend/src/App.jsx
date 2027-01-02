import { Routes, Route, Navigate } from 'react-router-dom';
import { Suspense, lazy, useEffect } from 'react';
import { api } from './api';
import { AuthProvider, useAuth } from './context/AuthContext';
import SplashScreen from './components/SplashScreen';
import { isPhoneApp, wantsDesktopView } from './utils/phone';
import { DarkModeProvider } from './context/DarkModeContext';
import { SystemHealthProvider } from './context/SystemHealthContext';
import { NotificationsProvider } from './context/NotificationsContext';

// Desktop pages & layout are lazy-loaded so the mobile PWA (/m/*) never downloads
// Recharts, Quill, react-beautiful-dnd, or other desktop-only bundles.
const Layout = lazy(() => import('./components/Layout'));
const Campaigns = lazy(() => import('./pages/Campaigns'));
const AddCampaign = lazy(() => import('./pages/AddCampaign'));
const CampaignDetail = lazy(() => import('./pages/CampaignDetail'));
const Inboxes = lazy(() => import('./pages/Inboxes'));
const Schedule = lazy(() => import('./pages/Schedule'));
const Settings = lazy(() => import('./pages/Settings'));
const Analytics = lazy(() => import('./pages/Analytics'));
const Apps = lazy(() => import('./pages/Apps'));
const Unibox = lazy(() => import('./pages/Unibox'));
const DeliverabilityTips = lazy(() => import('./pages/DeliverabilityTips'));
const SystemHealth = lazy(() => import('./pages/SystemHealth'));
const Leads = lazy(() => import('./pages/Leads'));
const LeadDetail = lazy(() => import('./pages/LeadDetail'));
const Notifications = lazy(() => import('./pages/Notifications'));
const Login = lazy(() => import('./pages/Login'));

// Mobile command center routes (code-split per view, lightweight shell)
const MobileShell = lazy(() => import('./pages/mobile/MobileShell'));
const MobileHeute = lazy(() => import('./pages/mobile/MobileHeute'));
const MobileReplies = lazy(() => import('./pages/mobile/MobileReplies'));
const MobileReplyDetail = lazy(() => import('./pages/mobile/MobileReplyDetail'));
const MobileCrm = lazy(() => import('./pages/mobile/MobileCrm'));
const MobileZahlen = lazy(() => import('./pages/mobile/MobileZahlen'));
const MobileGehirn = lazy(() => import('./pages/mobile/MobileGehirn'));
const MobileSettings = lazy(() => import('./pages/mobile/MobileSettings'));

// Desktop command center (/cockpit/*): same data as /m/*, wide layouts. Lazy so /m/* never loads it.
const CockpitShell = lazy(() => import('./pages/cockpit/CockpitShell'));
const CockpitHeute = lazy(() => import('./pages/cockpit/CockpitHeute'));

function ProtectedRoute({ children }) {
  const { user, loading } = useAuth();
  if (loading) {
    return <SplashScreen />;
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

// On the phone app, the desktop shell is never the landing page.
function DesktopGate({ children }) {
  if (isPhoneApp() && !wantsDesktopView()) {
    return <Navigate to="/m/replies" replace />;
  }
  return children;
}

function AppRoutes() {
  const { user, loading } = useAuth();

  // Register this browser's IP as a known IP (auto-expires after 1 week)
  useEffect(() => {
    if (user) {
      api.post('/settings/known-ips/heartbeat', {}).catch(() => {});
    }
  }, [user]);

  if (loading) {
    return <SplashScreen />;
  }

  return (
    <Suspense fallback={<SplashScreen />}>
      <Routes>
        <Route path="/login" element={
          user ? <Navigate to="/" replace /> : <Login />
        } />
        {/* Phone app (installable PWA / Android app): 4-tab command center shell */}
        <Route path="/m" element={<ProtectedRoute><MobileShell /></ProtectedRoute>}>
          <Route index element={<Navigate to="/m/heute" replace />} />
          <Route path="heute" element={<MobileHeute />} />
          <Route path="replies" element={<MobileReplies />} />
          <Route path="replies/:id" element={<MobileReplyDetail />} />
          <Route path="crm" element={<MobileCrm />} />
          <Route path="zahlen" element={<MobileZahlen />} />
          <Route path="gehirn" element={<MobileGehirn />} />
          <Route path="settings" element={<MobileSettings />} />
          <Route path="*" element={<Navigate to="/m/heute" replace />} />
        </Route>
        <Route path="/*" element={
          <ProtectedRoute>
            <DesktopGate>
            <Layout>
              <Suspense fallback={null}>
                <Routes>
                  <Route path="/" element={<Analytics />} />
                  <Route path="/campaigns" element={<Campaigns />} />
                  <Route path="/campaigns/add" element={<AddCampaign />} />
                  <Route path="/campaigns/:id" element={<CampaignDetail />} />
                  <Route path="/leads" element={<Leads />} />
                  <Route path="/leads/:id" element={<LeadDetail />} />
                  <Route path="/inboxes" element={<Inboxes />} />
                  <Route path="/unibox" element={<Unibox />} />
                  <Route path="/schedule" element={<Schedule />} />
                  <Route path="/analytics" element={<Analytics />} />
                  <Route path="/apps" element={<Apps />} />
                  <Route path="/settings" element={<Settings />} />
                  <Route path="/deliverability-tips" element={<DeliverabilityTips />} />
                  <Route path="/system-health" element={<SystemHealth />} />
                  <Route path="/notifications" element={<Notifications />} />
                  <Route path="/cockpit" element={<CockpitShell />}>
                    <Route index element={<Navigate to="/cockpit/heute" replace />} />
                    <Route path="heute" element={<CockpitHeute />} />
                    <Route path="antworten" element={<MobileReplies />}>
                      <Route path=":id" element={<MobileReplyDetail />} />
                    </Route>
                    <Route path="crm" element={<MobileCrm />} />
                    <Route path="zahlen" element={<MobileZahlen />} />
                    <Route path="gehirn" element={<MobileGehirn />} />
                    <Route path="*" element={<Navigate to="/cockpit/heute" replace />} />
                  </Route>
                  <Route path="*" element={<Navigate to="/" />} />
                </Routes>
              </Suspense>
            </Layout>
            </DesktopGate>
          </ProtectedRoute>
        } />
      </Routes>
    </Suspense>
  );
}

export default function App() {
  return (
    <DarkModeProvider>
      <AuthProvider>
        <SystemHealthProvider>
          <NotificationsProvider>
            <AppRoutes />
          </NotificationsProvider>
        </SystemHealthProvider>
      </AuthProvider>
    </DarkModeProvider>
  );
}
