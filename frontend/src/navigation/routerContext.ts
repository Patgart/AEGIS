// SPDX-License-Identifier: AGPL-3.0-only
import { createContext, useContext } from "react";

export interface RouterState {
  path: string;
  navigate: (path: string) => void;
}

export const RouterContext = createContext<RouterState | null>(null);

export function useRouter(): RouterState {
  const state = useContext(RouterContext);
  if (!state) throw new Error("useRouter must be used inside <Router>");
  return state;
}
