import React, { useCallback, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { apiRequest, toErrorState } from "../api";
import PageAlert from "../components/PageAlert";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";
import { useAuth } from "../context/useAuth";

const ALL_STATUSES = [
  "ACTIVE",
  "APPROVED",
  "RESTRICTED",
  "SUSPENDED",
  "PENDING_COMPLIANCE_DECISION",
  "SUBMITTED",
  "UNDER_VERIFICATION",
  "NEEDS_CORRECTION",
  "DRAFT",
  "REJECTED",
];

export default function VendorDirectory() {
  const { user } = useAuth();
  const location = useLocation();
  const isProcurement = user?.role === "PROCUREMENT_OFFICER";
  const isSeniorFinance = user?.role === "SENIOR_FINANCE_APPROVER";

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ items: [], total: 0, page: 1, page_size: 10 });
  const [selectedVendor, setSelectedVendor] = useState(null);
  const [scorecard, setScorecard] = useState(null);
  const [unmaskedBank, setUnmaskedBank] = useState(null);
  const [bankReason, setBankReason] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const detailRef = useRef(null);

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
          setError(toErrorState(err, "Failed to load vendors."));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [page, search, statusFilter]);

  const handleViewVendor = useCallback(async (vendorId) => {
    setError("");
    setUnmaskedBank(null);
    try {
      const detail = await apiRequest(`/vendors/${vendorId}`);
      setSelectedVendor(detail);
      try {
        const sc = await apiRequest(`/vendors/${vendorId}/scorecard`);
        setScorecard(sc);
      } catch {
        setScorecard(null);
      }
      window.setTimeout(() => {
        detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
    } catch (err) {
      setError(toErrorState(err, "Failed to load vendor details."));
    }
  }, []);

  useEffect(() => {
    const focusId = Number(new URLSearchParams(location.search).get("focusId")) || 0;
    if (!focusId) return undefined;
    const timer = window.setTimeout(() => {
      handleViewVendor(focusId);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [handleViewVendor, location.search]);

  const handleViewUnmaskedBank = async () => {
    if (!selectedVendor || bankReason.trim().length < 5) {
      setError("Enter a short audit reason (min 5 chars) to view unmasked bank details.");
      return;
    }
    setError("");
    try {
      const res = await apiRequest(
        `/vendors/${selectedVendor.id}/bank-details?reason=${encodeURIComponent(
          bankReason.trim()
        )}`
      );
      setUnmaskedBank(res);
    } catch (err) {
      setError(toErrorState(err, "Failed to fetch unmasked bank details."));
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
                  ? "Eligible vendors for invitations and scorecards."
                  : "Browse vendors and inspect 12-month scorecards."}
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

        <PageAlert error={error} onDismissError={() => setError("")} />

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

        {selectedVendor && (
          <div ref={detailRef} className="surface-card rounded-4 p-4">
            <div className="d-flex align-items-center justify-content-between mb-3">
              <div>
                <h5 className="fw-bold mb-1">{selectedVendor.legal_name}</h5>
                <div className="small text-secondary">
                  Bank: {selectedVendor.bank_name || "—"} (
                  {selectedVendor.bank_account_number || "—"})
                </div>
              </div>
              <StatusBadge status={selectedVendor.status} />
            </div>

            {isSeniorFinance && (
              <div className="p-3 rounded-3 bg-app border border-secondary-subtle mb-3">
                <div className="small fw-semibold text-accent mb-2">
                  Senior Finance Unmasked Bank View (Audited)
                </div>
                <div className="d-flex flex-wrap gap-2">
                  <input
                    className="form-control form-control-sm flex-grow-1"
                    placeholder="Audit reason (min 5 chars)..."
                    value={bankReason}
                    onChange={(e) => setBankReason(e.target.value)}
                  />
                  <button
                    type="button"
                    onClick={handleViewUnmaskedBank}
                    className="btn btn-sm accent-btn rounded-pill px-3"
                  >
                    Reveal Unmasked Bank
                  </button>
                </div>
                {unmaskedBank && (
                  <div className="mt-2 small text-warning">
                    <strong>{unmaskedBank.bank_name}</strong>: {unmaskedBank.bank_account_number}
                  </div>
                )}
              </div>
            )}

            {scorecard && (
              <div className="p-3 rounded-3 bg-app border border-secondary-subtle mb-3">
                <div className="small fw-bold text-accent mb-2">
                  12-Month Performance Scorecard
                </div>
                <div className="row g-2 small">
                  <div className="col-sm-3">
                    <span className="text-secondary">Orders (12m):</span>{" "}
                    <strong>{scorecard.orders_12m}</strong>
                  </div>
                  <div className="col-sm-3">
                    <span className="text-secondary">On-Time:</span>{" "}
                    <strong>{scorecard.on_time_pct ?? "—"}%</strong>
                  </div>
                  <div className="col-sm-3">
                    <span className="text-secondary">Avg Quality:</span>{" "}
                    <strong>{scorecard.avg_quality_pct ?? "—"}%</strong>
                  </div>
                  <div className="col-sm-3">
                    <span className="text-secondary">Avg Rating:</span>{" "}
                    <strong>{scorecard.avg_rating ?? "—"} / 5</strong>
                  </div>
                </div>
              </div>
            )}

          </div>
        )}
      </div>
    </Sidebar>
  );
}
