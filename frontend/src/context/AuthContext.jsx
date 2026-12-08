import React, { useEffect, useState } from "react";
import { apiRequest } from "../api";
import { AuthContext } from "./useAuth";

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => sessionStorage.getItem("access_token"));
  const [user, setUser] = useState(() => {
    const raw = sessionStorage.getItem("user");
    try {
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  });
  const [loading, setLoading] = useState(() => Boolean(sessionStorage.getItem("access_token")));

  const logout = () => {
    sessionStorage.removeItem("access_token");
    sessionStorage.removeItem("user");
    setToken(null);
    setUser(null);
  };

  useEffect(() => {
    const handleUnauthorized = () => logout();
    window.addEventListener("vpcm:unauthorized", handleUnauthorized);
    return () => window.removeEventListener("vpcm:unauthorized", handleUnauthorized);
  }, []);

  useEffect(() => {
    let active = true;
    async function verifySession() {
      if (!token) {
        setLoading(false);
        return;
      }
      try {
        const me = await apiRequest("/me");
        if (active) {
          setUser(me);
          sessionStorage.setItem("user", JSON.stringify(me));
        }
      } catch {
        if (active) {
          logout();
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    }
    verifySession();
    return () => {
      active = false;
    };
  }, [token]);

  const login = async (email, password) => {
    const data = await apiRequest("/auth/login", {
      method: "POST",
      skipAuthRedirect: true,
      body: JSON.stringify({ email, password }),
    });
    sessionStorage.setItem("access_token", data.access_token);
    sessionStorage.setItem("user", JSON.stringify(data.user));
    setToken(data.access_token);
    setUser(data.user);
    return data;
  };

  const registerVendor = async ({ email, password, legal_name }) => {
    return apiRequest("/auth/register-vendor", {
      method: "POST",
      skipAuthRedirect: true,
      body: JSON.stringify({ email, password, legal_name }),
    });
  };

  return (
    <AuthContext.Provider value={{ user, token, loading, login, registerVendor, logout }}>
      {children}
    </AuthContext.Provider>
  );
}
