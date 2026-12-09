import { useEffect, useState } from "react";

export type Theme = "dark" | "light" | "system";

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem("rvcc-theme") as Theme) || "system");
  useEffect(() => {
    localStorage.setItem("rvcc-theme", theme);
    const resolved =
      theme === "system" ? (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark") : theme;
    document.documentElement.dataset.theme = resolved;
  }, [theme]);
  return [theme, setTheme] as const;
}
