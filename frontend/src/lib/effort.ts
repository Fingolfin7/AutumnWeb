/* How a reasoning-effort value reads wherever one is chosen (Insights,
   the weekly recap, Luna's timer suggestions in Profile). */
export function effortLabel(effort: string): string {
  if (effort === "xhigh") return "Extra high";
  return effort.charAt(0).toUpperCase() + effort.slice(1);
}
