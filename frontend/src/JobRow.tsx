import { useState } from "react";
import { api, type Job } from "./api";
import { formatBytes, formatDate, formatDuration } from "./format";
import { button, Icon, IconButton, Thumbnail } from "./ui";

export const isActive = (job: Job) =>
  job.status === "queued" || job.status === "downloading" || job.status === "processing";

export function qualityName(quality: string): string {
  if (quality === "1440p") return "2K";
  if (quality === "original") return "Original";
  return quality.endsWith("p") ? quality : quality.toUpperCase();
}

const isMoving = (job: Job) => job.status === "downloading" && job.downloaded > 0;

function details(job: Job, showDate: boolean): string {
  const parts: (string | null)[] = [qualityName(job.quality)];
  if (isMoving(job)) {
    parts.push([formatBytes(job.downloaded), formatBytes(job.total)].filter(Boolean).join(" of "));
    if (job.speed !== null) parts.push(`${formatBytes(job.speed)}/s`);
  } else if (!isActive(job)) {
    if (job.status === "completed") parts.push(formatBytes(job.size));
    if (job.status === "cancelled") parts.push("cancelled");
    if (job.status === "expired") parts.push("file removed");
    parts.push(showDate ? formatDate(job.created_at) : job.status === "completed" ? "ready" : null);
  }
  return parts.filter(Boolean).join(", ");
}

function Progress({ job }: { job: Job }) {
  const moving = isMoving(job);
  let label = "Waiting for its turn";
  if (moving) label = `${Math.floor(job.percent)}%`;
  else if (job.status === "downloading") label = "Starting";
  else if (job.status === "processing") {
    label = ["mp3", "m4a"].includes(job.quality)
      ? "Converting audio, this can take a few minutes"
      : "Finishing file, this can take a few minutes";
  }
  return (
    <div className="mt-4">
      <div
        className="h-1 overflow-hidden rounded-full bg-line"
        role="progressbar"
        aria-label={`Progress of ${job.title ?? job.url}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(job.percent)}
        aria-valuetext={label}
      >
        <div
          className={`h-full bg-tape motion-safe:transition-[width] motion-safe:duration-500 motion-safe:ease-linear ${
            job.status === "processing" ? "motion-safe:animate-pulse" : ""
          }`}
          style={{ width: `${job.percent}%` }}
        />
      </div>
      <p className="mt-3 flex justify-between gap-4 text-sm tabular-nums">
        <span className="font-semibold">{label}</span>
        {moving && job.eta !== null && (
          <span className="text-soft">{formatDuration(job.eta)} left</span>
        )}
      </p>
    </div>
  );
}

/** One download. In the history, saving is an icon and the date is shown. */
export function JobRow({ job, history = false }: { job: Job; history?: boolean }) {
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const active = isActive(job);
  const error = actionError ?? job.error;
  const canRetry = ["failed", "cancelled", "expired"].includes(job.status);

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setActionError(null);
    try {
      await action();
    } catch (reason) {
      setActionError((reason as Error).message);
    } finally {
      setBusy(false);
      setConfirming(false);
    }
  };

  const remove = () => {
    // Only ask when there is a file to lose.
    if (job.status === "completed" && !confirming) setConfirming(true);
    else void run(() => api.deleteJob(job.id));
  };

  return (
    <li>
      <div className="flex flex-wrap items-center justify-end gap-x-3 gap-y-2 sm:gap-x-4">
        <Thumbnail src={job.thumbnail} className="w-16 rounded-md sm:w-24 sm:rounded-lg" />
        <div className="min-w-0 flex-1 basis-32">
          <h2 className="line-clamp-2 leading-snug font-semibold break-words">
            <a href={job.url} target="_blank" rel="noreferrer" className="hover:underline">
              {job.title ?? job.url}
            </a>
          </h2>
          <p className="mt-0.5 text-sm tabular-nums text-soft">{details(job, history)}</p>
        </div>
        <div className="flex shrink-0 items-center">
          {confirming ? (
            <div className="flex gap-2">
              <button
                type="button"
                autoFocus
                disabled={busy}
                onClick={() => setConfirming(false)}
                className={button.quiet}
              >
                Keep
              </button>
              <button type="button" disabled={busy} onClick={remove} className={button.danger}>
                Delete file
              </button>
            </div>
          ) : active ? (
            <IconButton
              icon="close"
              label="Cancel"
              disabled={busy}
              onClick={() => void run(() => api.cancelJob(job.id))}
            />
          ) : (
            <>
              {job.status === "completed" && (
                <a
                  href={api.fileUrl(job.id)}
                  download
                  aria-label={history ? "Save file" : undefined}
                  title={history ? "Save file" : undefined}
                  className={history ? `${button.icon} text-ink` : button.solid}
                >
                  {history ? <Icon name="save" /> : "Save file"}
                </a>
              )}
              {canRetry && (
                <IconButton
                  icon="again"
                  label={job.status === "expired" ? "Download again" : "Try again"}
                  disabled={busy}
                  onClick={() => void run(() => api.retryJob(job.id))}
                />
              )}
              {(history || canRetry) && (
                <IconButton icon="trash" label="Delete" disabled={busy} onClick={remove} />
              )}
            </>
          )}
        </div>
      </div>
      {error && (
        <p
          role={actionError ? "alert" : undefined}
          className="mt-2 text-sm text-bad sm:mt-1 sm:pl-28"
        >
          {error}
        </p>
      )}
      {active && <Progress job={job} />}
    </li>
  );
}
