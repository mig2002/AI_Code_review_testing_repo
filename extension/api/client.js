const API_BASE_URL = "http://localhost:8000";

const ApiClient = {
  async getToken() {
    return new Promise((resolve) => {
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        chrome.storage.local.get(["auth_token"], (result) => {
          resolve(result.auth_token || null);
        });
      } else {
        resolve(localStorage.getItem("auth_token") || null);
      }
    });
  },

  async setToken(token) {
    return new Promise((resolve) => {
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        chrome.storage.local.set({ auth_token: token }, () => resolve());
      } else {
        localStorage.setItem("auth_token", token);
        resolve();
      }
    });
  },

  async clearToken() {
    return new Promise((resolve) => {
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        chrome.storage.local.remove(["auth_token"], () => resolve());
      } else {
        localStorage.removeItem("auth_token");
        resolve();
      }
    });
  },

  async request(endpoint, options = {}) {
    const token = await this.getToken();
    const headers = {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    };

    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }

    let response;
    try {
      response = await fetch(`${API_BASE_URL}${endpoint}`, {
        ...options,
        headers,
      });
    } catch (networkErr) {
      throw new Error(`Cannot connect to backend at ${API_BASE_URL}. Ensure the backend server is running!`);
    }

    if (response.status === 401) {
      await this.clearToken();
      throw new Error("UNAUTHORIZED");
    }

    if (!response.ok) {
      const err = await response.json().catch(() => ({ detail: "Network error" }));
      throw new Error(err.detail || `Request failed with status ${response.status}`);
    }

    return response.json();
  },

  async getMe() {
    return this.request("/api/me");
  },

  async getInstallUrl() {
    return this.request("/api/auth/install-url");
  },

  async devLogin(username = "dev_user") {
    const data = await this.request(`/api/auth/dev-login?github_username=${encodeURIComponent(username)}`, {
      method: "POST",
    });
    if (data.access_token) {
      await this.setToken(data.access_token);
    }
    return data;
  },

  async getRepositories(sync = false) {
    return this.request(`/api/repositories?sync=${sync}`);
  },

  async toggleRepository(repoId, enabled) {
    return this.request(`/api/repositories/${repoId}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    });
  },

  async getReviews(repositoryId = null, prNumber = null) {
    let query = "";
    const params = [];
    if (repositoryId) params.push(`repository_id=${repositoryId}`);
    if (prNumber) params.push(`pr_number=${prNumber}`);
    if (params.length > 0) query = `?${params.join("&")}`;
    return this.request(`/api/reviews${query}`);
  },

  async getReviewDetail(reviewId) {
    return this.request(`/api/reviews/${reviewId}`);
  },

  async getJobStatus(jobId) {
    return this.request(`/api/jobs/${jobId}`);
  },
};

if (typeof window !== "undefined") {
  window.ApiClient = ApiClient;
}
if (typeof module !== "undefined" && module.exports) {
  module.exports = ApiClient;
}
