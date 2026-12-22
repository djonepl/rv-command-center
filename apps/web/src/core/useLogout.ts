import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { post } from "./api";

/** Signs out and returns to the sign-in screen (at `to`, so a TV stays on /tv). */
export function useLogout(to = "/") {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return async () => {
    await post("/api/auth/logout").catch(() => undefined);
    // Setting "me" to null is what switches the app to the sign-in screen. (Clearing the
    // cache alone left the old user on screen, because nothing asked for "me" again.)
    qc.setQueryData(["me"], null);
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
    navigate(to, { replace: true });
  };
}
