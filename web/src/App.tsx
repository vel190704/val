import { useEffect, useState } from "react";
import { BrandKitPage } from "./components/BrandKitPage";
import { LibraryPage } from "./components/LibraryPage";
import { ProjectList } from "./components/ProjectList";
import { ProjectPage } from "./components/ProjectPage";

/** Tiny hash router: #/, #/p/<projectId>, #/library, #/brand. */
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
        <nav className="topnav">
          <a href="#/" className={!section || section === "p" ? "on" : ""}>Projects</a>
          <a href="#/library" className={section === "library" ? "on" : ""}>Library</a>
          <a href="#/brand" className={section === "brand" ? "on" : ""}>Brand kit</a>
        </nav>
      </header>
      <main>
        {section === "p" && id ? (
          <ProjectPage projectId={id} />
        ) : section === "library" ? (
          <LibraryPage />
        ) : section === "brand" ? (
          <BrandKitPage />
        ) : (
          <ProjectList />
        )}
      </main>
    </div>
  );
}
