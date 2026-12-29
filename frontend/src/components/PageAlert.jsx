import React, { useEffect, useRef } from "react";

function normalizeError(error) {
  if (!error) return null;
  if (typeof error === "string") {
    return { code: "", status: null, message: error, details: [] };
  }
  return {
    code: error.code || "",
    status: error.status || null,
    message: error.message || "Something went wrong.",
    details: Array.isArray(error.details) ? error.details : [],
  };
}

export default function PageAlert({ error, success, onDismissError, onDismissSuccess }) {
  const errRef = useRef(null);
  const normErr = normalizeError(error);

  useEffect(() => {
    if (!error) return;
    if (typeof window !== "undefined") {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
    errRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [error]);

  if (!normErr && !success) return null;

  return (
    <>
      {normErr && (
        <div
          ref={errRef}
          className="alert alert-danger d-flex align-items-start justify-content-between gap-3 mb-3"
          role="alert"
        >
          <div className="d-flex align-items-start gap-2 flex-grow-1">
            <i className="bi bi-exclamation-octagon-fill fs-5 text-danger mt-1 flex-shrink-0"></i>
            <div>
              <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
                <strong className="text-uppercase small" style={{ letterSpacing: "0.04em" }}>
                  {(normErr.code || "ERROR").replaceAll("_", " ")}
                </strong>
                {normErr.status ? (
                  <span className="badge bg-danger bg-opacity-25 text-light border border-danger-subtle">
                    HTTP {normErr.status}
                  </span>
                ) : null}
              </div>
              <div className="small">{normErr.message}</div>
              {normErr.details.length > 0 && (
                <ul className="small mb-0 mt-1 ps-3">
                  {normErr.details.map((d, idx) => (
                    <li key={idx}>
                      {d.field ? <strong>{d.field}: </strong> : null}
                      {d.message}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
          {onDismissError && (
            <button
              type="button"
              onClick={onDismissError}
              className="btn-close btn-close-white btn-sm flex-shrink-0"
              aria-label="Close error"
            />
          )}
        </div>
      )}

      {success && (
        <div
          className="alert alert-success d-flex align-items-center justify-content-between gap-3 mb-3"
          role="status"
        >
          <div className="d-flex align-items-center gap-2">
            <i className="bi bi-check-circle-fill fs-5 text-success flex-shrink-0"></i>
            <span className="small fw-semibold">{success}</span>
          </div>
          {onDismissSuccess && (
            <button
              type="button"
              onClick={onDismissSuccess}
              className="btn-close btn-close-white btn-sm flex-shrink-0"
              aria-label="Close message"
            />
          )}
        </div>
      )}
    </>
  );
}
