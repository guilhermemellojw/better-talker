import { Canvas } from "@react-three/fiber";
import { OrbitControls, PerspectiveCamera } from "@react-three/drei";
import { useMemo } from "react";
import { deriveCells, hexPosition, shouldUse3D } from "./officeEngine";

interface SceneSeat {
  id: string;
  state?: string;
  mission_id?: string;
  role_label?: string;
  stale_unknown?: boolean;
  stale_seconds?: number;
}

interface ScenePayload {
  paused?: boolean;
  seats?: SceneSeat[];
}

export function Honeycomb({ scene }: { scene: ScenePayload }) {
  const cells = useMemo(() => deriveCells(scene), [scene]);
  if (!shouldUse3D()) {
    return (
      <div className="bt-3d-fallback" role="region" aria-label="Visão em lista">
        <p>WebGL indisponível ou movimento reduzido — usando visão em lista.</p>
        <ul>
          {cells.map((c) => (
            <li key={c.id}>
              {c.label} · {c.role} · {c.state}
              {c.stale_unknown ? ` · sem sinal há ${c.stale_seconds}s` : ""}
            </li>
          ))}
        </ul>
      </div>
    );
  }
  return (
    <div className="bt-3d-root" style={{ width: "100%", height: 420 }}>
      <Canvas frameloop="demand" dpr={[1, 1.5]} camera={{ position: [8, 8, 8], fov: 45 }}>
        <ambientLight intensity={0.6} />
        <directionalLight position={[5, 10, 5]} intensity={0.8} />
        <group>
          {cells.map((cell, i) => {
            const [x, , z] = hexPosition(i);
            const color =
              cell.state === "paused"
                ? "#334155"
                : cell.state === "stale"
                ? "#f59e0b"
                : cell.state === "limited"
                ? "#fbbf24"
                : cell.state === "working" || cell.state === "dispatching"
                ? "#4ade80"
                : "#94a3b8";
            return (
              <mesh key={cell.id} position={[x, 0, z]}>
                <boxGeometry args={[1, 0.6, 1]} />
                <meshStandardMaterial color={color} />
              </mesh>
            );
          })}
        </group>
        <OrbitControls enablePan={false} />
      </Canvas>
    </div>
  );
}
