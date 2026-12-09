import { useMe } from "./core/hooks";
import { RealtimeProvider } from "./core/realtime";
import { Shell } from "./core/Shell";
import { useTheme } from "./core/theme";
import { AuthGate } from "./pages/AuthPages";

export function App() {
  const [theme, setTheme] = useTheme();
  const me = useMe();
  if (me.isLoading) return <div className="center muted">Connecting to the RV server…</div>;
  if (me.isError) return <div className="center notice">The RV server is unreachable. Check that you are on the RV network.</div>;
  if (!me.data) return <AuthGate />;
  return (
    <RealtimeProvider>
      <Shell user={me.data} theme={theme} setTheme={setTheme} />
    </RealtimeProvider>
  );
}
