import React, { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import {
  apiRequest,
  downloadReceiptEvidence,
  toErrorState,
  validateAllowedUploadFile,
} from "../api";
import PageAlert from "../components/PageAlert";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";
import { useAuth } from "../context/useAuth";

function buildInitialLines(po) {
  const lines = {};
  for (const it of po?.items || []) {
    lines[it.id] = {
      received_qty: String(it.outstanding_qty || 0),
      accepted_qty: String(it.outstanding_qty || 0),
      rejected_qty: "0",
      damaged_qty: "0",
    };
  }
  return lines;
}

export default function PurchaseOrders() {
  const { user } = useAuth();
  const location = useLocation();
  const isVendor = user?.role === "VENDOR";
  const isOfficer = user?.role === "PROCUREMENT_OFFICER";
  const isReceiver = user?.role === "RECEIVING_OFFICER";

  const [orders, setOrders] = useState([]);
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const detailRef = useRef(null);

  // PO Lifecycle & Receiving form state
  const [receivingOfficers, setReceivingOfficers] = useState([]);
  const [receiverIdInput, setReceiverIdInput] = useState("");
  const [cancelReason, setCancelReason] = useState("");
  const [receiptForm, setReceiptForm] = useState({
    received_on: "",
    delivery_note_ref: "",
    notes: "",
    file: null,
    lines: {}, // { po_item_id: { received_qty, accepted_qty, rejected_qty, damaged_qty } }
  });
  const [discForm, setDiscForm] = useState({
    discrepancy_type: "SHORT",
    po_item_id: "",
    description: "",
  });
  const [resolveForms, setResolveForms] = useState({});
  const [ratingForm, setRatingForm] = useState({
    officer_rating: "5",
    officer_comment: "",
  });

  const initReceiptLines = (po) => {
    const lines = buildInitialLines(po);
    setReceiptForm((prev) => ({
      ...prev,
      received_on: prev.received_on || new Date().toISOString().slice(0, 10),
      delivery_note_ref: "",
      notes: "",
      file: null,
      lines,
    }));
  };

  useEffect(() => {
    let active = true;
    const focusId = Number(new URLSearchParams(location.search).get("focusId")) || 0;
    Promise.all([
      apiRequest("/purchase-orders?page=1&page_size=50"),
      isOfficer ? apiRequest("/receiving-officers").catch(() => []) : Promise.resolve([]),
    ])
      .then(([res, roList]) => {
        if (!active) return;
        const list = res.items || [];
        setOrders(list);
        setReceivingOfficers(Array.isArray(roList) ? roList : []);
        const pick = (focusId > 0 && list.find((po) => po.id === focusId)) || list[0] || null;
        setSelected(pick);
        if (pick) {
          const lines = buildInitialLines(pick);
          setReceiptForm((prev) => ({
            ...prev,
            received_on: prev.received_on || new Date().toISOString().slice(0, 10),
            delivery_note_ref: "",
            notes: "",
            file: null,
            lines,
          }));
        }
      })
      .catch((err) => {
        if (active) {
          setError(toErrorState(err, "Failed to load purchase orders."));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [isOfficer, location.search]);

  const refreshAll = async (poId) => {
    const res = await apiRequest("/purchase-orders?page=1&page_size=50");
    const list = res.items || [];
    setOrders(list);
    if (poId) {
      const detail = await apiRequest(`/purchase-orders/${poId}`);
      setSelected(detail);
      initReceiptLines(detail);
    }
  };

  const openDetail = async (poId) => {
    setError("");
    setSuccess("");
    try {
      const detail = await apiRequest(`/purchase-orders/${poId}`);
      setSelected(detail);
      initReceiptLines(detail);
      window.setTimeout(() => {
        detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
    } catch (err) {
      setError(toErrorState(err, "Failed to load purchase order."));
    }
  };

  const handleAssignReceiver = async (e) => {
    e.preventDefault();
    if (!selected || !receiverIdInput.trim()) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/purchase-orders/${selected.id}/receiving-officer`, {
        method: "PATCH",
        body: JSON.stringify({ receiving_officer_id: Number(receiverIdInput) }),
      });
      setReceiverIdInput("");
      setSuccess("Receiving Officer assigned.");
      await refreshAll(selected.id);
    } catch (err) {
      setError(toErrorState(err, "Failed to assign Receiving Officer."));
    } finally {
      setBusy(false);
    }
  };

  const handleAcknowledge = async () => {
    if (!selected) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/purchase-orders/${selected.id}/acknowledge`, { method: "POST" });
      setSuccess(`Purchase Order ${selected.po_number} acknowledged.`);
      await refreshAll(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to acknowledge PO.");
    } finally {
      setBusy(false);
    }
  };

  const handleCancelPo = async (e) => {
    e.preventDefault();
    if (!selected) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/purchase-orders/${selected.id}/cancel`, {
        method: "POST",
        body: JSON.stringify({ reason: cancelReason.trim() }),
      });
      setCancelReason("");
      setSuccess(`Purchase Order ${selected.po_number} cancelled.`);
      await refreshAll(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to cancel PO.");
    } finally {
      setBusy(false);
    }
  };

  const handleRecordReceipt = async (e) => {
    e.preventDefault();
    if (!selected) return;
    const fileErr = validateAllowedUploadFile(receiptForm.file);
    if (fileErr) {
      setError(fileErr);
      return;
    }
    const itemsPayload = (selected.items || []).map((it) => {
      const ln = receiptForm.lines[it.id] || {};
      return {
        po_item_id: it.id,
        received_qty: Number(ln.received_qty || 0),
        accepted_qty: Number(ln.accepted_qty || 0),
        rejected_qty: Number(ln.rejected_qty || 0),
        damaged_qty: Number(ln.damaged_qty || 0),
      };
    });
    const fd = new FormData();
    fd.append("received_on", receiptForm.received_on);
    fd.append("delivery_note_ref", receiptForm.delivery_note_ref.trim());
    if (receiptForm.notes.trim()) fd.append("notes", receiptForm.notes.trim());
    fd.append("items_json", JSON.stringify(itemsPayload));
    fd.append("file", receiptForm.file);

    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/purchase-orders/${selected.id}/receipts`, {
        method: "POST",
        body: fd,
      });
      setSuccess("Delivery receipt recorded.");
      await refreshAll(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to record receipt.");
    } finally {
      setBusy(false);
    }
  };

  const handleRaiseDiscrepancy = async (e) => {
    e.preventDefault();
    if (!selected) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/purchase-orders/${selected.id}/discrepancies`, {
        method: "POST",
        body: JSON.stringify({
          discrepancy_type: discForm.discrepancy_type,
          po_item_id: discForm.po_item_id ? Number(discForm.po_item_id) : null,
          description: discForm.description.trim(),
        }),
      });
      setDiscForm({ discrepancy_type: "SHORT", po_item_id: "", description: "" });
      setSuccess("Discrepancy raised.");
      await refreshAll(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to raise discrepancy.");
    } finally {
      setBusy(false);
    }
  };

  const handleResolveDiscrepancy = async (discId) => {
    if (!selected) return;
    const rf = resolveForms[discId] || {
      resolution: "REPLACEMENT_EXPECTED",
      resolution_comment: "",
      credit_amount: "",
      written_off_qty: "0",
    };
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const body = {
        resolution: rf.resolution,
        resolution_comment: rf.resolution_comment.trim(),
        written_off_qty: Number(rf.written_off_qty || 0),
      };
      if (rf.resolution === "CREDIT_AGREED" && rf.credit_amount) {
        body.credit_amount = rf.credit_amount;
      }
      await apiRequest(`/purchase-orders/${selected.id}/discrepancies/${discId}/resolve`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setSuccess(`Discrepancy #${discId} resolved.`);
      await refreshAll(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to resolve discrepancy.");
    } finally {
      setBusy(false);
    }
  };

  const handleClosePo = async () => {
    if (!selected) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/purchase-orders/${selected.id}/close`, { method: "POST" });
      setSuccess(`PO ${selected.po_number} closed and vendor performance calculated.`);
      await refreshAll(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to close PO.");
    } finally {
      setBusy(false);
    }
  };

  const handleRatePo = async (e) => {
    e.preventDefault();
    if (!selected) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/purchase-orders/${selected.id}/performance/rate`, {
        method: "POST",
        body: JSON.stringify({
          officer_rating: Number(ratingForm.officer_rating),
          officer_comment: ratingForm.officer_comment.trim(),
        }),
      });
      setRatingForm({ officer_rating: "5", officer_comment: "" });
      setSuccess("Vendor performance rating saved.");
      await refreshAll(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save rating.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sidebar>
      <div className="container-fluid px-0">
        <div className="surface-card rounded-4 p-4 mb-4">
          <h3 className="fw-bold mb-1">Purchase Orders &amp; Receiving</h3>
          <p className="text-secondary small mb-0">
            Track immutable POs, vendor acknowledgements, receiving receipts, discrepancies, closure, and vendor performance.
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
              {loading ? (
                <div className="text-center py-4">
                  <div className="spinner-border text-accent" />
                </div>
              ) : orders.length === 0 ? (
                <p className="text-secondary text-center py-4 mb-0">
                  No purchase orders issued yet.
                </p>
              ) : (
                <div className="table-responsive">
                  <table className="table table-dark table-hover align-middle mb-0">
                    <thead>
                      <tr className="text-secondary small">
                        <th>PO Number</th>
                        <th>Vendor</th>
                        <th>Total</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {orders.map((po) => (
                        <tr
                          key={po.id}
                          onClick={() => openDetail(po.id)}
                          style={{ cursor: "pointer" }}
                          className={selected?.id === po.id ? "table-active" : ""}
                        >
                          <td className="fw-bold text-accent">{po.po_number}</td>
                          <td className="small text-secondary">
                            {po.vendor_name || `Vendor #${po.vendor_id}`}
                          </td>
                          <td className="fw-semibold small">
                            {po.currency}{" "}
                            {Number(po.total_amount).toLocaleString(undefined, {
                              minimumFractionDigits: 2,
                              maximumFractionDigits: 2,
                            })}
                          </td>
                          <td>
                            <StatusBadge status={po.status || "ISSUED"} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          <div className="col-lg-7" ref={detailRef}>
            {!selected ? (
              <div className="surface-card rounded-4 p-5 text-center text-secondary">
                Select a Purchase Order to view details.
              </div>
            ) : (
              <div className="surface-card rounded-4 p-4">
                <div className="d-flex justify-content-between align-items-start mb-3">
                  <div>
                    <div className="mb-2 d-flex align-items-center gap-2">
                      <StatusBadge status={selected.status || "ISSUED"} />
                      {selected.acknowledgement_overdue && (
                        <span className="badge bg-danger">Acknowledgement Overdue (&gt;5d)</span>
                      )}
                    </div>
                    <h4 className="fw-bold text-accent mb-0">{selected.po_number}</h4>
                  </div>
                  <div className="small text-secondary text-end">
                    Issued: {new Date(selected.issued_at).toLocaleString()}
                  </div>
                </div>

                <div className="row g-2 small p-3 rounded-3 bg-app border border-secondary-subtle mb-3">
                  <div className="col-sm-6">
                    <span className="text-secondary">Requirement:</span>{" "}
                    <strong>{selected.requirement_title || `#${selected.requirement_id}`}</strong>
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Vendor:</span>{" "}
                    <strong>{selected.vendor_name || `#${selected.vendor_id}`}</strong>
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Unit Price:</span>{" "}
                    {selected.currency}{" "}
                    {Number(selected.unit_price).toLocaleString(undefined, {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    })}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Quantity:</span> {selected.quantity}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Total Amount:</span>{" "}
                    <strong className="text-accent">
                      {selected.currency}{" "}
                      {Number(selected.total_amount).toLocaleString(undefined, {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                    </strong>
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Delivery Target:</span>{" "}
                    {selected.delivery_target}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Delivery Location:</span>{" "}
                    {selected.delivery_location}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Receiving Officer:</span>{" "}
                    {selected.receiving_officer_name ||
                      (selected.receiving_officer_id
                        ? `User #${selected.receiving_officer_id}`
                        : "Unassigned")}
                  </div>
                </div>

                <div className="mb-3">
                  <div className="small text-secondary fw-semibold mb-1">PO Notes</div>
                  <p className="small mb-0 text-light">
                    {selected.notes || "No additional notes."}
                  </p>
                </div>

                {/* Line Items & Outstanding */}
                {selected.items?.length > 0 && (
                  <div className="mb-4">
                    <h6 className="fw-bold text-accent mb-2">PO Line Items &amp; Outstanding</h6>
                    <div className="table-responsive">
                      <table className="table table-dark table-sm small mb-0">
                        <thead>
                          <tr className="text-secondary">
                            <th>Item</th>
                            <th>Ordered</th>
                            <th>Accepted</th>
                            <th>Written Off</th>
                            <th>Outstanding</th>
                            <th>Max (Tol%)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {selected.items.map((it) => (
                            <tr key={it.id}>
                              <td>{it.description}</td>
                              <td>{it.ordered_qty}</td>
                              <td className="text-success">{it.accepted_qty}</td>
                              <td>{it.written_off_qty}</td>
                              <td className="fw-bold text-warning">{it.outstanding_qty}</td>
                              <td>
                                {it.max_allowed_qty} ({it.over_delivery_tolerance_pct}%)
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {/* Vendor Acknowledge */}
                {isVendor && selected.status === "ISSUED" && (
                  <div className="mb-4">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={handleAcknowledge}
                      className="btn accent-btn rounded-pill px-4"
                    >
                      Acknowledge Purchase Order
                    </button>
                  </div>
                )}

                {/* Officer Assign Receiver / Cancel / Close */}
                {isOfficer && !["CANCELLED", "CLOSED"].includes(selected.status) && (
                  <div className="row g-2 mb-4">
                    <div className="col-md-6">
                      <form onSubmit={handleAssignReceiver} className="input-group input-group-sm">
                        <select
                          aria-label="Receiving Officer"
                          className="form-select"
                          value={receiverIdInput}
                          onChange={(e) => setReceiverIdInput(e.target.value)}
                        >
                          <option value="">Select Receiving Officer...</option>
                          {receivingOfficers.map((ro) => (
                            <option key={ro.id} value={ro.id}>
                              {ro.full_name} ({ro.email})
                            </option>
                          ))}
                        </select>
                        <button
                          type="submit"
                          disabled={busy || !receiverIdInput}
                          className="btn btn-outline-light"
                        >
                          Assign Receiver
                        </button>
                      </form>
                    </div>
                    {selected.status === "FULLY_RECEIVED" && (
                      <div className="col-md-6 text-md-end">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={handleClosePo}
                          className="btn btn-sm btn-success rounded-pill px-4"
                        >
                          Close Purchase Order
                        </button>
                      </div>
                    )}
                    {["ISSUED", "ACKNOWLEDGED"].includes(selected.status) &&
                      (!selected.receipts || selected.receipts.length === 0) && (
                        <div className="col-12 mt-2">
                          <form onSubmit={handleCancelPo} className="input-group input-group-sm">
                            <input
                              className="form-control"
                              placeholder="Cancellation reason (20-1000 chars)..."
                              value={cancelReason}
                              onChange={(e) => setCancelReason(e.target.value)}
                            />
                            <button type="submit" disabled={busy} className="btn btn-outline-danger">
                              Cancel PO
                            </button>
                          </form>
                        </div>
                      )}
                  </div>
                )}

                {/* Receiving Officer Receipt Form */}
                {isReceiver &&
                  ["ACKNOWLEDGED", "PARTIALLY_RECEIVED"].includes(selected.status) && (
                    <form
                      onSubmit={handleRecordReceipt}
                      className="p-3 rounded-3 bg-app border border-warning-subtle mb-4"
                    >
                      <h6 className="fw-bold text-accent mb-3">Record Delivery Receipt</h6>
                      <div className="row g-2 mb-3 small">
                        <div className="col-md-4">
                          <label className="form-label">Received On</label>
                          <input
                            type="date"
                            className="form-control form-control-sm"
                            value={receiptForm.received_on}
                            onChange={(e) =>
                              setReceiptForm((p) => ({ ...p, received_on: e.target.value }))
                            }
                            required
                          />
                        </div>
                        <div className="col-md-4">
                          <label className="form-label">Delivery Note Ref</label>
                          <input
                            className="form-control form-control-sm"
                            value={receiptForm.delivery_note_ref}
                            onChange={(e) =>
                              setReceiptForm((p) => ({ ...p, delivery_note_ref: e.target.value }))
                            }
                            required
                          />
                        </div>
                        <div className="col-md-4">
                          <label className="form-label">Evidence (PDF/PNG/JPG)</label>
                          <input
                            type="file"
                            accept=".pdf,.png,.jpg,.jpeg"
                            className="form-control form-control-sm"
                            onChange={(e) =>
                              setReceiptForm((p) => ({
                                ...p,
                                file: e.target.files?.[0] || null,
                              }))
                            }
                            required
                          />
                        </div>
                      </div>

                      {(selected.items || []).map((it) => {
                        const ln = receiptForm.lines[it.id] || {
                          received_qty: "0",
                          accepted_qty: "0",
                          rejected_qty: "0",
                          damaged_qty: "0",
                        };
                        const qtyFields = [
                          { key: "received_qty", label: "Received Qty", cls: "text-light" },
                          { key: "accepted_qty", label: "Accepted Qty", cls: "text-success" },
                          { key: "rejected_qty", label: "Rejected Qty", cls: "text-danger" },
                          { key: "damaged_qty", label: "Damaged Qty", cls: "text-warning" },
                        ];
                        return (
                          <div
                            key={it.id}
                            className="p-3 rounded-3 surface-card border border-secondary-subtle mb-3 small"
                          >
                            <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2 pb-2 border-bottom border-secondary-subtle">
                              <strong className="text-light">{it.description}</strong>
                              <span className="text-secondary">
                                Ordered: <strong className="text-light">{it.ordered_qty}</strong> · Outstanding:{" "}
                                <strong className="text-warning">{it.outstanding_qty}</strong>
                              </span>
                            </div>
                            <div className="row g-2">
                              {qtyFields.map(({ key, label, cls }) => (
                                <div className="col-6 col-sm-3" key={key}>
                                  <label className={`form-label fw-semibold mb-1 ${cls}`} style={{ fontSize: 12 }}>
                                    {label}
                                  </label>
                                  <input
                                    type="number"
                                    min="0"
                                    aria-label={`${it.description} ${label}`}
                                    className="form-control form-control-sm"
                                    value={ln[key]}
                                    onChange={(e) =>
                                      setReceiptForm((p) => ({
                                        ...p,
                                        lines: {
                                          ...p.lines,
                                          [it.id]: { ...ln, [key]: e.target.value },
                                        },
                                      }))
                                    }
                                  />
                                </div>
                              ))}
                            </div>
                            <div className="text-secondary mt-2" style={{ fontSize: 11 }}>
                              Rule: Accepted + Rejected + Damaged must equal Received Qty.
                            </div>
                          </div>
                        );
                      })}

                      <div className="mb-3">
                        <label className="form-label small text-secondary mb-1">
                          Receipt Notes (Optional)
                        </label>
                        <input
                          className="form-control form-control-sm"
                          placeholder="Add optional delivery condition or carrier notes..."
                          value={receiptForm.notes}
                          onChange={(e) => setReceiptForm((p) => ({ ...p, notes: e.target.value }))}
                        />
                      </div>
                      <button type="submit" disabled={busy} className="btn btn-sm accent-btn rounded-pill px-4">
                        Submit Receipt
                      </button>
                    </form>
                  )}

                {/* Receipts List */}
                {selected.receipts?.length > 0 && (
                  <div className="mb-4">
                    <h6 className="fw-bold text-accent mb-2">Receipts ({selected.receipts.length})</h6>
                    <div className="d-flex flex-column gap-2 small">
                      {selected.receipts.map((rec) => (
                        <div
                          key={rec.id}
                          className="p-2 px-3 rounded-3 bg-app border border-secondary-subtle d-flex justify-content-between align-items-center"
                        >
                          <div>
                            <strong>{rec.delivery_note_ref}</strong> · Received {rec.received_on} by{" "}
                            {rec.received_by_name || `#${rec.received_by}`}
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              downloadReceiptEvidence(
                                selected.id,
                                rec.id,
                                rec.evidence_original_filename
                              )
                            }
                            className="btn btn-sm btn-outline-secondary"
                          >
                            Evidence
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Discrepancies */}
                {(selected.discrepancies?.length > 0 ||
                  ((isReceiver || isOfficer) &&
                    ["ACKNOWLEDGED", "PARTIALLY_RECEIVED", "FULLY_RECEIVED"].includes(
                      selected.status
                    ))) && (
                  <div className="mb-4">
                    <h6 className="fw-bold text-accent mb-2">
                      Discrepancies ({selected.discrepancies?.length || 0})
                    </h6>
                    {(isReceiver || isOfficer) &&
                      ["ACKNOWLEDGED", "PARTIALLY_RECEIVED", "FULLY_RECEIVED"].includes(
                        selected.status
                      ) && (
                        <form onSubmit={handleRaiseDiscrepancy} className="row g-2 mb-3">
                          <div className="col-md-3">
                            <select
                              className="form-select form-select-sm"
                              value={discForm.discrepancy_type}
                              onChange={(e) =>
                                setDiscForm((p) => ({ ...p, discrepancy_type: e.target.value }))
                              }
                            >
                              <option value="SHORT">SHORT</option>
                              <option value="WRONG_ITEM">WRONG_ITEM</option>
                              <option value="DAMAGED">DAMAGED</option>
                            </select>
                          </div>
                          <div className="col-md-6">
                            <input
                              className="form-control form-control-sm"
                              placeholder="Describe shortage/wrong item/damage (10+ chars)..."
                              value={discForm.description}
                              onChange={(e) =>
                                setDiscForm((p) => ({ ...p, description: e.target.value }))
                              }
                              required
                            />
                          </div>
                          <div className="col-md-3">
                            <button type="submit" disabled={busy} className="btn btn-sm btn-outline-warning w-100">
                              Raise Discrepancy
                            </button>
                          </div>
                        </form>
                      )}

                    <div className="d-flex flex-column gap-2 small">
                      {(selected.discrepancies || []).map((d) => {
                        const rf = resolveForms[d.id] || {
                          resolution: "REPLACEMENT_EXPECTED",
                          resolution_comment: "",
                          credit_amount: "",
                          written_off_qty: "0",
                        };
                        return (
                          <div
                            key={d.id}
                            className="p-3 rounded-3 bg-app border border-secondary-subtle"
                          >
                            <div className="d-flex justify-content-between align-items-center mb-1">
                              <strong>
                                #{d.id} · {d.discrepancy_type}
                              </strong>
                              <StatusBadge status={d.status} />
                            </div>
                            <div className="text-secondary mb-2">{d.description}</div>
                            {d.resolution && (
                              <div className="text-info">
                                Resolution: {d.resolution} — {d.resolution_comment}
                              </div>
                            )}
                            {isOfficer && d.status === "OPEN" && (
                              <div className="row g-2 mt-2">
                                <div className="col-md-4">
                                  <select
                                    className="form-select form-select-sm"
                                    value={rf.resolution}
                                    onChange={(e) =>
                                      setResolveForms((prev) => ({
                                        ...prev,
                                        [d.id]: { ...rf, resolution: e.target.value },
                                      }))
                                    }
                                  >
                                    <option value="REPLACEMENT_EXPECTED">REPLACEMENT_EXPECTED</option>
                                    <option value="WRITTEN_OFF">WRITTEN_OFF</option>
                                    <option value="CREDIT_AGREED">CREDIT_AGREED</option>
                                  </select>
                                </div>
                                {rf.resolution === "WRITTEN_OFF" && (
                                  <div className="col-md-2">
                                    <input
                                      type="number"
                                      min="1"
                                      className="form-control form-control-sm"
                                      placeholder="Qty"
                                      value={rf.written_off_qty}
                                      onChange={(e) =>
                                        setResolveForms((prev) => ({
                                          ...prev,
                                          [d.id]: { ...rf, written_off_qty: e.target.value },
                                        }))
                                      }
                                    />
                                  </div>
                                )}
                                {rf.resolution === "CREDIT_AGREED" && (
                                  <div className="col-md-2">
                                    <input
                                      type="number"
                                      step="0.01"
                                      className="form-control form-control-sm"
                                      placeholder="Credit $"
                                      value={rf.credit_amount}
                                      onChange={(e) =>
                                        setResolveForms((prev) => ({
                                          ...prev,
                                          [d.id]: { ...rf, credit_amount: e.target.value },
                                        }))
                                      }
                                    />
                                  </div>
                                )}
                                <div className="col-md-4">
                                  <input
                                    className="form-control form-control-sm"
                                    placeholder="Resolution comment (10+ chars)"
                                    value={rf.resolution_comment}
                                    onChange={(e) =>
                                      setResolveForms((prev) => ({
                                        ...prev,
                                        [d.id]: { ...rf, resolution_comment: e.target.value },
                                      }))
                                    }
                                  />
                                </div>
                                <div className="col-md-2">
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => handleResolveDiscrepancy(d.id)}
                                    className="btn btn-sm btn-success w-100"
                                  >
                                    Resolve
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Vendor Performance & Rating */}
                {selected.performance && (
                  <div className="p-3 rounded-3 bg-app border border-success-subtle small">
                    <div className="fw-bold text-accent mb-2">PO Performance Record</div>
                    <div className="row g-2 mb-2">
                      <div className="col-sm-3">
                        On-Time: <strong>{selected.performance.on_time ? "YES" : "NO"}</strong>
                      </div>
                      <div className="col-sm-3">
                        Quality: <strong>{selected.performance.quality_rate}%</strong>
                      </div>
                      <div className="col-sm-3">
                        Discrepancies: <strong>{selected.performance.discrepancy_count}</strong>
                      </div>
                      <div className="col-sm-3">
                        Rating: <strong>{selected.performance.officer_rating ?? "Unrated"} / 5</strong>
                      </div>
                    </div>
                    {selected.performance.officer_comment && (
                      <div className="text-secondary mb-2">
                        Officer Comment: {selected.performance.officer_comment}
                      </div>
                    )}
                    {isOfficer && !selected.performance.officer_rating && (
                      <form onSubmit={handleRatePo} className="row g-2 mt-2">
                        <div className="col-md-3">
                          <select
                            className="form-select form-select-sm"
                            value={ratingForm.officer_rating}
                            onChange={(e) =>
                              setRatingForm((p) => ({ ...p, officer_rating: e.target.value }))
                            }
                          >
                            {[5, 4, 3, 2, 1].map((n) => (
                              <option key={n} value={n}>
                                {n} Stars
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="col-md-7">
                          <input
                            className="form-control form-control-sm"
                            placeholder="Rating comment (10-500 chars)..."
                            value={ratingForm.officer_comment}
                            onChange={(e) =>
                              setRatingForm((p) => ({ ...p, officer_comment: e.target.value }))
                            }
                            required
                          />
                        </div>
                        <div className="col-md-2">
                          <button type="submit" disabled={busy} className="btn btn-sm accent-btn w-100">
                            Rate PO
                          </button>
                        </div>
                      </form>
                    )}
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
