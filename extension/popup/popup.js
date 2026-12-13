/**
 * AI Code Reviewer Popup Logic
 */

document.addEventListener("DOMContentLoaded", async () => {
  const authSection = document.getElementById("auth-section");
  const dashboardSection = document.getElementById("dashboard-section");
  const userPill = document.getElementById("user-pill");
  const userAvatar = document.getElementById("user-avatar");
  const userName = document.getElementById("user-name");
  const btnLogout = document.getElementById("btn-logout");
  const btnGithubLogin = document.getElementById("btn-github-login");
  const btnDevLogin = document.getElementById("btn-dev-login");
  const installBanner = document.getElementById("install-banner");
  const btnInstallApp = document.getElementById("btn-install-app");
  const reposList = document.getElementById("repos-list");
  const reviewsList = document.getElementById("reviews-list");
  const btnSyncRepos = document.getElementById("btn-sync-repos");

  // Tab switching
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-content").forEach((c) => c.classList.remove("active"));
      btn.classList.add("active");
      const targetId = btn.getAttribute("data-tab");
      document.getElementById(targetId).classList.add("active");
    });
  });

  async function checkServerHealth() {
    const statusIndicator = document.getElementById("api-status-indicator");
    if (!statusIndicator) return false;
    try {
      const res = await fetch("http://localhost:8000/api/health", { method: "GET" });
      if (res.ok) {
        statusIndicator.innerHTML = '<span class="dot online"></span> API Ready';
        return true;
      } else {
        statusIndicator.innerHTML = '<span class="dot" style="background:#f85149"></span> API Error';
        return false;
      }
    } catch (e) {
      statusIndicator.innerHTML = '<span class="dot" style="background:#f85149"></span> Backend Offline';
      return false;
    }
  }

  // Check login status
  async function init() {
    await checkServerHealth();
    try {
      const token = await ApiClient.getToken();
      if (!token) {
        showAuthView();
        return;
      }

      const me = await ApiClient.getMe();
      showDashboardView(me);
    } catch (err) {
      console.warn("Auth initialization failed:", err);
      showAuthView();
    }
  }

  function showAuthView() {
    authSection.classList.remove("hidden");
    dashboardSection.classList.add("hidden");
    userPill.classList.add("hidden");
  }

  async function showDashboardView(meData) {
    authSection.classList.add("hidden");
    dashboardSection.classList.remove("hidden");
    userPill.classList.remove("hidden");

    const user = meData.user;
    userName.textContent = user.github_username;
    userAvatar.src = user.avatar_url || `https://github.com/${user.github_username}.png`;

    if (!meData.has_app_installed) {
      installBanner.classList.remove("hidden");
    } else {
      installBanner.classList.add("hidden");
    }

    await loadRepositories();
    await loadReviews();
  }

  async function loadRepositories(sync = false) {
    reposList.innerHTML = '<div class="empty-state">Loading repositories...</div>';
    try {
      const repos = await ApiClient.getRepositories(sync);
      if (!repos || repos.length === 0) {
        reposList.innerHTML = `
          <div class="empty-state">
            No repositories found. Ensure you installed the GitHub App on your repositories!
          </div>
        `;
        return;
      }

      reposList.innerHTML = "";
      repos.forEach((repo) => {
        const row = document.createElement("div");
        row.className = "item-row";
        row.innerHTML = `
          <span class="item-name" title="${repo.full_name}">${repo.full_name}</span>
          <label class="switch">
            <input type="checkbox" ${repo.enabled ? "checked" : ""} data-id="${repo.id}">
            <span class="slider"></span>
          </label>
        `;

        const checkbox = row.querySelector("input");
        checkbox.addEventListener("change", async (e) => {
          try {
            await ApiClient.toggleRepository(repo.id, e.target.checked);
          } catch (err) {
            alert(`Failed to update repository settings: ${err.message}`);
            e.target.checked = !e.target.checked;
          }
        });

        reposList.appendChild(row);
      });
    } catch (err) {
      reposList.innerHTML = `<div class="empty-state">Failed to load repositories: ${err.message}</div>`;
    }
  }

  async function loadReviews() {
    reviewsList.innerHTML = '<div class="empty-state">Loading review history...</div>';
    try {
      const reviews = await ApiClient.getReviews();
      if (!reviews || reviews.length === 0) {
        reviewsList.innerHTML = '<div class="empty-state">No reviews yet. Open a PR to trigger review!</div>';
        return;
      }

      reviewsList.innerHTML = "";
      reviews.forEach((review) => {
        const card = document.createElement("div");
        card.className = "review-card";

        let riskClass = "risk-low";
        let riskText = `🟢 ${review.risk_score}/100`;
        if (review.risk_score >= 70) {
          riskClass = "risk-high";
          riskText = `🔴 ${review.risk_score}/100`;
        } else if (review.risk_score >= 35) {
          riskClass = "risk-med";
          riskText = `🟡 ${review.risk_score}/100`;
        }

        card.innerHTML = `
          <div class="review-card-header">
            <span class="review-pr-title">${review.repository_full_name || "Repo"} #${review.pr_number}</span>
            <span class="pill-risk ${riskClass}">${riskText}</span>
          </div>
          <div class="review-summary-snippet">${review.summary || "Review completed."}</div>
          <div style="font-size: 10px; color: #8b949e; display: flex; justify-content: space-between;">
            <span>Verdict: <b>${review.verdict}</b></span>
            <span>${review.issues_count} findings</span>
          </div>
        `;
        reviewsList.appendChild(card);
      });
    } catch (err) {
      reviewsList.innerHTML = `<div class="empty-state">Failed to load reviews: ${err.message}</div>`;
    }
  }

  // Event Listeners
  btnGithubLogin.addEventListener("click", () => {
    chrome.tabs.create({ url: "http://localhost:8000/api/auth/github" });
  });

  btnDevLogin.addEventListener("click", async () => {
    try {
      btnDevLogin.textContent = "Signing in...";
      await ApiClient.devLogin("developer");
      const me = await ApiClient.getMe();
      showDashboardView(me);
    } catch (err) {
      alert(`Dev sign-in failed: ${err.message}`);
    } finally {
      btnDevLogin.textContent = "⚡ One-Click Local Sign In";
    }
  });

  btnInstallApp.addEventListener("click", async () => {
    try {
      const res = await ApiClient.getInstallUrl();
      if (res.install_url) {
        chrome.tabs.create({ url: res.install_url });
      }
    } catch (err) {
      alert(`Could not fetch install URL: ${err.message}`);
    }
  });

  btnSyncRepos.addEventListener("click", async () => {
    btnSyncRepos.querySelector(".sync-icon").style.animation = "spin 0.8s linear infinite";
    await loadRepositories(true);
    btnSyncRepos.querySelector(".sync-icon").style.animation = "none";
  });

  btnLogout.addEventListener("click", async () => {
    await ApiClient.clearToken();
    showAuthView();
  });

  init();
});
