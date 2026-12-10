export const API_BASE =
  import.meta.env.VITE_API_URL || "http://127.0.0.1:8000/api/v1";

export class ApiError extends Error {
  constructor(status, code, message, details = []) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
    this.fieldErrors = {};

    for (const item of details) {
      if (item.field && !this.fieldErrors[item.field]) {
        this.fieldErrors[item.field] = item.message;
      }
    }
  }
}

export async function apiRequest(path, options = {}) {
  const token = sessionStorage.getItem("access_token");
  const headers = {
    ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...options.headers,
  };

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    if (response.status === 401 && token && !options.skipAuthRedirect) {
      sessionStorage.removeItem("access_token");
      sessionStorage.removeItem("user");
      window.dispatchEvent(new CustomEvent("vpcm:unauthorized"));
    }

    const err = data?.error;
    throw new ApiError(
      response.status,
      err?.code || "REQUEST_FAILED",
      err?.message || "Something went wrong.",
      err?.details || []
    );
  }

  return data;
}

export async function downloadDocumentFile(docId, filename = "document") {
  const token = sessionStorage.getItem("access_token");
  const response = await fetch(`${API_BASE}/documents/${docId}/download`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });

  if (!response.ok) {
    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    if (response.status === 401 && token) {
      sessionStorage.removeItem("access_token");
      sessionStorage.removeItem("user");
      window.dispatchEvent(new CustomEvent("vpcm:unauthorized"));
    }
    const err = data?.error;
    throw new ApiError(
      response.status,
      err?.code || "DOWNLOAD_FAILED",
      err?.message || "Failed to download document.",
      err?.details || []
    );
  }

  const blob = await response.blob();
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}
