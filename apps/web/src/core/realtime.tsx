import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";

export type Connection = "connecting" | "online" | "offline";

export interface ServerEvent {
  id: string;
  type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

type Listener = (event: ServerEvent) => void;

interface RealtimeValue {
  connection: Connection;
  lastContact: Date | null;
  subscribe: (listener: Listener) => () => void;
}

const RealtimeContext = createContext<RealtimeValue>({
  connection: "connecting",
  lastContact: null,
  subscribe: () => () => {},
});

/** Keeps one WebSocket open to the RV server and refreshes cached data when events arrive. */
export function RealtimeProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [connection, setConnection] = useState<Connection>("connecting");
  const [lastContact, setLastContact] = useState<Date | null>(null);
  const listeners = useRef(new Set<Listener>());

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/api/ws`);
      ws.onopen = () => {
        retry = 0;
        setConnection("online");
        setLastContact(new Date());
        // Anything may have changed while we were away.
        queryClient.invalidateQueries();
      };
      ws.onmessage = (msg) => {
        setLastContact(new Date());
        const data = JSON.parse(msg.data);
        if (data.kind === "ping") ws?.send("pong");
        if (data.kind !== "event") return;
        const event = data.event as ServerEvent;
        if (event.type.startsWith("module.")) queryClient.invalidateQueries({ queryKey: ["modules"] });
        if (event.type === "user.updated") {
          queryClient.invalidateQueries({ queryKey: ["users"] });
          queryClient.invalidateQueries({ queryKey: ["me"] });
        }
        listeners.current.forEach((l) => l(event));
      };
      ws.onclose = (e) => {
        if (closed) return;
        setConnection("offline");
        if (e.code === 4401) queryClient.invalidateQueries({ queryKey: ["me"] });
        retry = Math.min(retry + 1, 6);
        timer = setTimeout(connect, 1000 * 2 ** (retry - 1));
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, [queryClient]);

  const subscribe = useCallback((listener: Listener) => {
    listeners.current.add(listener);
    return () => {
      listeners.current.delete(listener);
    };
  }, []);

  return <RealtimeContext.Provider value={{ connection, lastContact, subscribe }}>{children}</RealtimeContext.Provider>;
}

export const useRealtime = () => useContext(RealtimeContext);
