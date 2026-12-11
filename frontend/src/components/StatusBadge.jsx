import React from "react";

const STATUS_STYLES = {
  DRAFT: "bg-secondary text-white",
  SUBMITTED: "bg-info text-dark",
  UNDER_VERIFICATION: "bg-warning text-dark",
  NEEDS_CORRECTION: "bg-warning text-dark",
  APPROVED: "bg-success text-white",
  VERIFIED: "bg-success text-white",
  REJECTED: "bg-danger text-white",
  PENDING: "bg-secondary text-white",
  PUBLISHED: "bg-primary text-white",
  UNDER_EVALUATION: "bg-warning text-dark",
  PENDING_APPROVAL: "bg-info text-dark",
  ORDERED: "bg-success text-white",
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
