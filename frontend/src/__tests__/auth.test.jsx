import React from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api";
import BrandLogo, { OwlSilhouetteIcon } from "../components/BrandLogo";
import Footer from "../components/Footer";
import ProtectedRoute from "../components/ProtectedRoute";
import { useAuth } from "../context/useAuth";
import Login from "../pages/Login";
import Register from "../pages/Register";

vi.mock("../context/useAuth", () => ({
  useAuth: vi.fn(),
}));

function LoginStateEcho() {
  const location = useLocation();
  return (
    <div>
      Login Destination — scroll={String(Boolean(location.state?.scrollToLogin))}
    </div>
  );
}

describe("Branding, Footer & Auth Flows", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAuth.mockReturnValue({
      user: null,
      loading: false,
      login: vi.fn(),
      registerVendor: vi.fn(),
      logout: vi.fn(),
    });
  });

  it("renders the owl silhouette SVG brand logo and VPCM wordmark", () => {
    const { container } = render(
      <BrandLogo showText subtitle="Phase 1 · Core" iconSize={22} />
    );

    expect(screen.getByText("VPCM")).toBeInTheDocument();
    expect(screen.getByText("Phase 1 · Core")).toBeInTheDocument();
    const svg = container.querySelector("svg");
    expect(svg).toBeInTheDocument();
    expect(svg.querySelectorAll("circle").length).toBeGreaterThanOrEqual(6);
  });

  it("renders standalone OwlSilhouetteIcon cleanly", () => {
    const { container } = render(<OwlSilhouetteIcon size={28} />);
    const svg = container.querySelector("svg");
    expect(svg).toHaveAttribute("width", "28");
    expect(svg).toHaveAttribute("height", "28");
  });

  it("renders public auth links in Footer when signed out and role links when signed in", () => {
    const { rerender } = render(
      <MemoryRouter>
        <Footer variant="public" />
      </MemoryRouter>
    );

    expect(screen.getByRole("link", { name: "Sign In" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Vendor Sign-Up" })).toHaveAttribute(
      "href",
      "/register"
    );
    expect(screen.getByText(/© 2026 VPCM/i)).toBeInTheDocument();

    useAuth.mockReturnValue({
      user: { id: 5, email: "officer@gmail.com", role: "PROCUREMENT_OFFICER" },
      logout: vi.fn(),
    });

    rerender(
      <MemoryRouter>
        <Footer />
      </MemoryRouter>
    );

    expect(screen.getByRole("link", { name: "Dashboard" })).toHaveAttribute("href", "/dashboard");
    expect(screen.getByRole("link", { name: "Requirements" })).toHaveAttribute(
      "href",
      "/requirements"
    );
  });

  it("redirects unauthenticated users from ProtectedRoute to /login with scrollToLogin state", () => {
    render(
      <MemoryRouter initialEntries={["/requirements"]}>
        <Routes>
          <Route
            path="/requirements"
            element={
              <ProtectedRoute allowedRoles={["PROCUREMENT_OFFICER"]}>
                <div>Secret Page</div>
              </ProtectedRoute>
            }
          />
          <Route path="/login" element={<LoginStateEcho />} />
        </Routes>
      </MemoryRouter>
    );

    expect(screen.queryByText("Secret Page")).not.toBeInTheDocument();
    expect(screen.getByText("Login Destination — scroll=true")).toBeInTheDocument();
  });

  it("renders ProtectedRoute children for authorized user role", () => {
    useAuth.mockReturnValue({
      user: { id: 2, email: "vendor@gmail.com", role: "VENDOR" },
      loading: false,
    });

    render(
      <MemoryRouter initialEntries={["/vendor/onboarding"]}>
        <Routes>
          <Route
            path="/vendor/onboarding"
            element={
              <ProtectedRoute allowedRoles={["VENDOR"]}>
                <div>Vendor Onboarding Content</div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByText("Vendor Onboarding Content")).toBeInTheDocument();
  });

  it("scrolls to login section on Welcome hero CTA and surfaces invalid credential error", async () => {
    const user = userEvent.setup();
    const loginMock = vi
      .fn()
      .mockRejectedValue(new ApiError(401, "INVALID_CREDENTIALS", "Invalid email or password."));

    useAuth.mockReturnValue({
      user: null,
      loading: false,
      login: loginMock,
    });

    const scrollSpy = vi.fn();
    Element.prototype.scrollIntoView = scrollSpy;

    render(
      <MemoryRouter>
        <Login />
      </MemoryRouter>
    );

    await user.click(screen.getByRole("button", { name: /Welcome/i }));
    expect(scrollSpy).toHaveBeenCalled();
    const emailInput = screen.getByLabelText(/Email Address/i);
    await vi.waitFor(() => {
      expect(document.activeElement).toBe(emailInput);
    });

    await user.type(emailInput, "bad@gmail.com");
    await user.type(screen.getByLabelText(/^Password$/i), "WrongPass123!");
    await user.click(screen.getByRole("button", { name: /Sign In/i }));

    expect(loginMock).toHaveBeenCalledWith("bad@gmail.com", "WrongPass123!");
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
  });

  it("blocks Register submission with mismatch message when confirmPassword differs", async () => {
    const user = userEvent.setup();
    const registerMock = vi.fn();
    useAuth.mockReturnValue({
      user: null,
      loading: false,
      registerVendor: registerMock,
    });

    render(
      <MemoryRouter>
        <Register />
      </MemoryRouter>
    );

    await user.type(screen.getByLabelText(/Company Legal Name/i), "Owl Logistics Ltd");
    await user.type(screen.getByLabelText(/Email Address/i), "owl@gmail.com");
    await user.type(screen.getByLabelText(/^Password$/i), "Password123!");
    await user.type(screen.getByLabelText(/^Confirm Password$/i), "Different123!");
    await user.click(screen.getByRole("button", { name: /Create Vendor Account/i }));

    expect(registerMock).not.toHaveBeenCalled();
    expect(screen.getByText("Passwords do not match.")).toBeInTheDocument();
  });
});
