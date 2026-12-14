import { describe, expect, it } from "vitest";

import { safeNextPath } from "./components/Login";

describe("safeNextPath", () => {
  it("accepts same-site relative paths and keeps the query string", () => {
    expect(safeNextPath("?next=%2Foauth%2Fauthorize%3Fclient_id%3Dx")).toBe(
      "/oauth/authorize?client_id=x",
    );
  });

  it("rejects protocol-relative, absolute and backslash paths", () => {
    expect(safeNextPath("?next=%2F%2Fevil.example")).toBe("");
    expect(safeNextPath("?next=https%3A%2F%2Fevil.example")).toBe("");
    expect(safeNextPath("?next=%5Cwindows")).toBe("");
    expect(safeNextPath("")).toBe("");
  });
});
