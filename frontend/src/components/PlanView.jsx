import { CATEGORY_LABEL, formatDate, formatTime, monthName, photoUrl } from "../api.js";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function Calendar({ run }) {
  const [y, m] = run.month.split("-").map(Number);
  const first = new Date(y, m - 1, 1);
  const days = new Date(y, m, 0).getDate();
  const offset = (first.getDay() + 6) % 7;                       // Monday first
  const byDay = Object.fromEntries(run.plan.posts.map((p) => [new Date(p.publish_at).getDate(), p]));
  const cells = [...Array(offset).fill(null), ...Array.from({ length: days }, (_, i) => i + 1)];

  return (
    <div className="calendar" aria-label={`Posting calendar for ${monthName(run.month)}`}>
      {WEEKDAYS.map((d) => <div key={d} className="cal-head">{d}</div>)}
      {cells.map((d, i) => {
        const post = d && byDay[d];
        return (
          <div key={i} className={`cal-day${d ? "" : " empty"}${post ? " has-post" : ""}`}>
            {d && <span className="cal-num">{d}</span>}
            {post && (
              <div className="cal-post" title={post.target_event}>
                <img src={photoUrl(run.run_id, post.filename, 240)} alt="" loading="lazy" />
                <span>{formatTime(post.publish_at)}</span>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

export default function PlanView({ run }) {
  const s = run.strategy;
  const weeks = [];
  run.plan.posts.forEach((p, i) => { (weeks[Math.floor(i / 2)] ||= []).push(p); });

  return (
    <div className="plan">
      <Calendar run={run} />

      {!s ? (
        <div className="panel"><p>The strategy could not be written for this run. The posts and calendar are still usable.</p></div>
      ) : (
        <section className="menu-card" aria-label="Monthly strategy">
          <p className="menu-house">Chateau</p>
          <h2>{monthName(run.month)}</h2>
          <p className="menu-summary">{s.summary}</p>

          <h3>For</h3>
          {s.audiences.map((a) => (
            <p key={a.persona} className="menu-item"><strong>{a.persona}</strong><span>{a.why}</span></p>
          ))}

          <h3>Occasions</h3>
          <p className="menu-line">{s.events.join(", ")}</p>

          <h3>The month, week by week</h3>
          {weeks.map((w, i) => (
            <p key={i} className="menu-item">
              <strong>Week {i + 1}</strong>
              <span>{w.map((p) => {
                const day = formatDate(p.publish_at, { weekday: "short", day: "numeric" });
                const what = (CATEGORY_LABEL[p.category] || p.category).toLowerCase();
                const event = /^theme:/i.test(p.target_event) ? "" : ` for ${p.target_event}`;
                return `${day}, ${what}${event}`;
              }).join("; ")}</span>
            </p>
          ))}

          <h3>Goals</h3>
          {s.goals.map((g) => <p key={g} className="menu-line">{g}</p>)}

          <h3>We will measure</h3>
          <p className="menu-line">{s.kpis.join(", ")}</p>

          <h3>Content pillars</h3>
          <p className="menu-line">{s.content_pillars.join(", ")}</p>

          <p className="menu-sources">Based on: {s.sources_used.join("; ")}</p>
        </section>
      )}
    </div>
  );
}
