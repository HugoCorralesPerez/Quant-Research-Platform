import { useQuery } from "@tanstack/react-query";
import type { Dataset, LibraryStrategy, Reference, SavedStrategy } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly kind: string,
  ) {
    super(message);
  }
}

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body !== undefined && !form ? { "Content-Type": "application/json" } : undefined,
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The server is not answering. Start it with “qrp serve” and try again.", 0, "Network");
  }
  if (response.status === 204) return undefined as T;
  const data = (await response.json().catch(() => null)) as { detail?: string; kind?: string } | null;
  if (!response.ok)
    throw new ApiError(
      data?.detail ?? `The server answered ${response.status}.`,
      response.status,
      data?.kind ?? "Error",
    );
  return data as T;
}

export const api = {
  get: <T>(path: string) => send<T>("GET", path),
  post: <T>(path: string, body: unknown = {}) => send<T>("POST", path, body),
  put: <T>(path: string, body: unknown) => send<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => send<T>("PATCH", path, body),
  delete: (path: string) => send<undefined>("DELETE", path),
};

export const useDatasets = () =>
  useQuery({ queryKey: ["datasets"], queryFn: () => api.get<Dataset[]>("/datasets") });
export const useReference = () =>
  useQuery({ queryKey: ["reference"], queryFn: () => api.get<Reference>("/reference"), staleTime: Infinity });
export const useLibrary = () =>
  useQuery({
    queryKey: ["library"],
    queryFn: () => api.get<LibraryStrategy[]>("/strategies/library"),
    staleTime: Infinity,
  });
export const useSavedStrategies = () =>
  useQuery({ queryKey: ["strategies"], queryFn: () => api.get<SavedStrategy[]>("/strategies") });
