
"use client";

import { useSyncExternalStore } from "react";

const MOBILE_BREAKPOINT = 768;
const MOBILE_QUERY = `(max-width: ${MOBILE_BREAKPOINT - 1}px)`;

/**
 * Subscribe to viewport breakpoint changes.
 *
 * MediaQueryList is the external browser store.
 * useSyncExternalStore keeps React synchronized with it.
 */
function subscribe(onStoreChange: () => void): () => void {
  const mediaQuery = window.matchMedia(MOBILE_QUERY);

  mediaQuery.addEventListener("change", onStoreChange);

  return () => {
    mediaQuery.removeEventListener("change", onStoreChange);
  };
}

/**
 * Read the current client-side viewport state.
 */
function getSnapshot(): boolean {
  return window.matchMedia(MOBILE_QUERY).matches;
}

/**
 * Return a stable server snapshot to avoid hydration mismatch.
 * React updates to the actual viewport state after hydration.
 */
function getServerSnapshot(): boolean {
  return false;
}

export function useIsMobile(): boolean {
  return useSyncExternalStore(
    subscribe,
    getSnapshot,
    getServerSnapshot
  );
}
