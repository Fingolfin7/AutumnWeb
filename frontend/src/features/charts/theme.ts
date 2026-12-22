/* Chart colours are the page's tokens (styles/theme.css), read as the browser
   resolves them, so day and night both reach the canvas. The fallbacks are the
   day values, for tests and a canvas drawn before the stylesheet applies. */
const FALLBACK = {
  "--ink": "#12261f",
  "--ink-2": "#34493f",
  "--muted": "#5a6d64",
  "--on-flood": "#ffffff",
  "--slab-solid": "#ffffff",
  "--hairline": "#dbe5df",
  "--hairline-2": "#b9c9c1",
  "--raised-2": "#e2ebe6",
  "--brand": "#1d6a4c",
  "--gold": "#ffc933",
};
export type Token = keyof typeof FALLBACK;
export const FONT = '"Encode Sans", "Segoe UI", sans-serif';

/* The eight .hue-N colours, then a deeper and a paler run of the same ones. */
const HUES = ["#cf3040", "#1e86a8", "#c98600", "#7a56c9", "#4f8f2f", "#d2498f", "#c95a14", "#3f66cc"];

const read = new Map<string, string>();
/** Forget what was read: the page changed between day and night. */
export const resetTokens = () => read.clear();

function resolve(key: string, className: string, value: string, fallback: string): string {
  const known = read.get(key);
  if (known) return known;
  let color = "";
  if (typeof document !== "undefined" && document.body) {
    const probe = document.createElement("i");
    probe.className = className;
    probe.style.color = `var(${value})`;
    document.body.append(probe);
    color = getComputedStyle(probe).color;
    probe.remove();
  }
  const rgb = /^rgba?\((\d+), (\d+), (\d+)/.exec(color);
  const hex = rgb ? `#${rgb.slice(1, 4).map((part) => Number(part).toString(16).padStart(2, "0")).join("")}` : fallback;
  read.set(key, hex);
  return hex;
}

export const token = (name: Token): string => resolve(name, "", name, FALLBACK[name]);
const hue = (index: number) => resolve(`hue-${index}`, `hue-${index}`, "--p", HUES[index]!);

const mix = (color: string, towards: number, amount: number) =>
  `#${[1, 3, 5].map((at) => Math.round(parseInt(color.slice(at, at + 2), 16) * (1 - amount) + towards * amount).toString(16).padStart(2, "0")).join("")}`;
/** The nth series to wear a hue: itself, then paler, then deeper. */
const shade = (color: string, repeat: number) => (repeat % 3 === 0 ? color : repeat % 3 === 1 ? mix(color, 255, 0.42) : mix(color, 0, 0.38));

let hueOf: (name: string) => number | undefined = () => undefined;
/** Tells the charts which colour each project already has in the app. */
export function setProjectHues(lookup: typeof hueOf) {
  hueOf = lookup;
}

/* One colour per series. A project keeps the colour it has everywhere else;
   when two in one chart share a hue the smaller one takes another shade of it. */
export function seriesColors(names: string[]): string[] {
  const worn = new Map<number, number>();
  return names.map((name, index) => {
    const at = hueOf(name) ?? index % HUES.length;
    const repeat = worn.get(at) ?? 0;
    worn.set(at, repeat + 1);
    return shade(hue(at), repeat);
  });
}
