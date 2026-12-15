// Thin wrapper around the FastAPI backend. All paths are relative, so the same code works
// with the Vite dev proxy and when the API serves the built frontend.

async function request(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch { /* not JSON */ }
    throw new Error(detail);
  }
  return res.json();
}

const json = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => request("/api/health"),
  listRuns: () => request("/api/runs"),
  getRun: (id) => request(`/api/runs/${id}`),
  createRun: (files, month) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    form.append("month", month);
    return request("/api/runs", { method: "POST", body: form });
  },
  updatePost: (id, order, changes) => request(`/api/runs/${id}/posts/${order}`, json("PATCH", changes)),
  setTodo: (id, index, done) => request(`/api/runs/${id}/todo/${index}`, json("PATCH", { done })),
};

export const photoUrl = (runId, filename, width) =>
  `/api/runs/${runId}/photos/${encodeURIComponent(filename)}${width ? `?w=${width}` : ""}`;

export const monthName = (month) => {
  const [y, m] = month.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString("en-GB", { month: "long", year: "numeric" });
};

export const formatDate = (iso, opts = { weekday: "short", day: "numeric", month: "short" }) =>
  new Date(iso).toLocaleDateString("en-GB", opts);

export const formatTime = (iso) =>
  new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

export const CATEGORY_LABEL = {
  dish: "Dish", dessert: "Dessert", drink: "Drink", interior: "Interior",
  table_setting: "Table setting", chef_kitchen: "Chef & kitchen", guests_dining: "Guests", other: "Other",
};
