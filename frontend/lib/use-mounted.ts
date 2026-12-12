import { useSyncExternalStore } from "react";

const subscribe = () => () => {};

/**
 * false during server rendering and hydration, true in the browser afterwards.
 *
 * Use it for UI that depends on browser-only state (e.g. the theme from
 * next-themes) to avoid hydration mismatches. It replaces the
 * `useState(false)` + `useEffect(() => setMounted(true))` pattern without an
 * extra render triggered from an effect.
 */
export function useMounted(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => true, // browser
    () => false, // server + hydration
  );
}
