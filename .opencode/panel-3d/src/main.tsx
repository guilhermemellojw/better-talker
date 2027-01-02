import React from "react";
import { createRoot } from "react-dom/client";
import { Honeycomb } from "./Honeycomb";

const rootEl = document.getElementById("bt-3d-root");
if (rootEl) {
  const scene = (window as unknown as { __BT_SCENE__?: unknown }).__BT_SCENE__ ?? {
    paused: false,
    seats: [],
  };
  createRoot(rootEl).render(<Honeycomb scene={scene as never} />);
}
