import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Login } from "./components/Login";

describe("Login notice", () => {
  it("shows the expiry notice as plain text above the token field", () => {
    render(<Login onLogin={() => undefined} notice="登录已过期，请重新登录" />);
    const notice = screen.getByText("登录已过期，请重新登录");
    expect(notice.className).toBe("login-notice");
  });

  it("renders no notice box without a notice", () => {
    const { container } = render(<Login onLogin={() => undefined} />);
    expect(container.querySelector(".login-notice")).toBeNull();
  });
});
