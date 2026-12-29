import React, { useCallback, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { ApiError, apiRequest, downloadQuotationFile, toErrorState } from "../api";
import PageAlert from "../components/PageAlert";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";
import { useAuth } from "../context/useAuth";

const UOM_OPTIONS = ["EACH", "BOX", "KG", "LITRE", "HOUR"];

const EMPTY_CRITERIA = [
  { name: "Price", weight: 60, criterion_type: "PRICE" },
  { name: "Technical & Delivery", weight: 40, criterion_type: "MANUAL" },
];

const EMPTY_FORM = {
  title: "",
  category_id: "",
  description: "",
  quantity: "",
  unit_of_measure: "EACH",
  estimated_unit_price: "",
  specifications: "",
  delivery_location: "",
  quotation_deadline: "",
  delivery_target: "",
  criteria: EMPTY_CRITERIA,
};

function toLocalInputDatetime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(
    d.getHours()
  )}:${pad(d.getMinutes())}`;
}

export default function Requirements() {
  const { user } = useAuth();
  const location = useLocation();
  const isOfficer = user?.role === "PROCUREMENT_OFFICER" || !user?.role;
  const isEvaluator = user?.role === "EVALUATOR";

  const [items, setItems] = useState([]);
  const [categories, setCategories] = useState([]);
  const [approvedVendors, setApprovedVendors] = useState([]);
  const [availableEvaluators, setAvailableEvaluators] = useState([]);
  const [selected, setSelected] = useState(null);
  const [quotationsState, setQuotationsState] = useState(null);
  const [evalSummary, setEvalSummary] = useState(null);
  const [declarationRequired, setDeclarationRequired] = useState(false);
  const [selectedPanelIds, setSelectedPanelIds] = useState([]);
  const [addEvalIdInput, setAddEvalIdInput] = useState("");
  const [declForm, setDeclForm] = useState({
    has_conflict: false,
    conflicted_vendor_ids: "",
    statement_confirmed: false,
    notes: "",
  });
  const [reqItemsForm, setReqItemsForm] = useState([]);
  const [form, setForm] = useState(EMPTY_FORM);
  const [inviteVendorId, setInviteVendorId] = useState("");
  const [cancelReason, setCancelReason] = useState("");
  const [scoringQuote, setScoringQuote] = useState(null);
  const [manualScores, setManualScores] = useState({});
  const [recommendQuotationId, setRecommendQuotationId] = useState("");
  const [recommendReason, setRecommendReason] = useState("");
  const [mode, setMode] = useState("LIST"); // LIST | FORM | DETAIL
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const detailRef = useRef(null);

  const scrollToDetail = () => {
    window.setTimeout(() => {
      detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 60);
  };

  const refreshList = async () => {
    const res = await apiRequest("/requirements?page=1&page_size=50");
    setItems(res.items || []);
  };

  useEffect(() => {
    let active = true;
    Promise.all([
      apiRequest("/requirements?page=1&page_size=50"),
      apiRequest("/categories"),
      isOfficer ? apiRequest("/vendors?page=1&page_size=100") : Promise.resolve({ items: [] }),
      isOfficer ? apiRequest("/evaluators").catch(() => []) : Promise.resolve([]),
    ])
      .then(([reqRes, catRes, venRes, evalRes]) => {
        if (!active) return;
        setItems(reqRes.items || []);
        setCategories(catRes || []);
        setApprovedVendors(
          (venRes.items || []).filter((v) => ["ACTIVE", "APPROVED"].includes(v.status))
        );
        setAvailableEvaluators(Array.isArray(evalRes) ? evalRes : []);
      })
      .catch((err) => {
        if (active) setError(toErrorState(err, "Failed to load data."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [isOfficer]);

  const totalWeight = form.criteria.reduce((sum, c) => sum + (Number(c.weight) || 0), 0);
  const previewTotal =
    Number(form.quantity) > 0 && Number(form.estimated_unit_price) > 0
      ? (Number(form.quantity) * Number(form.estimated_unit_price)).toFixed(2)
      : "0.00";

  const openCreate = () => {
    setSelected(null);
    setReqItemsForm([]);
    setForm({
      ...EMPTY_FORM,
      category_id: categories[0]?.id ? String(categories[0].id) : "",
      criteria: EMPTY_CRITERIA.map((c) => ({ ...c })),
    });
    setFieldErrors({});
    setError("");
    setSuccess("");
    setMode("FORM");
    scrollToDetail();
  };

  const openDetail = useCallback(async (reqId) => {
    setError("");
    setSuccess("");
    setDeclarationRequired(false);
    try {
      const detail = await apiRequest(`/requirements/${reqId}`);
      setSelected(detail);
      setCancelReason("");
      setScoringQuote(null);
      setManualScores({});
      setRecommendReason("");

      try {
        const sum = await apiRequest(`/requirements/${reqId}/evaluations/summary`);
        setEvalSummary(sum);
        setSelectedPanelIds((sum?.evaluators || []).map((e) => e.evaluator_id));
      } catch {
        setEvalSummary(null);
      }

      if (detail.status !== "DRAFT" && detail.status !== "CANCELLED") {
        try {
          const qRes = await apiRequest(`/requirements/${reqId}/quotations`);
          setQuotationsState(qRes);
          const firstQ = qRes.quotations?.[0];
          setRecommendQuotationId(firstQ ? String(firstQ.id) : "");
        } catch (qErr) {
          setQuotationsState(null);
          if (qErr instanceof ApiError && qErr.code === "DECLARATION_REQUIRED") {
            setDeclarationRequired(true);
          }
        }
      } else {
        setQuotationsState(null);
        setRecommendQuotationId("");
      }
      setMode("DETAIL");
      scrollToDetail();
    } catch (err) {
      setError(toErrorState(err, "Failed to load requirement."));
    }
  }, []);

  useEffect(() => {
    const focusId = Number(new URLSearchParams(location.search).get("focusId")) || 0;
    if (!focusId) return undefined;
    const timer = window.setTimeout(() => {
      openDetail(focusId);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [location.search, openDetail]);

  const openEditDraft = () => {
    if (!selected) return;
    setReqItemsForm(
      (selected.items || []).map((it) => ({
        description: it.description,
        quantity: String(it.quantity),
        unit_of_measure: it.unit_of_measure,
        estimated_unit_price: String(it.estimated_unit_price),
      }))
    );
    setForm({
      title: selected.title || "",
      category_id: String(selected.category_id || ""),
      description: selected.description || "",
      quantity: selected.quantity ? String(selected.quantity) : "",
      unit_of_measure: selected.unit_of_measure || "EACH",
      estimated_unit_price: selected.estimated_unit_price || "",
      specifications: selected.specifications || "",
      delivery_location: selected.delivery_location || "",
      quotation_deadline: toLocalInputDatetime(selected.quotation_deadline),
      delivery_target: selected.delivery_target || "",
      criteria:
        selected.criteria?.length >= 2
          ? selected.criteria.map((c) => ({
              name: c.name,
              weight: c.weight,
              criterion_type: c.criterion_type,
            }))
          : EMPTY_CRITERIA.map((c) => ({ ...c })),
    });
    setFieldErrors({});
    setError("");
    setSuccess("");
    setMode("FORM");
  };

  const handleCriterionChange = (index, field, value) => {
    setForm((prev) => {
      const next = prev.criteria.map((c, i) =>
        i === index ? { ...c, [field]: field === "weight" ? Number(value) : value } : c
      );
      return { ...prev, criteria: next };
    });
  };

  const addCriterion = () => {
    if (form.criteria.length >= 5) return;
    setForm((prev) => ({
      ...prev,
      criteria: [...prev.criteria, { name: "", weight: 0, criterion_type: "MANUAL" }],
    }));
  };

  const removeCriterion = (index) => {
    if (form.criteria.length <= 2) return;
    setForm((prev) => ({
      ...prev,
      criteria: prev.criteria.filter((_, i) => i !== index),
    }));
  };

  const handleSaveForm = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    setSuccess("");
    setFieldErrors({});

    const payload = {
      title: form.title.trim(),
      category_id: Number(form.category_id),
    };
    if (form.description.trim()) payload.description = form.description.trim();
    if (form.quantity) payload.quantity = Number(form.quantity);
    if (form.unit_of_measure) payload.unit_of_measure = form.unit_of_measure;
    if (form.estimated_unit_price) payload.estimated_unit_price = form.estimated_unit_price;
    if (form.specifications.trim()) payload.specifications = form.specifications.trim();
    if (form.delivery_location.trim()) payload.delivery_location = form.delivery_location.trim();
    if (form.quotation_deadline) {
      payload.quotation_deadline = new Date(form.quotation_deadline).toISOString();
    }
    if (form.delivery_target) payload.delivery_target = form.delivery_target;
    if (reqItemsForm.length > 0) {
      payload.items = reqItemsForm.map((it) => ({
        description: it.description.trim(),
        quantity: Number(it.quantity),
        unit_of_measure: it.unit_of_measure,
        estimated_unit_price: it.estimated_unit_price,
      }));
    }
    payload.criteria = form.criteria;

    try {
      let saved;
      if (selected) {
        saved = await apiRequest(`/requirements/${selected.id}`, {
          method: "PATCH",
          body: JSON.stringify({ ...payload, version: selected.version }),
        });
        setSuccess(`Draft updated (v${saved.version}).`);
      } else {
        saved = await apiRequest("/requirements", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setSuccess("Draft requirement created.");
      }
      setSelected(saved);
      await refreshList();
      setMode("DETAIL");
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldErrors(err.fieldErrors);
      }
      setError(toErrorState(err, "Failed to save requirement."));
    } finally {
      setBusy(false);
    }
  };

  const handleInvite = async () => {
    if (!selected || !inviteVendorId) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/requirements/${selected.id}/invitations`, {
        method: "POST",
        body: JSON.stringify({ vendor_id: Number(inviteVendorId) }),
      });
      setInviteVendorId("");
      await openDetail(selected.id);
      setSuccess("Vendor invited.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to invite vendor.");
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveInvite = async (invId) => {
    if (!selected) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/requirements/${selected.id}/invitations/${invId}`, {
        method: "DELETE",
      });
      await openDetail(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to remove invitation.");
    } finally {
      setBusy(false);
    }
  };

  const handleTransition = async (action) => {
    if (!selected) return;
    if (action === "cancel" && cancelReason.trim().length < 10) {
      setError("Cancellation reason must be at least 10 characters.");
      return;
    }
    if (!window.confirm(`Confirm ${action.toUpperCase()} for "${selected.title}"?`)) return;

    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const updated = await apiRequest(`/requirements/${selected.id}/${action}`, {
        method: "POST",
        body: action === "cancel" ? JSON.stringify({ reason: cancelReason.trim() }) : undefined,
      });
      setSelected(updated);
      await refreshList();
      await openDetail(updated.id);
      setSuccess(`Requirement moved to ${updated.status}.`);
    } catch (err) {
      setError(toErrorState(err, `Failed to ${action}.`));
    } finally {
      setBusy(false);
    }
  };

  const manualCriteria = (selected?.criteria || []).filter(
    (c) => c.criterion_type === "MANUAL"
  );

  const openScorePanel = (q) => {
    const initial = {};
    for (const c of manualCriteria) {
      const existing = (q.scores || []).find((s) => s.criterion_id === c.id);
      initial[c.id] = {
        score: existing ? String(existing.score) : "7",
        justification: existing ? existing.justification : "",
      };
    }
    setManualScores(initial);
    setScoringQuote(q);
    setError("");
    setSuccess("");
  };

  const handleSaveScores = async (e) => {
    e.preventDefault();
    if (!selected || !scoringQuote) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const scoresPayload = manualCriteria.map((c) => ({
        criterion_id: c.id,
        score: Number(manualScores[c.id]?.score ?? 0),
        justification: (manualScores[c.id]?.justification || "").trim(),
      }));
      await apiRequest(
        `/requirements/${selected.id}/quotations/${scoringQuote.id}/scores`,
        {
          method: "PUT",
          body: JSON.stringify({ scores: scoresPayload }),
        }
      );
      await openDetail(selected.id);
      setSuccess(`Saved evaluation scores for ${scoringQuote.vendor_name}.`);
    } catch (err) {
      setError(toErrorState(err, "Failed to save scores."));
    } finally {
      setBusy(false);
    }
  };

  const handleRecommend = async (e) => {
    e.preventDefault();
    if (!selected || !recommendQuotationId) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const body = { quotation_id: Number(recommendQuotationId) };
      if (recommendReason.trim()) {
        body.recommendation_reason = recommendReason.trim();
      }
      const purchase = await apiRequest(`/requirements/${selected.id}/recommend`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      await refreshList();
      await openDetail(selected.id);
      setSuccess(
        `Recommended quotation #${purchase.quotation_id} (${purchase.currency} ${purchase.amount}). Approvals required: ${purchase.required_approvals}.`
      );
    } catch (err) {
      setError(toErrorState(err, "Failed to recommend quotation."));
    } finally {
      setBusy(false);
    }
  };

  const togglePanelEvaluator = (evaluatorId) => {
    setSelectedPanelIds((prev) =>
      prev.includes(evaluatorId) ? prev.filter((id) => id !== evaluatorId) : [...prev, evaluatorId]
    );
  };

  const handleAssignPanel = async (e, overrideIds = null) => {
    if (e) e.preventDefault();
    if (!selected) return;
    const ids = overrideIds !== null ? overrideIds : selectedPanelIds;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/requirements/${selected.id}/evaluators`, {
        method: "PUT",
        body: JSON.stringify({ evaluator_ids: ids }),
      });
      await openDetail(selected.id);
      setSuccess(
        ids.length === 0
          ? "Evaluation panel cleared (you can score quotations directly)."
          : `Evaluation panel updated (${ids.length} evaluator${ids.length === 1 ? "" : "s"} assigned).`
      );
    } catch (err) {
      setError(toErrorState(err, "Failed to assign evaluation panel."));
    } finally {
      setBusy(false);
    }
  };

  const handleAddEvaluator = async (e) => {
    e.preventDefault();
    if (!selected || !addEvalIdInput.trim()) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/requirements/${selected.id}/evaluators`, {
        method: "POST",
        body: JSON.stringify({ evaluator_id: Number(addEvalIdInput.trim()) }),
      });
      setAddEvalIdInput("");
      await openDetail(selected.id);
      setSuccess("Evaluator added to panel.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add evaluator.");
    } finally {
      setBusy(false);
    }
  };

  const handleFileDeclaration = async (e) => {
    e.preventDefault();
    if (!selected) return;
    const vIds = declForm.has_conflict
      ? declForm.conflicted_vendor_ids
          .split(",")
          .map((s) => Number(s.trim()))
          .filter((n) => Number.isInteger(n) && n > 0)
      : [];
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/requirements/${selected.id}/conflict-declarations`, {
        method: "POST",
        body: JSON.stringify({
          has_conflict: declForm.has_conflict,
          conflicted_vendor_ids: vIds,
          statement_confirmed: declForm.statement_confirmed,
          notes: declForm.notes.trim() || null,
        }),
      });
      setSuccess("Conflict declaration submitted.");
      await openDetail(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to file declaration.");
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitEvaluation = async () => {
    if (!selected) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/requirements/${selected.id}/evaluations/submit`, {
        method: "POST",
      });
      setSuccess("Your evaluation scores have been submitted and locked.");
      await openDetail(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to submit evaluation.");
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
              {isEvaluator ? "Evaluation Workspace" : "Purchase Requirements"}
            </h3>
            <p className="text-secondary small mb-0">
              {isEvaluator
                ? "Review assigned requirements, file conflict declarations, score quotations, and submit evaluations."
                : "Create drafts, configure weighted evaluation criteria, invite approved vendors, and manage sealed bids."}
            </p>
          </div>
          <div className="d-flex gap-2">
            {mode !== "LIST" && (
              <button
                type="button"
                onClick={() => setMode("LIST")}
                className="btn btn-outline-secondary rounded-pill px-3"
              >
                Back to List
              </button>
            )}
            {isOfficer && (
              <button
                type="button"
                onClick={openCreate}
                className="btn accent-btn rounded-pill px-4"
              >
                + New Requirement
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

        {mode === "LIST" && (
          <div className="surface-card rounded-4 p-3">
            {loading ? (
              <div className="text-center py-4">
                <div className="spinner-border text-accent" />
              </div>
            ) : items.length === 0 ? (
              <p className="text-secondary text-center py-4 mb-0">No requirements yet.</p>
            ) : (
              <div className="table-responsive">
                <table className="table table-dark table-hover align-middle mb-0">
                  <thead>
                    <tr className="text-secondary small">
                      <th>ID</th>
                      <th>Title</th>
                      <th>Category</th>
                      <th>Est. Total</th>
                      <th>Deadline</th>
                      <th>Status</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((r) => (
                      <tr key={r.id}>
                        <td>#{r.id}</td>
                        <td className="fw-semibold">{r.title}</td>
                        <td>{r.category_name}</td>
                        <td>
                          {r.estimated_total
                            ? `${r.currency} ${Number(r.estimated_total).toLocaleString(undefined, { minimumFractionDigits: 2 })}`
                            : "—"}
                        </td>
                        <td className="small text-secondary">
                          {r.quotation_deadline
                            ? new Date(r.quotation_deadline).toLocaleString()
                            : "—"}
                        </td>
                        <td>
                          <StatusBadge status={r.status} />
                        </td>
                        <td className="text-end">
                          <button
                            type="button"
                            onClick={() => openDetail(r.id)}
                            className="btn btn-sm btn-outline-light rounded-pill px-3"
                          >
                            Open
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {mode === "FORM" && (
          <form onSubmit={handleSaveForm}>
            <div className="surface-card rounded-4 p-4 mb-4">
              <h5 className="fw-bold text-accent mb-3">
                {selected ? `Edit Draft #${selected.id} (v${selected.version})` : "New Draft Requirement"}
              </h5>
              <div className="row g-3">
                <div className="col-md-8">
                  <label className="form-label small fw-semibold">Title (10–150 chars)</label>
                  <input
                    className={`form-control ${fieldErrors.title ? "is-invalid" : ""}`}
                    value={form.title}
                    onChange={(e) => setForm({ ...form, title: e.target.value })}
                    required
                  />
                  <div className="invalid-feedback">{fieldErrors.title}</div>
                </div>
                <div className="col-md-4">
                  <label className="form-label small fw-semibold">Category</label>
                  <select
                    className={`form-select ${fieldErrors.category_id ? "is-invalid" : ""}`}
                    value={form.category_id}
                    onChange={(e) => setForm({ ...form, category_id: e.target.value })}
                    required
                  >
                    <option value="">Select category...</option>
                    {categories.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                  <div className="invalid-feedback">{fieldErrors.category_id}</div>
                </div>

                <div className="col-md-3">
                  <label className="form-label small fw-semibold">Quantity</label>
                  <input
                    type="number"
                    min="1"
                    max="100000"
                    className="form-control"
                    value={form.quantity}
                    onChange={(e) => setForm({ ...form, quantity: e.target.value })}
                  />
                </div>
                <div className="col-md-3">
                  <label className="form-label small fw-semibold">Unit</label>
                  <select
                    className="form-select"
                    value={form.unit_of_measure}
                    onChange={(e) => setForm({ ...form, unit_of_measure: e.target.value })}
                  >
                    {UOM_OPTIONS.map((u) => (
                      <option key={u} value={u}>
                        {u}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="col-md-3">
                  <label className="form-label small fw-semibold">Est. Unit Price (USD)</label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    className="form-control"
                    value={form.estimated_unit_price}
                    onChange={(e) => setForm({ ...form, estimated_unit_price: e.target.value })}
                  />
                </div>
                <div className="col-md-3">
                  <label className="form-label small fw-semibold">Est. Total (Server Calculated)</label>
                  <div className="form-control bg-app text-accent fw-bold">
                    USD {previewTotal}
                  </div>
                </div>

                <div className="col-md-4">
                  <label className="form-label small fw-semibold">Quotation Deadline (min +24h)</label>
                  <input
                    type="datetime-local"
                    className="form-control"
                    value={form.quotation_deadline}
                    onChange={(e) => setForm({ ...form, quotation_deadline: e.target.value })}
                  />
                </div>
                <div className="col-md-4">
                  <label className="form-label small fw-semibold">Delivery Target (min +7d)</label>
                  <input
                    type="date"
                    className="form-control"
                    value={form.delivery_target}
                    onChange={(e) => setForm({ ...form, delivery_target: e.target.value })}
                  />
                </div>
                <div className="col-md-4">
                  <label className="form-label small fw-semibold">Delivery Location</label>
                  <input
                    className="form-control"
                    value={form.delivery_location}
                    onChange={(e) => setForm({ ...form, delivery_location: e.target.value })}
                  />
                </div>

                <div className="col-md-6">
                  <label className="form-label small fw-semibold">Description (30–2000 chars)</label>
                  <textarea
                    rows={3}
                    className="form-control"
                    value={form.description}
                    onChange={(e) => setForm({ ...form, description: e.target.value })}
                  />
                </div>
                <div className="col-md-6">
                  <label className="form-label small fw-semibold">Specifications (20–3000 chars)</label>
                  <textarea
                    rows={3}
                    className="form-control"
                    value={form.specifications}
                    onChange={(e) => setForm({ ...form, specifications: e.target.value })}
                  />
                </div>
              </div>
            </div>

            {/* Optional Multi-Line Requirement Items (P2-7) */}
            <div className="surface-card rounded-4 p-4 mb-4">
              <div className="d-flex justify-content-between align-items-center mb-3">
                <div>
                  <h5 className="fw-bold text-accent mb-0">Line Items (Optional Multi-Line, 1–20)</h5>
                  <small className="text-secondary">
                    Add multiple line items or leave empty to use the single-item fields above.
                  </small>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setReqItemsForm((prev) => [
                      ...prev,
                      {
                        description: "",
                        quantity: "1",
                        unit_of_measure: "EACH",
                        estimated_unit_price: "100.00",
                      },
                    ])
                  }
                  className="btn btn-sm btn-outline-secondary rounded-pill"
                >
                  + Add Line Item
                </button>
              </div>
              {reqItemsForm.map((it, idx) => (
                <div className="row g-2 align-items-center mb-2" key={idx}>
                  <div className="col-md-5">
                    <input
                      className="form-control form-control-sm"
                      placeholder="Item description"
                      value={it.description}
                      onChange={(e) =>
                        setReqItemsForm((prev) =>
                          prev.map((r, i) => (i === idx ? { ...r, description: e.target.value } : r))
                        )
                      }
                    />
                  </div>
                  <div className="col-md-2">
                    <input
                      type="number"
                      min="1"
                      className="form-control form-control-sm"
                      value={it.quantity}
                      onChange={(e) =>
                        setReqItemsForm((prev) =>
                          prev.map((r, i) => (i === idx ? { ...r, quantity: e.target.value } : r))
                        )
                      }
                    />
                  </div>
                  <div className="col-md-2">
                    <select
                      className="form-select form-select-sm"
                      value={it.unit_of_measure}
                      onChange={(e) =>
                        setReqItemsForm((prev) =>
                          prev.map((r, i) =>
                            i === idx ? { ...r, unit_of_measure: e.target.value } : r
                          )
                        )
                      }
                    >
                      {UOM_OPTIONS.map((u) => (
                        <option key={u} value={u}>
                          {u}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="col-md-2">
                    <input
                      type="number"
                      step="0.01"
                      className="form-control form-control-sm"
                      value={it.estimated_unit_price}
                      onChange={(e) =>
                        setReqItemsForm((prev) =>
                          prev.map((r, i) =>
                            i === idx ? { ...r, estimated_unit_price: e.target.value } : r
                          )
                        )
                      }
                    />
                  </div>
                  <div className="col-md-1 text-end">
                    <button
                      type="button"
                      onClick={() =>
                        setReqItemsForm((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="btn btn-sm btn-outline-danger"
                    >
                      x
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Dynamic Criteria Builder */}
            <div className="surface-card rounded-4 p-4 mb-4">
              <div className="d-flex align-items-center justify-content-between mb-3">
                <div>
                  <h5 className="fw-bold text-accent mb-0">Evaluation Criteria (2–5 rows)</h5>
                  <small className="text-secondary">
                    Exactly one PRICE criterion required. Weights must sum to 100.
                  </small>
                </div>
                <span
                  className={`badge rounded-pill px-3 py-2 ${
                    totalWeight === 100 ? "bg-success" : "bg-warning text-dark"
                  }`}
                >
                  Total Weight: {totalWeight} / 100
                </span>
              </div>

              <div className="d-flex flex-column gap-2 mb-3">
                {form.criteria.map((c, idx) => (
                  <div className="row g-2 align-items-center" key={idx}>
                    <div className="col-md-5">
                      <input
                        className="form-control form-control-sm"
                        placeholder="Criterion name"
                        value={c.name}
                        onChange={(e) => handleCriterionChange(idx, "name", e.target.value)}
                      />
                    </div>
                    <div className="col-md-3">
                      <select
                        className="form-select form-select-sm"
                        value={c.criterion_type}
                        onChange={(e) =>
                          handleCriterionChange(idx, "criterion_type", e.target.value)
                        }
                      >
                        <option value="PRICE">PRICE (auto)</option>
                        <option value="MANUAL">MANUAL</option>
                      </select>
                    </div>
                    <div className="col-md-2">
                      <input
                        type="number"
                        min="1"
                        max="100"
                        className="form-control form-control-sm"
                        value={c.weight}
                        onChange={(e) => handleCriterionChange(idx, "weight", e.target.value)}
                      />
                    </div>
                    <div className="col-md-2 text-end">
                      <button
                        type="button"
                        disabled={form.criteria.length <= 2}
                        onClick={() => removeCriterion(idx)}
                        className="btn btn-sm btn-outline-danger"
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              {form.criteria.length < 5 && (
                <button
                  type="button"
                  onClick={addCriterion}
                  className="btn btn-sm btn-outline-secondary rounded-pill"
                >
                  + Add Criterion
                </button>
              )}
            </div>

            <button type="submit" disabled={busy} className="btn accent-btn rounded-pill px-5 py-2">
              {busy ? "Saving..." : selected ? "Save Draft Changes" : "Create Draft"}
            </button>
          </form>
        )}

        {mode === "DETAIL" && selected && (
          <div className="row g-4" ref={detailRef}>
            <div className="col-lg-7">
              <div className="surface-card rounded-4 p-4 mb-4">
                <div className="d-flex justify-content-between align-items-start gap-2 mb-3">
                  <div>
                    <h4 className="fw-bold mb-1">{selected.title}</h4>
                    <div className="small text-secondary">
                      {selected.category_name} · Version v{selected.version}
                    </div>
                  </div>
                  <StatusBadge status={selected.status} />
                </div>

                <div className="row g-2 small mb-3 p-3 rounded-3 bg-app border border-secondary-subtle">
                  <div className="col-sm-6">
                    <span className="text-secondary">Quantity:</span> {selected.quantity || "—"}{" "}
                    {selected.unit_of_measure || ""}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Est. Total:</span>{" "}
                    {selected.estimated_total ? `${selected.currency} ${selected.estimated_total}` : "—"}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Deadline:</span>{" "}
                    {selected.quotation_deadline
                      ? new Date(selected.quotation_deadline).toLocaleString()
                      : "—"}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Delivery Target:</span>{" "}
                    {selected.delivery_target || "—"}
                  </div>
                </div>

                <p className="small text-secondary mb-3">{selected.description || "No description."}</p>

                {selected.items?.length > 0 && (
                  <div className="mb-3">
                    <div className="small fw-bold text-accent mb-2">Line Items ({selected.items.length})</div>
                    <table className="table table-dark table-sm small mb-0">
                      <thead>
                        <tr className="text-secondary">
                          <th>#</th>
                          <th>Description</th>
                          <th>Qty</th>
                          <th>Est. Total</th>
                        </tr>
                      </thead>
                      <tbody>
                        {selected.items.map((it) => (
                          <tr key={it.id}>
                            <td>{it.line_number}</td>
                            <td>{it.description}</td>
                            <td>
                              {it.quantity} {it.unit_of_measure}
                            </td>
                            <td>{it.estimated_total}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {isOfficer && (
                <div className="d-flex flex-wrap gap-2">
                  {selected.status === "DRAFT" && (
                    <>
                      <button
                        type="button"
                        onClick={openEditDraft}
                        className="btn btn-sm btn-outline-light rounded-pill px-3"
                      >
                        Edit Draft
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleTransition("publish")}
                        className="btn btn-sm accent-btn rounded-pill px-4"
                      >
                        Publish Requirement
                      </button>
                    </>
                  )}
                  {selected.status === "PUBLISHED" && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleTransition("close-quotations")}
                      className="btn btn-sm accent-btn rounded-pill px-4"
                    >
                      Close Quotations
                    </button>
                  )}
                </div>
                )}

                {isOfficer && ["DRAFT", "PUBLISHED", "UNDER_EVALUATION"].includes(selected.status) && (
                  <div className="mt-4 pt-3 border-top border-secondary-subtle">
                    <div className="input-group input-group-sm">
                      <input
                        type="text"
                        className="form-control"
                        placeholder="Cancellation reason (min 10 chars)"
                        value={cancelReason}
                        onChange={(e) => setCancelReason(e.target.value)}
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleTransition("cancel")}
                        className="btn btn-outline-danger"
                      >
                        Cancel Requirement
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* Conflict of Interest Declaration (Evaluator) */}
              {isEvaluator && selected.status === "UNDER_EVALUATION" && (
                <form
                  onSubmit={handleFileDeclaration}
                  className={`surface-card rounded-4 p-4 mb-4 ${
                    declarationRequired ? "border border-warning" : ""
                  }`}
                >
                  <h5 className="fw-bold text-accent mb-2">
                    {declarationRequired
                      ? "Conflict of Interest Declaration Required"
                      : "File Additional Conflict Declaration"}
                  </h5>
                  <div className="form-check mb-2">
                    <input
                      type="checkbox"
                      className="form-check-input"
                      checked={declForm.has_conflict}
                      onChange={(e) =>
                        setDeclForm((p) => ({ ...p, has_conflict: e.target.checked }))
                      }
                    />
                    <label className="form-check-label small">
                      I have a conflict of interest with one or more invited vendors
                    </label>
                  </div>
                  {declForm.has_conflict && (
                    <input
                      className="form-control form-control-sm mb-2"
                      placeholder="Conflicted Vendor IDs (comma-separated, e.g. 1, 3)"
                      value={declForm.conflicted_vendor_ids}
                      onChange={(e) =>
                        setDeclForm((p) => ({ ...p, conflicted_vendor_ids: e.target.value }))
                      }
                      required
                    />
                  )}
                  <div className="form-check mb-2">
                    <input
                      type="checkbox"
                      className="form-check-input"
                      checked={declForm.statement_confirmed}
                      onChange={(e) =>
                        setDeclForm((p) => ({ ...p, statement_confirmed: e.target.checked }))
                      }
                      required
                    />
                    <label className="form-check-label small text-warning">
                      I have no other conflict of interest
                    </label>
                  </div>
                  <input
                    className="form-control form-control-sm mb-3"
                    placeholder="Optional notes..."
                    value={declForm.notes}
                    onChange={(e) => setDeclForm((p) => ({ ...p, notes: e.target.value }))}
                  />
                  <button type="submit" disabled={busy} className="btn btn-sm accent-btn rounded-pill px-4">
                    Submit Declaration
                  </button>
                </form>
              )}

              {/* Sealed / Unsealed Quotations */}
              {quotationsState && (
                <div className="surface-card rounded-4 p-4">
                  <h5 className="fw-bold text-accent mb-3">
                    {quotationsState.sealed
                      ? "Sealed Submission Status (Prices Hidden Until Close)"
                      : "Submitted Quotations"}
                  </h5>

                  {quotationsState.sealed ? (
                    <table className="table table-dark table-sm mb-0">
                      <thead>
                        <tr className="text-secondary small">
                          <th>Vendor</th>
                          <th>Submitted</th>
                          <th>Submitted At</th>
                        </tr>
                      </thead>
                      <tbody>
                        {quotationsState.submissions.map((s) => (
                          <tr key={s.invitation_id}>
                            <td>{s.vendor_name}</td>
                            <td>
                              <span
                                className={`badge ${s.submitted ? "bg-success" : "bg-secondary"}`}
                              >
                                {s.submitted ? "YES" : "NO"}
                              </span>
                            </td>
                            <td className="small text-secondary">
                              {s.submitted_at ? new Date(s.submitted_at).toLocaleString() : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : quotationsState.quotations.length === 0 ? (
                    <p className="text-secondary small mb-0">No submitted quotations.</p>
                  ) : (
                    <>
                      <div className="table-responsive">
                        <table className="table table-dark table-sm align-middle mb-0">
                          <thead>
                            <tr className="text-secondary small">
                              <th>Vendor</th>
                              <th>Unit Price</th>
                              <th>Total</th>
                              <th>Lead Time</th>
                              <th>Price Score</th>
                              <th>Weighted</th>
                              <th>File</th>
                              {selected.status === "UNDER_EVALUATION" && <th>Action</th>}
                            </tr>
                          </thead>
                          <tbody>
                            {quotationsState.quotations.map((q) => (
                              <tr key={q.id}>
                                <td>
                                  <div className="fw-semibold">{q.vendor_name}</div>
                                  <div className="text-secondary small">
                                    Valid until {q.valid_until}
                                  </div>
                                </td>
                                <td>{q.unit_price}</td>
                                <td className="text-accent fw-bold">{q.total_price}</td>
                                <td>{q.lead_time_days} d</td>
                                <td>{q.price_score ?? "—"}</td>
                                <td className="fw-bold text-info">
                                  {q.weighted_total ?? "—"}
                                </td>
                                <td>
                                  {q.supporting_original_filename ? (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        downloadQuotationFile(
                                          q.id,
                                          q.supporting_original_filename
                                        )
                                      }
                                      className="btn btn-sm btn-outline-secondary"
                                    >
                                      <i className="bi bi-download me-1"></i>
                                      File
                                    </button>
                                  ) : (
                                    "—"
                                  )}
                                </td>
                                {selected.status === "UNDER_EVALUATION" && (
                                  <td>
                                    <button
                                      type="button"
                                      onClick={() => openScorePanel(q)}
                                      className="btn btn-sm btn-outline-warning rounded-pill px-3"
                                    >
                                      {q.scores?.length ? "Edit Scores" : "Score"}
                                    </button>
                                  </td>
                                )}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>

                      {scoringQuote && selected.status === "UNDER_EVALUATION" && (
                        <form
                          onSubmit={handleSaveScores}
                          className="mt-4 p-3 rounded-3 bg-app border border-warning-subtle"
                        >
                          <div className="d-flex justify-content-between align-items-center mb-2">
                            <h6 className="fw-bold text-accent mb-0">
                              Score Manual Criteria — {scoringQuote.vendor_name}
                            </h6>
                            <button
                              type="button"
                              onClick={() => setScoringQuote(null)}
                              className="btn btn-sm btn-link text-secondary text-decoration-none p-0"
                            >
                              Close
                            </button>
                          </div>
                          <p className="small text-secondary mb-3">
                            <strong>Technical Response:</strong>{" "}
                            {scoringQuote.technical_response}
                          </p>
                          <div className="d-flex flex-column gap-3 mb-3">
                            {manualCriteria.map((c) => (
                              <div key={c.id} className="row g-2 align-items-start">
                                <div className="col-md-4">
                                  <div className="small fw-semibold">
                                    {c.name} ({c.weight}%)
                                  </div>
                                  <input
                                    type="number"
                                    min="0"
                                    max="10"
                                    required
                                    className="form-control form-control-sm mt-1"
                                    value={manualScores[c.id]?.score ?? "7"}
                                    onChange={(e) =>
                                      setManualScores((prev) => ({
                                        ...prev,
                                        [c.id]: {
                                          ...prev[c.id],
                                          score: e.target.value,
                                        },
                                      }))
                                    }
                                  />
                                  <div className="form-text text-secondary">0–10</div>
                                </div>
                                <div className="col-md-8">
                                  <label className="small text-secondary">
                                    Justification (10–500 chars)
                                  </label>
                                  <textarea
                                    rows={2}
                                    required
                                    className="form-control form-control-sm"
                                    value={manualScores[c.id]?.justification ?? ""}
                                    onChange={(e) =>
                                      setManualScores((prev) => ({
                                        ...prev,
                                        [c.id]: {
                                          ...prev[c.id],
                                          justification: e.target.value,
                                        },
                                      }))
                                    }
                                  />
                                </div>
                              </div>
                            ))}
                          </div>
                          <button
                            type="submit"
                            disabled={busy}
                            className="btn btn-sm accent-btn rounded-pill px-4"
                          >
                            {busy ? "Saving..." : "Save Scores"}
                          </button>
                        </form>
                      )}

                      {selected.status === "UNDER_EVALUATION" &&
                        quotationsState.quotations.every((q) => q.weighted_total !== null) &&
                        isOfficer && (
                          <form
                            onSubmit={handleRecommend}
                            className="mt-4 p-3 rounded-3 bg-app border border-secondary-subtle"
                          >
                            <h6 className="fw-bold text-accent mb-2">
                              Recommend Winning Quotation
                            </h6>
                            <div className="row g-2 mb-2">
                              <div className="col-12">
                                <select
                                  className="form-select form-select-sm"
                                  value={recommendQuotationId}
                                  onChange={(e) => setRecommendQuotationId(e.target.value)}
                                >
                                  {quotationsState.quotations.map((q) => (
                                    <option key={q.id} value={q.id}>
                                      {q.vendor_name} — {selected.currency} {q.total_price} (Score:{" "}
                                      {q.weighted_total})
                                    </option>
                                  ))}
                                </select>
                              </div>
                              <div className="col-12">
                                <textarea
                                  rows={2}
                                  className="form-control form-control-sm"
                                  placeholder="Recommendation reason (optional for top score; required 30–1000 chars if selecting a lower-scoring quote)"
                                  value={recommendReason}
                                  onChange={(e) => setRecommendReason(e.target.value)}
                                />
                              </div>
                            </div>
                            <button
                              type="submit"
                              disabled={busy}
                              className="btn btn-sm accent-btn rounded-pill px-4"
                            >
                              {busy ? "Submitting..." : "Recommend for Approval"}
                            </button>
                          </form>
                        )}
                      {isEvaluator && selected.status === "UNDER_EVALUATION" && (
                        <div className="mt-3">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={handleSubmitEvaluation}
                            className="btn btn-success rounded-pill px-4"
                          >
                            Submit &amp; Lock My Evaluation Scores
                          </button>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>

            {/* Right: Invitations, Evaluation Panel & Criteria */}
            <div className="col-lg-5">
              {evalSummary && (
                <div className="surface-card rounded-4 p-4 mb-4">
                  <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
                    <h5 className="fw-bold text-accent mb-0">
                      Evaluation Panel ({evalSummary.evaluators?.length || 0} assigned)
                    </h5>
                    {isOfficer && (
                      <span className="badge rounded-pill bg-app border border-secondary-subtle text-secondary">
                        Available Evaluators: {availableEvaluators.filter((ev) => ev.id !== user?.id).length}
                      </span>
                    )}
                  </div>
                  {isOfficer && (
                    <p className="small text-secondary mb-3">
                      Optional: choose <strong>0 (None — you score directly)</strong>,{" "}
                      <strong>1</strong>, or <strong>2+</strong> evaluators.
                    </p>
                  )}
                  {evalSummary.warnings?.map((w, idx) => (
                    <div key={idx} className="alert alert-warning small py-2 mb-2">
                      {w}
                    </div>
                  ))}
                  {isOfficer && selected.status === "DRAFT" && (
                    <form onSubmit={handleAssignPanel} className="mb-3">
                      {availableEvaluators.filter((ev) => ev.id !== user?.id).length === 0 ? (
                        <div className="small text-secondary mb-2">
                          No active Evaluator accounts available. You can leave the panel empty and score directly.
                        </div>
                      ) : (
                        <div className="d-flex flex-column gap-2 mb-3">
                          {availableEvaluators
                            .filter((ev) => ev.id !== user?.id)
                            .map((ev) => {
                              const checked = selectedPanelIds.includes(ev.id);
                              return (
                                <label
                                  key={ev.id}
                                  style={{ cursor: "pointer" }}
                                  className={`p-2 px-3 rounded-3 bg-app border d-flex align-items-center gap-2 small ${
                                    checked ? "border-warning" : "border-secondary-subtle"
                                  }`}
                                >
                                  <input
                                    type="checkbox"
                                    className="form-check-input mt-0"
                                    checked={checked}
                                    onChange={() => togglePanelEvaluator(ev.id)}
                                  />
                                  <div className="flex-grow-1">
                                    <span className="fw-semibold text-light">
                                      {ev.full_name || ev.email}
                                    </span>
                                    <span className="text-secondary ms-2">({ev.email})</span>
                                  </div>
                                </label>
                              );
                            })}
                        </div>
                      )}
                      <div className="d-flex flex-wrap gap-2">
                        <button type="submit" disabled={busy} className="btn btn-sm accent-btn rounded-pill px-3">
                          Save Panel ({selectedPanelIds.length})
                        </button>
                        {selectedPanelIds.length > 0 && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => {
                              setSelectedPanelIds([]);
                              handleAssignPanel(null, []);
                            }}
                            className="btn btn-sm btn-outline-secondary rounded-pill px-3"
                          >
                            Clear (None)
                          </button>
                        )}
                      </div>
                    </form>
                  )}
                  {isOfficer && selected.status === "UNDER_EVALUATION" && (() => {
                    const unassigned = availableEvaluators.filter(
                      (ev) =>
                        ev.id !== user?.id &&
                        !(evalSummary.evaluators || []).some((a) => a.evaluator_id === ev.id)
                    );
                    if (unassigned.length === 0) return null;
                    return (
                      <form onSubmit={handleAddEvaluator} className="input-group input-group-sm mb-3">
                        <select
                          aria-label="Add Evaluator"
                          className="form-select"
                          value={addEvalIdInput}
                          onChange={(e) => setAddEvalIdInput(e.target.value)}
                        >
                          <option value="">Select evaluator to add...</option>
                          {unassigned.map((ev) => (
                            <option key={ev.id} value={ev.id}>
                              {ev.full_name || ev.email} ({ev.email})
                            </option>
                          ))}
                        </select>
                        <button
                          type="submit"
                          disabled={busy || !addEvalIdInput}
                          className="btn btn-outline-warning"
                        >
                          + Add Evaluator
                        </button>
                      </form>
                    );
                  })()}
                  {(evalSummary.evaluators || []).map((ev) => (
                    <div
                      key={ev.id}
                      className="p-2 px-3 rounded-3 bg-app border border-secondary-subtle small d-flex justify-content-between align-items-center mb-2"
                    >
                      <span>
                        {ev.evaluator_name || `User #${ev.evaluator_id}`}
                      </span>
                      <span className="text-secondary">
                        {ev.submitted ? "Submitted" : ev.has_declared ? "Declared" : "Pending"}
                      </span>
                    </div>
                  ))}
                  {evalSummary.rankings?.length > 0 && (
                    <div className="mt-3 pt-2 border-top border-secondary-subtle small">
                      <div className="fw-bold text-accent mb-1">Combined Rankings</div>
                      {evalSummary.rankings.map((r) => (
                        <div key={r.quotation_id} className="d-flex justify-content-between py-1">
                          <span>
                            #{r.rank} {r.vendor_name}
                            {r.tied_with_next ? " (TIE)" : ""}
                          </span>
                          <strong className="text-info">{r.weighted_total ?? "—"}</strong>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <div className="surface-card rounded-4 p-4 mb-4">
                <h5 className="fw-bold text-accent mb-3">
                  Invited Vendors ({selected.invitations?.length || 0})
                </h5>

                {isOfficer && ["DRAFT", "PUBLISHED"].includes(selected.status) && (
                  <div className="input-group input-group-sm mb-3">
                    <select
                      className="form-select"
                      value={inviteVendorId}
                      onChange={(e) => setInviteVendorId(e.target.value)}
                    >
                      <option value="">Select APPROVED vendor...</option>
                      {approvedVendors.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.legal_name} ({v.registration_number})
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      disabled={busy || !inviteVendorId}
                      onClick={handleInvite}
                      className="btn accent-btn"
                    >
                      Invite
                    </button>
                  </div>
                )}

                <div className="d-flex flex-column gap-2">
                  {(selected.invitations || []).map((inv) => (
                    <div
                      key={inv.id}
                      className="p-2 px-3 rounded-3 bg-app border border-secondary-subtle d-flex align-items-center justify-content-between small"
                    >
                      <span>{inv.vendor_name}</span>
                      {isOfficer && selected.status === "DRAFT" && (
                        <button
                          type="button"
                          onClick={() => handleRemoveInvite(inv.id)}
                          className="btn btn-sm btn-link text-danger text-decoration-none p-0"
                        >
                          Remove
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div className="surface-card rounded-4 p-4">
                <h5 className="fw-bold text-accent mb-3">Criteria</h5>
                <div className="d-flex flex-column gap-2 small">
                  {(selected.criteria || []).map((c) => (
                    <div
                      key={c.id}
                      className="d-flex justify-content-between p-2 px-3 rounded-3 bg-app border border-secondary-subtle"
                    >
                      <span>
                        {c.name} <span className="text-secondary">({c.criterion_type})</span>
                      </span>
                      <strong className="text-accent">{c.weight}%</strong>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </Sidebar>
  );
}
