import React, { useCallback, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { ApiError, apiRequest, downloadDocumentFile, toErrorState } from "../api";
import ChangeRequestDiff from "../components/ChangeRequestDiff";
import PageAlert from "../components/PageAlert";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";
import { useAuth } from "../context/useAuth";

const QUEUE_FILTERS = [
  "SUBMITTED",
  "UNDER_VERIFICATION",
  "PENDING_COMPLIANCE_DECISION",
  "NEEDS_CORRECTION",
  "ACTIVE",
  "APPROVED",
  "RESTRICTED",
  "SUSPENDED",
  "ALL",
];

export default function VerificationQueue() {
  const { user } = useAuth();
  const location = useLocation();
  const isComplianceManager = user?.role === "COMPLIANCE_MANAGER";
  const isVerifier = user?.role === "VERIFICATION_OFFICER";

  const [viewTab, setViewTab] = useState("VENDORS"); // VENDORS | CHANGES
  const [statusFilter, setStatusFilter] = useState(
    isComplianceManager ? "PENDING_COMPLIANCE_DECISION" : "SUBMITTED"
  );
  const [vendors, setVendors] = useState([]);
  const [selected, setSelected] = useState(null);
  const [docComments, setDocComments] = useState({});
  const [reviewComment, setReviewComment] = useState("");
  const [changeRequests, setChangeRequests] = useState([]);
  const [crComments, setCrComments] = useState({});
  const [loadingList, setLoadingList] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const detailRef = useRef(null);

  const loadQueue = useCallback(async () => {
    setLoadingList(true);
    setError("");
    try {
      const qs = statusFilter === "ALL" ? "" : `&status=${statusFilter}`;
      const res = await apiRequest(`/vendors?page=1&page_size=50${qs}`);
      setVendors(res.items || []);
    } catch (err) {
      setError(toErrorState(err, "Failed to load verification queue."));
    } finally {
      setLoadingList(false);
    }
  }, [statusFilter]);

  const loadChangeRequests = useCallback(async () => {
    try {
      const res = await apiRequest("/vendors/change-requests");
      setChangeRequests(Array.isArray(res) ? res : []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load change requests.");
    }
  }, []);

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

  const selectVendor = useCallback(async (vendorId) => {
    setError("");
    setSuccess("");
    try {
      const detail = await apiRequest(`/vendors/${vendorId}`);
      setSelected(detail);
      setReviewComment("");
      setDocComments({});
      window.setTimeout(() => {
        detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
    } catch (err) {
      setError(toErrorState(err, "Failed to load vendor detail."));
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const focusId = Number(params.get("focusId")) || 0;
    const entityType = (params.get("entityType") || "").toUpperCase();
    if (entityType !== "VENDOR_CHANGE_REQUEST" && !focusId) return undefined;
    const timer = window.setTimeout(() => {
      if (entityType === "VENDOR_CHANGE_REQUEST") {
        setViewTab("CHANGES");
        loadChangeRequests();
      } else if (focusId > 0) {
        selectVendor(focusId);
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, [loadChangeRequests, location.search, selectVendor]);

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

  const handleRecommendCompliance = async (decision) => {
    if (!selected) return;
    const trimmed = reviewComment.trim();
    if (decision === "REJECT" && trimmed.length < 10) {
      setError("Recommendation comment (10+ chars) required for REJECT.");
      return;
    }
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const updated = await apiRequest(`/vendors/${selected.id}/recommend`, {
        method: "POST",
        body: JSON.stringify({ decision, comment: trimmed || null }),
      });
      setSelected(updated);
      setReviewComment("");
      setSuccess(`Recommendation (${decision}) forwarded to Compliance Manager.`);
      await loadQueue();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Recommendation failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleComplianceFinalDecision = async (decision) => {
    if (!selected) return;
    const trimmed = reviewComment.trim();
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const updated = await apiRequest(`/vendors/${selected.id}/final-decision`, {
        method: "POST",
        body: JSON.stringify({ decision, comment: trimmed || null }),
      });
      setSelected(updated);
      setReviewComment("");
      setSuccess(`Compliance decision recorded: ${updated.status}.`);
      await loadQueue();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Final decision failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleComplianceStatusAction = async (action) => {
    if (!selected) return;
    const trimmed = reviewComment.trim();
    if (trimmed.length < 10) {
      setError("Reason (10+ chars) is required.");
      return;
    }
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const updated = await apiRequest(`/vendors/${selected.id}/${action}`, {
        method: "POST",
        body: JSON.stringify({ reason: trimmed }),
      });
      setSelected(updated);
      setReviewComment("");
      setSuccess(`Vendor status changed to ${updated.status}.`);
      await loadQueue();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : `Failed to ${action} vendor.`);
    } finally {
      setBusy(false);
    }
  };

  const handleChangeRequestAction = async (reqId, stage, decision) => {
    const comment = (crComments[reqId] || "").trim();
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/vendors/change-requests/${reqId}/${stage}`, {
        method: "POST",
        body: JSON.stringify({
          approve: decision === "APPROVE",
          comment: comment.length >= 10 ? comment : `${decision} reviewed by compliance.`,
        }),
      });
      setSuccess(`Change request #${reqId} updated (${decision}).`);
      await loadChangeRequests();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to process change request.");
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
            <h3 className="fw-bold mb-1">Verification &amp; Compliance Queue</h3>
            <p className="text-secondary small mb-0">
              Verify KYC documents, recommend compliance approvals, decide final onboarding, and review change requests.
            </p>
          </div>

          <div className="d-flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setViewTab("VENDORS")}
              className={`btn btn-sm rounded-pill px-3 ${
                viewTab === "VENDORS" ? "accent-btn" : "btn-outline-secondary"
              }`}
            >
              Vendor Queue
            </button>
            <button
              type="button"
              onClick={() => {
                setViewTab("CHANGES");
                loadChangeRequests();
              }}
              className={`btn btn-sm rounded-pill px-3 ${
                viewTab === "CHANGES" ? "accent-btn" : "btn-outline-secondary"
              }`}
            >
              Change Requests
            </button>
          </div>
        </div>

        {viewTab === "VENDORS" && (
          <div className="d-flex flex-wrap gap-1 mb-3">
            {QUEUE_FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setStatusFilter(f)}
                className={`btn btn-sm rounded-pill ${
                  statusFilter === f ? "accent-btn" : "btn-outline-secondary"
                }`}
              >
                {f.replaceAll("_", " ")}
              </button>
            ))}
          </div>
        )}

        <PageAlert
          error={error}
          success={success}
          onDismissError={() => setError("")}
          onDismissSuccess={() => setSuccess("")}
        />

        {viewTab === "CHANGES" ? (
          <div className="surface-card rounded-4 p-4">
            <h5 className="fw-bold text-accent mb-3">
              Vendor Change Requests ({changeRequests.length})
            </h5>
            {changeRequests.length === 0 ? (
              <p className="text-secondary small mb-0">No change requests found.</p>
            ) : (
              <div className="d-flex flex-column gap-3">
                {changeRequests.map((cr) => (
                  <div
                    key={cr.id}
                    className="p-3 rounded-3 bg-app border border-secondary-subtle"
                  >
                    <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
                      <div>
                        <span className="badge rounded-pill bg-dark border border-secondary-subtle text-accent me-2">
                          {cr.change_type || cr.request_type}
                        </span>
                        <strong>
                          Request #{cr.id} · Vendor #{cr.vendor_id}
                        </strong>
                        {cr.created_at && (
                          <span className="small text-secondary ms-2">
                            · {new Date(cr.created_at).toLocaleString()}
                          </span>
                        )}
                      </div>
                      <StatusBadge status={cr.status} />
                    </div>
                    <div className="mb-2">
                      <ChangeRequestDiff
                        previousSnapshot={cr.previous_snapshot || cr.old_values}
                        newPayload={cr.payload || cr.new_values}
                      />
                    </div>
                    {(cr.verifier_comment || cr.compliance_comment) && (
                      <div className="small text-secondary mb-2">
                        {cr.verifier_comment && (
                          <div>
                            <strong className="text-light">Verifier Note:</strong> {cr.verifier_comment}
                          </div>
                        )}
                        {cr.compliance_comment && (
                          <div>
                            <strong className="text-light">Compliance Note:</strong> {cr.compliance_comment}
                          </div>
                        )}
                      </div>
                    )}
                    {((isVerifier && cr.status === "PENDING_VERIFICATION") ||
                      (isComplianceManager && cr.status === "PENDING_COMPLIANCE")) && (
                      <div className="d-flex flex-wrap gap-2 mt-2">
                        <input
                          className="form-control form-control-sm flex-grow-1"
                          placeholder="Review comment / override note"
                          value={crComments[cr.id] || ""}
                          onChange={(e) =>
                            setCrComments((p) => ({ ...p, [cr.id]: e.target.value }))
                          }
                        />
                        {isVerifier && cr.status === "PENDING_VERIFICATION" && (
                          <>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleChangeRequestAction(cr.id, "verify", "APPROVE")}
                              className="btn btn-sm btn-success"
                            >
                              Verify Forward
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleChangeRequestAction(cr.id, "verify", "REJECT")}
                              className="btn btn-sm btn-danger"
                            >
                              Reject
                            </button>
                          </>
                        )}
                        {isComplianceManager && cr.status === "PENDING_COMPLIANCE" && (
                          <>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleChangeRequestAction(cr.id, "decide", "APPROVE")}
                              className="btn btn-sm btn-success"
                            >
                              Approve &amp; Apply
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleChangeRequestAction(cr.id, "decide", "REJECT")}
                              className="btn btn-sm btn-danger"
                            >
                              Reject
                            </button>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="row g-4">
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
                          selected?.id === v.id ? "border-warning" : "border-secondary-subtle"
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

            <div className="col-lg-7" ref={detailRef}>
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

                  {selected.compliance_recommendation && (
                    <div className="alert alert-info small mb-3">
                      Officer Recommendation:{" "}
                      <strong>{selected.compliance_recommendation}</strong>
                      {selected.review_comment ? ` — ${selected.review_comment}` : ""}
                    </div>
                  )}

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

                  {selected.status === "SUBMITTED" && isVerifier && (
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
                                setDocComments((prev) => ({
                                  ...prev,
                                  [doc.id]: e.target.value,
                                }))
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

                  {(isAssignedToMe || isComplianceManager) && (
                    <div className="pt-3 border-top border-secondary-subtle">
                      <label className="form-label small fw-semibold">
                        Comment / Override / Suspension Reason
                      </label>
                      <textarea
                        rows={3}
                        className="form-control mb-3"
                        placeholder="Enter review or override comment (10-1000 characters)..."
                        value={reviewComment}
                        onChange={(e) => setReviewComment(e.target.value)}
                      />

                      {isAssignedToMe && (
                        <div className="d-flex flex-wrap gap-2">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleRecommendCompliance("APPROVE")}
                            className="btn btn-success rounded-pill px-3"
                          >
                            Recommend Approve (P2)
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleRecommendCompliance("REJECT")}
                            className="btn btn-outline-danger rounded-pill px-3"
                          >
                            Recommend Reject
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleFinalAction("return")}
                            className="btn btn-warning rounded-pill px-3"
                          >
                            Return for Correction
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleFinalAction("approve")}
                            className="btn btn-outline-success rounded-pill px-3"
                          >
                            Approve (Direct)
                          </button>
                        </div>
                      )}

                      {isComplianceManager && (
                        <div className="d-flex flex-wrap gap-2 mt-2">
                          {selected.status === "PENDING_COMPLIANCE_DECISION" && (
                            <>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleComplianceFinalDecision("APPROVE")}
                                className="btn btn-success rounded-pill px-3"
                              >
                                Final Approve (ACTIVE)
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() =>
                                  handleComplianceFinalDecision("RETURN_TO_VERIFIER")
                                }
                                className="btn btn-warning rounded-pill px-3"
                              >
                                Return to Verifier
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleComplianceFinalDecision("REJECT")}
                                className="btn btn-danger rounded-pill px-3"
                              >
                                Final Reject
                              </button>
                            </>
                          )}
                          {["ACTIVE", "APPROVED", "RESTRICTED"].includes(selected.status) && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleComplianceStatusAction("suspend")}
                              className="btn btn-outline-danger rounded-pill px-3"
                            >
                              Suspend Vendor
                            </button>
                          )}
                          {["RESTRICTED", "SUSPENDED", "APPROVED"].includes(selected.status) && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleComplianceStatusAction("reinstate")}
                              className="btn btn-outline-success rounded-pill px-3"
                            >
                              {selected.status === "APPROVED"
                                ? "Activate Vendor (ACTIVE)"
                                : "Reinstate Vendor"}
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </Sidebar>
  );
}
