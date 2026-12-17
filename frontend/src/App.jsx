import { Routes, Route, Navigate } from 'react-router-dom';
import { lazy, Suspense, useEffect } from 'react';
import Layout from './components/Layout';
import Campaigns from './pages/Campaigns';
import AddCampaign from './pages/AddCampaign';
import CampaignDetail from './pages/CampaignDetail';
import Inboxes from './pages/Inboxes';
import Schedule from './pages/Schedule';
import Settings from './pages/Settings';
import Analytics from './pages/Analytics';
import Unibox from './pages/Unibox';
import DeliverabilityTips from './pages/DeliverabilityTips';
import SystemHealth from './pages/SystemHealth';
import Leads from './pages/Leads';
import LeadDetail from './pages/LeadDetail';
import Notifications from './pages/Notifications';
import Login from './pages/Login';
import MobileLayout from './pages/mobile/MobileLayout';
import MobileReplies from './pages/mobile/MobileReplies';
import MobileReplyDetail from './pages/mobile/MobileReplyDetail';
import MobileSettings from './pages/mobile/MobileSettings';
import { api } from './api';
import { AuthProvider, useAuth } from './context/AuthContext';
import { CommandCenterAccessProvider, useCommandCenterAccess } from './context/CommandCenterAccess';
import SplashScreen from './components/SplashScreen';
import { isPhoneApp, wantsDesktopView } from './utils/phone';
import { DarkModeProvider } from './context/DarkModeContext';
import { SystemHealthProvider } from './context/SystemHealthContext';
import { NotificationsProvider } from './context/NotificationsContext';

const CommandCenter = lazy(() => import('./pages/command/ConnectedCommandCenter'));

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

function CommandCenterGate({ children, fallback }) {
  const access = useCommandCenterAccess();
  if (access === 'loading') {
    return <p role="status" className="p-4">Zugriff wird geprüft …</p>;
  }
  return access === 'allowed' ? children : <Navigate to={fallback} replace />;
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
    <Routes>
      <Route path="/login" element={
        user ? <Navigate to="/" replace /> : <Login />
      } />
      {/* Phone app (installable PWA / Android app): own shell, no desktop sidebar */}
      <Route path="/m" element={<ProtectedRoute><MobileLayout /></ProtectedRoute>}>
        <Route index element={<Navigate to="/m/replies" replace />} />
        <Route path="replies" element={<MobileReplies />} />
        <Route path="replies/:id" element={<MobileReplyDetail />} />
        <Route path="settings" element={<MobileSettings />} />
        <Route path="overview" element={<CommandCenterGate fallback="/m/replies"><Suspense fallback={<p role="status" className="p-4">Übersicht lädt …</p>}><CommandCenter surface="mobile" /></Suspense></CommandCenterGate>} />
        <Route path="*" element={<Navigate to="/m/replies" replace />} />
      </Route>
      <Route path="/*" element={
        <ProtectedRoute>
          <DesktopGate>
          <Layout>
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
              <Route path="/command-center" element={<CommandCenterGate fallback="/analytics"><Suspense fallback={<p role="status" className="p-4">Übersicht lädt …</p>}><div className="min-h-0 flex-1 overflow-y-auto"><CommandCenter surface="desktop" /></div></Suspense></CommandCenterGate>} />
              <Route path="/settings" element={<Settings />} />
              <Route path="/deliverability-tips" element={<DeliverabilityTips />} />
              <Route path="/system-health" element={<SystemHealth />} />
              <Route path="/notifications" element={<Notifications />} />
              <Route path="*" element={<Navigate to="/" />} />
            </Routes>
          </Layout>
          </DesktopGate>
        </ProtectedRoute>
      } />
    </Routes>
  );
}

export default function App() {
  return (
    <DarkModeProvider>
      <AuthProvider>
        <SystemHealthProvider>
          <NotificationsProvider>
            <CommandCenterAccessProvider><AppRoutes /></CommandCenterAccessProvider>
          </NotificationsProvider>
        </SystemHealthProvider>
      </AuthProvider>
    </DarkModeProvider>
  );
}
