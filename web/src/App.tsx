import { useEffect, useState } from "react";
import { BatchPage } from "./components/BatchPage";
import { BrandKitPage } from "./components/BrandKitPage";
import { PreferencesPage } from "./components/PreferencesPage";
import { AnalyticsPage } from "./components/AnalyticsPage";
import { WatchPage } from "./components/WatchPage";
import { MatchesPage } from "./components/MatchesPage";
import { PipelinePage } from "./components/PipelinePage";
import { SystemPage } from "./components/SystemPage";
import { LibraryPage } from "./components/LibraryPage";
import { PlayersPage } from "./components/PlayersPage";
import { ProjectList } from "./components/ProjectList";
import { ProjectPage } from "./components/ProjectPage";

/** Tiny hash router: #/, #/p/<projectId>, #/library, #/brand, #/players, #/batch, #/watch. */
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
          <a href="#/players" className={section === "players" ? "on" : ""}>Players</a>
          <a href="#/brand" className={section === "brand" ? "on" : ""}>Brand kit</a>
          <a href="#/batch" className={section === "batch" ? "on" : ""}>Batch</a>
          <a href="#/watch" className={section === "watch" ? "on" : ""}>Watch</a>
          <a href="#/matches" className={section === "matches" ? "on" : ""}>Matches</a>
          <a href="#/pipeline" className={section === "pipeline" ? "on" : ""}>Pipeline</a>
          <a href="#/analytics" className={section === "analytics" ? "on" : ""}>Analytics</a>
          <a href="#/learned" className={section === "learned" ? "on" : ""}>Learned</a>
          <a href="#/system" className={section === "system" ? "on" : ""}>System</a>
        </nav>
      </header>
      <main>
        {section === "p" && id ? (
          <ProjectPage projectId={id} />
        ) : section === "library" ? (
          <LibraryPage />
        ) : section === "players" ? (
          <PlayersPage />
        ) : section === "batch" ? (
          <BatchPage />
        ) : section === "brand" ? (
          <BrandKitPage />
        ) : section === "learned" ? (
          <PreferencesPage />
        ) : section === "system" ? (
          <SystemPage />
        ) : section === "pipeline" ? (
          <PipelinePage />
        ) : section === "matches" ? (
          <MatchesPage />
        ) : section === "watch" ? (
          <WatchPage />
        ) : section === "analytics" ? (
          <AnalyticsPage />
        ) : (
          <ProjectList />
        )}
      </main>
    </div>
  );
}
