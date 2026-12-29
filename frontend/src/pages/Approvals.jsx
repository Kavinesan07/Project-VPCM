import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { apiRequest, downloadQuotationFile, toErrorState } from "../api";
import PageAlert from "../components/PageAlert";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";
import { useAuth } from "../context/useAuth";

const STATUS_FILTERS = ["ALL", "PENDING_APPROVAL", "APPROVED", "REJECTED"];

export default function Approvals() {
  const { user } = useAuth();
  const location = useLocation();
  const focusId = Number(new URLSearchParams(location.search).get("focusId")) || 0;
  const isApprover = ["APPROVER", "SENIOR_FINANCE_APPROVER"].includes(user?.role);
  const isOfficer = user?.role === "PROCUREMENT_OFFICER";

  const [statusFilter, setStatusFilter] = useState(
    isApprover ? "PENDING_APPROVAL" : isOfficer ? "APPROVED" : "ALL"
  );
  const [purchases, setPurchases] = useState([]);
  const [selected, setSelected] = useState(null);
  const [quotationDetail, setQuotationDetail] = useState(null);
  const [comment, setComment] = useState("");
  const [poNotes, setPoNotes] = useState("");
  const [receivingOfficers, setReceivingOfficers] = useState([]);
  const [receivingOfficerId, setReceivingOfficerId] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const detailRef = useRef(null);

  const scrollToDetail = () => {
    window.setTimeout(() => {
      detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 60);
  };

  useEffect(() => {
    let active = true;
    const qId = selected?.quotation_id;
    if (!qId) return undefined;
    apiRequest(`/quotations/${qId}`)
      .then((q) => {
        if (active) setQuotationDetail(q || null);
      })
      .catch(() => {
        if (active) setQuotationDetail(null);
      });
    return () => {
      active = false;
    };
  }, [selected?.quotation_id]);

  const activeQuote =
    quotationDetail && quotationDetail.id === selected?.quotation_id ? quotationDetail : null;

  const applyPurchases = useCallback((res) => {
    const list = res.items || [];
    setPurchases(list);
    setSelected((prev) => {
      if (focusId > 0) {
        const hit = list.find((item) => item.id === focusId);
        if (hit) return hit;
      }
      return prev ? list.find((item) => item.id === prev.id) || list[0] || null : list[0] || null;
    });
  }, [focusId]);

  const loadPurchases = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const qs =
        !isApprover && statusFilter !== "ALL" ? `&status=${statusFilter}` : "";
      const res = await apiRequest(`/purchases?page=1&page_size=50${qs}`);
      applyPurchases(res);
    } catch (err) {
      setError(toErrorState(err, "Failed to load purchases."));
    } finally {
      setLoading(false);
    }
  }, [applyPurchases, isApprover, statusFilter]);

  useEffect(() => {
    let active = true;
    const qs =
      !isApprover && statusFilter !== "ALL" ? `&status=${statusFilter}` : "";
    Promise.all([
      apiRequest(`/purchases?page=1&page_size=50${qs}`),
      isOfficer ? apiRequest("/receiving-officers").catch(() => []) : Promise.resolve([]),
    ])
      .then(([res, roList]) => {
        if (active) {
          setError("");
          applyPurchases(res);
          setReceivingOfficers(Array.isArray(roList) ? roList : []);
        }
      })
      .catch((err) => {
        if (active) {
          setError(toErrorState(err, "Failed to load purchases."));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [applyPurchases, isApprover, isOfficer, statusFilter]);

  const handleDecision = async (action) => {
    if (!selected) return;
    if (comment.trim().length < 10) {
      setError("Approval or rejection comment must be at least 10 characters.");
      return;
    }
    if (
      !window.confirm(
        `Confirm ${action.toUpperCase()} for Purchase #${selected.id} (${selected.currency} ${Number(
          selected.amount
        ).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })})?`
      )
    ) {
      return;
    }
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const updated = await apiRequest(`/purchases/${selected.id}/${action}`, {
        method: "POST",
        body: JSON.stringify({ comment: comment.trim() }),
      });
      setComment("");
      setSuccess(
        `Purchase #${updated.id} updated (${updated.status}, ${updated.approvals_received}/${updated.required_approvals} approvals).`
      );
      await loadPurchases();
    } catch (err) {
      setError(toErrorState(err, `Failed to ${action} purchase.`));
    } finally {
      setBusy(false);
    }
  };

  const handleIssuePo = async (e) => {
    e.preventDefault();
    if (!selected) return;
    if (
      !window.confirm(
        `Issue an immutable Purchase Order for Purchase #${selected.id} (${selected.currency} ${Number(
          selected.amount
        ).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })})?`
      )
    ) {
      return;
    }
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const body = {};
      if (poNotes.trim()) body.notes = poNotes.trim();
      if (receivingOfficerId.trim()) {
        body.receiving_officer_id = Number(receivingOfficerId.trim());
      }
      const po = await apiRequest(`/purchases/${selected.id}/purchase-order`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setPoNotes("");
      setReceivingOfficerId("");
      setSuccess(`Purchase Order ${po.po_number} issued successfully.`);
      await loadPurchases();
    } catch (err) {
      setError(toErrorState(err, "Failed to issue Purchase Order."));
    } finally {
      setBusy(false);
    }
  };

  const handleNewRound = async () => {
    if (!selected) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const updated = await apiRequest(`/purchases/${selected.id}/new-round`, {
        method: "POST",
      });
      setSuccess(`Started approval round #${updated.approval_round} for Purchase #${updated.id}.`);
      await loadPurchases();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to start new approval round.");
    } finally {
      setBusy(false);
    }
  };

  const alreadyDecidedByMe = Boolean(
    selected?.approvals?.some((ap) => ap.approver_id === user?.id)
  );

  return (
    <Sidebar>
      <div className="container-fluid px-0">
        <div className="surface-card rounded-4 p-4 mb-4 d-flex flex-wrap align-items-center justify-content-between gap-3">
          <div>
            <h3 className="fw-bold mb-1">
              {isApprover ? "Approval Queue" : "Purchase Recommendations & PO Issuance"}
            </h3>
            <p className="text-secondary small mb-0">
              {isApprover
                ? `Showing pending purchases within your limit (${
                    user?.approval_limit ? `USD ${Number(user.approval_limit).toLocaleString()}` : "Not set"
                  }).`
                : "Track purchase approval progress and issue Purchase Orders for approved recommendations."}
            </p>
          </div>
          {!isApprover && (
            <div className="d-flex flex-wrap gap-2">
              {STATUS_FILTERS.map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setStatusFilter(st)}
                  className={`btn btn-sm rounded-pill px-3 ${
                    statusFilter === st ? "accent-btn" : "btn-outline-secondary"
                  }`}
                >
                  {st.replaceAll("_", " ")}
                </button>
              ))}
            </div>
          )}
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
              <div className="d-flex justify-content-between align-items-center mb-3 px-1">
                <h6 className="fw-bold mb-0">Recommendations ({purchases.length})</h6>
                <button
                  type="button"
                  onClick={loadPurchases}
                  className="btn btn-sm btn-outline-secondary rounded-pill"
                >
                  Refresh
                </button>
              </div>

              {loading ? (
                <div className="text-center py-4">
                  <div className="spinner-border text-accent" />
                </div>
              ) : purchases.length === 0 ? (
                <p className="text-secondary small text-center py-4 mb-0">
                  No purchase recommendations found for this filter.
                </p>
              ) : (
                <div className="d-flex flex-column gap-2">
                  {purchases.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => {
                        setSelected(p);
                        setError("");
                        setSuccess("");
                        scrollToDetail();
                      }}
                      className={`text-start p-3 rounded-3 border bg-app ${
                        selected?.id === p.id ? "border-warning" : "border-secondary-subtle"
                      }`}
                    >
                      <div className="d-flex justify-content-between align-items-start gap-2 mb-1">
                        <span className="fw-semibold text-light">
                          {p.requirement_title || `Requirement #${p.requirement_id}`}
                        </span>
                        <StatusBadge status={p.status} />
                      </div>
                      <div className="small text-secondary mb-1">
                        Vendor: <span className="text-light">{p.vendor_name || `#${p.vendor_id}`}</span>
                      </div>
                      <div className="d-flex justify-content-between small">
                        <span className="text-accent fw-bold">
                          {p.currency}{" "}
                          {Number(p.amount).toLocaleString(undefined, {
                            minimumFractionDigits: 2,
                            maximumFractionDigits: 2,
                          })}
                        </span>
                        <span className="text-secondary">
                          Approvals: {p.approvals_received}/{p.required_approvals}
                        </span>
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
                Select a purchase recommendation to inspect details.
              </div>
            ) : (
              <div className="surface-card rounded-4 p-4">
                <div className="d-flex justify-content-between align-items-start gap-2 mb-3">
                  <div>
                    <h4 className="fw-bold mb-1">
                      Purchase #{selected.id} —{" "}
                      {selected.requirement_title || `Requirement #${selected.requirement_id}`}
                    </h4>
                    <div className="small text-secondary">
                      Recommended Vendor: <strong className="text-light">{selected.vendor_name}</strong>
                    </div>
                  </div>
                  <StatusBadge status={selected.status} />
                </div>

                <div className="row g-2 small p-3 rounded-3 bg-app border border-secondary-subtle mb-3">
                  <div className="col-sm-6">
                    <span className="text-secondary">Total Amount:</span>{" "}
                    <strong className="text-accent">
                      {selected.currency}{" "}
                      {Number(selected.amount).toLocaleString(undefined, {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                    </strong>
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Approval Rule:</span>{" "}
                    {selected.approvals_received} / {selected.required_approvals} required
                    {selected.approval_policy_version
                      ? ` (Policy v${selected.approval_policy_version}, Round #${
                          selected.approval_round || 1
                        })`
                      : ""}
                  </div>
                  {selected.requires_senior_finance && (
                    <div className="col-12">
                      <span className="badge bg-warning text-dark">
                        Senior Finance Approver Required
                      </span>
                    </div>
                  )}
                  {selected.vendor_status &&
                    !["ACTIVE", "APPROVED"].includes(selected.vendor_status) && (
                      <div className="col-12">
                        <div className="alert alert-danger py-1 px-2 small mb-0">
                          Warning: Vendor status is {selected.vendor_status} (PO issuance blocked until reinstated).
                        </div>
                      </div>
                    )}
                  <div className="col-sm-6">
                    <span className="text-secondary">Quotation ID:</span> #{selected.quotation_id}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Purchase Order:</span>{" "}
                    {selected.purchase_order_id ? (
                      <Link to="/purchase-orders" className="text-accent fw-semibold">
                        Issued (PO #{selected.purchase_order_id})
                      </Link>
                    ) : (
                      "Not issued yet"
                    )}
                  </div>
                  {selected.recommendation_reason && (
                    <div className="col-12 mt-2 pt-2 border-top border-secondary-subtle">
                      <span className="text-secondary">Recommendation Reason:</span>{" "}
                      {selected.recommendation_reason}
                    </div>
                  )}
                </div>

                {activeQuote && (
                  <div className="p-3 rounded-3 bg-app border border-secondary-subtle mb-4 small">
                    <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
                      <h6 className="fw-bold text-accent mb-0">
                        Awarded Quotation Details (#{activeQuote.id})
                      </h6>
                      {activeQuote.supporting_original_filename && (
                        <button
                          type="button"
                          onClick={() =>
                            downloadQuotationFile(
                              activeQuote.id,
                              activeQuote.supporting_original_filename
                            )
                          }
                          className="btn btn-sm btn-outline-light rounded-pill px-3"
                        >
                          <i className="bi bi-download me-1"></i>
                          {activeQuote.supporting_original_filename}
                        </button>
                      )}
                    </div>
                    <div className="row g-2 mb-2">
                      <div className="col-sm-4">
                        <span className="text-secondary">Unit Price:</span>{" "}
                        <strong>
                          {selected.currency} {activeQuote.unit_price}
                        </strong>
                      </div>
                      <div className="col-sm-4">
                        <span className="text-secondary">Quantity:</span>{" "}
                        <strong>{activeQuote.quantity}</strong>
                      </div>
                      <div className="col-sm-4">
                        <span className="text-secondary">Lead Time:</span>{" "}
                        <strong>{activeQuote.lead_time_days} days</strong>
                      </div>
                      <div className="col-sm-4">
                        <span className="text-secondary">Valid Until:</span>{" "}
                        <strong>{activeQuote.valid_until}</strong>
                      </div>
                      <div className="col-sm-4">
                        <span className="text-secondary">Price Score:</span>{" "}
                        <strong>{activeQuote.price_score ?? "—"} / 10</strong>
                      </div>
                      <div className="col-sm-4">
                        <span className="text-secondary">Weighted Total:</span>{" "}
                        <strong className="text-accent">
                          {activeQuote.weighted_total ?? "—"} / 100
                        </strong>
                      </div>
                    </div>
                    <div className="pt-2 border-top border-secondary-subtle mb-2">
                      <span className="text-secondary">Technical Response:</span>{" "}
                      <div>{activeQuote.technical_response}</div>
                    </div>
                    {activeQuote.items?.length > 0 && (
                      <div className="pt-2 border-top border-secondary-subtle mb-2">
                        <div className="text-secondary mb-1">Line Items:</div>
                        <table className="table table-dark table-sm mb-0">
                          <thead>
                            <tr className="text-secondary">
                              <th>Item</th>
                              <th>Unit Price</th>
                              <th>Qty</th>
                              <th>Total</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activeQuote.items.map((it) => (
                              <tr key={it.id}>
                                <td>{it.description || `Item #${it.requirement_item_id}`}</td>
                                <td>{it.unit_price}</td>
                                <td>{it.quantity}</td>
                                <td>{it.line_total}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    {activeQuote.scores?.length > 0 && (
                      <div className="pt-2 border-top border-secondary-subtle">
                        <div className="text-secondary mb-1">Evaluation Criteria Scores:</div>
                        <div className="d-flex flex-column gap-1">
                          {activeQuote.scores.map((sc) => (
                            <div key={sc.id} className="d-flex justify-content-between gap-2">
                              <span>
                                <strong>{sc.criterion_name || `Criterion #${sc.criterion_id}`}</strong>
                                {sc.weight ? ` (${sc.weight}%)` : ""}:{" "}
                                <span className="text-secondary">{sc.justification}</span>
                              </span>
                              <span className="text-accent fw-bold flex-shrink-0">
                                {sc.score} / 10
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {selected.status === "APPROVED" && !selected.purchase_order_id && !isOfficer && (
                  <div className="alert alert-info small mb-4">
                    <i className="bi bi-check-circle me-2"></i>
                    Purchase is <strong>APPROVED</strong>. Next step: Procurement Officer issues the Purchase Order under <strong>Approvals &amp; Issue PO</strong>.
                  </div>
                )}

                <h6 className="fw-bold text-accent mb-2">Approval History</h6>
                {selected.approvals?.length ? (
                  <div className="d-flex flex-column gap-2 mb-4">
                    {selected.approvals.map((ap) => (
                      <div
                        key={ap.id}
                        className="p-2 px-3 rounded-3 bg-app border border-secondary-subtle small"
                      >
                        <div className="d-flex justify-content-between align-items-center mb-1">
                          <strong>{ap.approver_name || `Approver #${ap.approver_id}`}</strong>
                          <StatusBadge status={ap.decision} />
                        </div>
                        <div className="text-secondary">{ap.comment}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="small text-secondary mb-4">No approval decisions recorded yet.</p>
                )}

                {isApprover && selected.status === "PENDING_APPROVAL" && (
                  <div className="pt-3 border-top border-secondary-subtle">
                    {alreadyDecidedByMe ? (
                      <div className="alert alert-info mb-0 small">
                        You have already recorded your decision on this purchase. Waiting for second approver.
                      </div>
                    ) : (
                      <>
                        <label className="form-label small fw-semibold">
                          Decision Comment (10–1000 chars)
                        </label>
                        <textarea
                          rows={3}
                          className="form-control mb-3"
                          placeholder="Enter justification for approval or rejection..."
                          value={comment}
                          onChange={(e) => setComment(e.target.value)}
                        />
                        <div className="d-flex gap-2">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleDecision("approve")}
                            className="btn btn-success rounded-pill px-4"
                          >
                            {busy ? "Processing..." : "Approve Purchase"}
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleDecision("reject")}
                            className="btn btn-outline-danger rounded-pill px-4"
                          >
                            Reject
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                )}

                {isOfficer &&
                  selected.status === "APPROVED" &&
                  !selected.purchase_order_id && (
                    <form
                      onSubmit={handleIssuePo}
                      className="pt-3 border-top border-secondary-subtle"
                    >
                      <h6 className="fw-bold text-accent mb-2">Issue Purchase Order</h6>
                      <select
                        aria-label="Optional Receiving Officer"
                        className="form-select mb-2"
                        value={receivingOfficerId}
                        onChange={(e) => setReceivingOfficerId(e.target.value)}
                      >
                        <option value="">Optional: Assign Receiving Officer...</option>
                        {receivingOfficers.map((ro) => (
                          <option key={ro.id} value={ro.id}>
                            {ro.full_name} ({ro.email})
                          </option>
                        ))}
                      </select>
                      <textarea
                        rows={2}
                        className="form-control mb-3"
                        placeholder="Optional PO delivery/billing notes..."
                        value={poNotes}
                        onChange={(e) => setPoNotes(e.target.value)}
                      />
                      <button
                        type="submit"
                        disabled={busy}
                        className="btn accent-btn rounded-pill px-4"
                      >
                        {busy ? "Issuing..." : "Issue Purchase Order"}
                      </button>
                    </form>
                  )}

                {isOfficer && selected.status === "REJECTED" && (
                  <div className="pt-3 border-top border-secondary-subtle">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={handleNewRound}
                      className="btn btn-outline-warning rounded-pill px-4"
                    >
                      Start New Approval Round
                    </button>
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
