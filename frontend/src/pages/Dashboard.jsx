import React from "react";
import Sidebar from "../components/Sidebar";
import { useAuth } from "../context/useAuth";

export default function Dashboard() {
  const { user } = useAuth();

  return (
    <Sidebar>
      <div className="card border-0 shadow-sm rounded-4 p-4">
        <h2 className="fw-bold mb-2">Welcome, {user?.full_name || user?.email}</h2>
        <p className="text-muted mb-4">
          Authenticated via JWT token (<code>GET /api/v1/me</code>).
        </p>

        <div className="row g-3">
          <div className="col-md-4">
            <div className="p-3 bg-light rounded-3 border">
              <div className="text-muted small">User ID</div>
              <div className="fw-bold fs-5">{user?.id}</div>
            </div>
          </div>
          <div className="col-md-4">
            <div className="p-3 bg-light rounded-3 border">
              <div className="text-muted small">Role</div>
              <div className="fw-bold fs-5">{user?.role}</div>
            </div>
          </div>
          <div className="col-md-4">
            <div className="p-3 bg-light rounded-3 border">
              <div className="text-muted small">Vendor ID</div>
              <div className="fw-bold fs-5">{user?.vendor_id ?? "Internal"}</div>
            </div>
          </div>
        </div>
      </div>
    </Sidebar>
  );
}
