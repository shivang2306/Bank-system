// Thin fetch wrapper for the same-origin JSON API under /api.
// Every failure becomes an ApiError with a message that is safe to show to a person.

export class ApiError extends Error {
  constructor(message, { status = 0, code = "error", details = null, body = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.body = body; // parsed error body, e.g. { error: { transaction_id } }
  }
}

function buildUrl(path, query) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query || {})) {
    if (value !== undefined && value !== null && value !== "") params.append(key, String(value));
  }
  const qs = params.toString();
  return "/api" + path + (qs ? "?" + qs : "");
}

function messageFrom(body, status) {
  const err = body && body.error;
  if (err && typeof err.message === "string") {
    if (Array.isArray(err.details) && err.details.length) {
      const parts = err.details.map((d) => (d.field ? `${d.field}: ${d.message}` : d.message));
      return `${err.message} (${parts.join("; ")})`;
    }
    return err.message;
  }
  if (status === 404) return "Not found";
  if (status >= 500) return "The server had a problem. Please try again.";
  return `Request failed (HTTP ${status})`;
}

async function request(method, path, { query, body } = {}) {
  let response;
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json", Accept: "application/json" } : { Accept: "application/json" },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (cause) {
    throw new ApiError("Cannot reach the server. Is it running?", { code: "network_error" });
  }

  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (cause) {
      if (response.ok) throw new ApiError("The server sent an unreadable response", { status: response.status, code: "bad_json" });
    }
  }

  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) {
      window.dispatchEvent(new Event("auth-expired"));
    }
    const err = (data && data.error) || {};
    throw new ApiError(messageFrom(data, response.status), {
      status: response.status,
      code: err.code || "http_error",
      details: err.details || null,
      body: data,
    });
  }
  return data;
}

export const api = {
  get: (path, query) => request("GET", path, { query }),
  post: (path, body) => request("POST", path, { body: body === undefined ? {} : body }),
};
