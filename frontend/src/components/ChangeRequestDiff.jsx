import React from "react";

const FIELD_LABELS = {
  contact_name: "Contact Name",
  business_email: "Business Email",
  phone: "Phone Number",
  address_line: "Address Line",
  city: "City",
  bank_name: "Bank Name",
  bank_account_masked: "Bank Account",
  bank_account_number: "Bank Account",
};

const SNAPSHOT_KEY_MAP = {
  bank_account_masked: "bank_account_number",
};

function formatValue(val) {
  if (val === null || val === undefined || val === "") return "—";
  if (typeof val === "boolean") return val ? "Yes" : "No";
  return String(val);
}

/** Displays only the changed fields in a human-friendly Previous vs Requested table. */
export default function ChangeRequestDiff({ previousSnapshot, newPayload }) {
  const prev = previousSnapshot || {};
  const next = newPayload || {};
  const keys = Object.keys(next);

  if (keys.length === 0) {
    return <div className="small text-secondary">No field changes recorded.</div>;
  }

  return (
    <div className="table-responsive rounded-3 border border-secondary-subtle overflow-hidden">
      <table className="table table-dark table-sm align-middle mb-0 small">
        <thead>
          <tr className="text-secondary" style={{ backgroundColor: "#141414" }}>
            <th style={{ width: "26%" }}>Field</th>
            <th style={{ width: "37%" }}>Current Value</th>
            <th style={{ width: "37%" }}>Requested Value</th>
          </tr>
        </thead>
        <tbody>
          {keys.map((key) => {
            const label =
              FIELD_LABELS[key] ||
              key.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
            const prevKey = SNAPSHOT_KEY_MAP[key] || key;
            const oldVal = formatValue(prev[prevKey]);
            const newVal = formatValue(next[key]);
            return (
              <tr key={key}>
                <td className="fw-semibold text-light">{label}</td>
                <td className="text-secondary text-break">{oldVal}</td>
                <td className="text-accent fw-semibold text-break">
                  <i className="bi bi-arrow-right-short text-info me-1"></i>
                  {newVal}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
