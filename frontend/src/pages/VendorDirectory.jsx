import React, { useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";
import { useAuth } from "../context/useAuth";

const ALL_STATUSES = [
  "APPROVED",
  "SUBMITTED",
  "UNDER_VERIFICATION",
  "NEEDS_CORRECTION",
  "DRAFT",
  "REJECTED",
];

export default function VendorDirectory() {
  const { user } = useAuth();
  const isProcurement = user?.role === "PROCUREMENT_OFFICER";

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState(isProcurement ? "APPROVED" : "");
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ items: [], total: 0, page: 1, page_size: 10 });
  const [selectedVendor, setSelectedVendor] = useState(null);
  const [versions, setVersions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const params = new URLSearchParams({
      page: String(page),
      page_size: "10",
    });
    if (statusFilter) params.set("status", statusFilter);
    if (search.trim()) params.set("search", search.trim());

    apiRequest(`/vendors?${params.toString()}`)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Failed to load vendors.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [page, search, statusFilter]);

  const handleViewVendor = async (vendorId) => {
    setError("");
    try {
      const detail = await apiRequest(`/vendors/${vendorId}`);
      setSelectedVendor(detail);
      if (!isProcurement) {
        const vers = await apiRequest(`/vendors/${vendorId}/versions`);
        setVersions(vers);
      } else {
        setVersions([]);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load vendor details.");
    }
  };

  const totalPages = Math.max(1, Math.ceil(data.total / data.page_size));

  return (
    <Sidebar>
      <div className="container-fluid px-0">
        <div className="surface-card rounded-4 p-4 mb-4">
          <div className="d-flex flex-wrap align-items-center justify-content-between gap-3 mb-3">
            <div>
              <h3 className="fw-bold mb-1">Vendor Directory</h3>
              <p className="text-secondary small mb-0">
                {isProcurement
                  ? "Approved vendors eligible for invitations."
                  : "Browse all registered vendors and inspect version history."}
              </p>
            </div>
            <span className="badge rounded-pill bg-app border border-secondary-subtle text-accent px-3 py-2">
              {data.total} Vendors
            </span>
          </div>

          <div className="row g-2">
            <div className="col-md-7">
              <input
                type="search"
                className="form-control"
                placeholder="Search by legal name..."
                value={search}
                onChange={(e) => {
                  setPage(1);
                  setSearch(e.target.value);
                }}
              />
            </div>

            {!isProcurement && (
              <div className="col-md-5">
                <select
                  className="form-select"
                  value={statusFilter}
                  onChange={(e) => {
                    setPage(1);
                    setStatusFilter(e.target.value);
                  }}
                >
                  <option value="">All Statuses</option>
                  {ALL_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {s.replaceAll("_", " ")}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        </div>

        {error && <div className="alert alert-danger mb-3">{error}</div>}

        <div className="surface-card rounded-4 p-3 mb-4">
          {loading ? (
            <div className="text-center py-4">
              <div className="spinner-border text-accent" />
            </div>
          ) : data.items.length === 0 ? (
            <p className="text-secondary text-center py-4 mb-0">No vendors found.</p>
          ) : (
            <div className="table-responsive">
              <table className="table table-dark table-hover align-middle mb-0">
                <thead>
                  <tr className="text-secondary small">
                    <th>ID</th>
                    <th>Legal Name</th>
                    <th>Reg No.</th>
                    <th>Tax ID</th>
                    <th>City</th>
                    <th>Status</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((v) => (
                    <tr key={v.id}>
                      <td>#{v.id}</td>
                      <td className="fw-semibold">{v.legal_name}</td>
                      <td>{v.registration_number || "—"}</td>
                      <td>{v.tax_id || "—"}</td>
                      <td>{v.city || "—"}</td>
                      <td>
                        <StatusBadge status={v.status} />
                      </td>
                      <td className="text-end">
                        <button
                          type="button"
                          onClick={() => handleViewVendor(v.id)}
                          className="btn btn-sm btn-outline-light rounded-pill px-3"
                        >
                          View
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* Pagination */}
          <div className="d-flex align-items-center justify-content-between pt-3 mt-3 border-top border-secondary-subtle">
            <span className="small text-secondary">
              Page {page} of {totalPages}
            </span>
            <div className="btn-group btn-group-sm">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="btn btn-outline-secondary"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="btn btn-outline-secondary"
              >
                Next
              </button>
            </div>
          </div>
        </div>

        {/* Selected Vendor Detail + Version History */}
        {selectedVendor && (
          <div className="surface-card rounded-4 p-4">
            <div className="d-flex align-items-center justify-content-between mb-3">
              <div>
                <h5 className="fw-bold mb-1">{selectedVendor.legal_name}</h5>
                <div className="small text-secondary">
                  Bank: {selectedVendor.bank_name || "—"} ({selectedVendor.bank_account_number || "—"})
                </div>
              </div>
              <StatusBadge status={selectedVendor.status} />
            </div>

            {versions.length > 0 && (
              <>
                <h6 className="fw-bold text-accent mt-3 mb-2">Version History</h6>
                <div className="d-flex flex-column gap-2">
                  {versions.map((ver) => (
                    <div
                      key={ver.id}
                      className="p-2 px-3 rounded-3 bg-app border border-secondary-subtle small d-flex justify-content-between"
                    >
                      <span>
                        <strong className="text-accent">v{ver.version_number}</strong> · Status:{" "}
                        {ver.snapshot?.status} · Bank: {ver.snapshot?.bank_account_number || "—"}
                      </span>
                      <span className="text-secondary">
                        {new Date(ver.created_at).toLocaleString()}
                      </span>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </Sidebar>
  );
}
