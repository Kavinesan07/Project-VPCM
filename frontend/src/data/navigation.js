export const rolePages = {
  VENDOR: [
    { label: "Dashboard", path: "/dashboard", icon: "speedometer2" },
    { label: "Onboarding Profile", path: "/vendor/onboarding", icon: "building-check" },
    { label: "Invitations & Quotes", path: "/invitations", icon: "envelope-paper" },
    { label: "Purchase Orders", path: "/purchase-orders", icon: "receipt" },
  ],
  VERIFICATION_OFFICER: [
    { label: "Dashboard", path: "/dashboard", icon: "speedometer2" },
    { label: "Verification Queue", path: "/verification", icon: "shield-check" },
    { label: "Vendor Directory", path: "/vendors", icon: "people" },
  ],
  PROCUREMENT_OFFICER: [
    { label: "Dashboard", path: "/dashboard", icon: "speedometer2" },
    { label: "Requirements", path: "/requirements", icon: "clipboard-data" },
    { label: "Approvals & Issue PO", path: "/approvals", icon: "check2-square" },
    { label: "Vendor Directory", path: "/vendors", icon: "people" },
    { label: "Purchase Orders", path: "/purchase-orders", icon: "receipt" },
  ],
  APPROVER: [
    { label: "Dashboard", path: "/dashboard", icon: "speedometer2" },
    { label: "Approval Queue", path: "/approvals", icon: "check2-square" },
    { label: "Purchase Orders", path: "/purchase-orders", icon: "receipt" },
  ],
  ADMIN: [
    { label: "Dashboard", path: "/dashboard", icon: "speedometer2" },
    { label: "Vendor Directory", path: "/vendors", icon: "people" },
    { label: "Approvals", path: "/approvals", icon: "check2-square" },
    { label: "Purchase Orders", path: "/purchase-orders", icon: "receipt" },
    { label: "Admin & Audit", path: "/admin", icon: "gear" },
  ],
};
