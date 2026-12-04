import { getCurrentUser, handleExpiredSession } from "./api.js";
import { openModal } from "./components.js";

const IDLE_TIMEOUT_MS = 5 * 60 * 1000;
const WARNING_MS = 30 * 1000;
const ACTIVITY_THROTTLE_MS = 500;
const KEEP_ALIVE_INTERVAL_MS = 60 * 1000;

let stopCurrentTimer = null;

export function stopIdleTimeout() {
  stopCurrentTimer?.();
  stopCurrentTimer = null;
}

export function startIdleTimeout(user, onTimeout) {
  stopIdleTimeout();

  const userKey = encodeURIComponent(String(user.id));
  const activityKey = `lechon_last_activity:${userKey}`;
  const keepAliveKey = `lechon_last_keepalive:${userKey}`;
  const readTimestamp = (key) => {
    try {
      const value = Number(localStorage.getItem(key));
      return Number.isFinite(value) && value > 0 ? value : 0;
    } catch {
      return 0;
    }
  };
  const writeTimestamp = (key, value) => {
    try {
      localStorage.setItem(key, String(value));
    } catch {
      // The timeout still works in this tab when browser storage is unavailable.
    }
  };

  const now = Date.now();
  const savedActivity = readTimestamp(activityKey);
  let lastActivityAt =
    savedActivity > 0 && now - savedActivity < IDLE_TIMEOUT_MS
      ? savedActivity
      : now;
  let lastActivityHandledAt = 0;
  let keepAliveInFlight = false;
  let warning = null;
  let closingWarning = false;
  let expired = false;

  writeTimestamp(activityKey, lastActivityAt);

  function closeWarning() {
    if (!warning) return;
    const activeWarning = warning;
    warning = null;
    closingWarning = true;
    activeWarning.close();
    closingWarning = false;
  }

  function recordActivity() {
    if (expired) return;
    const activityTime = Date.now();
    if (activityTime - lastActivityHandledAt < ACTIVITY_THROTTLE_MS) return;
    lastActivityHandledAt = activityTime;
    lastActivityAt = activityTime;
    closeWarning();
    writeTimestamp(activityKey, activityTime);
  }

  function showWarning(secondsRemaining) {
    if (warning) return;
    const previousModal = document.querySelector(".shared-modal-overlay");
    const previouslyFocusedElement = document.activeElement;
    previousModal?.remove();
    warning = openModal({
      title: "Inactivity warning",
      size: "small",
      content: `
        <p>You will be logged out in <strong id="idle-countdown">${secondsRemaining}</strong> seconds due to inactivity.</p>
        <div class="idle-warning-actions">
          <button type="button" class="btn btn--primary btn--block" id="idle-stay-logged-in">
            Stay logged in
          </button>
        </div>
      `,
      onClose: () => {
        if (previousModal) {
          document.body.appendChild(previousModal);
          if (previouslyFocusedElement?.isConnected) {
            previouslyFocusedElement.focus();
          }
        }
        if (warning === activeWarning) warning = null;
        if (!closingWarning && !expired) recordActivity();
      },
    });
    const activeWarning = warning;
    activeWarning.element
      .querySelector("#idle-stay-logged-in")
      .addEventListener("click", recordActivity);
  }

  async function expireSession() {
    if (expired) return;
    expired = true;
    stopCurrentTimer?.();
    closeWarning();
    document.removeEventListener("pointerdown", recordActivity);
    document.removeEventListener("touchstart", recordActivity);
    document.removeEventListener("keydown", recordActivity);
    document.removeEventListener("mousemove", recordActivity);
    document.removeEventListener("wheel", recordActivity);
    document.removeEventListener("scroll", recordActivity);
    document.removeEventListener("visibilitychange", onVisibilityChange);
    window.removeEventListener("focus", recordActivity);
    window.removeEventListener("storage", onStorage);
    await onTimeout();
  }

  function onStorage(event) {
    if (event.key !== activityKey) return;
    const value = Number(event.newValue);
    if (Number.isFinite(value) && value > lastActivityAt) {
      lastActivityAt = value;
      closeWarning();
    }
  }

  const activityEvents = [
    "pointerdown",
    "touchstart",
    "keydown",
    "mousemove",
    "wheel",
    "scroll",
  ];
  for (const eventName of activityEvents) {
    document.addEventListener(eventName, recordActivity, { passive: true });
  }
  function onVisibilityChange() {
    if (document.visibilityState === "visible") recordActivity();
  }
  document.addEventListener("visibilitychange", onVisibilityChange);
  window.addEventListener("focus", recordActivity);
  window.addEventListener("storage", onStorage);

  const timer = window.setInterval(async () => {
    const sharedActivity = readTimestamp(activityKey);
    if (sharedActivity > lastActivityAt) {
      lastActivityAt = sharedActivity;
      closeWarning();
    }

    const currentTime = Date.now();
    const remaining = IDLE_TIMEOUT_MS - (currentTime - lastActivityAt);
    if (remaining <= 0) {
      await expireSession();
      return;
    }

    if (remaining <= WARNING_MS) {
      showWarning(Math.ceil(remaining / 1000));
      const countdown = warning?.element.querySelector("#idle-countdown");
      if (countdown)
        countdown.textContent = String(Math.ceil(remaining / 1000));
    }

    if (currentTime - lastActivityAt < IDLE_TIMEOUT_MS) {
      const lastKeepAlive = readTimestamp(keepAliveKey);
      if (
        !keepAliveInFlight &&
        currentTime - lastKeepAlive >= KEEP_ALIVE_INTERVAL_MS
      ) {
        keepAliveInFlight = true;
        writeTimestamp(keepAliveKey, currentTime);
        try {
          const currentUser = await getCurrentUser();
          if (!currentUser) await handleExpiredSession();
        } catch (error) {
          console.error("Unable to keep the current session alive:", error);
        } finally {
          keepAliveInFlight = false;
        }
      }
    }
  }, 1000);

  stopCurrentTimer = () => {
    window.clearInterval(timer);
    closeWarning();
    for (const eventName of activityEvents) {
      document.removeEventListener(eventName, recordActivity);
    }
    document.removeEventListener("visibilitychange", onVisibilityChange);
    window.removeEventListener("focus", recordActivity);
    window.removeEventListener("storage", onStorage);
  };
}
