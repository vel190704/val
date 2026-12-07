import { useEffect, useState } from "react";
import { ProjectList } from "./components/ProjectList";
import { ProjectPage } from "./components/ProjectPage";

/** Tiny hash router: #/ and #/p/<projectId>. */
function useHashRoute(): string[] {
  const parse = () => window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const [parts, setParts] = useState(parse);
  useEffect(() => {
    const on = () => setParts(parse());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return parts;
}

export function App() {
  const [section, id] = useHashRoute();
  return (
    <div className="app">
      <header className="topbar">
        <a href="#/" className="brand">
          VALORANT Shorts Studio
        </a>
      </header>
      <main>{section === "p" && id ? <ProjectPage projectId={id} /> : <ProjectList />}</main>
    </div>
  );
}
