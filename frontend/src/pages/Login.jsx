import React, { useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "../api";
import { useAuth } from "../context/useAuth";

export default function Login() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const heroSectionRef = useRef(null);
  const loginSectionRef = useRef(null);
  const emailInputRef = useRef(null);

  const [formData, setFormData] = useState({ email: "", password: "" });
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const notice = location.state?.notice;

  const scrollToLogin = () => {
    loginSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    setTimeout(() => {
      emailInputRef.current?.focus({ preventScroll: true });
    }, 450);
  };

  const scrollToHero = () => {
    heroSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  useEffect(() => {
    if (location.state?.scrollToLogin) {
      scrollToLogin();
    }
  }, [location.state]);

  if (user) {
    return <Navigate to="/dashboard" replace />;
  }

  const handleChange = (e) => {
    setError("");
    setFormData((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  const handleLogin = async (e) => {
    e.preventDefault();
    setError("");

    if (!formData.email.trim() || !formData.password.trim()) {
      setError("Please enter your email and password.");
      return;
    }

    setLoading(true);
    try {
      await login(formData.email.trim().toLowerCase(), formData.password);
      const destination = location.state?.from?.pathname || "/dashboard";
      navigate(destination, { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to reach server. Please try again.");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      {/* FULL-SCREEN HERO SECTION */}
      <section
        ref={heroSectionRef}
        className="hero-section min-vh-100 text-white d-flex flex-column justify-content-between p-4 p-lg-5"
      >
        {/* Top Brand */}
        <div className="container position-relative z-1">
          <div className="d-flex align-items-center gap-3">
            <div className="brand-icon rounded-3 d-grid align-items-center justify-content-center fs-5 shadow-sm">
              <i className="bi bi-buildings-fill"></i>
            </div>
            <span className="brand-text fs-3 fw-bold">VPCM</span>
          </div>
        </div>

        {/* Hero Content: Left (Info) + Right (Animated Welcome Button) */}
        <div className="container my-auto py-5 position-relative z-1">
          <div className="row align-items-center g-5">
            {/* LEFT SIDE */}
            <div className="col-lg-6 login-left">
              <span className="badge rounded-pill bg-white bg-opacity-10 border border-white border-opacity-25 text-info px-3 py-2 mb-4 d-inline-flex align-items-center gap-2">
                <span className="pulse-dot rounded-circle d-inline-block"></span>
                VENDOR MANAGEMENT PORTAL
              </span>

              <h1 className="display-4 fw-bold lh-sm mb-4">
                Smarter
                <br />
                Procurement.
                <br />
                <span className="text-info">Stronger</span>
                <br />
                Partnerships.
              </h1>

              <p className="text-white-50 fs-6 lh-lg mb-4" style={{ maxWidth: 460 }}>
                Simplify vendor onboarding, manage procurement requirements, and
                build trusted business relationships in one secure platform.
              </p>

              <div className="d-flex flex-wrap gap-4 small text-white-50">
                <span className="d-flex align-items-center gap-2">
                  <i className="bi bi-shield-check text-info fs-5"></i>
                  Secure Platform
                </span>
                <span className="d-flex align-items-center gap-2">
                  <i className="bi bi-graph-up-arrow text-info fs-5"></i>
                  Smart Procurement
                </span>
                <span className="d-flex align-items-center gap-2">
                  <i className="bi bi-people text-info fs-5"></i>
                  Trusted Vendors
                </span>
              </div>
            </div>

            {/* RIGHT SIDE: COOL ANIMATED WELCOME BUTTON */}
            <div className="col-lg-6 d-flex flex-column align-items-center align-items-lg-end justify-content-center text-center text-lg-end">
              <div className="p-4 p-md-5 rounded-4 bg-white bg-opacity-10 border border-white border-opacity-25 shadow-lg">
                <p className="text-info text-uppercase fw-semibold small mb-2">
                  Ready to get started?
                </p>
                <h2 className="fw-bold text-white mb-3">Access Your Portal</h2>
                <p className="text-white-50 small mb-4" style={{ maxWidth: 320 }}>
                  Click below to scroll down and sign in to your VPCM account.
                </p>

                <button
                  type="button"
                  onClick={scrollToLogin}
                  className="btn welcome-btn rounded-pill px-5 py-3 fs-5 fw-bold d-inline-flex align-items-center gap-3"
                >
                  <span>Welcome</span>
                  <i className="bi bi-arrow-down-circle-fill welcome-arrow fs-4"></i>
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="container position-relative z-1">
          <div className="d-flex justify-content-between flex-wrap gap-2 small text-white-50">
            <span>© 2026 VPCM. All rights reserved.</span>
            <span>Built for better business.</span>
          </div>
        </div>

        <div className="decor-circle circle-one"></div>
        <div className="decor-circle circle-two"></div>
      </section>

      {/* BELOW SECTION: LOGIN FORM */}
      <section
        ref={loginSectionRef}
        id="login-section"
        className="min-vh-100 bg-light d-flex align-items-center justify-content-center p-4"
      >
        <div className="card border-0 shadow-lg rounded-4 p-4 p-md-5 w-100" style={{ maxWidth: 460 }}>
          <div className="d-flex justify-content-between align-items-center mb-3">
            <span className="text-info fw-bold text-uppercase small">
              — Welcome Back
            </span>
            <button
              type="button"
              onClick={scrollToHero}
              className="btn btn-sm btn-outline-secondary rounded-pill d-inline-flex align-items-center gap-1"
            >
              <i className="bi bi-arrow-up"></i>
              Top
            </button>
          </div>

          <h2 className="fw-bold text-dark mb-1">Sign in to your account</h2>
          <p className="text-muted small mb-4">
            Enter your credentials to access your dashboard.
          </p>

          {notice && (
            <div className="alert alert-success py-2 small" role="status">
              {notice}
            </div>
          )}

          {error && (
            <div className="alert alert-danger py-2 small" role="alert">
              {error}
            </div>
          )}

          <form onSubmit={handleLogin} noValidate>
            {/* Email */}
            <div className="mb-3">
              <label htmlFor="email" className="form-label fw-semibold small">
                Email Address
              </label>
              <div className="input-group input-group-lg">
                <span className="input-group-text bg-light">
                  <i className="bi bi-envelope text-muted"></i>
                </span>
                <input
                  ref={emailInputRef}
                  id="email"
                  type="email"
                  name="email"
                  className="form-control fs-6"
                  placeholder="Enter your email address"
                  value={formData.email}
                  onChange={handleChange}
                  autoComplete="email"
                  required
                />
              </div>
            </div>

            {/* Password */}
            <div className="mb-3">
              <label htmlFor="password" className="form-label fw-semibold small">
                Password
              </label>
              <div className="input-group input-group-lg">
                <span className="input-group-text bg-light">
                  <i className="bi bi-lock text-muted"></i>
                </span>
                <input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  name="password"
                  className="form-control fs-6"
                  placeholder="Enter your password"
                  value={formData.password}
                  onChange={handleChange}
                  autoComplete="current-password"
                  required
                />
                <button
                  type="button"
                  className="btn btn-outline-secondary"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                >
                  <i className={showPassword ? "bi bi-eye-slash" : "bi bi-eye"}></i>
                </button>
              </div>
            </div>

            {/* Options */}
            <div className="d-flex justify-content-between align-items-center mb-4 flex-wrap gap-2">
              <div className="form-check">
                <input
                  id="rememberMe"
                  type="checkbox"
                  className="form-check-input"
                  checked={rememberMe}
                  onChange={(e) => setRememberMe(e.target.checked)}
                />
                <label htmlFor="rememberMe" className="form-check-label small text-muted">
                  Remember me
                </label>
              </div>

              <Link to="/forgot-password" className="small fw-semibold text-decoration-none text-info">
                Forgot password?
              </Link>
            </div>

            {/* Submit */}
            <button
              type="submit"
              disabled={loading}
              className="btn btn-primary login-button w-100 py-3 fw-semibold d-flex align-items-center justify-content-center gap-2"
            >
              {loading ? "Signing In..." : "Sign In"}
              <i className="bi bi-arrow-right"></i>
            </button>
          </form>

          <hr className="divider-line" />


         

          <p className="text-center text-muted small mb-0">
            Don&apos;t have a vendor account?{" "}
            <Link to="/register" className="fw-semibold text-decoration-none text-info">
              Create account
            </Link>
          </p>
        </div>
      </section>
    </div>
  );
}
