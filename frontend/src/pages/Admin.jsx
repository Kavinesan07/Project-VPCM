  import React, { useCallback, useEffect, useState } from "react";
  import { ApiError, apiRequest } from "../api";
  import Sidebar from "../components/Sidebar";
  import { useAuth } from "../context/useAuth";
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

  export default function Admin() {
    const { user: currentUser } = useAuth();
    const [tab, setTab] = useState(
      currentUser?.role === "AUDITOR" ? "AUDIT" : "USERS"
    ); // USERS | CATEGORIES | AUDIT
    const [users, setUsers] = useState([]);
    const [categories, setCategories] = useState([]);
    const [auditLogs, setAuditLogs] = useState([]);
    const [auditTotal, setAuditTotal] = useState(0);
    const [auditPage, setAuditPage] = useState(1);
    const [auditAction, setAuditAction] = useState("");
    const [auditEntity, setAuditEntity] = useState("");

   
    const [newCategoryName, setNewCategoryName] = useState("");
    const [limitEdits, setLimitEdits] = useState({});
    const [roleEdits, setRoleEdits] = useState({});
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
      const roles = {};
      for (const u of userList) {
        roles[u.id] = u.role;
        if (u.role === "APPROVER" || u.role === "SENIOR_FINANCE_APPROVER") {
          limits[u.id] = u.approval_limit || "";
        }
      }
      setLimitEdits(limits);
      setRoleEdits(roles);
      setRoleEdits(roles);
    }, []);

    const buildAuditParams = useCallback(() => {
      const params = new URLSearchParams({
        page: String(auditPage),
        page_size: "25",
      });
      if (auditAction.trim()) params.set("action", auditAction.trim());
      if (auditEntity.trim()) params.set("entity_type", auditEntity.trim());
      return params.toString();
    }, [auditAction, auditEntity, auditPage]);

    const fetchUsersSafe = useCallback(async () => {
      try {
        return await apiRequest("/admin/users?page=1&page_size=50");
      } catch (err) {
        if (err instanceof ApiError && err.status === 403) {
          return { items: [], total: 0 };
        }
        throw err;
      }
    }, []);

    const fetchAuditSafe = useCallback(async () => {
      try {
        return await apiRequest(`/audit-logs?${buildAuditParams()}`);
      } catch (err) {
        if (err instanceof ApiError && err.status === 403) {
          return { items: [], total: 0 };
        }
        throw err;
      }
    }, [buildAuditParams]);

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
        setError(err instanceof ApiError ? err.message : "Failed to load admin data.");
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
            setError(err instanceof ApiError ? err.message : "Failed to load admin data.");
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
        await apiRequest(`/admin/users/${targetUser.id}`, {
          method: "PATCH",
          body: JSON.stringify({ role: nextRole }),
        });
        setSuccess(`Changed role for ${targetUser.email} to ${nextRole}.`);
        setSuccess(`Changed role for ${targetUser.email} to ${nextRole}.`);
        await loadAll();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to change user role.");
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
              <h3 className="fw-bold mb-1">Admin & Audit Control</h3>
              <p className="text-secondary small mb-0">
                  Manage user roles, active status, approver spend limits, categories, and audit logs.
              </p>
            </div>
            <div className="d-flex gap-2">
              {[
                { id: "USERS", label: "Users" },
                { id: "CATEGORIES", label: "Categories" },
                { id: "AUDIT", label: "Audit Logs" },
              ].map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className={`btn btn-sm rounded-pill px-3 ${
                    tab === item.id ? "accent-btn" : "btn-outline-secondary"
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          {error && <div className="alert alert-danger mb-3">{error}</div>}
          {success && <div className="alert alert-success mb-3">{success}</div>}

          {loading && !users.length ? (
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

              {tab === "AUDIT" && (
                <div className="surface-card rounded-4 p-3">
                  <div className="row g-2 mb-3">
                    <div className="col-md-4">
                      <input
                        className="form-control form-control-sm"
                        placeholder="Filter by action (e.g. PO_ISSUED)"
                        value={auditAction}
                        onChange={(e) => {
                          setAuditPage(1);
                          setAuditAction(e.target.value);
                        }}
                      />
                    </div>
                    <div className="col-md-4">
                      <input
                        className="form-control form-control-sm"
                        placeholder="Filter by entity_type (e.g. VENDOR, PURCHASE)"
                        value={auditEntity}
                        onChange={(e) => {
                          setAuditPage(1);
                          setAuditEntity(e.target.value);
                        }}
                      />
                    </div>
                    <div className="col-md-4 d-flex justify-content-end align-items-center gap-2 small">
                      <span className="text-secondary">Total: {auditTotal}</span>
                      <button
                        type="button"
                        disabled={auditPage <= 1}
                        onClick={() => setAuditPage((p) => p - 1)}
                        className="btn btn-sm btn-outline-secondary"
                      >
                        Prev
                      </button>
                      <span>Page {auditPage}</span>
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

                  <div className="table-responsive">
                    <table className="table table-dark table-sm align-middle mb-0">
                      <thead>
                        <tr className="text-secondary small">
                          <th>Time</th>
                          <th>Actor</th>
                          <th>Action</th>
                          <th>Entity</th>
                          <th>Details</th>
                        </tr>
                      </thead>
                      <tbody>
                        {auditLogs.map((log) => (
                          <tr key={log.id}>
                            <td className="small text-secondary text-nowrap">
                              {new Date(log.created_at).toLocaleString()}
                            </td>
                            <td className="small">{log.actor_email || "system"}</td>
                            <td className="small fw-semibold text-accent">{log.action}</td>
                            <td className="small">
                              {log.entity_type} {log.entity_id ? `#${log.entity_id}` : ""}
                            </td>
                            <td className="small text-secondary">
                              <code>{log.details ? JSON.stringify(log.details) : "—"}</code>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </Sidebar>
    );
  }
