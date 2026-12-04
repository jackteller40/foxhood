"use client";

// Plaid Link (the bank sign-in widget), loaded from Plaid's CDN on first use.
// OAuth banks (Chase, Bank of America, ...) leave the page and come back to /plaid-oauth, sometimes in a new tab,
// so the token and what it was for are kept in localStorage (for 30 minutes, Plaid's link token lifetime is 4 hours)
// until Link finishes there.

type LinkHandler = { open: () => void; exit: (opts?: { force: boolean }) => void; destroy: () => void };
type PlaidGlobal = {
  create: (config: {
    token: string;
    receivedRedirectUri?: string;
    onSuccess: (publicToken: string, metadata: unknown) => void;
    onExit: (error: { error_code?: string; display_message?: string | null } | null) => void;
  }) => LinkHandler;
};

declare global {
  interface Window {
    Plaid?: PlaidGlobal;
  }
}

export type LinkMode = { kind: "new" } | { kind: "repair"; itemId: string };
const STORE = "foxhood.plaid.link";
const KEEP_MS = 30 * 60 * 1000;

let loading: Promise<PlaidGlobal> | null = null;

function loadPlaid(): Promise<PlaidGlobal> {
  if (window.Plaid) return Promise.resolve(window.Plaid);
  loading ??= new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://cdn.plaid.com/link/v2/stable/link-initialize.js";
    s.async = true;
    s.onload = () => (window.Plaid ? resolve(window.Plaid) : reject(new Error("Plaid didn't load")));
    s.onerror = () => {
      loading = null;
      reject(new Error("Couldn't load Plaid. Check your connection or ad blocker."));
    };
    document.head.appendChild(s);
  });
  return loading;
}

export function rememberLink(token: string, mode: LinkMode) {
  try {
    localStorage.setItem(STORE, JSON.stringify({ token, mode, at: Date.now() }));
  } catch {
    // private mode: OAuth banks then need a second try, everything else still works
  }
}

export function recallLink(): { token: string; mode: LinkMode } | null {
  try {
    const raw = localStorage.getItem(STORE);
    if (!raw) return null;
    const saved = JSON.parse(raw) as { token: string; mode: LinkMode; at?: number };
    if (!saved.at || Date.now() - saved.at > KEEP_MS) {
      localStorage.removeItem(STORE);
      return null;
    }
    return { token: saved.token, mode: saved.mode };
  } catch {
    return null;
  }
}

export function forgetLink() {
  try {
    localStorage.removeItem(STORE);
  } catch {}
}

// Opens Link and resolves with the public token, or null if the person closed it.
export async function openLink(token: string, receivedRedirectUri?: string): Promise<string | null> {
  const Plaid = await loadPlaid();
  return new Promise((resolve, reject) => {
    const handler = Plaid.create({
      token,
      receivedRedirectUri,
      onSuccess: (publicToken) => {
        handler.destroy();
        resolve(publicToken);
      },
      onExit: (error) => {
        handler.destroy();
        if (error) reject(new Error(error.display_message || error.error_code || "The bank connection didn't finish."));
        else resolve(null);
      },
    });
    handler.open();
  });
}
