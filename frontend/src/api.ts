export type Status =
  | "queued"
  | "downloading"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled"
  | "expired";

export interface Job {
  id: string;
  url: string;
  quality: string;
  status: Status;
  title: string | null;
  thumbnail: string | null;
  duration: number | null;
  percent: number;
  downloaded: number;
  total: number | null;
  speed: number | null;
  eta: number | null;
  filename: string | null;
  size: number | null;
  error: string | null;
  created_at: number;
  finished_at: number | null;
}

export interface Quality {
  id: string;
  kind: "video" | "audio";
  label: string;
  container: string;
  codec: string | null;
  fps: number | null;
  size: number | null;
}

export interface VideoInfo {
  url: string;
  title: string;
  thumbnail: string | null;
  duration: number | null;
  uploader: string | null;
  site: string | null;
  qualities: Quality[];
}

export interface ServerConfig {
  version: string;
  ytdlp_version: string;
  max_quality: number;
  retention_hours: number;
  allowed_sites: string[];
  site_names: string[];
  cookies: boolean;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("Cannot reach Cliptron. Check that the container is running.");
  }
  if (!response.ok) {
    const detail: unknown = await response
      .json()
      .then((data) => data.detail)
      .catch(() => null);
    throw new Error(
      typeof detail === "string" ? detail : `The server returned an error (${response.status}).`,
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export const api = {
  config: () => request<ServerConfig>("GET", "/api/config"),
  info: (url: string) => request<VideoInfo>("POST", "/api/info", { url }),
  createJob: (url: string, quality: string) =>
    request<Job>("POST", "/api/jobs", { url, quality }),
  cancelJob: (id: string) => request<Job>("POST", `/api/jobs/${id}/cancel`),
  retryJob: (id: string) => request<Job>("POST", `/api/jobs/${id}/retry`),
  deleteJob: (id: string) => request<void>("DELETE", `/api/jobs/${id}`),
  fileUrl: (id: string) => `/api/jobs/${id}/file`,
};
