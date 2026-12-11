import React, { useCallback, useEffect, useState } from "react";
import {
  ApiError,
  apiRequest,
  downloadDocumentFile,
  validateAllowedUploadFile,
} from "../api";
import Sidebar from "../components/Sidebar";
import StatusBadge from "../components/StatusBadge";

const ORG_TYPES = [
  "SOLE_PROPRIETOR",
  "PARTNERSHIP",
  "PRIVATE_LIMITED",
  "PUBLIC_LIMITED",
];

const DOC_TYPES = [
  { key: "REGISTRATION_CERTIFICATE", label: "Registration Certificate" },
  { key: "TAX_CERTIFICATE", label: "Tax Certificate" },
  { key: "BANK_PROOF", label: "Bank Proof" },
];

export default function VendorOnboarding() {
  const [vendor, setVendor] = useState(null);
  const [form, setForm] = useState({
    legal_name: "",
    registration_number: "",
    tax_id: "",
    organization_type: "",
    address_line: "",
    city: "",
    contact_name: "",
    business_email: "",
    phone: "",
    bank_name: "",
    bank_account_number: "",
    declaration_accepted: false,
  });
  const [fieldErrors, setFieldErrors] = useState({});
  const [error, setError] = useState("");
  const [staleError, setStaleError] = useState(false);
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [uploadingType, setUploadingType] = useState("");

  const syncFromVendor = (data) => {
    setVendor(data);
    setForm({
      legal_name: data.legal_name || "",
      registration_number: data.registration_number || "",
      tax_id: data.tax_id || "",
      organization_type: data.organization_type || "",
      address_line: data.address_line || "",
      city: data.city || "",
      contact_name: data.contact_name || "",
      business_email: data.business_email || "",
      phone: data.phone || "",
      bank_name: data.bank_name || "",
      bank_account_number: "",
      declaration_accepted: Boolean(data.declaration_accepted),
    });
  };

  const loadProfile = useCallback(async () => {
    setLoading(true);
    setError("");
    setStaleError(false);
    try {
      const data = await apiRequest("/vendors/me");
      syncFromVendor(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load vendor profile.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    apiRequest("/vendors/me")
      .then((data) => {
        if (active) syncFromVendor(data);
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Failed to load vendor profile.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const isEditable = vendor && ["DRAFT", "NEEDS_CORRECTION"].includes(vendor.status);

  const handleChange = (e) => {
    const { name, value, type, checked } = e.target;
    setError("");
    setSuccess("");
    setFieldErrors((prev) => ({ ...prev, [name]: "" }));
    setForm((prev) => ({
      ...prev,
      [name]: type === "checkbox" ? checked : value,
    }));
  };

  const buildPatchPayload = () => {
    const payload = { version: vendor.version };
    const textFields = [
      "legal_name",
      "registration_number",
      "tax_id",
      "organization_type",
      "address_line",
      "city",
      "contact_name",
      "business_email",
      "phone",
      "bank_name",
    ];

    for (const key of textFields) {
      const val = form[key].trim();
      if (val) payload[key] = val;
    }
    if (form.bank_account_number.trim()) {
      payload.bank_account_number = form.bank_account_number.trim();
    }
    payload.declaration_accepted = form.declaration_accepted;
    return payload;
  };

  const hasUnsavedChanges = () => {
    if (!vendor) return false;
    const textFields = [
      "legal_name",
      "registration_number",
      "tax_id",
      "organization_type",
      "address_line",
      "city",
      "contact_name",
      "business_email",
      "phone",
      "bank_name",
    ];
    for (const key of textFields) {
      if (form[key].trim() !== (vendor[key] || "")) return true;
    }
    if (form.bank_account_number.trim() !== "") return true;
    if (Boolean(form.declaration_accepted) !== Boolean(vendor.declaration_accepted)) return true;
    return false;
  };

  const handleSaveDraft = async (e) => {
    e.preventDefault();
    if (!vendor || !isEditable) return;
    setSaving(true);
    setError("");
    setSuccess("");
    setStaleError(false);
    setFieldErrors({});

    try {
      const updated = await apiRequest("/vendors/me", {
        method: "PATCH",
        body: JSON.stringify(buildPatchPayload()),
      });
      syncFromVendor(updated);
      setSuccess(`Draft saved (version ${updated.version}).`);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.code === "STALE_VERSION") {
          setStaleError(true);
        }
        setFieldErrors(err.fieldErrors);
        setError(
          err.details?.length
            ? `${err.message} ${err.details.map((d) => d.message).join(" ")}`
            : err.message
        );
      } else {
        setError("Failed to save draft.");
      }
    } finally {
      setSaving(false);
    }
  };

  const handleUploadDocument = async (docType, file) => {
    if (!file || !isEditable) return;
    const clientErr = validateAllowedUploadFile(file);
    if (clientErr) {
      setError(clientErr);
      return;
    }
    setUploadingType(docType);
    setError("");
    setSuccess("");

    const fd = new FormData();
    fd.append("document_type", docType);
    fd.append("file", file);

    try {
      const uploadedDoc = await apiRequest("/vendors/me/documents", {
        method: "POST",
        body: fd,
      });
      // Update only documents list so unsaved form inputs are preserved
      setVendor((prev) => {
        if (!prev) return prev;
        const otherDocs = (prev.documents || []).filter((d) => d.document_type !== docType);
        return { ...prev, documents: [...otherDocs, uploadedDoc] };
      });
      setFieldErrors((prev) => ({ ...prev, documents: "" }));
      setSuccess(`${docType.replaceAll("_", " ")} uploaded.`);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.details?.[0]?.message || err.message
          : "Document upload failed."
      );
    } finally {
      setUploadingType("");
    }
  };

  const handleSubmit = async () => {
    if (!isEditable) return;
    if (!window.confirm("Submit your vendor profile for verification?")) return;

    setSubmitting(true);
    setError("");
    setSuccess("");
    setStaleError(false);
    setFieldErrors({});

    try {
      if (hasUnsavedChanges()) {
        const saved = await apiRequest("/vendors/me", {
          method: "PATCH",
          body: JSON.stringify(buildPatchPayload()),
        });
        syncFromVendor(saved);
      }

      const updated = await apiRequest("/vendors/me/submit", { method: "POST" });
      syncFromVendor(updated);
      setSuccess("Vendor profile submitted for verification.");
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.code === "STALE_VERSION") {
          setStaleError(true);
        }
        setFieldErrors(err.fieldErrors);
        setError(
          err.details?.length
            ? `${err.message} ${err.details.map((d) => d.message).join(" ")}`
            : err.message
        );
      } else {
        setError("Failed to submit profile.");
      }
      window.scrollTo({ top: 0, behavior: "smooth" });
    } finally {
      setSubmitting(false);
    }
  };

  const docsByType = {};
  for (const doc of vendor?.documents || []) {
    docsByType[doc.document_type] = doc;
  }

  return (
    <Sidebar>
      <div className="container-fluid px-0">
        {loading ? (
          <div className="surface-card rounded-4 p-5 text-center">
            <div className="spinner-border text-accent" role="status" />
          </div>
        ) : !vendor ? (
          <div className="alert alert-danger">{error || "Profile unavailable."}</div>
        ) : (
          <>
            {/* Header */}
            <div className="surface-card rounded-4 p-4 mb-4 d-flex flex-wrap align-items-center justify-content-between gap-3">
              <div>
                <div className="d-flex align-items-center gap-3 mb-1">
                  <h3 className="fw-bold mb-0">Vendor Onboarding</h3>
                  <StatusBadge status={vendor.status} />
                </div>
                <div className="text-secondary small">
                  Profile Version: <strong className="text-accent">v{vendor.version}</strong>
                  {vendor.bank_account_number && (
                    <span className="ms-3">
                      Bank Account: <strong>{vendor.bank_account_number}</strong>
                    </span>
                  )}
                </div>
              </div>

              <button
                type="button"
                onClick={loadProfile}
                className="btn btn-outline-secondary btn-sm rounded-pill px-3"
              >
                <i className="bi bi-arrow-clockwise me-1"></i>
                Reload
              </button>
            </div>

            {vendor.review_comment && (
              <div className="alert alert-warning mb-4">
                <strong>Reviewer Comment:</strong> {vendor.review_comment}
              </div>
            )}

            {staleError && (
              <div className="alert alert-warning d-flex align-items-center justify-content-between mb-4">
                <span>Profile was changed by someone else. Reload to get the latest version.</span>
                <button
                  type="button"
                  onClick={loadProfile}
                  className="btn btn-sm btn-warning fw-semibold"
                >
                  Reload Now
                </button>
              </div>
            )}

            {error && <div className="alert alert-danger mb-4">{error}</div>}
            {success && <div className="alert alert-success mb-4">{success}</div>}

            <form onSubmit={handleSaveDraft}>
              {/* Company Details */}
              <div className="surface-card rounded-4 p-4 mb-4">
                <h5 className="fw-bold text-accent mb-3">1. Company Details</h5>
                <div className="row g-3">
                  <div className="col-md-6">
                    <label className="form-label small fw-semibold">Legal Name</label>
                    <input
                      name="legal_name"
                      className={`form-control ${fieldErrors.legal_name ? "is-invalid" : ""}`}
                      value={form.legal_name}
                      onChange={handleChange}
                      disabled={!isEditable}
                    />
                    <div className="invalid-feedback">{fieldErrors.legal_name}</div>
                  </div>

                  <div className="col-md-6">
                    <label className="form-label small fw-semibold">Organization Type</label>
                    <select
                      name="organization_type"
                      className={`form-select ${fieldErrors.organization_type ? "is-invalid" : ""}`}
                      value={form.organization_type}
                      onChange={handleChange}
                      disabled={!isEditable}
                    >
                      <option value="">Select type...</option>
                      {ORG_TYPES.map((t) => (
                        <option key={t} value={t}>
                          {t.replaceAll("_", " ")}
                        </option>
                      ))}
                    </select>
                    <div className="invalid-feedback">{fieldErrors.organization_type}</div>
                  </div>

                  <div className="col-md-6">
                    <label className="form-label small fw-semibold">
                      Registration Number (RC-123456)
                    </label>
                    <input
                      name="registration_number"
                      placeholder="RC-123456"
                      className={`form-control ${fieldErrors.registration_number ? "is-invalid" : ""}`}
                      value={form.registration_number}
                      onChange={handleChange}
                      disabled={!isEditable}
                    />
                    <div className="invalid-feedback">{fieldErrors.registration_number}</div>
                  </div>

                  <div className="col-md-6">
                    <label className="form-label small fw-semibold">Tax ID (TX123456789)</label>
                    <input
                      name="tax_id"
                      placeholder="TX123456789"
                      className={`form-control ${fieldErrors.tax_id ? "is-invalid" : ""}`}
                      value={form.tax_id}
                      onChange={handleChange}
                      disabled={!isEditable}
                    />
                    <div className="invalid-feedback">{fieldErrors.tax_id}</div>
                  </div>

                  <div className="col-md-8">
                    <label className="form-label small fw-semibold">Address Line</label>
                    <input
                      name="address_line"
                      className={`form-control ${fieldErrors.address_line ? "is-invalid" : ""}`}
                      value={form.address_line}
                      onChange={handleChange}
                      disabled={!isEditable}
                    />
                    <div className="invalid-feedback">{fieldErrors.address_line}</div>
                  </div>

                  <div className="col-md-4">
                    <label className="form-label small fw-semibold">City</label>
                    <input
                      name="city"
                      className={`form-control ${fieldErrors.city ? "is-invalid" : ""}`}
                      value={form.city}
                      onChange={handleChange}
                      disabled={!isEditable}
                    />
                    <div className="invalid-feedback">{fieldErrors.city}</div>
                  </div>
                </div>
              </div>

              {/* Contact & Bank */}
              <div className="row g-4 mb-4">
                <div className="col-lg-6">
                  <div className="surface-card rounded-4 p-4 h-100">
                    <h5 className="fw-bold text-accent mb-3">2. Contact Details</h5>
                    <div className="mb-3">
                      <label className="form-label small fw-semibold">Contact Name</label>
                      <input
                        name="contact_name"
                        className={`form-control ${fieldErrors.contact_name ? "is-invalid" : ""}`}
                        value={form.contact_name}
                        onChange={handleChange}
                        disabled={!isEditable}
                      />
                      <div className="invalid-feedback">{fieldErrors.contact_name}</div>
                    </div>

                    <div className="mb-3">
                      <label className="form-label small fw-semibold">Business Email</label>
                      <input
                        type="email"
                        name="business_email"
                        className={`form-control ${fieldErrors.business_email ? "is-invalid" : ""}`}
                        value={form.business_email}
                        onChange={handleChange}
                        disabled={!isEditable}
                      />
                      <div className="invalid-feedback">{fieldErrors.business_email}</div>
                    </div>

                    <div>
                      <label className="form-label small fw-semibold">Phone (E.164)</label>
                      <input
                        name="phone"
                        placeholder="+15551234567"
                        className={`form-control ${fieldErrors.phone ? "is-invalid" : ""}`}
                        value={form.phone}
                        onChange={handleChange}
                        disabled={!isEditable}
                      />
                      <div className="invalid-feedback">{fieldErrors.phone}</div>
                    </div>
                  </div>
                </div>

                <div className="col-lg-6">
                  <div className="surface-card rounded-4 p-4 h-100">
                    <h5 className="fw-bold text-accent mb-3">3. Bank &amp; Declaration</h5>
                    <div className="mb-3">
                      <label className="form-label small fw-semibold">Bank Name</label>
                      <input
                        name="bank_name"
                        className={`form-control ${fieldErrors.bank_name ? "is-invalid" : ""}`}
                        value={form.bank_name}
                        onChange={handleChange}
                        disabled={!isEditable}
                      />
                      <div className="invalid-feedback">{fieldErrors.bank_name}</div>
                    </div>

                    <div className="mb-3">
                      <label className="form-label small fw-semibold">
                        Bank Account Number{" "}
                        {vendor.bank_account_number && (
                          <span className="text-accent">({vendor.bank_account_number})</span>
                        )}
                      </label>
                      <input
                        name="bank_account_number"
                        placeholder={
                          vendor.bank_account_number
                            ? "Leave blank to keep existing account"
                            : "8 to 20 digits"
                        }
                        className={`form-control ${fieldErrors.bank_account_number ? "is-invalid" : ""}`}
                        value={form.bank_account_number}
                        onChange={handleChange}
                        disabled={!isEditable}
                      />
                      <div className="invalid-feedback">{fieldErrors.bank_account_number}</div>
                    </div>

                    <div className="form-check mt-4">
                      <input
                        id="declaration_accepted"
                        type="checkbox"
                        name="declaration_accepted"
                        className={`form-check-input ${fieldErrors.declaration_accepted ? "is-invalid" : ""}`}
                        checked={form.declaration_accepted}
                        onChange={handleChange}
                        disabled={!isEditable}
                      />
                      <label htmlFor="declaration_accepted" className="form-check-label small">
                        I declare all submitted company, tax, and bank details are accurate (v1).
                      </label>
                      <div className="invalid-feedback">{fieldErrors.declaration_accepted}</div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Action Buttons */}
              {isEditable && (
                <div className="d-flex flex-wrap gap-3 mb-4">
                  <button
                    type="submit"
                    disabled={saving}
                    className="btn btn-outline-light rounded-pill px-4 py-2"
                  >
                    {saving ? "Saving..." : "Save Draft"}
                  </button>

                  <button
                    type="button"
                    disabled={submitting}
                    onClick={handleSubmit}
                    className="btn accent-btn rounded-pill px-4 py-2"
                  >
                    {submitting ? "Submitting..." : "Submit for Verification"}
                  </button>
                </div>
              )}
            </form>

            {/* Documents Section */}
            <div className="surface-card rounded-4 p-4">
              <h5 className="fw-bold text-accent mb-3">
                4. Required Documents (PDF, PNG, JPG · Max 5 MB)
              </h5>
              <div className="row g-3">
                {DOC_TYPES.map((item) => {
                  const doc = docsByType[item.key];
                  return (
                    <div className="col-md-4" key={item.key}>
                      <div className="p-3 bg-app rounded-3 border border-secondary-subtle h-100 d-flex flex-column justify-content-between">
                        <div>
                          <div className="d-flex align-items-center justify-content-between mb-2">
                            <span className="fw-semibold small">{item.label}</span>
                            <StatusBadge status={doc ? doc.decision || "PENDING" : "MISSING"} />
                          </div>

                          {doc ? (
                            <div className="small text-secondary mb-2">
                              <div className="text-truncate text-light">{doc.original_filename}</div>
                              <div>{(doc.file_size / 1024).toFixed(1)} KB</div>
                              {doc.decision_comment && (
                                <div className="text-warning mt-1">
                                  Note: {doc.decision_comment}
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="small text-secondary mb-2">No file uploaded yet.</div>
                          )}
                        </div>

                        <div className="d-flex flex-column gap-2 mt-2">
                          {doc && (
                            <button
                              type="button"
                              onClick={() => downloadDocumentFile(doc.id, doc.original_filename)}
                              className="btn btn-sm btn-outline-secondary"
                            >
                              <i className="bi bi-download me-1"></i>
                              Download
                            </button>
                          )}

                          {isEditable && (
                            <label className="btn btn-sm accent-btn mb-0">
                              {uploadingType === item.key ? "Uploading..." : doc ? "Replace File" : "Upload File"}
                              <input
                                type="file"
                                accept=".pdf,.png,.jpg,.jpeg"
                                hidden
                                disabled={uploadingType === item.key}
                                onChange={(e) => {
                                  const f = e.target.files?.[0];
                                  e.target.value = "";
                                  handleUploadDocument(item.key, f);
                                }}
                              />
                            </label>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </>
        )}
      </div>
    </Sidebar>
  );
}
