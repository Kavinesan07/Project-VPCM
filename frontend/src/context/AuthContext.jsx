import React, { useEffect, useState } from "react";
import { apiRequest, getAccessToken, setAccessToken } from "../api";
import { AuthContext } from "./useAuth";

function getCookie(name) {
  const match = document.cookie.match(new RegExp(`(^| )${name}=([^;]+)`));
  return match ? decodeURIComponent(match[2]) : "";
}

let inFlightRefresh = null;

function refreshSessionOnce(csrf) {
  if (!inFlightRefresh) {
    inFlightRefresh = apiRequest("/auth/refresh", {
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": csrf },
      skipAuthRedirect: true,
    }).finally(() => {
      inFlightRefresh = null;
    });
  }
  return inFlightRefresh;
}

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => getAccessToken());
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const logout = async () => {
    try {
      const csrf = getCookie("csrf_token");
      if (csrf) {
        await apiRequest("/auth/logout", {
          method: "POST",
          credentials: "include",
          headers: { "X-CSRF-Token": csrf },
          skipAuthRedirect: true,
        });
      }
    } catch {
      // Ignore logout network failures
    }
    setAccessToken(null);
    setToken(null);
    setUser(null);
  };

  useEffect(() => {
    const handleUnauthorized = () => {
      setAccessToken(null);
      setToken(null);
      setUser(null);
    };
    window.addEventListener("vpcm:unauthorized", handleUnauthorized);
    return () => window.removeEventListener("vpcm:unauthorized", handleUnauthorized);
  }, []);

  useEffect(() => {
    let active = true;
    async function verifyOrRefreshSession() {
      if (!token) {
        const csrf = getCookie("csrf_token");
        if (csrf) {
          try {
            const refreshed = await refreshSessionOnce(csrf);
            if (active && refreshed?.access_token) {
              setAccessToken(refreshed.access_token);
              setToken(refreshed.access_token);
              setUser(refreshed.user);
              setLoading(false);
              return;
            }
          } catch {
            // No valid refresh session
          }
        }
        if (active) setLoading(false);
        return;
      }
      try {
        const me = await apiRequest("/me");
        if (active) {
          setUser(me);
        }
      } catch {
        if (active) {
          setAccessToken(null);
          setToken(null);
          setUser(null);
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    }
    verifyOrRefreshSession();
    return () => {
      active = false;
    };
  }, [token]);

  const refreshUser = async () => {
    const me = await apiRequest("/me");
    setUser(me);
    return me;
  };

  const login = async (email, password) => {
    const data = await apiRequest("/auth/login", {
      method: "POST",
      credentials: "include",
      skipAuthRedirect: true,
      body: JSON.stringify({ email, password }),
    });
    setAccessToken(data.access_token);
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
    <AuthContext.Provider
      value={{ user, token, loading, login, registerVendor, logout, refreshUser }}
    >
      {children}
    </AuthContext.Provider>
  );
}
