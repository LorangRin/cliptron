import type { Job, ServerConfig } from "./api";
import { formatBytes, formatHours } from "./format";
import { JobRow } from "./JobRow";

export function HistoryPage({ jobs, config }: { jobs: Job[]; config: ServerConfig | null }) {
  const used = jobs.reduce(
    (sum, job) => sum + (job.status === "completed" ? (job.size ?? 0) : 0),
    0,
  );

  return (
    <div className="mx-auto w-full max-w-180 pt-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h1 className="text-2xl font-bold tracking-tight">History</h1>
        {config && (
          <p className="text-sm tabular-nums text-soft">
            {used > 0 && `${formatBytes(used)} used. `}
            {config.retention_hours > 0
              ? `Files are removed after ${formatHours(config.retention_hours)}.`
              : "Files stay until you delete them."}
          </p>
        )}
      </div>
      {jobs.length > 0 ? (
        <ul className="mt-10 space-y-7">
          {jobs.map((job) => (
            <JobRow key={job.id} job={job} history />
          ))}
        </ul>
      ) : (
        <p className="mt-24 text-center text-soft">
          Nothing here yet.{" "}
          <a href="#/" className="text-ink underline underline-offset-4">
            Download a video
          </a>
        </p>
      )}
    </div>
  );
}
