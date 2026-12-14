import { useScene } from "./data";
import type { Scene } from "./types";

/** Scene buttons. A scene only switches the lights it lists. */
export function SceneBar({ scenes, onMessage, disabled = false }: { scenes: Scene[]; onMessage: (m: string | null) => void; disabled?: boolean }) {
  const run = useScene(onMessage);
  if (scenes.length === 0) return null;
  return (
    <div className="chips cp-scenes" role="group" aria-label="Lighting scenes">
      {scenes.map((s) => (
        <button key={s.key} type="button" disabled={disabled || run.isPending} title={`${s.actions.length} light${s.actions.length === 1 ? "" : "s"}`}
          onClick={() => { onMessage(null); run.mutate(s.key); }}>{s.name}</button>
      ))}
    </div>
  );
}
