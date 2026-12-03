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

