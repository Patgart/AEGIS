import { useEffect, useEffectEvent, useState } from "react";
import { errorMessage } from "../../services/api/phase1";
import type { Page } from "../../services/api/phase1";
import type { ApiResult } from "../../services/api/client";

type PageState<T> = {
  items: T[] | null;
  cursor: string | null;
  loading: boolean;
  error?: string;
};

type LoadPage<T> = (cursor?: string) => Promise<ApiResult<Page<T>>>;

async function getPage<T extends { id: string }>(
  load: LoadPage<T>,
  signal: AbortSignal,
  expired: () => void,
  update: (apply: (state: PageState<T>) => PageState<T>) => void,
  cursor?: string,
  ignore?: () => boolean,
) {
  const result = await load(cursor);
  if (signal.aborted || ignore?.()) return;
  if (!result.ok && result.kind === "http" && result.status === 401) {
    expired();
    return;
  }
  update((current) => {
    if (!result.ok) return { ...current, loading: false, error: errorMessage(result) };
    const items = cursor ? [...(current.items ?? []), ...result.data.items] : result.data.items;
    return { items: [...new Map(items.map((item) => [item.id, item])).values()], cursor: result.data.cursor, loading: false };
  });
}

export function useApiPage<T extends { id: string }>(load: LoadPage<T>, signal: AbortSignal, onExpired: () => void) {
  const [state, update] = useState<PageState<T>>({ items: null, cursor: null, loading: true });
  const notifyExpired = useEffectEvent(onExpired);

  useEffect(() => {
    let ignore = false;
    void getPage(load, signal, notifyExpired, update, undefined, () => ignore);
    return () => { ignore = true; };
  }, [load, signal]);

  function fetchPage(cursor?: string) {
    update((current) => ({ ...current, loading: true, error: undefined }));
    return getPage(load, signal, onExpired, update, cursor);
  }

  function put(item: T) {
    update((current) => {
      const items = current.items ?? [];
      return {
        ...current,
        items: items.some((value) => value.id === item.id)
          ? items.map((value) => value.id === item.id ? item : value)
          : [...items, item],
      };
    });
  }

  return {
    ...state,
    fetchPage,
    put,
    remove: (id: string) => update((current) => ({ ...current, items: current.items?.filter((item) => item.id !== id) ?? null })),
  };
}
