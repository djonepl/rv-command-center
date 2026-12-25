import { describe, expect, it } from "vitest";
import { parseRecipients, resultText } from "./data";

describe("email reports", () => {
  it("reads addresses however they are separated, without duplicates", () => {
    expect(parseRecipients(" a@x.com\nb@x.com, c@x.com;a@x.com ")).toEqual(["a@x.com", "b@x.com", "c@x.com"]);
    expect(parseRecipients(" \n")).toEqual([]);
  });
  it("never says sent when it was not", () => {
    const base = { recipients: ["a@x.com"], last_error: "no internet" };
    expect(resultText({ ...base, status: "sent" })).toContain("Sent to a@x.com");
    expect(resultText({ ...base, status: "queued" })).toBe("Not sent yet, it will be tried again: no internet");
    expect(resultText({ ...base, status: "failed" })).toBe("Not sent: no internet");
  });
});
