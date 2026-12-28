  import React, { useCallback, useEffect, useState } from "react";
  import { ApiError, apiRequest, downloadAuditExportCsv, toErrorState } from "../api";
  import PageAlert from "../components/PageAlert";
  import Sidebar from "../components/Sidebar";
  import { useAuth } from "../context/useAuth";

  const USER_ROLES = [
    "VENDOR",
    "VERIFICATION_OFFICER",
    "COMPLIANCE_MANAGER",
    "PROCUREMENT_OFFICER",
    "EVALUATOR",
    "APPROVER",
    "SENIOR_FINANCE_APPROVER",
    "RECEIVING_OFFICER",
    "AUDITOR",
    "ADMIN",
  ];

  const LABEL_MAP = {
    vendor_id: "Vendor",
    requirement_id: "Requirement",
    quotation_id: "Quotation",
    purchase_id: "Purchase",
    po_number: "PO #",
    legal_name: "Company",
    total_price: "Total",
    amount: "Amount",
    currency: "Currency",
    document_type: "Document",
    original_filename: "File",
    change_type: "Change Type",
    approval_round: "Round",
    required_approvals: "Approvals Needed",
    receiving_officer_id: "Receiver ID",
    discrepancy_type: "Discrepancy",
    resolution: "Resolution",
    reason: "Reason",
    comment: "Comment",
    method: "Method",
    path: "Path",
    email: "Email",
    roles: "Roles",
  };

  function formatKey(key) {
    if (LABEL_MAP[key]) return LABEL_MAP[key];
    return key
      .replaceAll("_", " ")
      .replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function formatValue(val) {
    if (val === null || val === undefined || val === "") return "—";
    if (typeof val === "boolean") return val ? "Yes" : "No";
    if (Array.isArray(val)) return val.length ? val.join(", ") : "None";
    if (typeof val === "object") {
      return Object.entries(val)
        .map(([k, v]) => `${formatKey(k)}: ${formatValue(v)}`)
        .join(", ");
    }
    return String(val);
  }

  function formatAuditCategory(action = "") {
    const upper = action.toUpperCase();
    if (
      upper.includes("REJECT") ||
      upper.includes("DENIED") ||
      upper.includes("CANCEL") ||
      upper.includes("SUSPEND") ||
      upper.includes("LOCKED") ||
      upper.includes("DEACTIVAT") ||
      upper.includes("REVOKED")
    ) {
      return {
        badgeClass: "bg-danger bg-opacity-25 text-danger border border-danger-subtle",
        icon: "bi-shield-exclamation",
      };
    }
    if (
      upper.includes("APPROVED") ||
      upper.includes("ISSUED") ||
      upper.includes("CREATED") ||
      upper.includes("ACTIVATED") ||
      upper.includes("REINSTATED") ||
      upper.includes("CLOSED") ||
      upper.includes("VERIFIED")
    ) {
      return {
        badgeClass: "bg-success bg-opacity-25 text-success border border-success-subtle",
        icon: "bi-check-circle",
      };
    }
    if (upper.includes("EXPORT") || upper.includes("VIEW") || upper.includes("LOGIN")) {
      return {
        badgeClass: "bg-info bg-opacity-25 text-info border border-info-subtle",
        icon: "bi-eye",
      };
    }
    return {
      badgeClass: "bg-warning bg-opacity-25 text-warning border border-warning-subtle",
      icon: "bi-activity",
    };
  }

  function formatActionTitle(action = "") {
    return action
      .replaceAll("_", " ")
      .toLowerCase()
      .replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function describeAuditEntry(log) {
    const d = log.details && typeof log.details === "object" ? { ...log.details } : {};
    const entity = (log.entity_type || "Item")
      .replaceAll("_", " ")
      .toLowerCase()
      .replace(/\b\w/g, (c) => c.toUpperCase());
    const ref = log.entity_id ? ` #${log.entity_id}` : "";
    const parts = [];

    if ("from_status" in d || "to_status" in d) {
      parts.push(`Status changed from ${d.from_status || "Start"} to ${d.to_status || "Updated"}`);
      delete d.from_status;
      delete d.to_status;
    }
    if ("from_role" in d || "to_role" in d) {
      parts.push(`Role updated from ${d.from_role || "None"} to ${d.to_role || "None"}`);
      delete d.from_role;
      delete d.to_role;
    }
    if ("from_active" in d || "to_active" in d) {
      parts.push(
        `Account ${d.from_active ? "Active" : "Inactive"} → ${d.to_active ? "Active" : "Inactive"}`
      );
      delete d.from_active;
      delete d.to_active;
    }
    if ("from_limit" in d || "to_limit" in d) {
      parts.push(`Spend limit changed from ${d.from_limit ?? "None"} to ${d.to_limit ?? "None"}`);
      delete d.from_limit;
      delete d.to_limit;
    }
    if (d.po_number) {
      parts.push(`PO Number ${d.po_number}`);
      delete d.po_number;
    }
    if (d.legal_name) {
      parts.push(`Vendor: ${d.legal_name}`);
      delete d.legal_name;
    }
    if (d.email) {
      parts.push(`User: ${d.email}`);
      delete d.email;
    }
    if (d.path && d.method) {
      parts.push(`${d.method} ${d.path}`);
      delete d.method;
      delete d.path;
    }
    if (d.reason || d.comment) {
      parts.push(`Note: "${d.reason || d.comment}"`);
      delete d.reason;
      delete d.comment;
    }

    for (const [k, v] of Object.entries(d)) {
      if (v === null || v === undefined || v === "") continue;
      parts.push(`${formatKey(k)}: ${formatValue(v)}`);
    }

    return {
      headline: `${formatActionTitle(log.action)} · ${entity}${ref}`,
      subtitle: parts.length ? parts.join("  •  ") : "Action recorded cleanly.",
    };
  }

  export default function Admin() {
    const { user: currentUser } = useAuth();
    const isAuditor = currentUser?.role === "AUDITOR";
    const isAdmin = currentUser?.role === "ADMIN";
    const [tab, setTab] = useState(
      isAuditor ? "AUDIT" : "USERS"
    ); // USERS | CATEGORIES | POLICY | AUDIT
    const [users, setUsers] = useState([]);
    const [categories, setCategories] = useState([]);
    const [policy, setPolicy] = useState(null);
    const [policyBands, setPolicyBands] = useState([]);
    const [auditLogs, setAuditLogs] = useState([]);
    const [auditTotal, setAuditTotal] = useState(0);
    const [auditPage, setAuditPage] = useState(1);
    const [auditAction, setAuditAction] = useState("");
    const [auditEntity, setAuditEntity] = useState("");
    const [auditRequestId, setAuditRequestId] = useState("");
    const [exportFrom, setExportFrom] = useState(() =>
      new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10)
    );
    const [exportTo, setExportTo] = useState(() =>
      new Date(Date.now() + 86400000).toISOString().slice(0, 10)
    );

   
    const [newCategoryName, setNewCategoryName] = useState("");
    const [limitEdits, setLimitEdits] = useState({});
    const [roleEdits, setRoleEdits] = useState({});
    const [loading, setLoading] = useState(true);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const [success, setSuccess] = useState("");

    const applyAdminData = useCallback(([userRes, catRes, auditRes]) => {
      const userList = userRes.items || [];
      setUsers(userList);
      setCategories(catRes || []);
      setAuditLogs(auditRes.items || []);
      setAuditTotal(auditRes.total || 0);

      const limits = {};
      const roles = {};
      for (const u of userList) {
        roles[u.id] = u.role;
        if (u.role === "APPROVER" || u.role === "SENIOR_FINANCE_APPROVER") {
          limits[u.id] = u.approval_limit || "";
        }
      }
      setLimitEdits(limits);
      setRoleEdits(roles);
    }, []);

    const buildAuditParams = useCallback(() => {
      const params = new URLSearchParams({
        page: String(auditPage),
        page_size: "25",
      });
      if (auditAction.trim()) params.set("action", auditAction.trim());
      if (auditEntity.trim()) params.set("entity_type", auditEntity.trim());
      if (auditRequestId.trim()) params.set("request_id", auditRequestId.trim());
      return params.toString();
    }, [auditAction, auditEntity, auditPage, auditRequestId]);

    const loadPolicy = useCallback(async () => {
      try {
        const res = await apiRequest("/admin/approval-policy");
        setPolicy(res);
        setPolicyBands(
          (res?.bands || []).map((b) => ({
            max_amount: b.max_amount ?? "",
            required_approvals: String(b.required_approvals ?? 1),
            requires_senior_finance: Boolean(b.requires_senior_finance),
          }))
        );
      } catch {
        setPolicy(null);
      }
    }, []);

    const buildAuditExportParams = useCallback(() => {
      const fromIso = exportFrom ? `${exportFrom}T00:00:00Z` : new Date(Date.now() - 30 * 86400000).toISOString();
      const toIso = exportTo ? `${exportTo}T23:59:59Z` : new Date().toISOString();
      const params = new URLSearchParams({ from: fromIso, to: toIso });
      if (auditAction.trim()) params.set("action", auditAction.trim());
      if (auditEntity.trim()) params.set("entity_type", auditEntity.trim());
      return params.toString();
    }, [auditAction, auditEntity, exportFrom, exportTo]);

    const handleSavePolicy = async (e) => {
      e.preventDefault();
      setBusy(true);
      setError("");
      setSuccess("");
      try {
        const bands = policyBands.map((b) => ({
          max_amount: String(b.max_amount).trim() ? String(b.max_amount).trim() : null,
          required_approvals: Number(b.required_approvals || 1),
          requires_senior_finance: Boolean(b.requires_senior_finance),
        }));
        const updated = await apiRequest("/admin/approval-policy", {
          method: "PUT",
          body: JSON.stringify({ bands }),
        });
        setPolicy(updated);
        setSuccess(`Approval policy saved (v${updated.version}).`);
      } catch (err) {
        setError(toErrorState(err, "Failed to update approval policy."));
      } finally {
        setBusy(false);
      }
    };

    const handleRunComplianceCheck = async () => {
      setBusy(true);
      setError("");
      setSuccess("");
      try {
        const res = await apiRequest("/admin/jobs/compliance-check", { method: "POST" });
        setSuccess(
          `Compliance job completed: ${JSON.stringify(res)}.`
        );
      } catch (err) {
        setError(toErrorState(err, "Compliance job failed."));
      } finally {
        setBusy(false);
      }
    };

    const fetchUsersSafe = useCallback(async () => {
      if (!isAdmin) return { items: [], total: 0 };
      try {
        return await apiRequest("/admin/users?page=1&page_size=50");
      } catch (err) {
        if (err instanceof ApiError && err.status === 403) {
          return { items: [], total: 0 };
        }
        throw err;
      }
    }, [isAdmin]);

    const fetchAuditSafe = useCallback(async () => {
      if (!isAuditor && !isAdmin) return { items: [], total: 0 };
      try {
        return await apiRequest(`/audit-logs?${buildAuditParams()}`);
      } catch (err) {
        if (err instanceof ApiError && err.status === 403) {
          return { items: [], total: 0 };
        }
        throw err;
      }
    }, [buildAuditParams, isAdmin, isAuditor]);

    const loadAll = useCallback(async () => {
      setLoading(true);
      setError("");
      try {
        const results = await Promise.all([
          fetchUsersSafe(),
          apiRequest("/categories?include_inactive=true"),
          fetchAuditSafe(),
        ]);
        applyAdminData(results);
      } catch (err) {
        setError(toErrorState(err, "Failed to load admin data."));
      } finally {
        setLoading(false);
      }
    }, [applyAdminData, fetchAuditSafe, fetchUsersSafe]);

    useEffect(() => {
      let active = true;
      Promise.all([
        fetchUsersSafe(),
        apiRequest("/categories?include_inactive=true"),
        fetchAuditSafe(),
      ])
        .then((results) => {
          if (active) {
            setError("");
            applyAdminData(results);
          }
        })
        .catch((err) => {
          if (active) {
            setError(toErrorState(err, "Failed to load admin data."));
          }
        })
        .finally(() => {
          if (active) setLoading(false);
        });
      return () => {
        active = false;
      };
    }, [applyAdminData, fetchAuditSafe, fetchUsersSafe]);

    const handleChangeRole = async (targetUser) => {
      const nextRole = roleEdits[targetUser.id];
      if (!nextRole || nextRole === targetUser.role) return;
      setBusy(true);
      setError("");
      setSuccess("");
      try {
        await apiRequest(`/admin/users/${targetUser.id}`, {
          method: "PATCH",
          body: JSON.stringify({ role: nextRole }),
        });
        setSuccess(`Changed role for ${targetUser.email} to ${nextRole}.`);
        await loadAll();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to change user role.");
      } finally {
        setBusy(false);
      }
    };

    const handleToggleUser = async (targetUser) => {
      setBusy(true);
      setError("");
      setSuccess("");
      try {
        await apiRequest(`/admin/users/${targetUser.id}`, {
          method: "PATCH",
          body: JSON.stringify({ is_active: !targetUser.is_active }),
        });
        setSuccess(`Updated status for ${targetUser.email}.`);
        await loadAll();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to update user.");
      } finally {
        setBusy(false);
      }
    };

    const handleUpdateLimit = async (targetUser) => {
      const val = limitEdits[targetUser.id];
      if (!val) return;
      setBusy(true);
      setError("");
      setSuccess("");
      try {
        await apiRequest(`/admin/users/${targetUser.id}`, {
          method: "PATCH",
          body: JSON.stringify({ approval_limit: val }),
        });
        setSuccess(`Updated approval limit for ${targetUser.email}.`);
        await loadAll();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to update approval limit.");
      } finally {
        setBusy(false);
      }
    };

    const handleCreateCategory = async (e) => {
      e.preventDefault();
      if (!newCategoryName.trim()) return;
      setBusy(true);
      setError("");
      setSuccess("");
      try {
        const cat = await apiRequest("/categories", {
          method: "POST",
          body: JSON.stringify({ name: newCategoryName.trim() }),
        });
        setNewCategoryName("");
        setSuccess(`Created category "${cat.name}".`);
        await loadAll();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to create category.");
      } finally {
        setBusy(false);
      }
    };

    const handleToggleCategory = async (cat) => {
      setBusy(true);
      setError("");
      setSuccess("");
      try {
        await apiRequest(`/categories/${cat.id}`, {
          method: "PATCH",
          body: JSON.stringify({ is_active: !cat.is_active }),
        });
        setSuccess(`Category "${cat.name}" ${cat.is_active ? "deactivated" : "activated"}.`);
        await loadAll();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to update category.");
      } finally {
        setBusy(false);
      }
    };

    return (
      <Sidebar>
        <div className="container-fluid px-0">
          <div className="surface-card rounded-4 p-4 mb-4 d-flex flex-wrap align-items-center justify-content-between gap-3">
            <div>
              <h3 className="fw-bold mb-1">
                {isAuditor ? "Audit Logs & Compliance History" : "Admin Control"}
              </h3>
              <p className="text-secondary small mb-0">
                {isAuditor
                  ? "Inspect immutable platform audit history, filter by action/entity/request ID, and export CSV."
                  : "Manage user roles, active status, approver spend limits, categories, approval policy, and audit logs."}
              </p>
            </div>
            <div className="d-flex flex-wrap gap-2">
              {(isAuditor
                ? [
                    { id: "AUDIT", label: "Audit Logs" },
                    { id: "POLICY", label: "Approval Policy" },
                  ]
                : [
                    { id: "USERS", label: "Users" },
                    { id: "CATEGORIES", label: "Categories" },
                    { id: "POLICY", label: "Approval Policy" },
                    { id: "AUDIT", label: "Audit Logs" },
                  ]
              ).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setTab(item.id);
                    if (item.id === "POLICY") loadPolicy();
                  }}
                  className={`btn btn-sm rounded-pill px-3 ${
                    tab === item.id ? "accent-btn" : "btn-outline-secondary"
                  }`}
                >
                  {item.label}
                </button>
              ))}
              {isAdmin && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleRunComplianceCheck}
                  className="btn btn-sm btn-outline-warning rounded-pill px-3"
                >
                  Run Compliance Job
                </button>
              )}
            </div>
          </div>

          <PageAlert
            error={error}
            success={success}
            onDismissError={() => setError("")}
            onDismissSuccess={() => setSuccess("")}
          />

          {loading ? (
            <div className="text-center py-5">
              <div className="spinner-border text-accent" />
            </div>
          ) : (
            <>
              {tab === "USERS" && (
                <div className="surface-card rounded-4 p-3">
                  <div className="table-responsive">
                    <table className="table table-dark table-hover align-middle mb-0">
                      <thead>
                        <tr className="text-secondary small">
                          <th>User</th>
                          <th>Role</th>
                          <th>Status</th>
                          <th>Approval Limit</th>
                          <th>Change Role</th>
                          <th>Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {users.map((u) => {
                          const selectedRole = roleEdits[u.id] ?? u.role;
                          const isSelf = currentUser?.id === u.id;
                          return (
                            <tr key={u.id}>
                              <td>
                                <div className="fw-semibold">{u.full_name}</div>
                                <div className="small text-secondary">{u.email}</div>
                              </td>
                              <td className="small text-accent">{u.role}</td>
                              <td>
                                <span
                                  className={`badge rounded-pill ${
                                    u.is_active ? "bg-success" : "bg-danger"
                                  }`}
                                >
                                  {u.is_active ? "ACTIVE" : "INACTIVE"}
                                </span>
                              </td>
                              <td>
                                {u.role === "APPROVER" || u.role === "SENIOR_FINANCE_APPROVER" ? (
                                  <div className="input-group input-group-sm" style={{ maxWidth: 180 }}>
                                    <input
                                      type="number"
                                      step="0.01"
                                      className="form-control"
                                      value={limitEdits[u.id] ?? ""}
                                      onChange={(e) =>
                                        setLimitEdits((prev) => ({
                                          ...prev,
                                          [u.id]: e.target.value,
                                        }))
                                      }
                                    />
                                    <button
                                      type="button"
                                      disabled={busy}
                                      onClick={() => handleUpdateLimit(u)}
                                      className="btn btn-outline-warning"
                                    >
                                      Save
                                    </button>
                                  </div>
                                ) : (
                                  "—"
                                )}
                              </td>
                              <td>
                                <div className="d-flex align-items-center gap-2">
                                  <select
                                    aria-label={`Role for ${u.email}`}
                                    className="form-select form-select-sm"
                                    style={{ minWidth: 185 }}
                                    value={selectedRole}
                                    disabled={busy || isSelf}
                                    onChange={(e) =>
                                      setRoleEdits((prev) => ({
                                        ...prev,
                                        [u.id]: e.target.value,
                                      }))
                                    }
                                  >
                                    {USER_ROLES.map((r) => (
                                      <option key={r} value={r}>
                                        {r}
                                      </option>
                                    ))}
                                  </select>
                                  <button
                                    type="button"
                                    disabled={busy || isSelf || selectedRole === u.role}
                                    onClick={() => handleChangeRole(u)}
                                    className="btn btn-sm btn-outline-warning rounded-pill text-nowrap"
                                  >
                                    Change Role
                                  </button>
                                </div>
                              </td>
                              <td>
                                <button
                                  type="button"
                                  disabled={busy || isSelf}
                                  onClick={() => handleToggleUser(u)}
                                  className={`btn btn-sm rounded-pill ${
                                    u.is_active
                                      ? "btn-outline-danger"
                                      : "btn-outline-success"
                                  }`}
                                >
                                  {u.is_active ? "Deactivate" : "Activate"}
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {tab === "CATEGORIES" && (
                <div className="row g-4">
                  <div className="col-lg-4">
                    <form
                      onSubmit={handleCreateCategory}
                      className="surface-card rounded-4 p-4"
                    >
                      <h5 className="fw-bold text-accent mb-3">Add Category</h5>
                      <div className="mb-3">
                        <label className="form-label small fw-semibold">Category Name</label>
                        <input
                          className="form-control"
                          required
                          value={newCategoryName}
                          onChange={(e) => setNewCategoryName(e.target.value)}
                        />
                      </div>
                      <button
                        type="submit"
                        disabled={busy}
                        className="btn accent-btn rounded-pill w-100"
                      >
                        {busy ? "Saving..." : "Create Category"}
                      </button>
                    </form>
                  </div>

                  <div className="col-lg-8">
                    <div className="surface-card rounded-4 p-3">
                      <table className="table table-dark table-hover align-middle mb-0">
                        <thead>
                          <tr className="text-secondary small">
                            <th>ID</th>
                            <th>Name</th>
                            <th>Status</th>
                            <th>Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {categories.map((cat) => (
                            <tr key={cat.id}>
                              <td>#{cat.id}</td>
                              <td className="fw-semibold">{cat.name}</td>
                              <td>
                                <span
                                  className={`badge rounded-pill ${
                                    cat.is_active ? "bg-success" : "bg-secondary"
                                  }`}
                                >
                                  {cat.is_active ? "ACTIVE" : "INACTIVE"}
                                </span>
                              </td>
                              <td>
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => handleToggleCategory(cat)}
                                  className="btn btn-sm btn-outline-warning rounded-pill"
                                >
                                  {cat.is_active ? "Deactivate" : "Activate"}
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              )}

              {tab === "POLICY" && (
                <form onSubmit={handleSavePolicy} className="surface-card rounded-4 p-4">
                  <div className="d-flex justify-content-between align-items-center mb-3">
                    <div>
                      <h5 className="fw-bold text-accent mb-1">
                        Approval Policy Bands {policy ? `(v${policy.version})` : ""}
                      </h5>
                      <div className="small text-secondary">
                        Leave Max Amount empty on the last band for unlimited spend.
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setPolicyBands((prev) => [
                          ...prev,
                          { max_amount: "", required_approvals: "2", requires_senior_finance: false },
                        ])
                      }
                      className="btn btn-sm btn-outline-secondary rounded-pill"
                    >
                      + Add Band
                    </button>
                  </div>
                  <div className="d-flex flex-column gap-2 mb-3">
                    {policyBands.map((b, idx) => (
                      <div className="row g-2 align-items-center" key={idx}>
                        <div className="col-md-4">
                          <input
                            type="number"
                            step="0.01"
                            className="form-control form-control-sm"
                            placeholder="Max amount (blank = unlimited)"
                            value={b.max_amount}
                            onChange={(e) =>
                              setPolicyBands((prev) =>
                                prev.map((row, i) =>
                                  i === idx ? { ...row, max_amount: e.target.value } : row
                                )
                              )
                            }
                          />
                        </div>
                        <div className="col-md-3">
                          <input
                            type="number"
                            min="1"
                            max="5"
                            className="form-control form-control-sm"
                            value={b.required_approvals}
                            onChange={(e) =>
                              setPolicyBands((prev) =>
                                prev.map((row, i) =>
                                  i === idx ? { ...row, required_approvals: e.target.value } : row
                                )
                              )
                            }
                          />
                        </div>
                        <div className="col-md-3">
                          <div className="form-check">
                            <input
                              type="checkbox"
                              className="form-check-input"
                              checked={b.requires_senior_finance}
                              onChange={(e) =>
                                setPolicyBands((prev) =>
                                  prev.map((row, i) =>
                                    i === idx
                                      ? { ...row, requires_senior_finance: e.target.checked }
                                      : row
                                  )
                                )
                              }
                            />
                            <label className="form-check-label small">Senior Finance</label>
                          </div>
                        </div>
                        <div className="col-md-2 text-end">
                          <button
                            type="button"
                            disabled={policyBands.length <= 1}
                            onClick={() =>
                              setPolicyBands((prev) => prev.filter((_, i) => i !== idx))
                            }
                            className="btn btn-sm btn-outline-danger"
                          >
                            Remove
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                  <button type="submit" disabled={busy} className="btn accent-btn rounded-pill px-4">
                    Save Approval Policy
                  </button>
                </form>
              )}

              {tab === "AUDIT" && (
                <div className="surface-card rounded-4 p-4">
                  <div className="d-flex flex-wrap justify-content-between align-items-center gap-3 mb-3 pb-3 border-bottom border-secondary-subtle">
                    <div>
                      <h5 className="fw-bold text-accent mb-1">Activity &amp; Compliance Trail</h5>
                      <div className="small text-secondary">
                        Showing {auditLogs.length} of {auditTotal} recorded system events
                      </div>
                    </div>
                    <div className="d-flex flex-wrap align-items-center gap-2 small">
                      <span className="text-secondary">CSV Range:</span>
                      <input
                        type="date"
                        className="form-control form-control-sm"
                        style={{ width: 145 }}
                        value={exportFrom}
                        onChange={(e) => setExportFrom(e.target.value)}
                      />
                      <span className="text-secondary">to</span>
                      <input
                        type="date"
                        className="form-control form-control-sm"
                        style={{ width: 145 }}
                        value={exportTo}
                        onChange={(e) => setExportTo(e.target.value)}
                      />
                      <button
                        type="button"
                        onClick={async () => {
                          setError("");
                          try {
                            await downloadAuditExportCsv(buildAuditExportParams());
                          } catch (err) {
                            setError(toErrorState(err, "Failed to export CSV."));
                          }
                        }}
                        className="btn btn-sm accent-btn rounded-pill px-3"
                      >
                        <i className="bi bi-download me-1"></i>Export CSV
                      </button>
                    </div>
                  </div>

                  <div className="row g-2 mb-4">
                    <div className="col-md-3">
                      <input
                        className="form-control form-control-sm"
                        placeholder="Search action (e.g. PO_ISSUED)"
                        value={auditAction}
                        onChange={(e) => {
                          setAuditPage(1);
                          setAuditAction(e.target.value);
                        }}
                      />
                    </div>
                    <div className="col-md-3">
                      <input
                        className="form-control form-control-sm"
                        placeholder="Filter entity (e.g. VENDOR)"
                        value={auditEntity}
                        onChange={(e) => {
                          setAuditPage(1);
                          setAuditEntity(e.target.value);
                        }}
                      />
                    </div>
                    <div className="col-md-3">
                      <input
                        className="form-control form-control-sm"
                        placeholder="Correlation / request ID"
                        value={auditRequestId}
                        onChange={(e) => {
                          setAuditPage(1);
                          setAuditRequestId(e.target.value);
                        }}
                      />
                    </div>
                    <div className="col-md-3 d-flex justify-content-end align-items-center gap-2 small">
                      {(auditAction || auditEntity || auditRequestId) && (
                        <button
                          type="button"
                          onClick={() => {
                            setAuditAction("");
                            setAuditEntity("");
                            setAuditRequestId("");
                            setAuditPage(1);
                          }}
                          className="btn btn-sm btn-outline-secondary rounded-pill"
                        >
                          Clear
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={auditPage <= 1}
                        onClick={() => setAuditPage((p) => p - 1)}
                        className="btn btn-sm btn-outline-secondary"
                      >
                        Prev
                      </button>
                      <span className="px-1 fw-semibold">Page {auditPage}</span>
                      <button
                        type="button"
                        disabled={auditPage * 25 >= auditTotal}
                        onClick={() => setAuditPage((p) => p + 1)}
                        className="btn btn-sm btn-outline-secondary"
                      >
                        Next
                      </button>
                    </div>
                  </div>

                  {auditLogs.length === 0 ? (
                    <p className="text-secondary small text-center py-5 mb-0">
                      No audit log entries match the current filters.
                    </p>
                  ) : (
                    <div className="vpcm-audit-table-wrap">
                      <table className="table table-dark table-hover vpcm-audit-table align-middle mb-0">
                        <thead>
                          <tr>
                            <th>Time</th>
                            <th>Actor</th>
                            <th>Action</th>
                            <th>Entity</th>
                            <th>Details</th>
                          </tr>
                        </thead>
                        <tbody>
                          {auditLogs.map((log) => {
                            const style = formatAuditCategory(log.action);
                            const summary = describeAuditEntry(log);
                            const dt = new Date(log.created_at);
                            const entityLabel = (log.entity_type || "Item")
                              .replaceAll("_", " ")
                              .toLowerCase()
                              .replace(/\b\w/g, (c) => c.toUpperCase());
                            return (
                              <tr key={log.id}>
                                <td className="small text-nowrap">
                                  <div className="text-light fw-medium">
                                    {dt.toLocaleDateString()}
                                  </div>
                                  <div className="text-secondary" style={{ fontSize: 11 }}>
                                    {dt.toLocaleTimeString([], {
                                      hour: "2-digit",
                                      minute: "2-digit",
                                    })}
                                  </div>
                                </td>
                                <td className="small text-nowrap">
                                  <i className="bi bi-person-circle text-accent me-2"></i>
                                  <span className="text-light">
                                    {log.actor_email || "System"}
                                  </span>
                                </td>
                                <td>
                                  <span
                                    className={`badge rounded-pill px-3 py-2 d-inline-flex align-items-center gap-1 ${style.badgeClass}`}
                                  >
                                    <i className={`bi ${style.icon}`}></i>
                                    {formatActionTitle(log.action)}
                                  </span>
                                </td>
                                <td className="small text-nowrap">
                                  <span className="text-light fw-semibold">{entityLabel}</span>
                                  {log.entity_id ? (
                                    <span className="text-accent ms-1">#{log.entity_id}</span>
                                  ) : null}
                                </td>
                                <td className="small text-secondary" style={{ minWidth: 240 }}>
                                  {summary.subtitle}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </Sidebar>
    );
  }
