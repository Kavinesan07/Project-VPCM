import React from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/useAuth";
import { rolePages } from "../data/navigation";
import BrandLogo from "./BrandLogo";

export default function Footer({ variant = "app" }) {
  const { user } = useAuth();
  const links = user ? (rolePages[user.role] || rolePages.VENDOR).slice(0, 4) : [];

  const isPublic = variant === "public";

  return (
    <footer
      className={
        isPublic
          ? "vpcm-footer border-top py-3 mt-auto"
          : "vpcm-footer surface-card border-start-0 border-end-0 border-bottom-0 px-4 py-3 mt-auto"
      }
      style={
        isPublic
          ? { borderColor: "rgba(255, 255, 255, 0.08)" }
          : undefined
      }
    >
      <div
        className={`${
          isPublic ? "container " : ""
        }d-flex flex-wrap align-items-center justify-content-between gap-3 small text-secondary`}
      >
        <div className="d-flex align-items-center gap-3">
          <BrandLogo
            showText
            iconSize={18}
            textClassName="fs-6"
            badgeClassName="flex-shrink-0"
          />
          <span className="d-none d-sm-inline">
            Vendor Onboarding &amp; Procurement Portal
          </span>
        </div>

        <nav aria-label="Footer navigation" className="d-flex flex-wrap align-items-center gap-3">
          {user ? (
            links.map((item) => (
              <Link
                key={item.path}
                to={item.path}
                className="text-secondary text-decoration-none"
              >
                {item.label}
              </Link>
            ))
          ) : (
            <>
              <Link to="/login" className="text-secondary text-decoration-none">
                Sign In
              </Link>
              <Link to="/register" className="text-secondary text-decoration-none">
                Vendor Sign-Up
              </Link>
            </>
          )}
        </nav>

        <div className="d-flex align-items-center gap-2">
          <span
            className="badge rounded-pill"
            style={{
              background: "rgba(255, 152, 47, 0.14)",
              color: "#ff982f",
              border: "1px solid rgba(255, 152, 47, 0.3)",
            }}
          >
             VPCM         · Core
          </span>
          <span>© 2026 VPCM. All rights reserved.</span>
        </div>
      </div>
    </footer>
  );
}
