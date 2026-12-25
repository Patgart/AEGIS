// SPDX-License-Identifier: AGPL-3.0-only
// Minimal same-origin router for a fixed set of top-level sections, on the History API.
// A routing library is deferred until nested or data-loading routes are needed (ADR-004).
import {
  type AnchorHTMLAttributes,
  type MouseEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";

import { RouterContext, useRouter } from "./routerContext";
import { normalisePath } from "./routes";


export function Router({ children }: { children: ReactNode }) {
  const [path, setPath] = useState(() => normalisePath(window.location.pathname));

  useEffect(() => {
    const onPopState = () => {
      setPath(normalisePath(window.location.pathname));
    };
    window.addEventListener("popstate", onPopState);
    return () => {
      window.removeEventListener("popstate", onPopState);
    };
  }, []);

  const navigate = useCallback((next: string) => {
    const target = normalisePath(next);
    if (target !== normalisePath(window.location.pathname)) {
      window.history.pushState(null, "", target);
    }
    setPath(target);
  }, []);

  const value = useMemo(() => ({ path, navigate }), [path, navigate]);
  return <RouterContext value={value}>{children}</RouterContext>;
}

type LinkProps = Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href"> & { to: string };

/** An ordinary link that navigates in place. Modified clicks keep browser behaviour. */
export function Link({ to, onClick, ...rest }: LinkProps) {
  const { path, navigate } = useRouter();
  const handleClick = (event: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(event);
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    ) {
      return;
    }
    event.preventDefault();
    navigate(to);
  };
  const current = normalisePath(to) === path;
  return (
    <a href={to} aria-current={current ? "page" : undefined} onClick={handleClick} {...rest} />
  );
}
