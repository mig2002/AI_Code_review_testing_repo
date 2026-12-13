/**
 * AI Code Reviewer Background Service Worker (Manifest V3)
 */

chrome.runtime.onInstalled.addListener(() => {
  console.log("AI Code Reviewer extension installed.");
});

// Handle messages from content script or popup
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (request.type === "CHECK_PR_REVIEW") {
    const { owner, repo, pullNumber } = request;
    // Proxy query to backend API
    chrome.storage.local.get(["auth_token"], async (result) => {
      const token = result.auth_token;
      if (!token) {
        sendResponse({ success: false, reason: "NOT_AUTHENTICATED" });
        return;
      }

      try {
        const fullName = `${owner}/${repo}`;
        const res = await fetch(`http://localhost:8000/api/reviews?pr_number=${pullNumber}`, {
          headers: {
            "Authorization": `Bearer ${token}`,
            "Content-Type": "application/json",
          },
        });

        if (res.ok) {
          const reviews = await res.json();
          // Find matching review for repo
          const matching = reviews.find((r) => r.repository_full_name === fullName || !r.repository_full_name);
          sendResponse({ success: true, review: matching || null });
        } else {
          sendResponse({ success: false, reason: `HTTP_${res.status}` });
        }
      } catch (err) {
        sendResponse({ success: false, reason: err.message });
      }
    });

    return true; // Keep message channel open for async response
  }
});
