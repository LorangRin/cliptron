import { useEffect, useState } from "react";
import { api, type ServerConfig } from "./api";
import { DownloadPage } from "./DownloadPage";
import { HistoryPage } from "./HistoryPage";
import { isActive } from "./JobRow";
import { IconButton } from "./ui";
import { useJobs } from "./useJobs";

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const update = () => setHash(window.location.hash);
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return hash;
}

function ThemeButton() {
  const [dark, setDark] = useState(document.documentElement.classList.contains("dark"));
  const toggle = () => {
    document.documentElement.classList.toggle("dark", !dark);
    try {
      localStorage.setItem("theme", dark ? "light" : "dark");
    } catch {
      // Storage can be blocked. The choice then lasts until the page is closed.
    }
    setDark(!dark);
  };
  return (
    <IconButton
      icon={dark ? "sun" : "moon"}
      label={dark ? "Use light mode" : "Use dark mode"}
      onClick={toggle}
    />
  );
}

export function App() {
  const { jobs, loaded, connected } = useJobs();
  const history = useHash() === "#/history";
  const [config, setConfig] = useState<ServerConfig | null>(null);
  const [idle, setIdle] = useState(true);
  // Jobs that finish while the page is open stay on the first page, next to "Save file".
  const [openedAt] = useState(() => Date.now() / 1000);

  useEffect(() => {
    api.config().then(setConfig, () => setConfig(null));
  }, []);

  const current = jobs.filter(
    (job) => isActive(job) || (job.finished_at !== null && job.finished_at > openedAt),
  );
  const running = jobs.find((job) => isActive(job) && job.status !== "queued");
  const title = running ? `${Math.floor(running.percent)}% Cliptron` : "Cliptron";
  useEffect(() => {
    // Lets you follow a long download from another tab.
    document.title = title;
  }, [title]);

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex items-center gap-3 px-5 py-3.5 sm:px-6">
        {(history || !idle) && (
          <a href="#/" className="flex h-11 items-center gap-2.5 font-bold">
            <img src="/favicon.svg" alt="" className="size-6" />
            Cliptron
          </a>
        )}
        <a
          href={history ? "#/" : "#/history"}
          className="ml-auto flex h-11 items-center text-sm font-medium text-soft hover:text-ink"
        >
          {history ? "Download" : "History"}
        </a>
        <div className="-mr-3 flex">
          <ThemeButton />
        </div>
      </header>

      {!connected && (
        <p role="status" className="px-5 py-2 text-center text-sm text-soft">
          Connection lost. Trying again. Downloads keep running on the server.
        </p>
      )}

      <main className="flex flex-1 flex-col px-5 pt-3 pb-10 sm:px-6">
        {/* Waits for the job list, so the page does not jump right after it opens. */}
        {(loaded || !connected) && (
          <>
            {/* Both pages stay mounted, so switching does not lose a fetched video. */}
            <div className={history ? "hidden" : "flex flex-1 flex-col"}>
              <DownloadPage
                current={current}
                sites={config?.site_names ?? []}
                onIdle={setIdle}
                logo={
                  <span className="flex items-center gap-3.5 text-[2rem] font-bold tracking-tight">
                    <img src="/favicon.svg" alt="" className="size-10" />
                    Cliptron
                  </span>
                }
              />
            </div>
            <div className={history ? "" : "hidden"}>
              <HistoryPage jobs={jobs} config={config} />
            </div>
          </>
        )}
      </main>

      <footer className="px-5 py-5 text-center text-xs leading-relaxed text-soft">
        You are responsible for following each site's terms and your local copyright law.
        {config && (
          <span className="block">
            Cliptron {config.version}, yt-dlp {config.ytdlp_version}
          </span>
        )}
      </footer>
    </div>
  );
}
