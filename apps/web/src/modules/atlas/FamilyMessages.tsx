import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { post } from "../../core/api";
import { useModules } from "../../core/hooks";
import { resultText } from "../announcements/data";
import type { Delivery } from "../announcements/types";
import { useAtlasAction, useFamilyMessages } from "./data";

/** "Dinner is ready" and the like with one tap, for everybody or for some, in Atlas's words. */
export function FamilyMessages({ destinations, onMessage }: { destinations: string[]; onMessage: (m: string | null) => void }) {
  const on = useModules().data?.find((m) => m.id === "atlas")?.enabled ?? false;
  const d = useFamilyMessages(on).data;
  const qc = useQueryClient();
  const [people, setPeople] = useState<string[]>([]);
  const send = useAtlasAction((message: string) => post<{ deliveries: Delivery[] }>("/api/atlas/family-messages", { message, people, destinations }), onMessage, (r) => {
    onMessage(resultText(r.deliveries));
    qc.invalidateQueries({ queryKey: ["announcements"] });
  });
  if (!on || !d?.can_send) return null;
  return (
    <div className="at-family-messages">
      <div className="row">{d.messages.map((m) => <button key={m.id} type="button" disabled={send.isPending} onClick={() => send.mutate(m.id)}>{m.label}</button>)}</div>
      {d.people.length > 0 && (
        <div className="row small">
          <span className="muted">For</span>
          {d.people.map((p) => <label key={p.id} className="check"><input type="checkbox" checked={people.includes(p.id)}
            onChange={(e) => setPeople(e.target.checked ? [...people, p.id] : people.filter((x) => x !== p.id))} /> {p.name}</label>)}
          <span className="muted">{people.length ? "" : "Everybody."}</span>
        </div>
      )}
    </div>
  );
}
