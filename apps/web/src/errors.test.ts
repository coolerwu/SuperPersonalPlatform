import { describe, expect, it } from "vitest";

import { ApiError } from "./api";
import { describeApiError } from "./errors";

describe("describeApiError", () => {
  it("keeps the login-expired wording as a fallback for stray 401s", () => {
    expect(describeApiError(new ApiError(401, "authentication required"))).toBe(
      "登录已过期：请重新登录。",
    );
  });
});
