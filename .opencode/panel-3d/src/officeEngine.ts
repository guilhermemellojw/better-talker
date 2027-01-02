export type CellState =
  | "dispatching"
  | "working"
  | "limited"
  | "stale"
  | "paused"
  | "idle"
  | "completed";

export interface SceneSeat {
  id: string;
  state?: string;
  mission_id?: string;
  agent?: string;
  role_label?: string;
  model?: unknown;
  stale_unknown?: boolean;
  stale_seconds?: number;
  mission_state?: string;
  dispatched_at?: string;
  updated_at?: string;
}

export interface ScenePayload {
  paused?: boolean;
  seats?: SceneSeat[];
  workers?: number;
}

export interface Cell {
  id: string;
  label: string;
  role: string;
  mission: string;
  state: CellState;
  stale_unknown: boolean;
  stale_seconds: number;
  lighting: "on" | "dim" | "warn" | "locked" | "off";
  delegation_from: string | null;
  queued_count: number;
}

const HEX = (i: number): [number, number] => {
  if (i === 0) return [0, 0];
  let ring = 1;
  let count = 1;
  while (count + 6 * ring <= i) {
    count += 6 * ring;
    ring += 1;
  }
  const idx = i - count;
  const side = Math.floor(idx / ring);
  const pos = idx % ring;
  const dirs: [number, number][] = [
    [1, 0],
    [0, 1],
    [-1, 1],
    [-1, 0],
    [0, -1],
    [1, -1],
  ];
  const [dx, dy] = dirs[side];
  // axial coords
  let q = dx * ring + (side > 0 ? 0 : 0);
  let r = dy * ring;
  // adjust along side
  const sideDirs: [number, number][] = [
    [0, 1],
    [-1, 1],
    [-1, 0],
    [0, -1],
    [1, -1],
    [1, 0],
  ];
  const [sx, sy] = sideDirs[side];
  q += sx * pos;
  r += sy * pos;
  return [q, r];
};

export function deriveCells(scene: ScenePayload): Cell[] {
  const paused = !!scene.paused;
  const seats = Array.isArray(scene.seats) ? scene.seats : [];
  const cells: Cell[] = [];
  // Coordination cell at center
  cells.push({
    id: "coordination",
    label: "Coordenação",
    role: "Coordenador",
    mission: "",
    state: paused ? "paused" : "idle",
    stale_unknown: false,
    stale_seconds: 0,
    lighting: paused ? "off" : "on",
    delegation_from: null,
    queued_count: 0,
  });
  seats.forEach((seat, i) => {
    const id = seat.id || `worker-${i + 1}`;
    const rawState = String(seat.state || "idle").toLowerCase();
    let state: CellState = "idle";
    if (paused) state = "paused";
    else if (seat.stale_unknown) state = "stale";
    else if (rawState === "dispatching") state = "dispatching";
    else if (rawState === "working") state = "working";
    else if (rawState === "limited") state = "limited";
    else if (rawState === "completed") state = "completed";
    const lighting =
      state === "paused"
        ? "off"
        : state === "limited" || state === "stale"
        ? "warn"
        : state === "working" || state === "dispatching"
        ? "on"
        : "dim";
    cells.push({
      id,
      label: id,
      role: seat.role_label || "Sem papel",
      mission: seat.mission_id || "",
      state,
      stale_unknown: !!seat.stale_unknown,
      stale_seconds: Number(seat.stale_seconds || 0),
      lighting,
      delegation_from: null,
      queued_count: 0,
    });
  });
  return cells;
}

export function hexPosition(index: number): [number, number, number] {
  const [q, r] = HEX(index);
  const size = 1.6;
  const x = size * (3 / 2) * q;
  const z = size * (Math.sqrt(3) / 2 * q + Math.sqrt(3) * r);
  return [x, 0, z];
}

export function shouldUse3D(): boolean {
  if (typeof window === "undefined") return false;
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)
    return false;
  const canvas = document.createElement("canvas");
  const gl =
    canvas.getContext("webgl2") || canvas.getContext("webgl");
  return !!gl;
}
