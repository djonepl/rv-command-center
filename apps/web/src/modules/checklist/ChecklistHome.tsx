import { NavLink, Route, Routes } from "react-router-dom";
import { useChecklistLiveSync } from "./data";
import { CycleDetailPage, HistoryPage } from "./HistoryPage";
import { TemplateEditor } from "./TemplateEditor";
import { TemplatesPage } from "./TemplatesPage";
import { TodayPage } from "./TodayPage";
import { PageHeader } from "../../core/PageHeader";

export function ChecklistHome() {
  useChecklistLiveSync();
  return (
    <section>
      <PageHeader title="Checklist">
        <nav className="tabs" aria-label="Checklist sections">
          <NavLink to="/checklist" end>Today</NavLink>
          <NavLink to="/checklist/templates">Templates</NavLink>
          <NavLink to="/checklist/history">History</NavLink>
        </nav>
      </PageHeader>
      <Routes>
        <Route index element={<TodayPage />} />
        <Route path="templates" element={<TemplatesPage />} />
        <Route path="templates/:id" element={<TemplateEditor />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="history/:id" element={<CycleDetailPage />} />
      </Routes>
    </section>
  );
}
