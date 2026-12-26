import { useEffect, useState } from "react";
import type { Job } from "./api";

type Message =
  | { type: "snapshot"; jobs: Job[] }
  | { type: "job"; job: Job }
  | { type: "deleted"; id: string };

export interface JobsState {
  jobs: Job[];
  loaded: boolean;
  connected: boolean;
}

function apply(jobs: Job[], message: Message): Job[] {
  switch (message.type) {
    case "snapshot":
      return message.jobs;
    case "deleted":
      return jobs.filter((job) => job.id !== message.id);
    case "job": {
      const others = jobs.filter((job) => job.id !== message.job.id);
      return [message.job, ...others].sort((a, b) => b.created_at - a.created_at);
    }
  }
}

/** Keeps the job list in sync with the server through Server-Sent Events. */
export function useJobs(): JobsState {
  const [state, setState] = useState<JobsState>({ jobs: [], loaded: false, connected: true });

  useEffect(() => {
    let source: EventSource;
    let timer: number | undefined;

    const connect = () => {
      source = new EventSource("/api/events");
      source.onmessage = (event) => {
        const message = JSON.parse(event.data) as Message;
        setState((old) => ({
          jobs: apply(old.jobs, message),
          loaded: true,
          connected: true,
        }));
      };
      source.onerror = () => {
        setState((old) => ({ ...old, connected: false }));
        // Browsers give up after an HTTP error, such as a proxy's 502 during a restart.
        if (source.readyState === EventSource.CLOSED) {
          timer = window.setTimeout(connect, 3000);
        }
      };
    };

    connect();
    return () => {
      window.clearTimeout(timer);
      source.close();
    };
  }, []);

  return state;
}
