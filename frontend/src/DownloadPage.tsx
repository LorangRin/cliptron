import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { api, type Job, type Quality, type VideoInfo } from "./api";
import { formatBytes, formatDuration } from "./format";
import { JobRow, qualityName } from "./JobRow";
import { button, IconButton, Thumbnail } from "./ui";

function describe(quality: Quality): string {
  return [
    quality.kind === "audio" ? "Audio only" : quality.container.toUpperCase(),
    quality.id === "1440p" && "1440p",
    quality.fps && `${quality.fps} fps`,
    formatBytes(quality.size),
  ]
    .filter(Boolean)
    .join(", ");
}

function LoadingVideo() {
  return (
    <div className="mt-7 motion-safe:animate-pulse">
      <p role="status" className="sr-only">
        Reading the video page
      </p>
      <div className="aspect-video rounded-xl bg-fill" />
      <div className="mt-4 h-6 w-4/5 rounded-md bg-fill" />
      <div className="mt-2 h-4 w-1/4 rounded-md bg-fill" />
    </div>
  );
}

function Video({ info, onStarted }: { info: VideoInfo; onStarted: () => void }) {
  const [selected, setSelected] = useState(info.qualities[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const choice = info.qualities.find((quality) => quality.id === selected);

  const start = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.createJob(info.url, selected);
      onStarted();
    } catch (reason) {
      setError((reason as Error).message);
      setBusy(false);
    }
  };

  return (
    <form onSubmit={start} className="mt-7">
      <Thumbnail src={info.thumbnail} className="w-full rounded-xl" />
      <h1 className="mt-4 text-lg leading-snug font-semibold tracking-tight break-words sm:text-xl">
        {info.title}
      </h1>
      <p className="mt-1 text-sm tabular-nums text-soft">
        {[info.uploader, formatDuration(info.duration)].filter(Boolean).join(", ")}
      </p>

      <fieldset className="mt-7">
        <legend className="sr-only">Quality</legend>
        <div className="flex flex-wrap gap-2">
          {info.qualities.map((quality) => (
            <label
              key={quality.id}
              className="inline-flex h-11 min-w-18 items-center justify-center rounded-full border border-line px-4 text-[15px] font-semibold transition-colors hover:border-soft has-checked:border-ink has-checked:bg-ink has-checked:text-page has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink"
            >
              <input
                type="radio"
                name="quality"
                value={quality.id}
                checked={quality.id === selected}
                onChange={() => setSelected(quality.id)}
                className="sr-only"
              />
              {qualityName(quality.id)}
            </label>
          ))}
        </div>
      </fieldset>
      {choice && (
        <p aria-live="polite" className="mt-3.5 text-sm tabular-nums text-soft">
          {describe(choice)}
        </p>
      )}

      <button
        type="submit"
        disabled={busy || !choice}
        className={`${button.main} mt-7 h-13 w-full rounded-xl text-base`}
      >
        Download {choice && qualityName(choice.id)}
      </button>
      {error && (
        <p role="alert" className="mt-3 text-center text-sm text-bad">
          {error}
        </p>
      )}
    </form>
  );
}

export function DownloadPage({
  current,
  sites,
  logo,
  onIdle,
}: {
  current: Job[];
  sites: string[];
  logo: ReactNode;
  onIdle: (idle: boolean) => void;
}) {
  const [url, setUrl] = useState("");
  const [fetched, setFetched] = useState<string | null>(null);
  const [info, setInfo] = useState<VideoInfo | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const idle = !info && !loading && current.length === 0;

  useEffect(() => onIdle(idle), [idle, onIdle]);

  const fetchInfo = async (event: FormEvent) => {
    event.preventDefault();
    setLoading(true);
    setError(null);
    setInfo(null);
    try {
      setInfo(await api.info(url));
      setFetched(url);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const reset = () => {
    setInfo(null);
    setError(null);
    setUrl("");
    input.current?.focus();
  };

  const notice = (
    <p className="mt-5 text-center text-[13px] text-soft">
      Only download videos you have the right to save.
    </p>
  );

  return (
    <div className={`mx-auto w-full max-w-150 ${idle ? "my-auto pb-18" : ""}`}>
      {idle && <h1 className="mb-8 flex justify-center">{logo}</h1>}
      <form
        onSubmit={fetchInfo}
        className="flex items-center gap-2 rounded-[13px] border border-line p-1.25 transition-colors focus-within:border-ink"
      >
        <input
          ref={input}
          type="url"
          required
          autoFocus
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder="Paste a video link"
          aria-label="Video link"
          autoComplete="off"
          className="h-11 min-w-0 flex-1 bg-transparent pl-3.5 outline-none placeholder:text-soft"
        />
        {info && url === fetched ? (
          <IconButton icon="close" label="Clear the link" onClick={reset} />
        ) : (
          <button type="submit" disabled={loading} className={button.main}>
            {loading ? "Fetching" : "Fetch"}
          </button>
        )}
      </form>
      {error && (
        <p role="alert" className="mt-4 text-center text-sm text-bad">
          {error}
        </p>
      )}
      {!info && notice}
      {idle && sites.length > 0 && (
        <p className="mt-2 text-center text-[13px] leading-relaxed text-balance text-soft">
          {sites.includes("*")
            ? "Works with every site that yt-dlp supports."
            : `Works with ${new Intl.ListFormat("en-GB").format(sites)}.`}
        </p>
      )}
      {loading && <LoadingVideo />}
      {info && <Video key={info.url} info={info} onStarted={reset} />}
      {info && notice}

      {current.length > 0 && (
        <section aria-label="Current downloads" className="mt-14">
          <ul className="space-y-10">
            {current.map((job) => (
              <JobRow key={job.id} job={job} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
