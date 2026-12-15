import { useState } from "react";
import { photoUrl } from "../api.js";
import PostDetail from "./PostDetail.jsx";

export default function FeedView({ run, onChange }) {
  const posts = run.plan.posts;
  const [selected, setSelected] = useState(posts[0]?.order);
  const newestFirst = [...posts].sort((a, b) => b.order - a.order);   // Instagram shows the latest post first
  const post = posts.find((p) => p.order === selected) || posts[0];

  return (
    <div className="feed">
      <div className="phone" aria-label="Instagram profile preview">
        <div className="ig-head">
          <div className="ig-avatar" aria-hidden="true">C</div>
          <div>
            <strong>chateau.thessaloniki</strong>
            <p>Modern Greek cuisine, French technique. Dinner Tue–Sun.</p>
          </div>
        </div>
        <p className="ig-note">Feed after the last post of the month</p>
        <div className="ig-grid">
          {newestFirst.map((p) => (
            <button key={p.order} className={`ig-tile${p.order === post?.order ? " selected" : ""}`}
                    onClick={() => setSelected(p.order)}
                    aria-label={`Post ${p.order}, ${p.category}`} aria-pressed={p.order === post?.order}>
              <img src={photoUrl(run.run_id, p.filename, 480)} alt="" loading="lazy" />
              {p.approved && <span className="tile-badge ok" title="Approved">✓</span>}
              {!p.approved && p.review_flags.length > 0 && <span className="tile-badge flag" title="Needs review">!</span>}
            </button>
          ))}
        </div>
      </div>

      {post && <PostDetail key={post.order + (post.edited ? "e" : "")} run={run} post={post} onChange={onChange} />}
    </div>
  );
}
