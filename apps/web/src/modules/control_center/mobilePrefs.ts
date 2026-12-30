import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, patch } from "../../core/api";

/** Choices for the phone's dashboard, per person. Apart from the dashboard layout, which other screens use too. */
export interface MobilePrefs { favorite_lights: string[]; hidden_layers: string[] }

const KEY = ["cc", "mobile"];

export const useMobilePrefs = (enabled = true) =>
  useQuery<MobilePrefs>({ queryKey: KEY, queryFn: () => api("/api/control-center/mobile"), enabled });

/** Save a part of the choices. The screen shows it right away, and goes back if the server refuses. */
export function useSaveMobilePrefs(onError?: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    scope: { id: "mobile-prefs" }, // one after the other, so quick taps can't overtake each other
    mutationFn: (v: Partial<MobilePrefs>) => patch<MobilePrefs>("/api/control-center/mobile", v),
    onMutate: async (v) => {
      await qc.cancelQueries({ queryKey: KEY });
      qc.setQueryData<MobilePrefs>(KEY, (old) => ({ favorite_lights: [], hidden_layers: [], ...old, ...v }));
    },
    onError: (err) => { onError?.(errorMessage(err)); void qc.invalidateQueries({ queryKey: KEY }); },
  });
}
