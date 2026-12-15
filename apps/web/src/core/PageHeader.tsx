import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Icon } from "./Icon";

/**
 * Page title with its actions (buttons, tabs, toggles) on the right.
 * Every page uses this so actions sit in the same place with the same spacing.
 * On phones the actions wrap onto their own line under the title.
 */
export function PageHeader({ title, children, className = "" }: { title: ReactNode; children?: ReactNode; className?: string }) {
  return (
    <header className={`page-head ${className}`}>
      <h1>{title}</h1>
      {children && <div className="page-actions">{children}</div>}
    </header>
  );
}

/** A real button (not a bare link) that opens a module's settings. */
export function SettingsButton({ to, label = "Settings" }: { to: string; label?: string }) {
  return (
    <Link to={to} className="button-link">
      <Icon name="settings" size={18} /> {label}
    </Link>
  );
}
