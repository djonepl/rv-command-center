import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { passing, RouteWeatherLines, RouteWeatherPanel } from "./RouteWeather";
import type { RouteReport, RouteWeather } from "./types";

const report: RouteReport = {
  stay_id: "s", name: "West Camp", on: "2027-03-10", travel_day: true, on_road: false, leave: "2027-03-10T17:00:00+00:00", arrive: "2027-03-10T21:47:00+00:00",
  basis: "check_out", tz: "America/Chicago", built_at: new Date().toISOString(), old: false, for_rv: true, height_in: 161, distance_km: 385, drive_seconds: 15400,
  alerts_checked: true, summary: "239 miles to West Camp.", level: 0, hazards: [], gaps: [],
  points: [{ latitude: 30, longitude: -98, km: 0, name: "Start", at: "2027-03-10T17:00:00+00:00", timezone: "America/Chicago", wind_side: "side", flags: [], weather: null }],
};
const data = (over: Partial<RouteReport> = {}, rest: Partial<RouteWeather> = {}): RouteWeather => ({
  state: "ready", trip: { stay_id: "s", name: "West Camp", on: "2027-03-10", travel_day: true, on_road: false }, error: null, report: { ...report, ...over }, ...rest,
});

function show(v: RouteWeather, canEdit = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  qc.setQueryData(["trips", "route-weather"], v);
  return render(<QueryClientProvider client={qc}><MemoryRouter><RouteWeatherPanel units="imperial" canEdit={canEdit} /><RouteWeatherLines /></MemoryRouter></QueryClientProvider>);
}
afterEach(cleanup);

describe("Route weather", () => {
  it("never calls a quiet or incomplete forecast safe", () => {
    const { container } = show(data({ gaps: ["There is no forecast for 1 of 1 places on the way."] }));
    expect(container.textContent).toContain("Nothing stands out in the part of the forecast there is.");
    expect(container.textContent).toContain("Parts of the forecast are missing.");
    expect(container.textContent).toContain("13'5\"");
    expect(container.textContent!.toLowerCase()).not.toContain("safe");
  });
  it("says when the route is not meant for the RV and when the report is old", () => {
    show(data({ for_rv: false, old: true }));
    expect(screen.getByText(/Don't follow it with the RV/)).toBeTruthy();
    expect(screen.getByText(/forecast may have changed/)).toBeTruthy();
  });
  it("lets only adults change the leaving time", () => {
    show(data(), false);
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("stays away without a trip, and off the dashboard before the travel day", () => {
    expect(show(data({}, { state: "none", trip: null, report: null })).container.textContent).toBe("");
    cleanup();
    const v = data({}, { trip: { stay_id: "s", name: "West Camp", on: "2027-03-10", travel_day: false, on_road: false } });
    expect(show(v).container.querySelector(".trv-route-lines")).toBeNull();
  });
  it("names the time zone once it changes", () => {
    expect(passing({ at: "2027-03-10T17:00:00+00:00", timezone: "America/Chicago" }, "America/Chicago")).toBe("11:00 AM");
    expect(passing({ at: "2027-03-10T17:00:00+00:00", timezone: "America/Denver" }, "America/Chicago")).toBe("10:00 AM MST");
  });
});
