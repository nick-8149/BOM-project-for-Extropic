import { createContext, useContext, useState, useEffect, type ReactNode } from 'react';
import { loginRequest, apiRequest } from '../api/client';
import { clearTransientVerifications } from '../api/identityClient';

interface User {
  id: string;
  username: string;
  email: string;
  role: string;
  is_active: boolean;
}

interface AuthContextType {
  user: User | null;
  token: string | null;
  isLoading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  refreshSession: (currentToken?: string | null) => Promise<string | null>;
}

const AuthContext = createContext<AuthContextType | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(() => localStorage.getItem('token'));
  const [isLoading, setIsLoading] = useState(true);

  const logout = () => {
    localStorage.removeItem('token');
    clearTransientVerifications();
    // Remove any non-auth keys defensively so zero DigiKey product info remains in browser storage
    try {
      sessionStorage.clear();
    } catch {
      // Ignore environments without sessionStorage
    }
    setToken(null);
    setUser(null);
  };

  useEffect(() => {
    const handleUnauthorized = () => {
      logout();
    };
    window.addEventListener('auth-unauthorized', handleUnauthorized);
    return () => window.removeEventListener('auth-unauthorized', handleUnauthorized);
  }, []);

  // On mount or token change, fetch the current user profile
  useEffect(() => {
    if (!token) {
      setIsLoading(false);
      return;
    }

    let cancelled = false;
    if (!user) {
      setIsLoading(true);
    }

    apiRequest<User>('/api/v1/users/me', { token })
      .then((me) => {
        if (!cancelled) setUser(me);
      })
      .catch(() => {
        if (!cancelled) {
          // Token is invalid or expired — clear it
          localStorage.removeItem('token');
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [token]);

  const login = async (username: string, password: string) => {
    const data = await loginRequest(username, password);
    const me = await apiRequest<User>('/api/v1/users/me', { token: data.access_token });
    localStorage.setItem('token', data.access_token);
    setUser(me);
    setToken(data.access_token);
  };

  const refreshSession = async (currentToken?: string | null): Promise<string | null> => {
    const active = currentToken ?? token;
    if (!active) return null;
    const data = await apiRequest<{ access_token: string }>('/api/v1/auth/refresh', {
      method: 'POST',
      token: active,
    });
    if (data?.access_token) {
      localStorage.setItem('token', data.access_token);
      setToken(data.access_token);
      return data.access_token;
    }
    return active;
  };

  return (
    <AuthContext.Provider value={{ user, token, isLoading, login, logout, refreshSession }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within an AuthProvider');
  return context;
}
