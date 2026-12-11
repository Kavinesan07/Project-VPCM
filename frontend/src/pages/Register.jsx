import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError } from "../api";
import { useAuth } from "../context/useAuth";

export default function Register() {
  const { registerVendor } = useAuth();
  const navigate = useNavigate();

  const [formData, setFormData] = useState({
    legal_name: "",
    email: "",
    password: "",
    confirmPassword: "",
  });
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState({});
  const [serverError, setServerError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleChange = (e) => {
    const { name, value } = e.target;
    setServerError("");
    setFieldErrors((prev) => ({
      ...prev,
      [name]: "",
      ...(name === "password" ? { confirmPassword: "" } : {}),
    }));
    setFormData((prev) => ({ ...prev, [name]: value }));
  };

  const validate = (values) => {
    const errors = {};
    const trimmedName = values.legal_name.trim();
    const trimmedEmail = values.email.trim();

    if (trimmedName.length < 3 || trimmedName.length > 200) {
      errors.legal_name = "Legal name must be 3 to 200 characters.";
    }
    if (!/^\S+@\S+\.\S+$/.test(trimmedEmail)) {
      errors.email = "Enter a valid email address.";
    }
    if (!values.password.trim() || values.password.length < 8) {
      errors.password = "Password must be at least 8 non-blank characters.";
    }
    if (values.password !== values.confirmPassword) {
      errors.confirmPassword = "Passwords do not match.";
    }

    setFieldErrors(errors);
    return Object.keys(errors).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setServerError("");

    // Read directly from form DOM as well so browser-autofilled inputs are always captured
    const raw = new FormData(e.currentTarget);
    const values = {
      legal_name: String(raw.get("legal_name") ?? formData.legal_name),
      email: String(raw.get("email") ?? formData.email),
      password: String(raw.get("password") ?? formData.password),
      confirmPassword: String(raw.get("confirmPassword") ?? formData.confirmPassword),
    };
    setFormData(values);

    if (!validate(values)) return;

    setLoading(true);
    try {
      await registerVendor({
        legal_name: values.legal_name.trim(),
        email: values.email.trim().toLowerCase(),
        password: values.password,
      });

      navigate("/login", {
        replace: true,
        state: {
          notice: "Vendor account created. Please sign in to continue.",
          scrollToLogin: true,
        },
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldErrors((prev) => ({ ...prev, ...err.fieldErrors }));
        setServerError(err.message);
      } else {
        setServerError("Unable to reach server. Please try again.");
      }
    } finally {
      setLoading(false);
    }
  };

  const passwordsMatchLive =
    formData.confirmPassword.length > 0 &&
    formData.password === formData.confirmPassword;

  return (
    <div className="hero-section min-vh-100 d-flex align-items-center justify-content-center p-4">
      <div
        className="card surface-card shadow-lg rounded-4 p-4 p-md-5 w-100 position-relative z-1"
        style={{ maxWidth: 480 }}
      >
        <div className="d-flex justify-content-between align-items-center mb-3">
          <div className="d-flex align-items-center gap-2">
            <div className="brand-icon rounded-3 d-grid align-items-center justify-content-center fs-5">
              <i className="bi bi-buildings-fill"></i>
            </div>
            <span className="brand-text fs-4 fw-bold">VPCM</span>
          </div>
          <Link to="/login" className="btn btn-sm btn-outline-secondary rounded-pill">
            <i className="bi bi-arrow-left me-1"></i>
            Back to Login
          </Link>
        </div>

        <p className="text-accent fw-bold text-uppercase small mb-1">— Vendor Onboarding</p>
        <h2 className="fw-bold mb-1">Create vendor account</h2>
        <p className="text-secondary small mb-4">
          Register your company to start vendor onboarding in Draft status.
        </p>

        {serverError && (
          <div className="alert alert-danger py-2 small" role="alert">
            {serverError}
          </div>
        )}

        <form onSubmit={handleSubmit} noValidate>
          <div className="mb-3">
            <label htmlFor="legal_name" className="form-label fw-semibold small">
              Company Legal Name
            </label>
            <div className="input-group">
              <span className="input-group-text">
                <i className="bi bi-building text-secondary"></i>
              </span>
              <input
                id="legal_name"
                type="text"
                name="legal_name"
                className={`form-control ${fieldErrors.legal_name ? "is-invalid" : ""}`}
                placeholder="e.g. Acme Supplies Ltd"
                value={formData.legal_name}
                onChange={handleChange}
                required
              />
              {fieldErrors.legal_name && (
                <div className="invalid-feedback">{fieldErrors.legal_name}</div>
              )}
            </div>
          </div>

          <div className="mb-3">
            <label htmlFor="email" className="form-label fw-semibold small">
              Email Address
            </label>
            <div className="input-group">
              <span className="input-group-text">
                <i className="bi bi-envelope text-secondary"></i>
              </span>
              <input
                id="email"
                type="email"
                name="email"
                className={`form-control ${fieldErrors.email ? "is-invalid" : ""}`}
                placeholder="vendor@company.com"
                value={formData.email}
                onChange={handleChange}
                autoComplete="email"
                required
              />
              {fieldErrors.email && (
                <div className="invalid-feedback">{fieldErrors.email}</div>
              )}
            </div>
          </div>

          <div className="mb-3">
            <label htmlFor="password" className="form-label fw-semibold small">
              Password
            </label>
            <div className="input-group">
              <span className="input-group-text">
                <i className="bi bi-lock text-secondary"></i>
              </span>
              <input
                id="password"
                type={showPassword ? "text" : "password"}
                name="password"
                className={`form-control ${fieldErrors.password ? "is-invalid" : ""}`}
                placeholder="Minimum 8 characters"
                value={formData.password}
                onChange={handleChange}
                autoComplete="new-password"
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
              {fieldErrors.password && (
                <div className="invalid-feedback">{fieldErrors.password}</div>
              )}
            </div>
          </div>

          <div className="mb-4">
            <label htmlFor="confirmPassword" className="form-label fw-semibold small">
              Confirm Password
            </label>
            <div className="input-group">
              <span className="input-group-text">
                <i className="bi bi-lock-fill text-secondary"></i>
              </span>
              <input
                id="confirmPassword"
                type={showConfirmPassword ? "text" : "password"}
                name="confirmPassword"
                className={`form-control ${
                  fieldErrors.confirmPassword
                    ? "is-invalid"
                    : passwordsMatchLive
                    ? "is-valid"
                    : ""
                }`}
                placeholder="Re-enter your password"
                value={formData.confirmPassword}
                onChange={handleChange}
                autoComplete="new-password"
                required
              />
              <button
                type="button"
                className="btn btn-outline-secondary"
                onClick={() => setShowConfirmPassword((prev) => !prev)}
                aria-label={showConfirmPassword ? "Hide confirm password" : "Show confirm password"}
              >
                <i className={showConfirmPassword ? "bi bi-eye-slash" : "bi bi-eye"}></i>
              </button>
              {fieldErrors.confirmPassword && (
                <div className="invalid-feedback">{fieldErrors.confirmPassword}</div>
              )}
              {passwordsMatchLive && !fieldErrors.confirmPassword && (
                <div className="valid-feedback">Passwords match.</div>
              )}
            </div>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="btn login-button w-100 py-3 d-flex align-items-center justify-content-center gap-2"
          >
            {loading ? "Creating Account..." : "Create Vendor Account"}
            <i className="bi bi-person-plus"></i>
          </button>
        </form>

        <p className="text-center text-secondary small mt-4 mb-0">
          Already registered?{" "}
          <Link
            to="/login"
            state={{ scrollToLogin: true }}
            className="fw-semibold text-decoration-none text-accent"
          >
            Sign in
          </Link>
        </p>
      </div>

      <div className="decor-circle circle-one"></div>
      <div className="decor-circle circle-two"></div>
    </div>
  );
}
