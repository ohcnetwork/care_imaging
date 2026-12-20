import type { Context } from "react";

declare global {
  interface Window {
    CARE_API_URL?: string;
    AuthUserContext?: Context<{
      user?: { id?: string; username?: string };
    } | null>;
  }
}

export class ImagingAPIError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
    super(detail);
  }
}

export function responseErrorMessage(value: unknown, status: number): string {
  if (typeof value === "string") return value.slice(0, 500);
  if (Array.isArray(value))
    return value
      .map((item) => responseErrorMessage(item, status))
      .slice(0, 3)
      .join("; ");
  if (value && typeof value === "object") {
    const result = value as Record<string, unknown>;
    if (typeof result.detail === "string") return result.detail.slice(0, 500);
    if (typeof result.msg === "string") return result.msg.slice(0, 500);
    if (result.errors) return responseErrorMessage(result.errors, status);
    const fields = Object.entries(result).filter(
      ([, messages]) =>
        Array.isArray(messages) &&
        messages.every((message) => typeof message === "string"),
    );
    if (fields.length)
      return fields
        .slice(0, 3)
        .map(
          ([field, messages]) =>
            `${field}: ${(messages as string[]).join("; ")}`,
        )
        .join("; ")
        .slice(0, 500);
  }
  return `CARE request failed (${status})`;
}

export function trustedAPIURL(
  path: string,
  base: string,
  origin: string,
): string {
  if (!path.startsWith("/api/care_imaging/") && !path.startsWith("/api/v1/")) {
    throw new Error("Unsupported CARE API path");
  }
  if (path.includes("\\") || path.includes("..") || path.startsWith("//"))
    throw new Error("Invalid CARE API path");
  const trusted = new URL(base || origin, origin);
  const url = new URL(path, trusted);
  if (url.origin !== trusted.origin || url.username || url.password)
    throw new Error("Invalid CARE API origin");
  return url.href;
}

export function safeViewerPath(path: string, origin: string): string {
  const url = new URL(path, origin);
  const allowedMount =
    /^\/imaging-viewer\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/viewer$/.test(
      url.pathname,
    );
  if (
    !path.startsWith("/imaging-viewer/") ||
    !allowedMount ||
    url.origin !== origin ||
    url.username ||
    url.password ||
    url.hash ||
    path.includes("\\")
  ) {
    throw new Error(
      "Viewer launch must use the authorized same-origin gateway",
    );
  }
  return url.pathname + url.search;
}

export async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const url = trustedAPIURL(
    path,
    window.CARE_API_URL ?? "",
    window.location.origin,
  );
  const headers = new Headers({ Accept: "application/json" });
  // Match the inspected CARE host authentication contract. Never forward to a viewer/archive origin.
  const token = window.localStorage.getItem("care_access_token");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const isForm = options.body instanceof FormData;
  if (options.body !== undefined && !isForm)
    headers.set("Content-Type", "application/json");
  const response = await fetch(url, {
    method: options.method ?? "GET",
    headers,
    credentials: "include",
    signal: options.signal,
    body:
      options.body === undefined
        ? undefined
        : isForm
          ? (options.body as FormData)
          : JSON.stringify(options.body),
    cache: "no-store",
    redirect: "error",
  });
  const result =
    response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const detail = responseErrorMessage(result, response.status);
    throw new ImagingAPIError(response.status, detail);
  }
  return result as T;
}

export const imagingPath = (path: string) => `/api/care_imaging/${path}`;
export const segment = (value: string) => encodeURIComponent(value);
export const reportRoot = (patient: string) =>
  `/api/v1/patient/${segment(patient)}/diagnostic_report/`;

export async function revokeViewerSession(id: string): Promise<void> {
  await request(imagingPath(`viewer-sessions/${segment(id)}/revoke/`), {
    method: "POST",
    body: {},
  });
  // A detached tab can still display already-decoded pixels after revocation.
  try {
    if (typeof window.BroadcastChannel !== "function") return;
    const channel = new window.BroadcastChannel(`care-imaging-end-${id}`);
    try {
      channel.postMessage("end");
    } finally {
      channel.close();
    }
  } catch {
    // Browser restrictions must not turn a successful server revoke into an error.
  }
}
