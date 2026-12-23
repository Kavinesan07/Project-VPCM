import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as apiModule from "../api";
import { ApiError } from "../api";
import { useAuth } from "../context/useAuth";
import Admin from "../pages/Admin";
import Approvals from "../pages/Approvals";
import InvitationsQuotations from "../pages/InvitationsQuotations";
import PurchaseOrders from "../pages/PurchaseOrders";
import Requirements from "../pages/Requirements";
import VendorOnboarding from "../pages/VendorOnboarding";

vi.mock("../context/useAuth", () => ({
  useAuth: vi.fn(),
}));

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    apiRequest: vi.fn(),
    downloadDocumentFile: vi.fn(),
    downloadQuotationFile: vi.fn(),
  };
});

describe("VPCM Phase 1 Module Pages", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.confirm = vi.fn(() => true);
  });

  it("displays masked bank account and handles 409 STALE_VERSION on VendorOnboarding", async () => {
    const user = userEvent.setup();
    useAuth.mockReturnValue({
      user: { id: 10, email: "vendor@gmail.com", role: "VENDOR" },
      logout: vi.fn(),
    });

    const mockVendor = {
      id: 1,
      legal_name: "Owl Supply Co",
      status: "DRAFT",
      version: 2,
      organization_type: "PRIVATE_LIMITED",
      registration_number: "RC-123456",
      tax_id: "TX123456789",
      address_line: "123 Market St",
      city: "Austin",
      contact_name: "Alex",
      business_email: "owl@gmail.com",
      phone: "+15551234567",
      bank_name: "First Bank",
      bank_account_number: "****6789",
      declaration_accepted: true,
      documents: [],
    };

    apiModule.apiRequest.mockImplementation((path, options) => {
      if (path === "/vendors/me" && (!options || options.method === "GET")) {
        return Promise.resolve(mockVendor);
      }
      if (path === "/vendors/me" && options?.method === "PATCH") {
        return Promise.reject(
          new ApiError(
            409,
            "STALE_VERSION",
            "Record was modified by another user."
          )
        );
      }
      return Promise.resolve({});
    });

    render(
      <MemoryRouter>
        <VendorOnboarding />
      </MemoryRouter>
    );

    expect(await screen.findByText("(****6789)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Save Draft" }));

    expect(
      await screen.findByText(
        "Profile was changed by someone else. Reload to get the latest version."
      )
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload Now" })).toBeInTheDocument();
  });

  it("updates live evaluation criteria weight indicator in Requirements create mode", async () => {
    const user = userEvent.setup();
    useAuth.mockReturnValue({
      user: { id: 5, email: "officer@gmail.com", role: "PROCUREMENT_OFFICER" },
      logout: vi.fn(),
    });

    apiModule.apiRequest.mockImplementation((path) => {
      if (path.startsWith("/categories")) {
        return Promise.resolve([{ id: 1, name: "IT Hardware", is_active: true }]);
      }
      if (path.startsWith("/requirements")) {
        return Promise.resolve({ items: [] });
      }
      return Promise.resolve({});
    });

    render(
      <MemoryRouter>
        <Requirements />
      </MemoryRouter>
    );

    expect(await screen.findByText("No requirements yet.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "+ New Requirement" }));

    const badge = await screen.findByText(/Total Weight: 100 \/ 100/i);
    expect(badge).toHaveClass("bg-success");

    const weightInputs = screen.getAllByRole("spinbutton").filter((el) => el.value === "60");
    expect(weightInputs.length).toBeGreaterThanOrEqual(1);
    await user.clear(weightInputs[0]);
    await user.type(weightInputs[0], "50");

    const updatedBadge = screen.getByText(/Total Weight: 90 \/ 100/i);
    expect(updatedBadge).toHaveClass("bg-warning");
  });

  it("shows countdown timer and locks submitted quotation fields in InvitationsQuotations", async () => {
    const user = userEvent.setup();
    useAuth.mockReturnValue({
      user: { id: 10, email: "vendor@gmail.com", role: "VENDOR" },
      logout: vi.fn(),
    });

    const futureDeadline = new Date(Date.now() + 2 * 24 * 3600 * 1000 + 3600 * 1000).toISOString();

    apiModule.apiRequest.mockImplementation((path) => {
      if (path === "/invitations") {
        return Promise.resolve([
          {
            invitation_id: 7,
            requirement_id: 3,
            requirement_title: "Cloud Workstations",
            quantity: 10,
            unit_of_measure: "PCS",
            currency: "USD",
            delivery_location: "HQ",
            delivery_target: "2027-01-15",
            quotation_deadline: futureDeadline,
            quotation_id: 99,
            quotation_status: "SUBMITTED",
          },
        ]);
      }
      if (path === "/quotations/99") {
        return Promise.resolve({
          id: 99,
          status: "SUBMITTED",
          unit_price: "1500.00",
          quantity: 10,
          lead_time_days: 14,
          valid_until: "2027-02-01",
          technical_response: "Enterprise 3-year warranty included.",
          submitted_at: "2026-12-10T10:00:00Z",
          supporting_original_filename: "spec.pdf",
        });
      }
      return Promise.resolve({});
    });

    render(
      <MemoryRouter>
        <InvitationsQuotations />
      </MemoryRouter>
    );

    const invBtn = await screen.findByRole("button", { name: /Cloud Workstations/i });
    expect(invBtn).toHaveTextContent(/\d+d \d+h left/);

    await user.click(invBtn);
    expect(await screen.findByText(/Quotation is locked\./i)).toBeInTheDocument();
    expect(screen.getByDisplayValue("1500.00")).toBeDisabled();
  });

  it("enforces APPROVER confirmation and shows PROCUREMENT_OFFICER PO issuance", async () => {
    const user = userEvent.setup();
    useAuth.mockReturnValue({
      user: {
        id: 21,
        email: "approver@gmail.com",
        role: "APPROVER",
        approval_limit: "100000.00",
      },
      logout: vi.fn(),
    });

    const pendingPurchase = {
      id: 12,
      requirement_id: 3,
      requirement_title: "Server Rack",
      vendor_name: "Owl Supply Co",
      quotation_id: 99,
      currency: "USD",
      amount: "25000.00",
      status: "PENDING_APPROVAL",
      approvals_received: 0,
      required_approvals: 1,
      approvals: [],
    };

    apiModule.apiRequest.mockImplementation((path, options) => {
      if (path.startsWith("/purchases?")) {
        return Promise.resolve({ items: [pendingPurchase] });
      }
      if (path === "/purchases/12/approve" && options?.method === "POST") {
        return Promise.resolve({ ...pendingPurchase, status: "APPROVED", approvals_received: 1 });
      }
      return Promise.resolve({});
    });

    const { rerender } = render(
      <MemoryRouter>
        <Approvals />
      </MemoryRouter>
    );

    expect(
      await screen.findByRole("heading", { name: "Approval Queue" })
    ).toBeInTheDocument();
    expect((await screen.findAllByText(/USD 25,000\.00/)).length).toBeGreaterThanOrEqual(1);

    await user.type(
      screen.getByPlaceholderText(/Enter justification/i),
      "Budget verified and compliant with Q4 procurement target."
    );
    await user.click(screen.getByRole("button", { name: "Approve Purchase" }));

    expect(window.confirm).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(apiModule.apiRequest).toHaveBeenCalledWith(
        "/purchases/12/approve",
        expect.objectContaining({ method: "POST" })
      );
    });

    // Switch role to PROCUREMENT_OFFICER viewing an APPROVED purchase
    useAuth.mockReturnValue({
      user: { id: 5, email: "officer@gmail.com", role: "PROCUREMENT_OFFICER" },
      logout: vi.fn(),
    });
    apiModule.apiRequest.mockResolvedValue({
      items: [{ ...pendingPurchase, status: "APPROVED", approvals_received: 1 }],
    });

    rerender(
      <MemoryRouter key="officer-view">
        <Approvals />
      </MemoryRouter>
    );

    expect(
      await screen.findByRole("button", { name: "Issue Purchase Order" })
    ).toBeInTheDocument();
  });

  it("renders PurchaseOrders empty state and populated 2-decimal PO detail", async () => {
    useAuth.mockReturnValue({
      user: { id: 5, email: "officer@gmail.com", role: "PROCUREMENT_OFFICER" },
      logout: vi.fn(),
    });

    apiModule.apiRequest.mockResolvedValueOnce({ items: [] });

    const { rerender } = render(
      <MemoryRouter>
        <PurchaseOrders />
      </MemoryRouter>
    );

    expect(await screen.findByText("No purchase orders issued yet.")).toBeInTheDocument();

    apiModule.apiRequest.mockResolvedValueOnce({
      items: [
        {
          id: 4,
          po_number: "PO-2026-000001",
          requirement_id: 3,
          requirement_title: "Cloud Workstations",
          vendor_id: 1,
          vendor_name: "Owl Supply Co",
          currency: "USD",
          unit_price: "1500.00",
          quantity: 10,
          total_amount: "15000.00",
          delivery_location: "Austin HQ",
          delivery_target: "2027-01-15",
          issued_at: "2026-12-15T12:00:00Z",
          notes: "Standard dock delivery",
        },
      ],
    });

    rerender(
      <MemoryRouter key="po-populated">
        <PurchaseOrders />
      </MemoryRouter>
    );

    expect(await screen.findAllByText("PO-2026-000001")).not.toHaveLength(0);
    expect(screen.getAllByText(/USD 15,000\.00/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Standard dock delivery")).toBeInTheDocument();
  });

  it("switches between Users, Categories, and Audit Logs tabs in Admin", async () => {
    const user = userEvent.setup();
    useAuth.mockReturnValue({
      user: { id: 1, email: "admin@gmail.com", role: "ADMIN" },
      logout: vi.fn(),
    });

    apiModule.apiRequest.mockImplementation((path) => {
      if (path.startsWith("/admin/users")) {
        return Promise.resolve({
          items: [
            {
              id: 1,
              email: "admin@gmail.com",
              full_name: "System Admin",
              role: "ADMIN",
              is_active: true,
            },
            {
              id: 2,
              email: "kaka@gmail.com",
              full_name: "Kaka",
              role: "VENDOR",
              is_active: true,
            },
          ],
        });
      }
      if (path.startsWith("/categories")) {
        return Promise.resolve([{ id: 1, name: "IT Hardware", is_active: true }]);
      }
      if (path.startsWith("/audit-logs")) {
        return Promise.resolve({
          items: [
            {
              id: 101,
              created_at: "2026-12-15T10:00:00Z",
              action: "VENDOR_APPROVED",
              entity_type: "VENDOR",
              entity_id: 1,
              actor_id: 2,
              details: { note: "Verified" },
            },
          ],
          total: 1,
        });
      }
      return Promise.resolve({});
    });

    render(
      <MemoryRouter>
        <Admin />
      </MemoryRouter>
    );

    expect(await screen.findByText("System Admin")).toBeInTheDocument();
    expect(screen.queryByText("Create Internal User")).not.toBeInTheDocument();

    await user.selectOptions(
      screen.getByLabelText("Role for kaka@gmail.com"),
      "PROCUREMENT_OFFICER"
    );
    const changeRoleButtons = screen.getAllByRole("button", { name: "Change Role" });
    await user.click(changeRoleButtons[1]);
    expect(apiModule.apiRequest).toHaveBeenCalledWith("/admin/users/2", {
      method: "PATCH",
      body: JSON.stringify({ role: "PROCUREMENT_OFFICER" }),
    });

    await user.click(screen.getByRole("button", { name: "Categories" }));
    expect(await screen.findByText("IT Hardware")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Audit Logs" }));
    expect(await screen.findByText("VENDOR_APPROVED")).toBeInTheDocument();
  });
});
