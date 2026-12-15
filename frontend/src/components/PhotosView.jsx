import { useState } from "react";
import { CATEGORY_LABEL, photoUrl } from "../api.js";

export default function PhotosView({ run }) {
  const [filter, setFilter] = useState("all");
  const planned = Object.fromEntries(run.plan.posts.map((p) => [p.photo_id, p.order]));
  const photos = run.analysis.photos.map((p) => ({
    ...p,
    group: planned[p.photo_id] ? "planned" : p.status === "candidate" ? "candidate" : p.status === "review" ? "candidate" : "rejected",
  }));
  const counts = photos.reduce((c, p) => ({ ...c, [p.group]: (c[p.group] || 0) + 1 }), {});
  const shown = filter === "all" ? photos : photos.filter((p) => p.group === filter);

  return (
    <div className="photos">
      <div className="filters" role="group" aria-label="Filter photos">
        {[["all", `All ${photos.length}`], ["planned", `In the plan ${counts.planned || 0}`],
          ["candidate", `Good, not used ${counts.candidate || 0}`], ["rejected", `Rejected ${counts.rejected || 0}`]]
          .map(([id, label]) => (
            <button key={id} className={filter === id ? "active" : ""} aria-pressed={filter === id}
                    onClick={() => setFilter(id)}>{label}</button>
          ))}
      </div>
      <ul className="photo-grid">
        {shown.map((p) => (
          <li key={p.photo_id} className={p.group}>
            <img src={photoUrl(run.run_id, p.filename, 360)} alt="" loading="lazy" />
            <div className="photo-meta">
              <strong>
                {p.group === "planned" ? `Post ${planned[p.photo_id]}` : p.group === "candidate" ? "Good, not used" : "Rejected"}
                {p.final_score > 0 && <span className="score">{Math.round(p.final_score)}</span>}
              </strong>
              <p className="small">
                {p.vision ? `${CATEGORY_LABEL[p.vision.category] || p.vision.category}. ` : ""}
                {p.reject_reason || p.vision?.description || ""}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
