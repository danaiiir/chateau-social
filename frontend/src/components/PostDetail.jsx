import { useState } from "react";
import { api, CATEGORY_LABEL, formatDate, formatTime, photoUrl } from "../api.js";

export default function PostDetail({ run, post, onChange }) {
  const [caption, setCaption] = useState(post.caption);
  const [tags, setTags] = useState(post.hashtags.join(" "));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const dirty = caption !== post.caption || tags !== post.hashtags.join(" ");
  const length = caption.length + 2 + tags.length;
  const isTheme = /^theme:/i.test(post.target_event);
  // caption problems are shown in the issues box below, not twice
  const flags = post.review_flags.filter((f) => !f.startsWith("caption failed brand checks"));

  const send = async (changes, done) => {
    setSaving(true);
    setMessage("");
    try {
      const updated = await api.updatePost(run.run_id, post.order, changes);
      onChange(updated);
      setMessage(done);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setSaving(false);
    }
  };

  const save = () => send({ caption, hashtags: tags.split(/\s+/).filter(Boolean) }, "Changes saved and checked.");
  const approve = () => send({ approved: !post.approved }, post.approved ? "Approval removed." : "Post approved.");

  return (
    <article className="post-detail">
      <div className="post-photo">
        <img src={photoUrl(run.run_id, post.filename, 1080)} alt={`Post ${post.order}`} />
      </div>

      <div className="post-body">
        <p className="post-when">
          Post {post.order} of {run.plan.posts.length}, {formatDate(post.publish_at, { weekday: "long", day: "numeric", month: "long" })} at {formatTime(post.publish_at)}
        </p>
        {isTheme ? (
          <>
            <h2>{CATEGORY_LABEL[post.category] || post.category}</h2>
            <p className="muted">Monthly theme: {post.target_event.replace(/^Theme:\s*/i, "").replace(/\.$/, "")}. {post.rationale}</p>
          </>
        ) : (
          <>
            <h2>{post.target_event}</h2>
            <p className="muted">{CATEGORY_LABEL[post.category] || post.category}. {post.rationale}</p>
          </>
        )}

        {flags.length > 0 && (
          <ul className="flags">
            {flags.map((f, i) => <li key={i}>{f}</li>)}
          </ul>
        )}

        <label className="field">
          <span>Caption</span>
          <textarea value={caption} rows={8} onChange={(e) => setCaption(e.target.value)} />
        </label>
        <label className="field">
          <span>Hashtags</span>
          <textarea value={tags} rows={4} onChange={(e) => setTags(e.target.value)} />
        </label>
        <p className={`small ${length > 2200 ? "error-text" : "muted"}`}>
          {length} / 2,200 characters, {tags.split(/\s+/).filter(Boolean).length} hashtags
        </p>

        {post.caption_issues.length > 0 && (
          <div className="issues" role="status">
            <strong>Fix before approving</strong>
            <ul>{post.caption_issues.map((i, k) => <li key={k}>{i}</li>)}</ul>
          </div>
        )}

        <div className="post-actions">
          {dirty && <button className="btn ghost" disabled={saving} onClick={save}>Save and check</button>}
          {dirty && <button className="link" onClick={() => { setCaption(post.caption); setTags(post.hashtags.join(" ")); }}>Discard</button>}
          {!dirty && (
            <button className={`btn ${post.approved ? "ghost" : "primary"}`} disabled={saving || post.caption_issues.length > 0}
                    onClick={approve}>
              {post.approved ? "Remove approval" : "Approve post"}
            </button>
          )}
          {message && <span className="small muted" role="status">{message}</span>}
        </div>

        <details className="sources">
          <summary>Sources used</summary>
          <ul>
            {[...new Set([...(post.caption_sources || []), ...post.sources])].map((s) => <li key={s}>{s}</li>)}
          </ul>
        </details>
      </div>
    </article>
  );
}
