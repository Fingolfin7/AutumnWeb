import { fmtHours, withAlpha } from "./data";
import { paletteColor, token } from "./theme";
import type { AnyConfig, Hierarchy } from "./payloads";

/* The server sends All -> context -> project -> subproject, only what has
   time; the treemap groups by project, then subproject, so the context level
   is skipped. */

interface TreemapLeaf {
  name: string;
  project: string;
  /** Hours. */
  value: number;
}

export function flattenHierarchy(data: Hierarchy): { leaves: TreemapLeaf[]; colors: Record<string, string> } {
  const leaves: TreemapLeaf[] = [];
  const colors: Record<string, string> = {};
  /* Biggest project first, so each wears the colour it has on every kind. */
  const projects = data.children.flatMap((context) => context.children).sort((a, b) => b.total_time - a.total_time);
  projects.forEach((project, index) => {
    colors[project.name] = paletteColor(index);
    const parts = project.children.length ? project.children : [project];
    for (const part of parts) leaves.push({ name: part.name, project: project.name, value: part.total_time / 60 });
  });
  return { leaves, colors };
}

/* What the plugin hands a callback for a project's frame or a subproject's
   tile: only a tile has a name, and both keep the leaves they were built from. */
interface TreemapRaw {
  /** Hours. */
  v: number;
  _data: { name?: string; children: TreemapLeaf[] };
}
interface TreemapContext {
  type: string;
  raw: TreemapRaw;
}

const projectOf = (raw: TreemapRaw) => raw._data.children[0]!.project;

export function treemapConfig(data: Hierarchy): AnyConfig | null {
  const { leaves, colors } = flattenHierarchy(data);
  if (!leaves.length) return null;

  /* Projects are quiet tinted frames with their name as a caption; their
     subprojects are solid tiles in the project's colour, with dark labels
     (light text on these mid-tone fills is hard to read). */
  return {
    type: "treemap",
    data: {
      datasets: [
        {
          tree: leaves,
          key: "value",
          groups: ["project", "name"],
          spacing: 2,
          borderWidth: 0,
          borderRadius: 4,
          backgroundColor(context: TreemapContext) {
            if (context.type !== "data") return "transparent";
            const color = colors[projectOf(context.raw)]!;
            return context.raw._data.name ? color : withAlpha(color, 0.22);
          },
          captions: { display: true, align: "left", color: token("--ink"), font: { size: 12, weight: "600" }, padding: 4 },
          labels: {
            display: true,
            align: "left",
            position: "top",
            overflow: "hidden",
            formatter: ({ raw }: TreemapContext) => (raw._data.name ? [raw._data.name, fmtHours(raw.v)] : ""),
            color: token("--ink-invert"),
            font: [{ size: 12, weight: "600" }, { size: 11 }],
          },
        },
      ],
    },
    options: {
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            title: (items: TreemapContext[]) => projectOf(items[0]!.raw),
            label: ({ raw }: TreemapContext) => `${raw._data.name ?? projectOf(raw)}: ${fmtHours(raw.v)}`,
          },
        },
      },
    },
  };
}
