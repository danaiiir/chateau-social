import { useEffect, useMemo, useRef, useState } from "react";
import { api, monthName } from "../api.js";

const MIN = 10, MAX = 60, MAX_MB = 15;
const STATUS_LABEL = { processing: "Running", completed: "Ready", needs_review: "Needs review",
                       approved: "Approved", failed: "Failed" };

export default function StartPage() {
  const [files, setFiles] = useState([]);
  const [month, setMonth] = useState("2027-01");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);
  const [runs, setRuns] = useState(null);
  const input = useRef(null);

  useEffect(() => {
    api.listRuns().then(setRuns).catch(() => setRuns([]));
  }, []);

  const addFiles = (list) => {
    const images = [...list].filter((f) => /^image\//.test(f.type) || /\.(heic|heif)$/i.test(f.name));
    setFiles((prev) => {
      const names = new Set(prev.map((f) => f.name + f.size));
      return [...prev, ...images.filter((f) => !names.has(f.name + f.size))];
    });
    setError("");
  };

  const previews = useMemo(() => files.slice(0, 23).map((f) => URL.createObjectURL(f)), [files]);
  useEffect(() => () => previews.forEach(URL.revokeObjectURL), [previews]);

  const tooBig = files.filter((f) => f.size > MAX_MB * 1024 * 1024);
  const countProblem = files.length < MIN ? `Add at least ${MIN} photos (${files.length} so far).`
    : files.length > MAX ? `Use at most ${MAX} photos (${files.length} selected).` : "";

  const start = async () => {
    setBusy(true);
    setError("");
    try {
      const { run_id } = await api.createRun(files, month);
      window.location.hash = `#/runs/${run_id}`;
    } catch (e) {
      setError(`The plan could not start: ${e.message}`);
      setBusy(false);
    }
  };

  return (
    <div className="start">
      <section className="start-main">
        <h1>Plan a month of posts</h1>
        <p className="lede">
          Add the restaurant's latest photos. Chateau Social checks their quality and brand fit, picks
          eight for the month, writes the captions and drafts the strategy for you to review.
        </p>

        <div
          className={`dropzone${dragging ? " dragging" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files); }}
        >
          <p className="drop-title">Drop photos here</p>
          <p className="muted">JPG, PNG, WebP or HEIC. {MIN} to {MAX} photos, up to {MAX_MB} MB each.</p>
          <button type="button" className="btn ghost" onClick={() => input.current.click()}>Choose photos</button>
          <input ref={input} type="file" accept="image/*,.heic,.heif" multiple hidden
                 onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
        </div>

        {files.length > 0 && (
          <div className="file-summary">
            <strong>{files.length} photos selected</strong>
            <span className="muted">{(files.reduce((s, f) => s + f.size, 0) / 1048576).toFixed(0)} MB</span>
            <button type="button" className="link" onClick={() => setFiles([])}>Clear</button>
          </div>
        )}
        {files.length > 0 && (
          <ul className="picked" aria-label="Selected photos">
            {previews.map((src, i) => <li key={src}><img src={src} alt={files[i].name} /></li>)}
            {files.length > previews.length && <li className="more">+{files.length - previews.length}</li>}
          </ul>
        )}
        {tooBig.length > 0 && (
          <p className="note warn">{tooBig.length} photo(s) are over {MAX_MB} MB and will be rejected.</p>
        )}

        <div className="start-actions">
          <label className="field">
            <span>Month</span>
            <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} required />
          </label>
          <button type="button" className="btn primary" disabled={busy || !!countProblem || !month} onClick={start}>
            {busy ? "Uploading…" : `Plan ${month ? monthName(month) : "the month"}`}
          </button>
        </div>
        {files.length > 0 && countProblem && <p className="note">{countProblem}</p>}
        {error && <p className="note error" role="alert">{error}</p>}
      </section>

      <aside className="start-side">
        <h2>Recent plans</h2>
        {runs === null && <p className="muted">Loading…</p>}
        {runs?.length === 0 && <p className="muted">No plans yet. Your first one will appear here.</p>}
        <ul className="run-list">
          {runs?.map((r) => (
            <li key={r.run_id}>
              <a href={`#/runs/${r.run_id}`}>
                <span className="run-month">{r.month ? monthName(r.month) : "—"}</span>
                <span className={`status ${r.status}`}>{STATUS_LABEL[r.status] || r.status}</span>
                <span className="muted small">
                  {new Date(r.created_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                </span>
              </a>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
