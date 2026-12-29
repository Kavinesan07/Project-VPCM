import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import ProtectedRoute from "./components/ProtectedRoute";
import { AuthProvider } from "./context/AuthContext";
import Admin from "./pages/Admin";
import Approvals from "./pages/Approvals";
import Dashboard from "./pages/Dashboard";
import InvitationsQuotations from "./pages/InvitationsQuotations";
import Login from "./pages/Login";
import PurchaseOrders from "./pages/PurchaseOrders";
import Register from "./pages/Register";
import Requirements from "./pages/Requirements";
import VendorDirectory from "./pages/VendorDirectory";
import VendorOnboarding from "./pages/VendorOnboarding";
import VerificationQueue from "./pages/VerificationQueue";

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
              <ProtectedRoute allowedRoles={["VENDOR"]}>
                <VendorOnboarding />
              </ProtectedRoute>
            }
          />
          <Route
            path="/invitations"
            element={
              <ProtectedRoute allowedRoles={["VENDOR"]}>
                <InvitationsQuotations />
              </ProtectedRoute>
            }
          />
          <Route
            path="/verification"
            element={
              <ProtectedRoute allowedRoles={["VERIFICATION_OFFICER", "COMPLIANCE_MANAGER"]}>
                <VerificationQueue />
              </ProtectedRoute>
            }
          />
          <Route
            path="/vendors"
            element={
              <ProtectedRoute
                allowedRoles={[
                  "VERIFICATION_OFFICER",
                  "COMPLIANCE_MANAGER",
                  "PROCUREMENT_OFFICER",
                  "AUDITOR",
                  "ADMIN",
                  "SENIOR_FINANCE_APPROVER",
                ]}
              >
                <VendorDirectory />
              </ProtectedRoute>
            }
          />
          <Route
            path="/requirements"
            element={
              <ProtectedRoute allowedRoles={["PROCUREMENT_OFFICER", "EVALUATOR"]}>
                <Requirements />
              </ProtectedRoute>
            }
          />
          <Route
            path="/approvals"
            element={
              <ProtectedRoute
                allowedRoles={[
                  "PROCUREMENT_OFFICER",
                  "APPROVER",
                  "SENIOR_FINANCE_APPROVER",
                  "AUDITOR",
                  "ADMIN",
                ]}
              >
                <Approvals />
              </ProtectedRoute>
            }
          />
          <Route
            path="/purchase-orders"
            element={
              <ProtectedRoute
                allowedRoles={[
                  "VENDOR",
                  "PROCUREMENT_OFFICER",
                  "APPROVER",
                  "SENIOR_FINANCE_APPROVER",
                  "RECEIVING_OFFICER",
                  "AUDITOR",
                  "ADMIN",
                ]}
              >
                <PurchaseOrders />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin"
            element={
              <ProtectedRoute allowedRoles={["ADMIN", "AUDITOR"]}>
                <Admin />
              </ProtectedRoute>
            }
          />
          <Route
            path="/audit-logs"
            element={
              <ProtectedRoute allowedRoles={["AUDITOR"]}>
                <Admin />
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
