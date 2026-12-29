import React from "react";

const STATUS_STYLES = {
  DRAFT: "bg-secondary text-white",
  SUBMITTED: "bg-info text-dark",
  UNDER_VERIFICATION: "bg-warning text-dark",
  PENDING_COMPLIANCE_DECISION: "bg-warning text-dark",
  NEEDS_CORRECTION: "bg-warning text-dark",
  APPROVED: "bg-success text-white",
  ACTIVE: "bg-success text-white",
  RESTRICTED: "bg-warning text-dark",
  SUSPENDED: "bg-danger text-white",
  VERIFIED: "bg-success text-white",
  REJECTED: "bg-danger text-white",
  SUPERSEDED: "bg-secondary text-white",
  PENDING: "bg-secondary text-white",
  PENDING_VERIFICATION: "bg-warning text-dark",
  PENDING_COMPLIANCE: "bg-info text-dark",
  PUBLISHED: "bg-primary text-white",
  UNDER_EVALUATION: "bg-warning text-dark",
  PENDING_APPROVAL: "bg-info text-dark",
  ORDERED: "bg-success text-white",
  ISSUED: "bg-primary text-white",
  ACKNOWLEDGED: "bg-info text-dark",
  PARTIALLY_RECEIVED: "bg-warning text-dark",
  FULLY_RECEIVED: "bg-success text-white",
  CLOSED: "bg-success text-white",
  OPEN: "bg-danger text-white",
  RESOLVED: "bg-success text-white",
  CANCELLED: "bg-danger text-white",
};

export default function StatusBadge({ status }) {
  const label = status || "PENDING";
  const cls = STATUS_STYLES[label] || "bg-secondary text-white";
  return (
    <span className={`badge rounded-pill px-3 py-1 ${cls}`}>
      {label.replaceAll("_", " ")}
    </span>
  );
}
