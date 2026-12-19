import { initializeApp, getApps } from 'firebase/app';
import {
  getAuth,
  GoogleAuthProvider,
  signInWithPopup,
  signInWithEmailAndPassword,
  createUserWithEmailAndPassword,
  signOut as fbSignOut,
} from 'firebase/auth';

const firebaseConfig = {
  apiKey: (import.meta as any).env?.VITE_FIREBASE_API_KEY ?? '',
  authDomain: (import.meta as any).env?.VITE_FIREBASE_AUTH_DOMAIN ?? '',
  projectId: (import.meta as any).env?.VITE_FIREBASE_PROJECT_ID ?? '',
  appId: (import.meta as any).env?.VITE_FIREBASE_APP_ID ?? '',
};

export const firebaseConfigured = Boolean(
  firebaseConfig.apiKey && firebaseConfig.authDomain && firebaseConfig.projectId && firebaseConfig.appId,
);

const app = firebaseConfigured
  ? (getApps().length ? getApps()[0] : initializeApp(firebaseConfig))
  : null;

export const auth = app ? getAuth(app) : null;
const googleProvider = new GoogleAuthProvider();

export async function signInWithGoogle() {
  if (!auth) throw new Error('Firebase is not configured (set VITE_FIREBASE_* in frontend/.env.local)');
  return signInWithPopup(auth, googleProvider);
}

export async function signInEmail(email: string, password: string) {
  if (!auth) throw new Error('Firebase is not configured (set VITE_FIREBASE_* in frontend/.env.local)');
  return signInWithEmailAndPassword(auth, email, password);
}

export async function signUpEmail(email: string, password: string) {
  if (!auth) throw new Error('Firebase is not configured (set VITE_FIREBASE_* in frontend/.env.local)');
  return createUserWithEmailAndPassword(auth, email, password);
}

export async function signOut() {
  if (!auth) return;
  await fbSignOut(auth);
}
