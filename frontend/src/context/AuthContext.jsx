import React, { createContext, useState, useContext, useEffect, useCallback } from 'react';
import { authService, userService } from '../services/api';

const AuthContext = createContext({
  user: null,
  loading: true,
  isAuthenticated: false,
  isAdmin: false,
  isSeller: false,
  login: async () => {},
  loginWithGoogle: async () => {},
  register: async () => {},
  logout: () => {},
  refreshProfile: async () => {},
});

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const normalizeProfile = (profile) => {
    if (!profile) return null;
    const roleStr =
      typeof profile.role === 'string'
        ? profile.role.toLowerCase()
        : profile.role?.value
        ? String(profile.role.value).toLowerCase()
        : 'user';
    return { ...profile, role: roleStr };
  };

  const clearSession = useCallback(() => {
    localStorage.removeItem('token');
    localStorage.removeItem('refreshToken');
    localStorage.removeItem('userId');
    setUser(null);
  }, []);

  const initAuth = useCallback(async () => {
    const token = localStorage.getItem('token');
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }

    try {
      const profile = await userService.getProfile();
      const normalized = normalizeProfile(profile);
      if (normalized?.id) {
        localStorage.setItem('userId', String(normalized.id));
        setUser(normalized);
      } else {
        clearSession();
      }
    } catch {
      clearSession();
    } finally {
      setLoading(false);
    }
  }, [clearSession]);

  useEffect(() => {
    initAuth();
    const onExpired = () => setUser(null);
    window.addEventListener('auth:expired', onExpired);
    return () => window.removeEventListener('auth:expired', onExpired);
  }, [initAuth]);

  const persistTokensAndLoadProfile = async (data) => {
    if (!data?.access_token) {
      throw new Error('Authentication failed: no access token received');
    }
    localStorage.setItem('token', data.access_token);
    if (data.refresh_token) {
      localStorage.setItem('refreshToken', data.refresh_token);
    }
    const profile = await userService.getProfile();
    const normalized = normalizeProfile(profile);
    localStorage.setItem('userId', String(normalized.id));
    setUser(normalized);
    return normalized;
  };

  const login = async (credentials) => {
    const data = await authService.login(credentials);
    return await persistTokensAndLoadProfile(data);
  };

  const loginWithGoogle = async (credential) => {
    const data = await authService.googleLogin(credential);
    return await persistTokensAndLoadProfile(data);
  };

  const register = async (userData) => {
    return await authService.register(userData);
  };

  const refreshProfile = async () => {
    try {
      const profile = await userService.getProfile();
      const normalized = normalizeProfile(profile);
      setUser(normalized);
      return normalized;
    } catch {
      return null;
    }
  };

  const logout = () => {
    const refreshToken = localStorage.getItem('refreshToken');
    clearSession();
    authService.logout(refreshToken);
  };

  const isAdmin = Boolean(user && user.role === 'admin');
  const isSeller = Boolean(user && (user.role === 'seller' || user.role === 'admin'));
  const isAuthenticated = Boolean(user && user.id);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        isAuthenticated,
        isAdmin,
        isSeller,
        login,
        loginWithGoogle,
        register,
        logout,
        refreshProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);
