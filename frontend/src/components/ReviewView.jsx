import { useState } from "react";
import { api, formatDate, photoUrl } from "../api.js";

export default function ReviewView({ run, onChange }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState({});          // to-do ticks shown immediately, undone on failure
  const s = run.strategy;
  const done = new Set(s?.todo_done || []);
  const posts = run.plan.posts;

  const act = async (key, fn) => {
    setBusy(key);
    setError("");
    try { onChange(await fn()); } catch (e) { setError(e.message); } finally { setBusy(null); }
  };

  return (
    <div className="review">
      <section>
        <h2>To do before publishing</h2>
        <p className="muted">Missing content and checks the AI could not settle on its own.</p>
        {!s?.todo.length && <p>Nothing open.</p>}
        <ul className="todo">
          {s?.todo.map((t, i) => (
            <li key={i} className={(pending[i] ?? done.has(i)) ? "done" : ""}>
              <label>
                <input type="checkbox" checked={pending[i] ?? done.has(i)}
                       onChange={(e) => {
                         const value = e.target.checked;
                         setPending((p) => ({ ...p, [i]: value }));
                         act(`t${i}`, () => api.setTodo(run.run_id, i, value))
                           .finally(() => setPending((p) => { const { [i]: _, ...rest } = p; return rest; }));
                       }} />
                <span>{t}</span>
              </label>
            </li>
          ))}
        </ul>
        {run.warnings?.length > 0 && (
          <details className="sources">
            <summary>System warnings ({run.warnings.length})</summary>
            <ul>{run.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
          </details>
        )}
      </section>

      <section>
        <h2>Posts</h2>
        <p className="muted">Approve each post once the caption reads well. Edit captions in Feed preview.</p>
        {error && <p className="note error" role="alert">{error}</p>}
        <ul className="post-list">
          {posts.map((p) => (
            <li key={p.order}>
              <img src={photoUrl(run.run_id, p.filename, 240)} alt="" loading="lazy" />
              <div>
                <strong>{p.order}. {formatDate(p.publish_at)}</strong>
                <p className="small">{p.caption.split("\n")[0]}</p>
                {p.review_flags.map((f, i) => <p key={i} className="small flag-text">{f}</p>)}
              </div>
              <button className={`btn small ${p.approved ? "ghost" : "primary"}`}
                      disabled={busy === `p${p.order}` || p.caption_issues.length > 0}
                      title={p.caption_issues.length ? "Fix the caption issues first" : ""}
                      onClick={() => act(`p${p.order}`, () => api.updatePost(run.run_id, p.order, { approved: !p.approved }))}>
                {p.approved ? "Approved" : "Approve"}
              </button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
