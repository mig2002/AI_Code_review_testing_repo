/**
 * Automatically captures auth token from GitHub callback page and saves it to chrome.storage.local
 */
(() => {
  function syncAuthToken() {
    const tokenElement = document.getElementById("ai-auth-token");
    if (!tokenElement) return;

    const token = tokenElement.textContent.trim();
    if (token) {
      chrome.storage.local.set({ auth_token: token }, () => {
        console.log("AI Code Reviewer: Successfully saved auth token to extension storage.");
        const banner = document.getElementById("sync-status");
        if (banner) {
          banner.style.display = "block";
          banner.innerHTML = "<b>✓ Extension connected!</b> You can now close this tab and open the extension.";
        }
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", syncAuthToken);
  } else {
    syncAuthToken();
  }
})();
