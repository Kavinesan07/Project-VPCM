import React, { useCallback, useEffect, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { apiRequest } from "../api";
import { useAuth } from "../context/useAuth";
import { rolePages } from "../data/navigation";
import BrandLogo from "./BrandLogo";
import Footer from "./Footer";

function resolveNotificationRoute(notif, role) {
  const entityType = (notif?.entity_type || "").toUpperCase();
  const eventType = (notif?.event_type || "").toUpperCase();

  if (
    role === "VENDOR" &&
    (eventType.includes("INVIT") || entityType === "INVITATION" || entityType === "QUOTATION")
  ) {
    return "/invitations";
  }

  switch (entityType) {
    case "VENDOR":
    case "VENDOR_DOCUMENT":
    case "VENDOR_MEMBER":
    case "VENDOR_CHANGE_REQUEST":
      if (role === "VENDOR") return "/vendor/onboarding";
      if (role === "VERIFICATION_OFFICER" || role === "COMPLIANCE_MANAGER") return "/verification";
      return "/vendors";
    case "REQUIREMENT":
    case "EVALUATION":
      if (role === "VENDOR") return "/invitations";
      if (role === "PROCUREMENT_OFFICER" || role === "EVALUATOR") return "/requirements";
      if (role === "APPROVER" || role === "SENIOR_FINANCE_APPROVER") return "/approvals";
      return "/dashboard";
    case "INVITATION":
    case "QUOTATION":
      if (role === "VENDOR") return "/invitations";
      if (role === "PROCUREMENT_OFFICER" || role === "EVALUATOR") return "/requirements";
      return "/approvals";
    case "PURCHASE":
      return "/approvals";
    case "PURCHASE_ORDER":
    case "PO_RECEIPT":
    case "PO_DISCREPANCY":
      return "/purchase-orders";
    case "AUDIT_LOG":
      return role === "AUDITOR" || role === "ADMIN" ? "/admin" : "/dashboard";
    default:
      return "/dashboard";
  }
}

export default function Sidebar({ children }) {
  const { user, logout, refreshUser } = useAuth();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);

  // Notifications bell state (polls every 60s)
  const [unreadCount, setUnreadCount] = useState(0);
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifications, setNotifications] = useState([]);

  // Verification / forced password change state
  const [verifyToken, setVerifyToken] = useState("");
  const [pwForm, setPwForm] = useState({ current_password: "", new_password: "" });
  const [bannerMsg, setBannerMsg] = useState("");
  const [bannerErr, setBannerErr] = useState("");

  const links = rolePages[user?.role] || rolePages.VENDOR;
  const displayName = user?.full_name || user?.email || "VPCM User";
  const initials = displayName
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");

  const loadUnreadCount = useCallback(async () => {
    if (!user?.id) return;
    try {
      const res = await apiRequest("/notifications/unread-count");
      const countVal = Number(res?.count ?? res?.unread_count ?? 0);
      setUnreadCount(Number.isFinite(countVal) ? countVal : 0);
    } catch {
      // Ignore in mocked/offline states
    }
  }, [user?.id]);

  useEffect(() => {
    if (!user?.id || import.meta.env.MODE === "test") return undefined;
    let active = true;
    const fetchCount = async () => {
      try {
        const res = await apiRequest("/notifications/unread-count");
        if (!active) return;
        const countVal = Number(res?.count ?? res?.unread_count ?? 0);
        setUnreadCount(Number.isFinite(countVal) ? countVal : 0);
      } catch {
        // Ignore offline/mocked states
      }
    };
    fetchCount();
    const timer = window.setInterval(fetchCount, 60000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [user?.id]);

  const toggleNotifications = async () => {
    const next = !notifOpen;
    setNotifOpen(next);
    if (next) {
      try {
        const list = await apiRequest("/notifications?unread=false");
        setNotifications(Array.isArray(list) ? list : []);
      } catch {
        setNotifications([]);
      }
    }
  };

  const handleMarkRead = async (id) => {
    try {
      await apiRequest(`/notifications/${id}/read`, { method: "POST" });
      setNotifications((prev) =>
        prev.map((n) => (n.id === id ? { ...n, is_read: true } : n))
      );
      loadUnreadCount();
    } catch {
      // Ignore
    }
  };

  const handleOpenNotification = async (notif) => {
    setNotifOpen(false);
    if (!notif.is_read) {
      await handleMarkRead(notif.id);
    }
    const basePath = resolveNotificationRoute(notif, user?.role);
    const params = new URLSearchParams();
    if (notif.entity_id) params.set("focusId", String(notif.entity_id));
    if (notif.entity_type) params.set("entityType", String(notif.entity_type));
    const query = params.toString();
    navigate(query ? `${basePath}?${query}` : basePath, {
      state: {
        fromNotification: true,
        entityType: notif.entity_type,
        entityId: notif.entity_id,
      },
    });
  };

  const handleMarkAllRead = async () => {
    try {
      await apiRequest("/notifications/read-all", { method: "POST" });
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
      setUnreadCount(0);
    } catch {
      // Ignore
    }
  };

  const handleVerifyEmail = async (e) => {
    e.preventDefault();
    if (!verifyToken.trim()) return;
    setBannerErr("");
    setBannerMsg("");
    try {
      await apiRequest("/auth/verify-email", {
        method: "POST",
        body: JSON.stringify({ token: verifyToken.trim() }),
      });
      setVerifyToken("");
      setBannerMsg("Email verified successfully.");
      if (refreshUser) await refreshUser();
    } catch (err) {
      setBannerErr(err.message || "Email verification failed.");
    }
  };

  const handleChangePassword = async (e) => {
    e.preventDefault();
    setBannerErr("");
    setBannerMsg("");
    try {
      await apiRequest("/auth/change-password", {
        method: "POST",
        body: JSON.stringify(pwForm),
      });
      setPwForm({ current_password: "", new_password: "" });
      setBannerMsg("Password updated.");
      if (refreshUser) await refreshUser();
    } catch (err) {
      setBannerErr(err.message || "Password change failed.");
    }
  };

  const handleLogout = async () => {
    await logout();
    navigate("/login", { replace: true, state: { scrollToLogin: true } });
  };

  const sidebarContent = (
    <div className="vpcm-sidebar d-flex flex-column justify-content-between min-vh-100 p-3">
      <div>
        <div className="d-flex align-items-center justify-content-between px-2 py-2 mb-4">
          <BrandLogo showText subtitle="Phase 2 · Compliance" iconSize={22} />

          <button
            type="button"
            className="btn btn-sm btn-outline-secondary d-lg-none"
            onClick={() => setMobileOpen(false)}
            aria-label="Close sidebar"
          >
            <i className="bi bi-x-lg"></i>
          </button>
        </div>

        <div
          className="text-uppercase text-secondary fw-semibold px-2 mb-2"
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

      <div className="pt-3 border-top border-secondary-subtle">
        <div className="surface-card d-flex align-items-center gap-2 p-2 rounded-3 mb-2">
          <div
            className="rounded-circle brand-icon fw-bold d-flex align-items-center justify-content-center flex-shrink-0"
            style={{ width: 38, height: 38, fontSize: 13 }}
          >
            {initials || "VP"}
          </div>
          <div className="overflow-hidden">
            <div className="fw-semibold small text-truncate">{displayName}</div>
            <div className="text-accent text-truncate" style={{ fontSize: 11 }}>
              {user?.role}
            </div>
          </div>
        </div>

        <button
          type="button"
          onClick={handleLogout}
          className="btn btn-outline-secondary btn-sm w-100 d-flex align-items-center justify-content-center gap-2"
        >
          <i className="bi bi-box-arrow-right"></i>
          Logout
        </button>
      </div>
    </div>
  );

  return (
    <div className="d-flex min-vh-100 bg-app">
      <aside className="d-none d-lg-block flex-shrink-0">
        <div className="sticky-top">{sidebarContent}</div>
      </aside>

      {mobileOpen && (
        <div
          className="position-fixed top-0 start-0 w-100 h-100 d-lg-none"
          style={{ zIndex: 1050, backgroundColor: "rgba(0,0,0,0.6)" }}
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

      <div className="flex-grow-1 d-flex flex-column min-w-0">
        <header className="surface-card border-start-0 border-end-0 border-top-0 px-4 py-3 d-flex align-items-center justify-content-between position-relative">
          <div className="d-flex align-items-center gap-2">
            <button
              type="button"
              className="btn btn-outline-secondary btn-sm d-lg-none"
              onClick={() => setMobileOpen(true)}
              aria-label="Open sidebar"
            >
              <i className="bi bi-list fs-5"></i>
            </button>
            <span className="fw-semibold">
              Vendor Onboarding &amp; Procurement Compliance
            </span>
          </div>

          <div className="d-flex align-items-center gap-2">
            <div className="position-relative">
              <button
                type="button"
                className="btn btn-sm btn-outline-secondary position-relative"
                onClick={toggleNotifications}
                aria-label="Notifications"
              >
                <i className="bi bi-bell"></i>
                {unreadCount > 0 && (
                  <span className="position-absolute top-0 start-100 translate-middle badge rounded-pill bg-danger">
                    {unreadCount}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div
                  className="surface-card border border-secondary-subtle rounded-4 p-3 shadow-lg position-absolute end-0 mt-2"
                  style={{ width: 340, maxHeight: 380, overflowY: "auto", zIndex: 1060 }}
                >
                  <div className="d-flex justify-content-between align-items-center mb-2">
                    <span className="fw-bold small text-accent">Notifications</span>
                    <button
                      type="button"
                      onClick={handleMarkAllRead}
                      className="btn btn-link btn-sm text-secondary p-0 text-decoration-none"
                    >
                      Mark all read
                    </button>
                  </div>
                  {notifications.length === 0 ? (
                    <div className="text-secondary small py-2">No notifications.</div>
                  ) : (
                    <div className="d-flex flex-column gap-2">
                      {notifications.map((n) => (
                        <div
                          key={n.id}
                          role="button"
                          tabIndex={0}
                          onClick={() => handleOpenNotification(n)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              handleOpenNotification(n);
                            }
                          }}
                          className={`p-2 rounded-3 border vpcm-notif-item ${
                            n.is_read
                              ? "border-secondary-subtle bg-app"
                              : "border-warning bg-app"
                          }`}
                        >
                          <div className="d-flex justify-content-between align-items-start gap-2">
                            <div className="fw-semibold small">{n.title}</div>
                            <div className="d-flex align-items-center gap-2 flex-shrink-0">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  handleOpenNotification(n);
                                }}
                                className="btn btn-link btn-sm p-0 text-info text-decoration-none"
                                style={{ fontSize: 12 }}
                              >
                                Open <i className="bi bi-arrow-right-short"></i>
                              </button>
                              {!n.is_read && (
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    handleMarkRead(n.id);
                                  }}
                                  className="btn btn-link btn-sm p-0 text-accent text-decoration-none"
                                  style={{ fontSize: 12 }}
                                >
                                  Read
                                </button>
                              )}
                            </div>
                          </div>
                          <div className="text-secondary small">{n.message}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            <span className="badge rounded-pill surface-card text-accent px-3 py-2">
              {user?.role}
            </span>
            <span className="text-secondary small d-none d-md-inline">
              {user?.email}
            </span>
          </div>
        </header>

        {(bannerMsg || bannerErr) && (
          <div className="px-4 pt-3">
            {bannerMsg && <div className="alert alert-success small mb-0">{bannerMsg}</div>}
            {bannerErr && <div className="alert alert-danger small mb-0">{bannerErr}</div>}
          </div>
        )}

        {user?.email_verified === false && (
          <div className="px-4 pt-3">
            <form
              onSubmit={handleVerifyEmail}
              className="alert alert-warning small d-flex flex-wrap align-items-center justify-content-between gap-2 mb-0"
            >
              <span>Your email is not verified yet. Paste your verification token:</span>
              <div className="d-flex gap-2">
                <input
                  type="text"
                  className="form-control form-control-sm"
                  placeholder="Verification token"
                  value={verifyToken}
                  onChange={(e) => setVerifyToken(e.target.value)}
                />
                <button type="submit" className="btn btn-sm btn-dark">
                  Verify Email
                </button>
              </div>
            </form>
          </div>
        )}

        {user?.must_change_password === true && (
          <div className="px-4 pt-3">
            <form
              onSubmit={handleChangePassword}
              className="alert alert-info small d-flex flex-wrap align-items-center justify-content-between gap-2 mb-0"
            >
              <span>Temporary password active — please set a new strong password (min 12 chars):</span>
              <div className="d-flex flex-wrap gap-2">
                <input
                  type="password"
                  className="form-control form-control-sm"
                  placeholder="Current password"
                  value={pwForm.current_password}
                  onChange={(e) =>
                    setPwForm((p) => ({ ...p, current_password: e.target.value }))
                  }
                  required
                />
                <input
                  type="password"
                  className="form-control form-control-sm"
                  placeholder="New password (12+ chars)"
                  value={pwForm.new_password}
                  onChange={(e) =>
                    setPwForm((p) => ({ ...p, new_password: e.target.value }))
                  }
                  required
                />
                <button type="submit" className="btn btn-sm btn-dark">
                  Update Password
                </button>
              </div>
            </form>
          </div>
        )}

        <main className="flex-grow-1 p-4">{children}</main>
        <Footer />
      </div>
    </div>
  );
}
