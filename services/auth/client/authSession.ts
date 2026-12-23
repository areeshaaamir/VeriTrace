import * as SecureStore from 'expo-secure-store';

const TOKEN_KEY = 'veritrace_jwt_token';
const ROLE_KEY = 'veritrace_user_role';

export type UserRole = 'citizen' | 'journalist' | 'osint_analyst' | 'editor' | 'admin';

export interface AuthSession {
  accessToken: string;
  role: UserRole;
}

// VF-11: Persist authenticated session securely on React Native client
export async function saveAuthSession(session: AuthSession): Promise<void> {
  await SecureStore.setItemAsync(TOKEN_KEY, session.accessToken);
  await SecureStore.setItemAsync(ROLE_KEY, session.role);
}

export async function getAuthSession(): Promise<AuthSession | null> {
  const accessToken = await SecureStore.getItemAsync(TOKEN_KEY);
  const role = (await SecureStore.getItemAsync(ROLE_KEY)) as UserRole | null;
  if (!accessToken || !role) return null;
  return { accessToken, role };
}

export async function clearAuthSession(): Promise<void> {
  await SecureStore.deleteItemAsync(TOKEN_KEY);
  await SecureStore.deleteItemAsync(ROLE_KEY);
}

// VF-10: Form guard keeping registration submit disabled until Privacy Notice is checked
export function isRegistrationSubmitEnabled(
  name: string,
  email: string,
  password: string,
  privacyAccepted: boolean
): boolean {
  return (
    name.trim().length >= 2 &&
    email.includes('@') &&
    password.length >= 8 &&
    privacyAccepted === true
  );
}

// VF-13 [AU-05]: Log out user, invalidate token on backend, and clear SecureStore
export async function logoutAndClearSession(apiBaseUrl: string): Promise<void> {
  const token = await SecureStore.getItemAsync(TOKEN_KEY);

  if (token) {
    try {
      await fetch(`${apiBaseUrl}/auth/logout`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
    } catch {
      // Network fail ho tab bhi local session clear karna zaroori hai
    }
  }

  await SecureStore.deleteItemAsync(TOKEN_KEY);
  await SecureStore.deleteItemAsync(ROLE_KEY);
}

// VF-13 [AU-05]: Auto-clear session and redirect to login on 401 (expired/invalid token)
export async function authenticatedFetch(
  url: string,
  options: RequestInit = {},
  onUnauthorized?: () => void
): Promise<Response> {
  const token = await SecureStore.getItemAsync(TOKEN_KEY);
  const headers = new Headers(options.headers || {});

  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(url, {
    ...options,
    headers,
  });

  if (response.status === 401) {
    await SecureStore.deleteItemAsync(TOKEN_KEY);
    await SecureStore.deleteItemAsync(ROLE_KEY);
    if (onUnauthorized) {
      onUnauthorized();
    }
  }

  return response;
}

// VF-14 [AU-06]: Update account password from Profile settings and clear local session
export async function updateAccountPassword(
  apiBaseUrl: string,
  currentPassword: string,
  newPassword: string,
  onUnauthorized?: () => void
): Promise<{ ok: boolean; message: string }> {
  const response = await authenticatedFetch(
    `${apiBaseUrl}/auth/password`,
    {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    },
    onUnauthorized
  );

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    return {
      ok: false,
      message: data.detail || 'Could not update password.',
    };
  }

  // Password changed → prior tokens are invalidated, so clear local session
  await SecureStore.deleteItemAsync(TOKEN_KEY);
  await SecureStore.deleteItemAsync(ROLE_KEY);

  return {
    ok: true,
    message: data.message || 'Password updated successfully. Please log in again.',
  };
}

// VF-15 [AU-07]: Permanently delete user account and clear SecureStore session
export async function deleteAccount(
  apiBaseUrl: string,
  onUnauthorized?: () => void
): Promise<{ ok: boolean; message: string }> {
  const response = await authenticatedFetch(
    `${apiBaseUrl}/auth/account`,
    {
      method: 'DELETE',
    },
    onUnauthorized
  );

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    return {
      ok: false,
      message: data.detail || 'Could not delete account.',
    };
  }

  // Account deleted → clear local session immediately
  await SecureStore.deleteItemAsync(TOKEN_KEY);
  await SecureStore.deleteItemAsync(ROLE_KEY);

  return {
    ok: true,
    message: data.message || 'Account permanently deleted.',
  };
} 