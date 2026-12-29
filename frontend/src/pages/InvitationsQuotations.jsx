import React, { useCallback, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import {
  ApiError,
  apiRequest,
  downloadQuotationFile,
  toErrorState,
  validateAllowedUploadFile,
} from "../api";
import PageAlert from "../components/PageAlert";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";

function formatCountdown(deadlineIso) {
  if (!deadlineIso) return "—";
  const diffMs = new Date(deadlineIso).getTime() - Date.now();
  if (diffMs <= 0) return "Deadline passed";
  const hrs = Math.floor(diffMs / 3600000);
  const days = Math.floor(hrs / 24);
  const remHrs = hrs % 24;
  return days > 0 ? `${days}d ${remHrs}h left` : `${remHrs}h left`;
}

export default function InvitationsQuotations() {
  const location = useLocation();
  const [invitations, setInvitations] = useState([]);
  const [selectedInv, setSelectedInv] = useState(null);
  const [quotation, setQuotation] = useState(null);
  const [form, setForm] = useState({
    unit_price: "",
    quantity: "",
    lead_time_days: "",
    valid_until: "",
    technical_response: "",
  });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [quoteItems, setQuoteItems] = useState([]);
  const [reviseReason, setReviseReason] = useState("");
  const detailRef = useRef(null);

  const loadInvitations = async () => {
    const res = await apiRequest("/invitations");
    setInvitations(res || []);
  };

  useEffect(() => {
    let active = true;
    apiRequest("/invitations")
      .then((res) => {
        if (active) setInvitations(res || []);
      })
      .catch((err) => {
        if (active) setError(toErrorState(err, "Failed to load invitations."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const openInvitation = useCallback(async (inv) => {
    setSelectedInv(inv);
    setError("");
    setSuccess("");
    setFieldErrors({});
    if (inv.quotation_id) {
      try {
        const q = await apiRequest(`/quotations/${inv.quotation_id}`);
        setQuotation(q);
        setQuoteItems(
          (q.items || []).map((it) => ({
            requirement_item_id: it.requirement_item_id,
            description: it.description,
            unit_price: String(it.unit_price),
            quantity: String(it.quantity),
          }))
        );
        setForm({
          unit_price: String(q.unit_price),
          quantity: String(q.quantity),
          lead_time_days: String(q.lead_time_days),
          valid_until: q.valid_until,
          technical_response: q.technical_response,
        });
      } catch (err) {
        setError(toErrorState(err, "Failed to load quotation."));
      }
    } else {
      setQuotation(null);
      setQuoteItems([]);
      setForm({
        unit_price: "",
        quantity: inv.quantity ? String(inv.quantity) : "",
        lead_time_days: "",
        valid_until: "",
        technical_response: "",
      });
    }
    window.setTimeout(() => {
      detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 60);
  }, []);

  useEffect(() => {
    const focusId = Number(new URLSearchParams(location.search).get("focusId")) || 0;
    if (!focusId || !invitations.length) return undefined;
    const match = invitations.find(
      (inv) =>
        inv.requirement_id === focusId ||
        inv.invitation_id === focusId ||
        inv.quotation_id === focusId
    );
    if (!match) return undefined;
    const timer = window.setTimeout(() => {
      openInvitation(match);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [invitations, location.search, openInvitation]);

  const isLocked =
    !selectedInv ||
    selectedInv.requirement_status !== "PUBLISHED" ||
    quotation?.status === "SUBMITTED";

  const previewTotal =
    Number(form.unit_price) > 0 && Number(form.quantity) > 0
      ? (Number(form.unit_price) * Number(form.quantity)).toFixed(2)
      : "0.00";

  const handleSaveDraft = async (e) => {
    e.preventDefault();
    if (!selectedInv || isLocked) return;
    setBusy(true);
    setError("");
    setSuccess("");
    setFieldErrors({});

    const payload = {
      lead_time_days: Number(form.lead_time_days),
      valid_until: form.valid_until,
      technical_response: form.technical_response.trim(),
    };
    if (quoteItems.length > 0) {
      payload.items = quoteItems.map((it) => ({
        requirement_item_id: it.requirement_item_id,
        unit_price: it.unit_price,
        quantity: Number(it.quantity),
      }));
    } else {
      payload.unit_price = form.unit_price;
      payload.quantity = Number(form.quantity);
    }

    try {
      let saved;
      if (quotation) {
        saved = await apiRequest(`/quotations/${quotation.id}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
      } else {
        saved = await apiRequest(`/invitations/${selectedInv.invitation_id}/quotation`, {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setQuotation(saved);
      await loadInvitations();
      setSuccess("Quotation draft saved.");
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldErrors(err.fieldErrors);
      }
      setError(toErrorState(err, "Failed to save quotation."));
    } finally {
      setBusy(false);
    }
  };

  const handleUploadFile = async (file) => {
    if (!file || !quotation || isLocked) return;
    const clientErr = validateAllowedUploadFile(file);
    if (clientErr) {
      setError(clientErr);
      return;
    }
    setBusy(true);
    setError("");
    setSuccess("");
    const fd = new FormData();
    fd.append("file", file);
    try {
      const updated = await apiRequest(`/quotations/${quotation.id}/file`, {
        method: "POST",
        body: fd,
      });
      setQuotation(updated);
      setSuccess("Supporting file attached.");
    } catch (err) {
      setError(toErrorState(err, "File upload failed."));
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitQuotation = async () => {
    if (!quotation || isLocked) return;
    if (
      !window.confirm(
        "Submit this sealed quotation? Once submitted, it is locked and cannot be edited."
      )
    ) {
      return;
    }

    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const submitted = await apiRequest(`/quotations/${quotation.id}/submit`, {
        method: "POST",
      });
      setQuotation(submitted);
      await loadInvitations();
      setSuccess("Quotation submitted and locked.");
    } catch (err) {
      setError(toErrorState(err, "Submission failed."));
    } finally {
      setBusy(false);
    }
  };

  const handleReviseQuotation = async () => {
    if (!quotation) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const nextDraft = await apiRequest(`/quotations/${quotation.id}/revise`, {
        method: "POST",
        body: JSON.stringify(
          reviseReason.trim().length >= 5 ? { reason: reviseReason.trim() } : {}
        ),
      });
      setReviseReason("");
      setQuotation(nextDraft);
      await loadInvitations();
      setSuccess(
        `Revision #${nextDraft.revision_number} created as editable DRAFT.`
      );
    } catch (err) {
      setError(toErrorState(err, "Failed to start quotation revision."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sidebar>
      <div className="container-fluid px-0">
        <div className="surface-card rounded-4 p-4 mb-4">
          <h3 className="fw-bold mb-1">My Invitations &amp; Quotations</h3>
          <p className="text-secondary small mb-0">
            Review invited requirements and submit sealed quotations before the deadline.
          </p>
        </div>

        <PageAlert
          error={error}
          success={success}
          onDismissError={() => setError("")}
          onDismissSuccess={() => setSuccess("")}
        />

        <div className="row g-4">
          <div className="col-lg-5">
            <div className="surface-card rounded-4 p-3">
              <h6 className="fw-bold text-accent mb-3">Invitations ({invitations.length})</h6>
              {loading ? (
                <div className="text-center py-4">
                  <div className="spinner-border spinner-border-sm text-accent" />
                </div>
              ) : invitations.length === 0 ? (
                <p className="text-secondary small mb-0">No invitations received yet.</p>
              ) : (
                <div className="d-flex flex-column gap-2">
                  {invitations.map((inv) => (
                    <button
                      key={inv.invitation_id}
                      type="button"
                      onClick={() => openInvitation(inv)}
                      className={`text-start p-3 rounded-3 border bg-app stat-card ${
                        selectedInv?.invitation_id === inv.invitation_id
                          ? "border-warning"
                          : "border-secondary-subtle"
                      }`}
                    >
                      <div className="d-flex justify-content-between align-items-center mb-1">
                        <span className="fw-semibold text-light">{inv.requirement_title}</span>
                        <StatusBadge status={inv.quotation_status || "NOT_STARTED"} />
                      </div>
                      <div className="small text-secondary">
                        Qty: {inv.quantity} {inv.unit_of_measure} ·{" "}
                        <span className="text-accent">
                          {formatCountdown(inv.quotation_deadline)}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="col-lg-7" ref={detailRef}>
            {!selectedInv ? (
              <div className="surface-card rounded-4 p-5 text-center text-secondary">
                Select an invitation to prepare or view your quotation.
              </div>
            ) : (
              <div className="surface-card rounded-4 p-4">
                <div className="d-flex justify-content-between align-items-start mb-3">
                  <div>
                    <h4 className="fw-bold mb-1">{selectedInv.requirement_title}</h4>
                    <div className="small text-secondary">
                      Required: {selectedInv.quantity} {selectedInv.unit_of_measure} · Delivery:{" "}
                      {selectedInv.delivery_location} · Target: {selectedInv.delivery_target}
                    </div>
                  </div>
                  <StatusBadge status={quotation?.status || "DRAFT"} />
                </div>

                {quotation?.status === "SUBMITTED" && (
                  <div className="alert alert-success small d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
                    <span>
                      Submitted at {new Date(quotation.submitted_at).toLocaleString()}. Quotation is locked.
                      {quotation.revision_number ? ` (Revision #${quotation.revision_number})` : ""}
                    </span>
                    <div className="d-flex flex-wrap gap-2 align-items-center">
                      {quotation.supporting_original_filename && (
                        <button
                          type="button"
                          onClick={() =>
                            downloadQuotationFile(quotation.id, quotation.supporting_original_filename)
                          }
                          className="btn btn-sm btn-outline-light"
                        >
                          <i className="bi bi-download me-1"></i>
                          {quotation.supporting_original_filename}
                        </button>
                      )}
                      {selectedInv.requirement_status === "PUBLISHED" && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={handleReviseQuotation}
                          className="btn btn-sm btn-warning text-dark fw-semibold"
                        >
                          Revise Before Deadline
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {quoteItems.length > 0 && (
                  <div className="p-3 rounded-3 bg-app border border-secondary-subtle mb-3">
                    <div className="small fw-bold text-accent mb-2">Line Items Pricing</div>
                    {quoteItems.map((it, idx) => (
                      <div className="row g-2 align-items-center mb-2 small" key={it.requirement_item_id}>
                        <div className="col-md-6">{it.description || `Item #${it.requirement_item_id}`}</div>
                        <div className="col-md-3">
                          <input
                            type="number"
                            step="0.01"
                            min="0.01"
                            className="form-control form-control-sm"
                            placeholder="Unit Price"
                            disabled={isLocked}
                            value={it.unit_price}
                            onChange={(e) =>
                              setQuoteItems((prev) =>
                                prev.map((row, i) =>
                                  i === idx ? { ...row, unit_price: e.target.value } : row
                                )
                              )
                            }
                          />
                        </div>
                        <div className="col-md-3">
                          <input
                            type="number"
                            min="1"
                            className="form-control form-control-sm"
                            placeholder="Qty"
                            disabled={isLocked}
                            value={it.quantity}
                            onChange={(e) =>
                              setQuoteItems((prev) =>
                                prev.map((row, i) =>
                                  i === idx ? { ...row, quantity: e.target.value } : row
                                )
                              )
                            }
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                <form onSubmit={handleSaveDraft}>
                  <div className="row g-3 mb-3">
                    <div className="col-md-4">
                      <label className="form-label small fw-semibold">
                        Unit Price ({selectedInv.currency})
                      </label>
                      <input
                        type="number"
                        step="0.01"
                        min="0.01"
                        className={`form-control ${fieldErrors.unit_price ? "is-invalid" : ""}`}
                        value={form.unit_price}
                        onChange={(e) => setForm({ ...form, unit_price: e.target.value })}
                        disabled={isLocked}
                        required
                      />
                      <div className="invalid-feedback">{fieldErrors.unit_price}</div>
                    </div>

                    <div className="col-md-4">
                      <label className="form-label small fw-semibold">Quantity</label>
                      <input
                        type="number"
                        className={`form-control ${fieldErrors.quantity ? "is-invalid" : ""}`}
                        value={form.quantity}
                        onChange={(e) => setForm({ ...form, quantity: e.target.value })}
                        disabled={isLocked}
                        required
                      />
                      <div className="invalid-feedback">{fieldErrors.quantity}</div>
                    </div>

                    <div className="col-md-4">
                      <label className="form-label small fw-semibold">Server Total</label>
                      <div className="form-control bg-app text-accent fw-bold">
                        {selectedInv.currency} {quotation ? quotation.total_price : previewTotal}
                      </div>
                    </div>

                    <div className="col-md-6">
                      <label className="form-label small fw-semibold">Lead Time (Days 1–365)</label>
                      <input
                        type="number"
                        min="1"
                        max="365"
                        className={`form-control ${fieldErrors.lead_time_days ? "is-invalid" : ""}`}
                        value={form.lead_time_days}
                        onChange={(e) => setForm({ ...form, lead_time_days: e.target.value })}
                        disabled={isLocked}
                        required
                      />
                      <div className="invalid-feedback">{fieldErrors.lead_time_days}</div>
                    </div>

                    <div className="col-md-6">
                      <label className="form-label small fw-semibold">
                        Valid Until (min +30 days after deadline)
                      </label>
                      <input
                        type="date"
                        className={`form-control ${fieldErrors.valid_until ? "is-invalid" : ""}`}
                        value={form.valid_until}
                        onChange={(e) => setForm({ ...form, valid_until: e.target.value })}
                        disabled={isLocked}
                        required
                      />
                      <div className="invalid-feedback">{fieldErrors.valid_until}</div>
                    </div>

                    <div className="col-12">
                      <label className="form-label small fw-semibold">
                        Technical Response (30–3000 chars)
                      </label>
                      <textarea
                        rows={4}
                        className={`form-control ${
                          fieldErrors.technical_response ? "is-invalid" : ""
                        }`}
                        value={form.technical_response}
                        onChange={(e) => setForm({ ...form, technical_response: e.target.value })}
                        disabled={isLocked}
                        required
                      />
                      <div className="invalid-feedback">{fieldErrors.technical_response}</div>
                    </div>
                  </div>

                  {!isLocked && (
                    <div className="d-flex flex-wrap align-items-center gap-2">
                      <button
                        type="submit"
                        disabled={busy}
                        className="btn btn-outline-light rounded-pill px-4"
                      >
                        {busy ? "Saving..." : "Save Draft"}
                      </button>

                      {quotation && (
                        <>
                          <label className="btn btn-outline-secondary rounded-pill px-3 mb-0">
                            {quotation.supporting_original_filename
                              ? `File: ${quotation.supporting_original_filename}`
                              : "Attach Supporting File"}
                            <input
                              type="file"
                              accept=".pdf,.png,.jpg,.jpeg"
                              hidden
                              onChange={(e) => {
                                const f = e.target.files?.[0];
                                e.target.value = "";
                                handleUploadFile(f);
                              }}
                            />
                          </label>

                          <button
                            type="button"
                            disabled={busy}
                            onClick={handleSubmitQuotation}
                            className="btn accent-btn rounded-pill px-4"
                          >
                            Submit Sealed Quotation
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </form>
              </div>
            )}
          </div>
        </div>
      </div>
    </Sidebar>
  );
}
