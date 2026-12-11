import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import ProtectedRoute from "./components/ProtectedRoute";
import Sidebar from "./components/Sidebar";
import { AuthProvider } from "./context/AuthContext";
import Dashboard from "./pages/Dashboard";
import InvitationsQuotations from "./pages/InvitationsQuotations";
import Login from "./pages/Login";
import Register from "./pages/Register";
import Requirements from "./pages/Requirements";
import VendorDirectory from "./pages/VendorDirectory";
import VendorOnboarding from "./pages/VendorOnboarding";
import VerificationQueue from "./pages/VerificationQueue";

function ModulePlaceholder({ title }) {
  return (
    <Sidebar>
      <div className="card surface-card shadow-sm rounded-4 p-4">
        <h3 className="fw-bold mb-2">{title}</h3>
        <p className="text-secondary mb-0">
          This module will be connected as its backend endpoints are implemented.
        </p>
      </div>
    </Sidebar>
  );
}

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<Navigate to="/login" replace />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <Dashboard />
              </ProtectedRoute>
            }
          />
          <Route
            path="/vendor/onboarding"
            element={
              <ProtectedRoute>
                <VendorOnboarding />
              </ProtectedRoute>
            }
          />
          <Route
            path="/invitations"
            element={
              <ProtectedRoute>
                <InvitationsQuotations />
              </ProtectedRoute>
            }
          />
          <Route
            path="/verification"
            element={
              <ProtectedRoute>
                <VerificationQueue />
              </ProtectedRoute>
            }
          />
          <Route
            path="/vendors"
            element={
              <ProtectedRoute>
                <VendorDirectory />
              </ProtectedRoute>
            }
          />
          <Route
            path="/requirements"
            element={
              <ProtectedRoute>
                <Requirements />
              </ProtectedRoute>
            }
          />
          <Route
            path="/approvals"
            element={
              <ProtectedRoute>
                <ModulePlaceholder title="Approval Queue" />
              </ProtectedRoute>
            }
          />
          <Route
            path="/purchase-orders"
            element={
              <ProtectedRoute>
                <ModulePlaceholder title="Purchase Orders" />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin"
            element={
              <ProtectedRoute>
                <ModulePlaceholder title="Admin & Audit Log" />
              </ProtectedRoute>
            }
          />
          <Route path="*" element={<Navigate to="/login" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
