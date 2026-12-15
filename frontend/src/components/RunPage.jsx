import { useCallback, useEffect, useRef, useState } from "react";
import { api, monthName } from "../api.js";
import FeedView from "./FeedView.jsx";
import PlanView from "./PlanView.jsx";
import ReviewView from "./ReviewView.jsx";
import PhotosView from "./PhotosView.jsx";

const STATUS_TEXT = {
  completed: "Ready to review",
  needs_review: "Needs your review",
  approved: "Approved",
  failed: "Failed",
};

export default function RunPage({ runId }) {
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("feed");
  const started = useRef(Date.now());

  const load = useCallback(() => api.getRun(runId).then(setRun).catch((e) => setError(e.message)), [runId]);

  useEffect(() => { load(); }, [load]);

  // poll while the run is processing
  useEffect(() => {
    if (run?.status !== "processing") return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [run?.status, load]);

  if (error) return <div className="panel error-panel" role="alert"><h1>This plan could not be loaded</h1><p>{error}</p><a className="btn ghost" href="#/">Back to start</a></div>;
  if (!run) return <p className="muted">Loading…</p>;
  if (run.status === "processing") return <Progress run={run} started={started.current} />;

  const posts = run.plan?.posts || [];
  const openTodo = run.strategy ? run.strategy.todo.length - new Set(run.strategy.todo_done).size : 0;
  const unapproved = posts.filter((p) => !p.approved).length;
  const update = (newRun) => setRun(newRun);

  return (
    <div className="run">
      <div className="run-head">
        <div>
          <h1>{monthName(run.month)}</h1>
          <p className="muted">
            {posts.length} posts planned from {run.analysis?.total ?? 0} photos
            {run.model_calls ? `, ${run.model_calls} AI requests` : ""}
          </p>
        </div>
        <div className={`run-status ${run.status}`}>
          <strong>{STATUS_TEXT[run.status] || run.status}</strong>
          {run.status !== "approved" && run.status !== "failed" && (
            <span>{unapproved} posts to approve, {openTodo} open to-dos</span>
          )}
        </div>
      </div>

      {run.errors?.length > 0 && (
        <div className="panel error-panel" role="alert">
          <strong>Some steps did not finish</strong>
          <ul>{run.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>
        </div>
      )}

      {run.status === "failed" && !posts.length ? (
        <div className="panel">
          <p>No plan could be made from these photos. Check the errors above, then start a new plan.</p>
          <a className="btn ghost" href="#/">New plan</a>
        </div>
      ) : (
        <>
          <div className="tabs" role="tablist">
            {[["feed", "Feed preview"], ["plan", "Calendar & strategy"],
              ["review", `Review${openTodo + unapproved ? ` (${openTodo + unapproved})` : ""}`],
              ["photos", "All photos"]].map(([id, label]) => (
              <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? "active" : ""}
                      onClick={() => setTab(id)}>{label}</button>
            ))}
          </div>
          {tab === "feed" && <FeedView run={run} onChange={update} />}
          {tab === "plan" && <PlanView run={run} />}
          {tab === "review" && <ReviewView run={run} onChange={update} />}
          {tab === "photos" && <PhotosView run={run} />}
        </>
      )}
    </div>
  );
}

function Progress({ run, started }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const secs = Math.round((now - (run.created_at ? Date.parse(run.created_at) : started)) / 1000);
  return (
    <div className="progress" aria-live="polite">
      <div className="candle" aria-hidden="true"><span /></div>
      <h1>Planning {monthName(run.month)}</h1>
      <p className="stage">{run.stage || "Starting…"}</p>
      <p className="muted small">{Math.max(secs, 0)} s. This usually takes one to two minutes; you can leave this page open.</p>
    </div>
  );
}
