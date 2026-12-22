import { lazy, Suspense } from "react";
import { useLocation } from "react-router-dom";
import { useMe } from "./core/hooks";
import { RealtimeProvider } from "./core/realtime";
import { Shell } from "./core/Shell";
import { useTheme } from "./core/theme";
import { AuthGate } from "./pages/AuthPages";
import { isTvPath } from "./tv/routes";

// The TV interface has its own layout and styles; it is loaded separately from the dashboard.
const TvRoot = lazy(() => import("./tv/TvRoot"));

export function App() {
  const { pathname } = useLocation();
  if (isTvPath(pathname)) return <Suspense fallback={null}><TvRoot /></Suspense>;
  return <Dashboard />;
}

function Dashboard() {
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
