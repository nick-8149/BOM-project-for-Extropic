import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import Layout from './layouts/Layout';
import DashboardPage from './pages/DashboardPage';
import PartSearchPage from './pages/PartSearchPage';
import PartDetailPage from './pages/PartDetailPage';
import ManufacturersPage from './pages/ManufacturersPage';
import SuppliersPage from './pages/SuppliersPage';
import BOMUploadPage from './pages/BOMUploadPage';
import BOMResultsPage from './pages/BOMResultsPage';
import LifecyclePage from './pages/LifecyclePage';
import CompliancePage from './pages/CompliancePage';
import ReplacementsPage from './pages/ReplacementsPage';
import AIReplacementsPage from './pages/AIReplacementsPage';
import ReportsPage from './pages/ReportsPage';
import AlertsPage from './pages/AlertsPage';
import AdminPage from './pages/AdminPage';
import LoginPage from './pages/LoginPage';
import IdentityResolutionPage from './pages/IdentityResolutionPage';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ToastProvider } from './context/ToastContext';

function AdminRoute({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  if (!user || user.role !== 'admin') {
    return (
      <div className="max-w-lg mx-auto mt-16 bg-slate-900 border border-red-500/30 rounded-2xl p-8 text-center space-y-4">
        <div className="text-xs font-bold uppercase tracking-widest text-red-400">HTTP 403 • Restricted Access</div>
        <h2 className="text-xl font-bold text-slate-100">Administrator Privileges Required</h2>
        <p className="text-sm text-slate-400">
          Your account ({user?.role || 'guest'}) is not authorized to access administration controls.
        </p>
        <a
          href="/"
          className="inline-block bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold px-4 py-2 rounded-lg transition-colors"
        >
          Return to Dashboard
        </a>
      </div>
    );
  }
  return <>{children}</>;
}

function ProtectedRoutes() {
  const { user, isLoading } = useAuth();

  if (isLoading) {
    return (
      <div className="min-h-screen bg-slate-950 flex items-center justify-center">
        {/* Loading skeleton for authentication state */}
        <div className="space-y-4 w-64 text-center">
          <div className="h-8 w-32 bg-slate-900 border border-slate-800 rounded-xl shimmer-bg mx-auto" />
          <div className="text-xs text-slate-500 font-bold uppercase tracking-widest animate-pulse">Authenticating Session...</div>
        </div>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  return (
    <Layout>
      <Routes>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/upload" element={<BOMUploadPage />} />
        <Route path="/bom/:bomId" element={<BOMResultsPage />} />
        <Route path="/identity-resolution" element={<IdentityResolutionPage />} />
        <Route path="/search" element={<PartSearchPage />} />
        <Route path="/parts/:partId" element={<PartDetailPage />} />
        <Route path="/manufacturers" element={<ManufacturersPage />} />
        <Route path="/suppliers" element={<SuppliersPage />} />
        <Route path="/lifecycle" element={<LifecyclePage />} />
        <Route path="/compliance" element={<CompliancePage />} />
        <Route path="/replacements" element={<ReplacementsPage />} />
        <Route path="/ai-replacements" element={<AIReplacementsPage />} />
        <Route path="/alerts" element={<AlertsPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/admin" element={<AdminRoute><AdminPage /></AdminRoute>} />
      </Routes>
    </Layout>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/*" element={<ProtectedRoutes />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ToastProvider>
  );
}
