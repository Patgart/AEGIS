import { useEffect, useState } from "react";
import { errorMessage } from "../../services/api/phase1";
import type { Failure, Page } from "../../services/api/phase1";
import type { ApiResult } from "../../services/api/client";

type PageState<T> = {
  items: T[] | null;
  cursor: string | null;
  loading: boolean;
  error?: string;
};

type LoadPage<T> = (cursor?: string, initial?: boolean) => Promise<ApiResult<Page<T>>>;

async function getPage<T extends { id: string }>(
  load: LoadPage<T>,
  signal: AbortSignal,
  update: (apply: (state: PageState<T>) => PageState<T>) => void,
  { cursor, initial, ignore, describe = errorMessage }: {
    cursor?: string; initial?: boolean; ignore?: () => boolean; describe?: (failure: Failure) => string;
  } = {},
) {
  const result = await load(cursor, initial);
  if (signal.aborted || ignore?.()) return;
  update((current) => {
    if (!result.ok) return { ...current, loading: false, error: describe(result) };
    const items = cursor ? [...(current.items ?? []), ...result.data.items] : result.data.items;
    return { items: [...new Map(items.map((item) => [item.id, item])).values()], cursor: result.data.cursor, loading: false };
  });
}

export function useApiPage<T extends { id: string }>(
  load: LoadPage<T>,
  signal: AbortSignal,
  describe: (failure: Failure) => string = errorMessage,
) {
  const [state, update] = useState<PageState<T>>({ items: null, cursor: null, loading: true });

  useEffect(() => {
    let ignore = false;
    update((current) => ({ ...current, loading: true, error: undefined }));
    void getPage(load, signal, update, { initial: true, ignore: () => ignore, describe });
    return () => { ignore = true; };
  }, [load, signal, describe]);

  function fetchPage(cursor?: string) {
    update((current) => ({ ...current, loading: true, error: undefined }));
    return getPage(load, signal, update, { cursor, describe });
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
