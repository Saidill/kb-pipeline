"use client";

import { useEffect, useState } from "react";

import { fetchJson } from "./api";

interface State<T> {
  url: string | null;
  data?: T;
  error?: string;
  updatedAt?: number;
}

export interface ApiResult<T> {
  data?: T;
  error?: string;
  loading: boolean;
  updatedAt?: number;
}

/**
 * Fetch `url`; when `liveMs` is set, refetch on that interval while the tab is visible.
 *
 * Data is only returned for the current URL: after switching role, the previous role's
 * data is never shown, even for a moment.
 */
export function useApi<T>(url: string | null, liveMs?: number, adminToken?: string): ApiResult<T> {
  const [state, setState] = useState<State<T>>({ url: null });

  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    const load = () =>
      fetchJson<T>(
        url,
        controller.signal,
        adminToken ? { headers: { "X-Admin-Token": adminToken } } : {},
      ).then(
        (data) => setState({ url, data, updatedAt: Date.now() }),
        (error: unknown) => {
          if (controller.signal.aborted) return;
          const message = error instanceof Error ? error.message : String(error);
          // Keep the last good data on a failed refresh; show the error beside it.
          setState((previous) =>
            previous.url === url ? { ...previous, error: message } : { url, error: message },
          );
        },
      );
    load();
    const timer = liveMs
      ? setInterval(() => {
          if (document.visibilityState === "visible") load();
        }, liveMs)
      : undefined;
    return () => {
      controller.abort();
      if (timer) clearInterval(timer);
    };
  }, [url, liveMs, adminToken]);

  const current = state.url === url;
  return {
    data: current ? state.data : undefined,
    error: current ? state.error : undefined,
    loading: Boolean(url) && !current,
    updatedAt: current ? state.updatedAt : undefined,
  };
}
