import { useEffect, useState } from "react";
import StartPage from "./components/StartPage.jsx";
import RunPage from "./components/RunPage.jsx";

// Minimal hash routing: #/ = start, #/runs/<id> = a run
function useRoute() {
  const read = () => window.location.hash.replace(/^#/, "") || "/";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const onChange = () => setRoute(read());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

export default function App() {
  const route = useRoute();
  const runId = route.match(/^\/runs\/([\w-]+)/)?.[1];

  return (
    <div className="app">
      <header className="topbar">
        <a href="#/" className="wordmark" aria-label="Chateau Social, start page">
          Chateau <span>social</span>
        </a>
        <nav>
          <a href="#/" className={!runId ? "active" : ""}>New plan</a>
        </nav>
      </header>
      <main className="page">
        {runId ? <RunPage key={runId} runId={runId} /> : <StartPage />}
      </main>
    </div>
  );
}
