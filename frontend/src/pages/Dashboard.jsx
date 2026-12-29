import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../api";
import Sidebar from "../components/Sidebar";
import { useAuth } from "../context/useAuth";
import { rolePages } from "../data/navigation";

const ROLE_SUMMARIES = {
  VENDOR: {
    subtitle: "Complete your company profile, upload documents, and respond to invitations.",
    ctaLabel: "Open Onboarding",
    ctaPath: "/vendor/onboarding",
  },
  VERIFICATION_OFFICER: {
    subtitle: "Review submitted vendor profiles, verify documents, and submit compliance recommendations.",
    ctaLabel: "Open Verification Queue",
    ctaPath: "/verification",
  },
  COMPLIANCE_MANAGER: {
    subtitle: "Issue final onboarding decisions, manage suspensions/reinstatements, and approve bank changes.",
    ctaLabel: "Open Compliance Queue",
    ctaPath: "/verification",
  },
  PROCUREMENT_OFFICER: {
    subtitle: "Publish purchase requirements, assign evaluation panels, invite active vendors, and issue POs.",
    ctaLabel: "Manage Requirements",
    ctaPath: "/requirements",
  },
  EVALUATOR: {
    subtitle: "File conflict declarations and score assigned quotations independently on weighted criteria.",
    ctaLabel: "Open Requirements",
    ctaPath: "/requirements",
  },
  APPROVER: {
    subtitle: "Review recommended purchases within your financial approval limit.",
    ctaLabel: "Open Approval Queue",
    ctaPath: "/approvals",
  },
  SENIOR_FINANCE_APPROVER: {
    subtitle: "Co-approve high-value procurement bands and audit unmasked vendor bank details when needed.",
    ctaLabel: "Open Approval Queue",
    ctaPath: "/approvals",
  },
  RECEIVING_OFFICER: {
    subtitle: "Record physical goods receipts with tolerance validation, upload evidence, and flag discrepancies.",
    ctaLabel: "Open Purchase Orders",
    ctaPath: "/purchase-orders",
  },
  AUDITOR: {
    subtitle: "Inspect immutable audit trails, correlation request IDs, version diffs, and CSV exports.",
    ctaLabel: "Open Audit Logs",
    ctaPath: "/admin",
  },
  ADMIN: {
    subtitle: "Manage internal users, role assignments, approval policies, categories, and compliance jobs.",
    ctaLabel: "Open Admin Panel",
    ctaPath: "/admin",
  },
};

export default function Dashboard() {
  const { user } = useAuth();
  const role = user?.role || "VENDOR";
  const roleInfo = ROLE_SUMMARIES[role] || ROLE_SUMMARIES.VENDOR;
  const quickLinks = (rolePages[role] || []).filter((item) => item.path !== "/dashboard");
  const [liveCounts, setLiveCounts] = useState(null);

  useEffect(() => {
    let active = true;
    apiRequest("/dashboard")
      .then((res) => {
        if (active) setLiveCounts(res?.counts || null);
      })
      .catch(() => {
        if (active) setLiveCounts(null);
      });
    return () => {
      active = false;
    };
  }, []);

  const metricEntries = liveCounts ? Object.entries(liveCounts) : [];

  return (
    <Sidebar>
      <div className="container-fluid px-0">
        {/* Welcome Banner */}
        <div className="dash-hero rounded-4 p-4 p-lg-5 mb-4 shadow-sm">
          <div className="d-flex flex-column flex-md-row align-items-md-center justify-content-between gap-3">
            <div>
              <span className="badge rounded-pill bg-app border border-secondary-subtle text-accent px-3 py-2 mb-3 d-inline-flex align-items-center gap-2">
                <span className="pulse-dot rounded-circle d-inline-block"></span>
                ACTIVE SESSION · PHASE 2
              </span>
              <h2 className="fw-bold mb-1">
                Welcome back,{" "}
                <span className="text-accent">{user?.full_name || user?.email}</span>
              </h2>
              <p className="text-secondary mb-0" style={{ maxWidth: 620 }}>
                {roleInfo.subtitle}
              </p>
            </div>

            <Link
              to={roleInfo.ctaPath}
              className="btn accent-btn rounded-pill px-4 py-2 d-inline-flex align-items-center gap-2 flex-shrink-0"
            >
              <span>{roleInfo.ctaLabel}</span>
              <i className="bi bi-arrow-right"></i>
            </Link>
          </div>
        </div>

        {/* Stat Cards */}
        <div className="row g-3 mb-4">
          <div className="col-sm-6 col-xl-3">
            <div className="surface-card stat-card rounded-4 p-3 h-100">
              <div className="d-flex align-items-center justify-content-between mb-3">
                <span className="text-secondary small fw-semibold">Assigned Role</span>
                <div className="accent-icon-box rounded-3 d-flex align-items-center justify-content-center">
                  <i className="bi bi-person-badge fs-5"></i>
                </div>
              </div>
              <div className="fw-bold fs-5 text-accent text-truncate">{role}</div>
              <div className="text-secondary small mt-1">Server-enforced RBAC</div>
            </div>
          </div>

          <div className="col-sm-6 col-xl-3">
            <div className="surface-card stat-card rounded-4 p-3 h-100">
              <div className="d-flex align-items-center justify-content-between mb-3">
                <span className="text-secondary small fw-semibold">Account Status</span>
                <div className="accent-icon-box rounded-3 d-flex align-items-center justify-content-center">
                  <i className="bi bi-shield-check fs-5"></i>
                </div>
              </div>
              <div className="fw-bold fs-5">
                {user?.is_active ? "Active" : "Inactive"}
              </div>
              <div className="text-secondary small mt-1">Verified on every request</div>
            </div>
          </div>

          <div className="col-sm-6 col-xl-3">
            <div className="surface-card stat-card rounded-4 p-3 h-100">
              <div className="d-flex align-items-center justify-content-between mb-3">
                <span className="text-secondary small fw-semibold">
                  {user?.approval_limit ? "Approval Limit" : "Workspace ID"}
                </span>
                <div className="accent-icon-box rounded-3 d-flex align-items-center justify-content-center">
                  <i className="bi bi-buildings fs-5"></i>
                </div>
              </div>
              <div className="fw-bold fs-5">
                {user?.approval_limit
                  ? `USD ${Number(user.approval_limit).toLocaleString()}`
                  : user?.vendor_id
                  ? `Vendor #${user.vendor_id}`
                  : "Internal"}
              </div>
              <div className="text-secondary small mt-1">
                {user?.approval_limit
                  ? "Configured max spend"
                  : user?.vendor_id
                  ? "Isolated vendor scope"
                  : "Internal portal access"}
              </div>
            </div>
          </div>

          <div className="col-sm-6 col-xl-3">
            <div className="surface-card stat-card rounded-4 p-3 h-100">
              <div className="d-flex align-items-center justify-content-between mb-3">
                <span className="text-secondary small fw-semibold">User ID</span>
                <div className="accent-icon-box rounded-3 d-flex align-items-center justify-content-center">
                  <i className="bi bi-key fs-5"></i>
                </div>
              </div>
              <div className="fw-bold fs-5">#{user?.id}</div>
              <div className="text-secondary small mt-1">JWT authenticated</div>
            </div>
          </div>
        </div>

        {/* Live Role Metrics */}
        {metricEntries.length > 0 && (
          <div className="surface-card rounded-4 p-4 mb-4">
            <div className="d-flex align-items-center justify-content-between mb-3">
              <h5 className="fw-bold mb-0">Live Overview</h5>
              <span className="text-accent small fw-semibold">Real-time DB counts</span>
            </div>
            <div className="row g-3">
              {metricEntries.map(([key, val]) => (
                <div className="col-6 col-md-4 col-lg-3" key={key}>
                  <div className="p-3 rounded-3 bg-app border border-secondary-subtle h-100">
                    <div className="text-secondary small text-capitalize">
                      {key.replaceAll("_", " ")}
                    </div>
                    <div className="fw-bold fs-4 text-accent mt-1">{String(val)}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Quick Actions + Account Details */}
        <div className="row g-4">
          <div className="col-lg-7">
            <div className="surface-card rounded-4 p-4 h-100">
              <div className="d-flex align-items-center justify-content-between mb-3">
                <h5 className="fw-bold mb-0">Quick Actions</h5>
                <span className="text-accent small fw-semibold">{quickLinks.length} modules</span>
              </div>

              <div className="row g-3">
                {quickLinks.map((item) => (
                  <div className="col-sm-6" key={item.path}>
                    <Link
                      to={item.path}
                      className="text-decoration-none d-flex align-items-center justify-content-between p-3 rounded-3 bg-app border border-secondary-subtle stat-card"
                    >
                      <div className="d-flex align-items-center gap-3">
                        <div className="accent-icon-box rounded-3 d-flex align-items-center justify-content-center flex-shrink-0">
                          <i className={`bi bi-${item.icon} fs-5`}></i>
                        </div>
                        <span className="fw-semibold text-light">{item.label}</span>
                      </div>
                      <i className="bi bi-chevron-right text-accent"></i>
                    </Link>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="col-lg-5">
            <div className="surface-card rounded-4 p-4 h-100">
              <h5 className="fw-bold mb-3">Account Details</h5>
              <div className="d-flex flex-column gap-2 small">
                <div className="d-flex justify-content-between py-2 border-bottom border-secondary-subtle">
                  <span className="text-secondary">Email</span>
                  <span className="fw-semibold text-truncate ms-3">{user?.email}</span>
                </div>
                <div className="d-flex justify-content-between py-2 border-bottom border-secondary-subtle">
                  <span className="text-secondary">Full Name</span>
                  <span className="fw-semibold">{user?.full_name || "—"}</span>
                </div>
                <div className="d-flex justify-content-between py-2 border-bottom border-secondary-subtle">
                  <span className="text-secondary">Role</span>
                  <span className="fw-semibold text-accent">{role}</span>
                </div>
                <div className="d-flex justify-content-between py-2 border-bottom border-secondary-subtle">
                  <span className="text-secondary">Session Auth</span>
                  <span className="fw-semibold">JWT Bearer (15 min + Refresh)</span>
                </div>
                <div className="d-flex justify-content-between py-2">
                  <span className="text-secondary">System Currency</span>
                  <span className="fw-semibold">USD</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Sidebar>
  );
}
