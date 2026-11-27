import WebApp from "@twa-dev/sdk";

export interface TelegramContext {
  initData: string;
  userId: number | null;
  firstName: string;
  isTelegramWebApp: boolean;
}

const DEV_USER_STORAGE_KEY = "telepoti_dev_user_id";

function getDevUserId(): number {
  const params = new URLSearchParams(window.location.search);
  const fromQuery = params.get("dev_user_id");
  if (fromQuery && /^\d+$/.test(fromQuery)) {
    window.localStorage.setItem(DEV_USER_STORAGE_KEY, fromQuery);
    return Number(fromQuery);
  }
  const stored = window.localStorage.getItem(DEV_USER_STORAGE_KEY);
  if (stored && /^\d+$/.test(stored)) {
    return Number(stored);
  }
  return 999999999;
}

export function initTelegramApp(): TelegramContext {
  let initData = "";
  let userId: number | null = null;
  let firstName = "";
  let isTelegramWebApp = false;

  try {
    initData = WebApp.initData || "";
    const tgUser = WebApp.initDataUnsafe?.user;
    if (initData && tgUser?.id) {
      isTelegramWebApp = true;
      userId = tgUser.id;
      firstName = tgUser.first_name || tgUser.username || "";
      WebApp.ready();
      WebApp.expand();
      try {
        WebApp.setHeaderColor("#0A0A0C");
        WebApp.setBackgroundColor("#0A0A0C");
      } catch {
        // Older Telegram clients may not support color setters.
      }
    }
  } catch {
    // Running outside Telegram WebView.
  }

  if (!isTelegramWebApp) {
    userId = getDevUserId();
  }

  return {
    initData,
    userId,
    firstName,
    isTelegramWebApp,
  };
}

export function openExternalOrSameWindow(url: string): void {
  try {
    if (WebApp.initData) {
      WebApp.openLink(url);
      return;
    }
  } catch {
    // Fallback to standard navigation.
  }
  window.location.assign(url);
}
