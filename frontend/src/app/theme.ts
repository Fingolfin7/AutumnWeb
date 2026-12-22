import { useSyncExternalStore } from "react";

/* Day, night or whatever the device is set to. A device setting, not an
   account one: the phone in bed and the desk by the window differ. spa.html
   applies it before the first paint. */
export type Theme = "auto" | "light" | "dark";
const KEY = "autumn.theme";
const listeners = new Set<() => void>();

const read = (): Theme => {
  try {
    const value = localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : "auto";
  } catch {
    return "auto";
  }
};

export function setTheme(theme: Theme) {
  try {
    if (theme === "auto") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, theme);
  } catch {
    /* Private mode: it lasts for this page. */
  }
  if (theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  listeners.forEach((listener) => listener());
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
export const useTheme = () => useSyncExternalStore(subscribe, read);

const night = () => window.matchMedia("(prefers-color-scheme: dark)");
const subscribeNight = (listener: () => void) => {
  const query = night();
  query.addEventListener("change", listener);
  const stop = subscribe(listener);
  return () => {
    query.removeEventListener("change", listener);
    stop();
  };
};
/** True while the page is drawn in its night colours. */
export const useIsNight = () => useSyncExternalStore(subscribeNight, () => (read() === "auto" ? night().matches : read() === "dark"));

const WIDE = "(min-width: 1000px)";
const subscribeWide = (listener: () => void) => {
  const query = window.matchMedia(WIDE);
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
};
/** Room for the "now" column beside the page. */
export const useWide = () => useSyncExternalStore(subscribeWide, () => window.matchMedia(WIDE).matches);
