import { create } from 'zustand';

export type UserRole = 'ADMIN' | 'OPERATOR' | 'VIEWER';

export interface UserProfile {
  id: string;
  username: string;
  email: string;
  role: UserRole;
  fullName: string;
}

interface AuthState {
  user: UserProfile | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;

  // Actions
  login: (token: string, user: UserProfile) => void;
  logout: () => void;
  quickSwitchRole: (role: UserRole) => void;
  hasRole: (roles: UserRole[]) => boolean;
}

const DEFAULT_DEMO_USERS: Record<UserRole, UserProfile> = {
  ADMIN: {
    id: 'user-admin-001',
    username: 'admin',
    email: 'admin@crowdsight.ai',
    role: 'ADMIN',
    fullName: 'Quản Trị Viên (Admin)',
  },
  OPERATOR: {
    id: 'user-operator-001',
    username: 'operator',
    email: 'operator@crowdsight.ai',
    role: 'OPERATOR',
    fullName: 'Giám Sát Viên (Operator)',
  },
  VIEWER: {
    id: 'user-viewer-001',
    username: 'viewer',
    email: 'viewer@crowdsight.ai',
    role: 'VIEWER',
    fullName: 'Khách Xem (Viewer)',
  },
};

const STORAGE_KEY_TOKEN = 'crowdsight_jwt_token';
const STORAGE_KEY_USER = 'crowdsight_auth_user';

/**
 * Offline role switching is a development convenience only. The tokens it
 * mints are not signed and the server rejects them, so it must never be
 * enabled in a build that talks to a real deployment.
 */
export const DEMO_AUTH_ENABLED = import.meta.env.DEV;

const getInitialState = (): { token: string | null; user: UserProfile | null } => {
  if (typeof window === 'undefined') {
    return { token: null, user: null };
  }
  try {
    const savedToken = localStorage.getItem(STORAGE_KEY_TOKEN);
    const savedUserJson = localStorage.getItem(STORAGE_KEY_USER);
    if (savedToken && savedUserJson) {
      const parsedUser = JSON.parse(savedUserJson) as UserProfile;
      return { token: savedToken, user: parsedUser };
    }
  } catch {
    // ignore
  }
  // Unauthenticated by default. A placeholder token would be sent to the API
  // and rejected, which reads as a broken app rather than a login prompt.
  return { token: null, user: null };
};

const initial = getInitialState();

export const useAuthStore = create<AuthState>((set, get) => ({
  user: initial.user,
  token: initial.token,
  isAuthenticated: Boolean(initial.user),
  isLoading: false,

  login: (token, user) => {
    try {
      localStorage.setItem(STORAGE_KEY_TOKEN, token);
      localStorage.setItem(STORAGE_KEY_USER, JSON.stringify(user));
    } catch {}
    set({ token, user, isAuthenticated: true });
  },

  logout: () => {
    try {
      localStorage.removeItem(STORAGE_KEY_TOKEN);
      localStorage.removeItem(STORAGE_KEY_USER);
    } catch {}
    set({ token: null, user: null, isAuthenticated: false });
  },

  quickSwitchRole: (role) => {
    if (!DEMO_AUTH_ENABLED) {
      console.warn('quickSwitchRole is a development-only helper; log in instead.');
      return;
    }
    const targetUser = DEFAULT_DEMO_USERS[role];
    const mockToken = `mock-demo-token-${role.toLowerCase()}`;
    try {
      localStorage.setItem(STORAGE_KEY_TOKEN, mockToken);
      localStorage.setItem(STORAGE_KEY_USER, JSON.stringify(targetUser));
    } catch {}
    set({ token: mockToken, user: targetUser, isAuthenticated: true });
  },

  hasRole: (roles) => {
    const current = get().user;
    if (!current) return false;
    return roles.includes(current.role);
  },
}));
