import React, { useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../context/useAuth";
import { rolePages } from "../data/navigation";

export default function Sidebar({ children }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);

  const links = rolePages[user?.role] || rolePages.VENDOR;
  const displayName = user?.full_name || user?.email || "VPCM User";
  const initials = displayName
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true, state: { scrollToLogin: true } });
  };

  const sidebarContent = (
    <div className="vpcm-sidebar text-white d-flex flex-column justify-content-between min-vh-100 p-3">
      <div>
        {/* Brand */}
        <div className="d-flex align-items-center justify-content-between px-2 py-2 mb-4">
          <div className="d-flex align-items-center gap-2">
            <div className="brand-icon rounded-3 d-grid align-items-center justify-content-center fs-5">
              <i className="bi bi-buildings-fill"></i>
            </div>
            <div>
              <div className="brand-text fs-5 fw-bold lh-1">VPCM</div>
              <small className="text-white-50" style={{ fontSize: 11 }}>
                Phase 1 · Core
              </small>
            </div>
          </div>

          <button
            type="button"
            className="btn btn-sm btn-outline-light d-lg-none"
            onClick={() => setMobileOpen(false)}
            aria-label="Close sidebar"
          >
            <i className="bi bi-x-lg"></i>
          </button>
        </div>

        {/* Workspace Navigation */}
        <div
          className="text-uppercase text-white-50 fw-semibold px-2 mb-2"
          style={{ fontSize: 11, letterSpacing: "0.08em" }}
        >
          Workspace
        </div>

        <nav className="nav flex-column gap-1">
          {links.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) =>
                `nav-link vpcm-nav-link rounded-3 px-3 py-2 d-flex align-items-center gap-2 ${
                  isActive ? "active" : ""
                }`
              }
            >
              <i className={`bi bi-${item.icon}`}></i>
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>
      </div>

      {/* Bottom User Card */}
      <div className="pt-3 border-top border-white border-opacity-10">
        <div className="d-flex align-items-center gap-2 p-2 rounded-3 bg-white bg-opacity-10 mb-2">
          <div
            className="rounded-circle bg-info text-dark fw-bold d-flex align-items-center justify-content-center flex-shrink-0"
            style={{ width: 38, height: 38, fontSize: 13 }}
          >
            {initials || "VP"}
          </div>
          <div className="overflow-hidden">
            <div className="fw-semibold small text-truncate">{displayName}</div>
            <div className="text-info text-truncate" style={{ fontSize: 11 }}>
              {user?.role}
            </div>
          </div>
        </div>

        <button
          type="button"
          onClick={handleLogout}
          className="btn btn-outline-light btn-sm w-100 d-flex align-items-center justify-content-center gap-2"
        >
          <i className="bi bi-box-arrow-right"></i>
          Logout
        </button>
      </div>
    </div>
  );

  return (
    <div className="d-flex min-vh-100 bg-light">
      {/* Desktop Sidebar */}
      <aside className="d-none d-lg-block flex-shrink-0">
        <div className="sticky-top">{sidebarContent}</div>
      </aside>

      {/* Mobile Sidebar Overlay */}
      {mobileOpen && (
        <div
          className="position-fixed top-0 start-0 w-100 h-100 d-lg-none"
          style={{ zIndex: 1050, backgroundColor: "rgba(0,0,0,0.45)" }}
          onClick={() => setMobileOpen(false)}
        >
          <aside
            className="h-100"
            style={{ width: 260 }}
            onClick={(e) => e.stopPropagation()}
          >
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-grow-1 d-flex flex-column min-w-0">
        <header className="bg-white border-bottom px-4 py-3 d-flex align-items-center justify-content-between">
          <div className="d-flex align-items-center gap-2">
            <button
              type="button"
              className="btn btn-outline-secondary btn-sm d-lg-none"
              onClick={() => setMobileOpen(true)}
              aria-label="Open sidebar"
            >
              <i className="bi bi-list fs-5"></i>
            </button>
            <span className="fw-semibold text-dark">
              Vendor Onboarding & Procurement Compliance
            </span>
          </div>

          <div className="d-flex align-items-center gap-2">
            <span className="badge p-2 text-dark">{user?.role}</span>
            <span className="text-muted small d-none d-md-inline">
              {user?.email}
            </span>
          </div>
        </header>

        <main className="flex-grow-1 p-4">{children}</main>
      </div>
    </div>
  );
}
