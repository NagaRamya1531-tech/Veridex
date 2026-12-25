type Job = {
  id: string;
  status: string;
  stage: string;
  error: string | null;
  retry: boolean;
};
type Version = {
  id: string;
  ordinal: number;
  status: string;
  active: boolean;
  jobs: Job[];
};
export type RecordInfo = {
  id: string;
  title: string;
  corpus_id: string;
  write: boolean;
  owner: boolean;
  versions: Version[];
};
export type Workspace = {
  corpora: { id: string; name: string; upload: boolean }[];
  documents: RecordInfo[];
};
export type Result = {
  status: string;
  text: string;
  sources: { id: string; title: string; locator: string }[];
};
export type Preview = { title: string; locator: string; text: string };

export function failure(status: number) {
  if (status === 401) return "Invalid or expired access token. Sign in again.";
  if (status === 403 || status === 404)
    return "Access denied or resource unavailable.";
  if (status === 422 || status === 415)
    return "Check the submitted information and file format.";
  if (status === 413) return "Request or file too large.";
  if (status === 429) return "Too many requests. Wait a minute and try again.";
  if (status === 409) return "The record changed. Refresh before trying again.";
  return "Request failed. Check your connection and try again.";
}

export async function request<T>(
  token: string,
  path: string,
  data?: unknown,
): Promise<T> {
  const response = await fetch("/v1/" + path, {
    method: data === undefined ? "GET" : "POST",
    headers: {
      Authorization: "Bearer " + token,
      ...(data === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: JSON.stringify(data),
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(path === "demo/ask" ? 90000 : 30000),
  });
  if (!response.ok) throw response.status;
  return response.status === 204 ? (undefined as T) : response.json();
}

export function upload(
  token: string,
  data: FormData,
  documentId: string | undefined,
  key: string,
  progress: (n: number) => void,
) {
  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(
      "POST",
      documentId
        ? "/v1/documents/" + encodeURIComponent(documentId) + "/versions"
        : "/v1/documents",
    );
    xhr.setRequestHeader("Authorization", "Bearer " + token);
    xhr.setRequestHeader("Idempotency-Key", key);
    if (location.pathname === "/demo")
      xhr.setRequestHeader("X-Demo-Synthetic", "confirmed");
    xhr.timeout = 120000;
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) progress(Math.floor((100 * e.loaded) / e.total));
    };
    xhr.onerror = xhr.ontimeout = xhr.onabort = () => reject(0);
    xhr.onload = () => (xhr.status === 202 ? resolve() : reject(xhr.status));
    xhr.send(data);
  });
}
