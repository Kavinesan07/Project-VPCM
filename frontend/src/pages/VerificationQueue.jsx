import React, { useCallback, useEffect, useState } from "react";
import { ApiError, apiRequest, downloadDocumentFile } from "../api";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";
import { useAuth } from "../context/useAuth";

const QUEUE_FILTERS = ["SUBMITTED", "UNDER_VERIFICATION", "NEEDS_CORRECTION", "ALL"];

export default function VerificationQueue() {
  const { user } = useAuth();
  const [statusFilter, setStatusFilter] = useState("SUBMITTED");
  const [vendors, setVendors] = useState([]);
  const [selected, setSelected] = useState(null);
  const [docComments, setDocComments] = useState({});
  const [reviewComment, setReviewComment] = useState("");
  const [loadingList, setLoadingList] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const loadQueue = useCallback(async () => {
    setLoadingList(true);
    setError("");
    try {
      const qs = statusFilter === "ALL" ? "" : `&status=${statusFilter}`;
      const res = await apiRequest(`/vendors?page=1&page_size=50${qs}`);
      setVendors(res.items || []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load verification queue.");
    } finally {
      setLoadingList(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    let active = true;
    const qs = statusFilter === "ALL" ? "" : `&status=${statusFilter}`;
    apiRequest(`/vendors?page=1&page_size=50${qs}`)
      .then((res) => {
        if (active) setVendors(res.items || []);
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Failed to load verification queue.");
        }
      })
      .finally(() => {
        if (active) setLoadingList(false);
      });
    return () => {
      active = false;
    };
  }, [statusFilter]);

  const selectVendor = async (vendorId) => {
    setError("");
    setSuccess("");
    try {
      const detail = await apiRequest(`/vendors/${vendorId}`);
      setSelected(detail);
      setReviewComment("");
      setDocComments({});
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load vendor detail.");
    }
  };

  const handleStartVerification = async () => {
    if (!selected) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const updated = await apiRequest(`/vendors/${selected.id}/start-verification`, {
        method: "POST",
      });
      setSelected(updated);
      setSuccess("Verification started and assigned to you.");
      await loadQueue();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start verification.");
    } finally {
      setBusy(false);
    }
  };

  const handleDocDecision = async (docId, decision) => {
    if (!selected) return;
    const comment = (docComments[docId] || "").trim();
    if (decision === "REJECTED" && comment.length < 10) {
      setError("Rejection comment must be at least 10 characters.");
      return;
    }

    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/vendors/${selected.id}/documents/${docId}/decision`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          comment: comment.length >= 10 ? comment : null,
        }),
      });
      await selectVendor(selected.id);
      setSuccess(`Document marked ${decision}.`);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.details?.[0]?.message || err.message
          : "Document decision failed."
      );
    } finally {
      setBusy(false);
    }
  };

  const handleFinalAction = async (action) => {
    if (!selected) return;
    const trimmed = reviewComment.trim();
    if ((action === "return" || action === "reject") && trimmed.length < 10) {
      setError("Please enter a comment (10–1000 characters) before returning or rejecting.");
      return;
    }
    if (!window.confirm(`Confirm ${action.toUpperCase()} for ${selected.legal_name}?`)) {
      return;
    }

    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const body =
        action === "approve"
          ? trimmed
            ? { comment: trimmed }
            : {}
          : { comment: trimmed };
      const updated = await apiRequest(`/vendors/${selected.id}/${action}`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setSelected(updated);
      setReviewComment("");
      setSuccess(`Vendor ${updated.status.replaceAll("_", " ").toLowerCase()}.`);
      await loadQueue();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.details?.[0]?.message || err.message
          : `Failed to ${action} vendor.`
      );
    } finally {
      setBusy(false);
    }
  };

  const isAssignedToMe =
    selected &&
    selected.status === "UNDER_VERIFICATION" &&
    selected.verifier_id === user?.id;

  return (
    <Sidebar>
      <div className="container-fluid px-0">
        <div className="surface-card rounded-4 p-4 mb-4 d-flex flex-wrap align-items-center justify-content-between gap-3">
          <div>
            <h3 className="fw-bold mb-1">Verification Queue</h3>
            <p className="text-secondary small mb-0">
              Take submitted vendors, inspect uploaded documents, and record your decision.
            </p>
          </div>

          <div className="btn-group">
            {QUEUE_FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setStatusFilter(f)}
                className={`btn btn-sm ${
                  statusFilter === f ? "accent-btn" : "btn-outline-secondary"
                }`}
              >
                {f.replaceAll("_", " ")}
              </button>
            ))}
          </div>
        </div>

        {error && <div className="alert alert-danger mb-3">{error}</div>}
        {success && <div className="alert alert-success mb-3">{success}</div>}

        <div className="row g-4">
          {/* Left Queue List */}
          <div className="col-lg-5">
            <div className="surface-card rounded-4 p-3">
              <h6 className="fw-bold text-accent mb-3">Vendors ({vendors.length})</h6>
              {loadingList ? (
                <div className="text-center py-4">
                  <div className="spinner-border spinner-border-sm text-accent" />
                </div>
              ) : vendors.length === 0 ? (
                <p className="text-secondary small mb-0">No vendors in this filter.</p>
              ) : (
                <div className="d-flex flex-column gap-2">
                  {vendors.map((v) => (
                    <button
                      key={v.id}
                      type="button"
                      onClick={() => selectVendor(v.id)}
                      className={`text-start p-3 rounded-3 border bg-app stat-card ${
                        selected?.id === v.id
                          ? "border-warning"
                          : "border-secondary-subtle"
                      }`}
                    >
                      <div className="d-flex align-items-center justify-content-between mb-1">
                        <span className="fw-semibold text-light">{v.legal_name}</span>
                        <StatusBadge status={v.status} />
                      </div>
                      <div className="small text-secondary">
                        {v.registration_number || "No RC"} · {v.city || "—"}
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Right Review Panel */}
          <div className="col-lg-7">
            {!selected ? (
              <div className="surface-card rounded-4 p-5 text-center text-secondary">
                Select a vendor from the queue to review profile and documents.
              </div>
            ) : (
              <div className="surface-card rounded-4 p-4">
                <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
                  <div>
                    <h4 className="fw-bold mb-1">{selected.legal_name}</h4>
                    <div className="small text-secondary">
                      {selected.registration_number} · {selected.tax_id} · Bank:{" "}
                      {selected.bank_account_number || "—"}
                    </div>
                  </div>
                  <StatusBadge status={selected.status} />
                </div>

                <div className="row g-2 small mb-4 p-3 rounded-3 bg-app border border-secondary-subtle">
                  <div className="col-sm-6">
                    <span className="text-secondary">Organization:</span>{" "}
                    {selected.organization_type || "—"}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Contact:</span>{" "}
                    {selected.contact_name || "—"} ({selected.phone || "—"})
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Email:</span>{" "}
                    {selected.business_email || "—"}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Address:</span>{" "}
                    {selected.address_line || "—"}, {selected.city || "—"}
                  </div>
                </div>

                {selected.status === "SUBMITTED" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleStartVerification}
                    className="btn accent-btn rounded-pill px-4 mb-4"
                  >
                    Start Verification
                  </button>
                )}

                {selected.status === "UNDER_VERIFICATION" && !isAssignedToMe && (
                  <div className="alert alert-warning small">
                    Assigned to Verification Officer #{selected.verifier_id}.
                  </div>
                )}

                {/* Documents */}
                <h6 className="fw-bold text-accent mb-3">Uploaded Documents</h6>
                <div className="d-flex flex-column gap-3 mb-4">
                  {(selected.documents || []).map((doc) => (
                    <div
                      key={doc.id}
                      className="p-3 rounded-3 bg-app border border-secondary-subtle"
                    >
                      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
                        <div>
                          <div className="fw-semibold small">{doc.document_type}</div>
                          <div className="text-secondary small">{doc.original_filename}</div>
                        </div>
                        <div className="d-flex align-items-center gap-2">
                          <StatusBadge status={doc.decision || "PENDING"} />
                          <button
                            type="button"
                            onClick={() => downloadDocumentFile(doc.id, doc.original_filename)}
                            className="btn btn-sm btn-outline-secondary"
                          >
                            <i className="bi bi-download me-1"></i>
                            Download
                          </button>
                        </div>
                      </div>

                      {doc.decision_comment && (
                        <div className="small text-warning mb-2">
                          Comment: {doc.decision_comment}
                        </div>
                      )}

                      {isAssignedToMe && (
                        <div className="d-flex flex-wrap gap-2 mt-2">
                          <input
                            type="text"
                            className="form-control form-control-sm flex-grow-1"
                            placeholder="Rejection comment (min 10 chars if rejecting)"
                            value={docComments[doc.id] || ""}
                            onChange={(e) =>
                              setDocComments((prev) => ({ ...prev, [doc.id]: e.target.value }))
                            }
                          />
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleDocDecision(doc.id, "VERIFIED")}
                            className="btn btn-sm btn-success"
                          >
                            Verify
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleDocDecision(doc.id, "REJECTED")}
                            className="btn btn-sm btn-danger"
                          >
                            Reject
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>

                {/* Final Decision */}
                {isAssignedToMe && (
                  <div className="pt-3 border-top border-secondary-subtle">
                    <label className="form-label small fw-semibold">
                      Final Decision Comment (required for Return / Reject)
                    </label>
                    <textarea
                      rows={3}
                      className="form-control mb-3"
                      placeholder="Enter review comment (10-1000 characters)..."
                      value={reviewComment}
                      onChange={(e) => setReviewComment(e.target.value)}
                    />
                    <div className="d-flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleFinalAction("approve")}
                        className="btn btn-success rounded-pill px-4"
                      >
                        Approve Vendor
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleFinalAction("return")}
                        className="btn btn-warning rounded-pill px-4"
                      >
                        Return for Correction
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleFinalAction("reject")}
                        className="btn btn-danger rounded-pill px-4"
                      >
                        Reject Vendor
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </Sidebar>
  );
}
