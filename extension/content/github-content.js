/**
 * Non-intrusive GitHub PR page status badge
 */
(() => {
  const prPathRegex = /^https:\/\/github\.com\/([^/]+)\/([^/]+)\/pull\/(\d+)/;
  const match = window.location.href.match(prPathRegex);

  if (!match) return;

  const [, owner, repo, pullNumber] = match;

  function renderReviewBanner(review) {
    if (document.getElementById("ai-code-review-banner")) return;

    const banner = document.createElement("div");
    banner.id = "ai-code-review-banner";
    banner.className = "ai-review-banner";

    let riskBadgeClass = "badge-low";
    let riskBadgeText = `🟢 Low Risk (${review.risk_score}/100)`;
    if (review.risk_score >= 70) {
      riskBadgeClass = "badge-high";
      riskBadgeText = `🔴 High Risk (${review.risk_score}/100)`;
    } else if (review.risk_score >= 35) {
      riskBadgeClass = "badge-med";
      riskBadgeText = `🟡 Moderate Risk (${review.risk_score}/100)`;
    }

    banner.innerHTML = `
      <div class="ai-review-content">
        <div class="ai-review-header">
          <span class="ai-review-logo">🤖 AI Code Review</span>
          <span class="ai-review-badge ${riskBadgeClass}">${riskBadgeText}</span>
          <span class="ai-review-verdict">${review.verdict}</span>
        </div>
        <p class="ai-review-summary">${review.summary || "No summary provided."}</p>
        <div class="ai-review-footer">
          <span>Found <b>${review.issues_count || 0}</b> issues across 5 quality levels</span>
        </div>
      </div>
    `;

    // Insert banner above the discussion timeline
    const targetContainer = document.querySelector("#discussion_bucket") || document.querySelector(".pull-discussion-timeline");
    if (targetContainer) {
      targetContainer.insertBefore(banner, targetContainer.firstChild);
    } else {
      document.body.appendChild(banner);
    }
  }

  // Ask service worker to check if review exists for this PR
  try {
    chrome.runtime.sendMessage(
      { type: "CHECK_PR_REVIEW", owner, repo, pullNumber },
      (response) => {
        if (chrome.runtime.lastError) {
          return;
        }
        if (response && response.success && response.review) {
          renderReviewBanner(response.review);
        }
      }
    );
  } catch (err) {
    // Extension context invalidated or not loaded
  }
})();

