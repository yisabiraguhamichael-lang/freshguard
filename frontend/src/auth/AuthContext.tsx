import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  api,
  clearSession,
  getAccessToken,
  getStoredUser,
  subscribeToAuthChanges,
} from "../api/client";
import type { RegisterPayload, User } from "../types";

interface AuthContextValue {
  user: User | null;
  initializing: boolean;
  login: (identifier: string, password: string) => Promise<void>;
  register: (payload: RegisterPayload) => Promise<void>;
  logout: () => void;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => getStoredUser());
  const [initializing, setInitializing] = useState(true);

  useEffect(() => {
    let active = true;

    const sync = () => {
      if (!getAccessToken()) {
        setUser(null);
        return;
      }
      const cached = getStoredUser();
      if (cached) setUser(cached);
    };

    const unsubscribe = subscribeToAuthChanges(sync);

    async function bootstrap() {
      if (!getAccessToken()) {
        if (active) {
          setUser(null);
          setInitializing(false);
        }
        return;
      }
      try {
        const profile = await api.auth.me();
        if (active) setUser(profile);
      } catch {
        if (active) {
          clearSession();
          setUser(null);
        }
      } finally {
        if (active) setInitializing(false);
      }
    }

    void bootstrap();
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  const login = useCallback(async (identifier: string, password: string) => {
    const session = await api.auth.login(identifier, password);
    setUser(session.user);
  }, []);

  const register = useCallback(async (payload: RegisterPayload) => {
    await api.auth.register(payload);
    const session = await api.auth.login(payload.username, payload.password);
    setUser(session.user);
  }, []);

  const logout = useCallback(() => {
    api.auth.logout();
    setUser(null);
  }, []);

  const refreshUser = useCallback(async () => {
    const profile = await api.auth.me();
    setUser(profile);
  }, []);

  const value = useMemo(
    () => ({ user, initializing, login, register, logout, refreshUser }),
    [user, initializing, login, register, logout, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider.");
  return context;
}
