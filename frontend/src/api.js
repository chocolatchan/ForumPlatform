/**
 * Centralized API Client for ForumPlatform Gateway
 * Targets /api/v1 through API Gateway (port 8000).
 * Handles cookie session authentication, CSRF synchronizer token management,
 * and canonical error parsing.
 */

export class ApiClient {
  constructor(baseUrl = "/api/v1") {
    this.baseUrl = baseUrl.replace(/\/$/, "");
    this.csrfToken = null;
    // Access token is kept in memory only; never localStorage/sessionStorage.
    this.accessToken = null;
    this.refreshPromise = null;
  }

  // Auth entry points must never receive a stale access token.
  static tokenFreePaths = [
    "/auth/csrf",
    "/auth/login",
    "/auth/register",
    "/auth/refresh",
    "/auth/recovery",
  ];

  isTokenFreePath(endpoint) {
    const path = endpoint.startsWith("/") ? endpoint : `/${endpoint}`;
    return ApiClient.tokenFreePaths.some(
      (prefix) => path === prefix || path.startsWith(`${prefix}/`)
    );
  }

  getAccessToken() {
    return this.accessToken;
  }

  setAccessToken(token) {
    this.accessToken = token || null;
  }

  clearAccessToken() {
    this.accessToken = null;
  }

  static errorMessages = {
    INVALID_CREDENTIALS: "Those sign-in details are not recognized. Check them and try again.",
    ACCOUNT_BANNED: "This account cannot sign in. Contact support if you think this is a mistake.",
    ACCOUNT_ALREADY_EXISTS: "An account with those details already exists. Try signing in instead.",
    INVALID_OTP: "That verification code is not valid. Check the latest email and try again.",
    OTP_EXPIRED: "That verification code has expired. Request a new code and try again.",
    OTP_ATTEMPTS_EXCEEDED: "Too many verification attempts. Request a new code later.",
    RATE_LIMITED: "Too many attempts. Please wait a moment before trying again.",
    RATE_LIMIT_EXCEEDED: "Too many requests. Please wait a moment and try again.",
    CATEGORY_NOT_FOUND: "That category is no longer available. Choose another category.",
    CATEGORY_SLUG_CONFLICT: "A category with that name already exists.",
    THREAD_NOT_FOUND: "This discussion is no longer available.",
    THREAD_LOCKED: "This discussion is locked and no longer accepts replies.",
    THREAD_REQUIRES_MODERATION: "Threads with active comments require moderator assistance to delete.",
    INVALID_TARGET: "That item cannot be changed with this action.",
    SELF_VOTE_NOT_ALLOWED: "You cannot vote on your own content.",
    DUPLICATE_REPORT: "You have already reported this item.",
    NOTIFICATION_NOT_FOUND: "That notification is no longer available.",
    SERVICE_UNAVAILABLE: "This service is temporarily unavailable. Please try again shortly.",
    VALIDATION_ERROR: "Some information needs attention. Review the form and try again.",
    FORBIDDEN: "You do not have permission to perform this action.",
    UNAUTHORIZED: "Your session has expired. Please sign in again.",
  };

  static friendlyError(code, status) {
    if (ApiClient.errorMessages[code]) return ApiClient.errorMessages[code];
    if (status === 401) return ApiClient.errorMessages.UNAUTHORIZED;
    if (status === 403) return ApiClient.errorMessages.FORBIDDEN;
    if (status === 404) return "The requested item could not be found.";
    if (status === 409) return "This action conflicts with the current state. Refresh and try again.";
    if (status === 429) return ApiClient.errorMessages.RATE_LIMIT_EXCEEDED;
    if (status >= 500) return ApiClient.errorMessages.SERVICE_UNAVAILABLE;
    return "We could not complete that request. Please review your information and try again.";
  }

  /**
   * Fetch a fresh CSRF token from the API Gateway.
   */
  async fetchCsrfToken() {
    try {
      const resp = await fetch(`${this.baseUrl}/auth/csrf`, {
        method: "GET",
        headers: { "Accept": "application/json" },
        credentials: "include",
      });
      if (resp.ok) {
        const data = await resp.json();
        this.csrfToken = data.csrf_token;
        return this.csrfToken;
      }
    } catch (e) {
      console.warn("Failed to fetch CSRF token:", e);
    }
    return null;
  }

  /**
   * Generic API request wrapper with standard credentials and error handling.
   *
   * Adds a Bearer access token when one is held in memory. On TOKEN_EXPIRED it
   * performs a single-flight refresh and retries the original request once.
   * Auth entry points (login/register/refresh/recovery) are never retried.
   */
  async request(endpoint, options = {}) {
    return this.requestOnce(endpoint, options, false);
  }

  async requestOnce(endpoint, options, allowRetry) {
    const url = `${this.baseUrl}${endpoint.startsWith("/") ? "" : "/"}${endpoint}`;
    const headers = {
      "Accept": "application/json",
      ...(options.headers || {}),
    };

    const tokenFree = this.isTokenFreePath(endpoint);
    if (this.accessToken && !tokenFree) {
      headers["Authorization"] = `Bearer ${this.accessToken}`;
    }

    // State-modifying methods require CSRF token. The Gateway skips CSRF for a
    // verified Bearer token, but user-service routes still use the cookie.
    const method = (options.method || "GET").toUpperCase();
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
      if (!this.csrfToken) {
        await this.fetchCsrfToken();
      }
      if (this.csrfToken) {
        headers["X-CSRF-Token"] = this.csrfToken;
      }
      if (options.body && typeof options.body === "object" && !(options.body instanceof FormData)) {
        headers["Content-Type"] = "application/json";
        options = { ...options, body: JSON.stringify(options.body) };
      }
    }

    try {
      const resp = await fetch(url, {
        ...options,
        headers,
        credentials: "include", // Preserves forum_session refresh cookie
      });

      // Handle 204 No Content
      if (resp.status === 204) {
        return { ok: true, status: 204, data: null };
      }

      const contentType = resp.headers.get("content-type") || "";
      let data = null;
      if (contentType.includes("application/json")) {
        data = await resp.json();
      } else {
        const text = await resp.text();
        data = { message: text };
      }

      if (!resp.ok) {
        // Canonical error payload structure: { error: { code, message, details, request_id } }
        const errorCode = data?.error?.code || `HTTP_${resp.status}`;
        const requestId = data?.error?.request_id || resp.headers.get("x-request-id") || null;
        const errorDetails = data?.error?.details || [];

        if (
          resp.status === 401 &&
          errorCode === "TOKEN_EXPIRED" &&
          !allowRetry &&
          !tokenFree
        ) {
          const refreshed = await this.refreshAccessToken();
          if (refreshed) {
            return this.requestOnce(endpoint, options, true);
          }
        }

        return {
          ok: false,
          status: resp.status,
          error: {
            code: errorCode,
            message: ApiClient.friendlyError(errorCode, resp.status),
            details: errorDetails,
            requestId,
            developerMessage: data?.error?.message || data?.message || null,
            raw: data,
          },
        };
      }

      return {
        ok: true,
        status: resp.status,
        data,
      };
    } catch (networkError) {
      return {
        ok: false,
        status: 0,
        error: {
          code: "NETWORK_ERROR",
          message: "We could not reach the ForumPlatform service. Check your connection and try again.",
          developerMessage: networkError.message,
          details: [],
        },
      };
    }
  }

  /**
   * Rotate the refresh cookie and store the new in-memory access token.
   * Concurrent callers share one request (single-flight).
   */
  async refreshAccessToken() {
    if (this.refreshPromise) return this.refreshPromise;

    this.refreshPromise = (async () => {
      try {
        const resp = await fetch(`${this.baseUrl}/auth/refresh`, {
          method: "POST",
          headers: { "Accept": "application/json" },
          credentials: "include",
        });
        if (!resp.ok) {
          this.clearAccessToken();
          return false;
        }
        const data = await resp.json();
        if (data?.access_token) {
          this.setAccessToken(data.access_token);
          return true;
        }
        this.clearAccessToken();
        return false;
      } catch (e) {
        console.warn("Failed to refresh access token:", e);
        this.clearAccessToken();
        return false;
      } finally {
        this.refreshPromise = null;
      }
    })();

    return this.refreshPromise;
  }

  // --- Auth Endpoints ---

  async register(username, email, password) {
    return this.request("/auth/register", {
      method: "POST",
      body: { username, email, password },
    });
  }

  async verifyOtp(email, otp) {
    return this.request("/auth/register/verify", {
      method: "POST",
      body: { email, otp },
    });
  }

  async resendOtp(email) {
    return this.request("/auth/register/resend-otp", {
      method: "POST",
      body: { email },
    });
  }

  async login(loginIdentifier, password) {
    const res = await this.request("/auth/login", {
      method: "POST",
      body: { login: loginIdentifier, password },
    });
    if (res.ok && res.data?.access_token) {
      this.setAccessToken(res.data.access_token);
    }
    return res;
  }

  async requestRecovery(email) {
    return this.request("/auth/recovery/request", {
      method: "POST",
      body: { email },
    });
  }

  async verifyRecovery(email, otp) {
    return this.request("/auth/recovery/verify", {
      method: "POST",
      body: { email, otp },
    });
  }

  async resetPassword(resetToken, newPassword) {
    return this.request("/auth/recovery/reset", {
      method: "POST",
      body: { reset_token: resetToken, new_password: newPassword },
    });
  }

  async logout() {
    const res = await this.request("/auth/logout", {
      method: "POST",
    });
    this.clearAccessToken();
    return res;
  }

  async getSession() {
    return this.request("/auth/session", {
      method: "GET",
    });
  }

  async getProfile() {
    return this.request("/profile", {
      method: "GET",
    });
  }

  async getUserProfile(userId) {
    return this.request(`/users/${userId}`, { method: "GET" });
  }

  async updateProfile(profile) {
    return this.request("/profile", { method: "PATCH", body: profile });
  }

  async changePassword(currentPassword, newPassword) {
    return this.request("/profile/change-password", {
      method: "POST",
      body: {
        current_password: currentPassword,
        new_password: newPassword,
      },
    });
  }

  async setAvatar(imageId) {
    return this.request("/profile/avatar", {
      method: "PUT",
      body: {
        image_id: imageId,
      },
    });
  }

  async deleteAvatar() {
    return this.request("/profile/avatar", {
      method: "DELETE",
    });
  }

  async requestEmailChange(newEmail, password) {
    return this.request("/profile/change-email/request", {
      method: "POST",
      body: {
        new_email: newEmail,
        password: password,
      },
    });
  }

  async verifyEmailChange(otp) {
    return this.request("/profile/change-email/verify", {
      method: "POST",
      body: {
        otp: otp,
      },
    });
  }

  async resendEmailChangeOtp() {
    return this.request("/profile/change-email/resend-otp", {
      method: "POST",
    });
  }

  // --- Content & Forum Endpoints ---

  async getCategories() {
    return this.request("/categories", {
      method: "GET",
    });
  }

  async getCategory(categoryId) {
    return this.request(`/categories/${categoryId}`, { method: "GET" });
  }

  async createCategory(name, slug, description = "") {
    return this.request("/admin/categories", {
      method: "POST",
      body: { name, slug, description },
    });
  }

  async updateCategory(categoryId, changes) {
    return this.request(`/admin/categories/${categoryId}`, { method: "PATCH", body: changes });
  }

  async getOwnReports(limit = 20, cursor = null) {
    const q = new URLSearchParams({ limit: String(limit) });
    if (cursor) q.set("cursor", cursor);
    return this.request(`/reports/mine?${q.toString()}`, { method: "GET" });
  }

  async listModerationActions(limit = 20, cursor = null) {
    const q = new URLSearchParams({ limit: String(limit) });
    if (cursor) q.set("cursor", cursor);
    return this.request(`/moderation/actions?${q.toString()}`, { method: "GET" });
  }

  async applyProactiveModerationAction(payload) {
    return this.request("/moderation/actions", { method: "POST", body: payload });
  }

  async getThreads(limit = 20, cursor = null, categoryId = null) {
    const q = new URLSearchParams({ limit: String(limit) });
    if (cursor) q.set("cursor", cursor);
    if (categoryId) q.set("category_id", categoryId);
    return this.request(`/threads?${q.toString()}`, {
      method: "GET",
    });
  }

  async getThread(threadId) {
    return this.request(`/threads/${threadId}`, {
      method: "GET",
    });
  }

  async recordThreadView(threadId) {
    return this.request(`/threads/${threadId}/view`, {
      method: "POST",
    });
  }

  async createThread(title, body, categoryId, imageIds = []) {
    return this.request("/threads", {
      method: "POST",
      body: { title, body, category_id: categoryId, image_ids: imageIds },
    });
  }

  async uploadImage(file) {
    const formData = new FormData();
    formData.append("file", file);
    return this.request("/uploads/images", {
      method: "POST",
      body: formData,
    });
  }

  async lockThread(threadId, locked = true, reason = "") {
    return this.request(`/threads/${threadId}/lock`, {
      method: "PUT",
      body: { is_locked: locked },
    });
  }

  async pinThread(threadId, pinned = true) {
    return this.request(`/threads/${threadId}/pin`, {
      method: "PUT",
      body: { is_pinned: pinned },
    });
  }

  async deleteThread(threadId) {
    return this.request(`/threads/${threadId}`, {
      method: "DELETE",
    });
  }

  async editThread(threadId, title, body, tags = []) {
    return this.request(`/threads/${threadId}`, { method: "PATCH", body: { title, body, tags } });
  }

  async getComments(threadId, limit = 50, cursor = null) {
    const q = new URLSearchParams({ limit: String(limit) });
    if (cursor) q.set("cursor", cursor);
    return this.request(`/threads/${threadId}/comments?${q.toString()}`, {
      method: "GET",
    });
  }

  async createComment(threadId, body, parentId = null) {
    const payload = { body };
    if (parentId) payload.parent_id = parentId;
    return this.request(`/threads/${threadId}/comments`, {
      method: "POST",
      body: payload,
    });
  }

  async deleteComment(commentId) {
    return this.request(`/comments/${commentId}`, {
      method: "DELETE",
    });
  }

  async editComment(commentId, body) {
    return this.request(`/comments/${commentId}`, { method: "PATCH", body: { body } });
  }

  // --- Interaction Endpoints ---

  async voteThread(threadId, value) {
    // value: 1 for upvote, -1 for downvote (toggling is handled by repeating same value)
    return this.request(`/threads/${threadId}/vote`, {
      method: "PUT",
      body: { value },
    });
  }

  async getThreadVote(threadId) {
    return this.request(`/threads/${threadId}/vote`, { method: "GET" });
  }

  async voteComment(commentId, value) {
    return this.request(`/comments/${commentId}/vote`, {
      method: "PUT",
      body: { value },
    });
  }

  async getCommentVote(commentId) {
    return this.request(`/comments/${commentId}/vote`, { method: "GET" });
  }

  async bookmarkThread(threadId) {
    return this.request(`/threads/${threadId}/bookmark`, {
      method: "PUT",
    });
  }

  async unbookmarkThread(threadId) {
    return this.request(`/threads/${threadId}/bookmark`, {
      method: "DELETE",
    });
  }

  async getBookmarks(limit = 20, cursor = null) {
    const q = new URLSearchParams({ limit: String(limit) });
    if (cursor) q.set("cursor", cursor);
    return this.request(`/profile/bookmarks?${q.toString()}`, {
      method: "GET",
    });
  }

  async getNotifications(limit = 20, cursor = null) {
    const q = new URLSearchParams({ limit: String(limit) });
    if (cursor) q.set("cursor", cursor);
    return this.request(`/notifications?${q.toString()}`, { method: "GET" });
  }

  async getUnreadNotificationCount() {
    return this.request("/notifications/unread-count", { method: "GET" });
  }

  async markNotificationRead(notificationId) {
    return this.request(`/notifications/${notificationId}/read`, { method: "PATCH" });
  }

  async markAllNotificationsRead() {
    return this.request("/notifications/read-all", { method: "POST" });
  }

  async getNotificationPreferences() {
    return this.request("/notifications/preferences", { method: "GET" });
  }

  async updateNotificationPreferences(preferences) {
    return this.request("/notifications/preferences", { method: "PATCH", body: preferences });
  }

  async setBestAnswer(threadId, commentId) {
    return this.request(`/threads/${threadId}/best-answer`, {
      method: "PUT",
      body: { comment_id: commentId },
    });
  }

  // --- Search Endpoints ---

  async searchThreads(query, categoryId = null, tag = null, limit = 20) {
    const q = new URLSearchParams({ q: query, limit: String(limit) });
    if (categoryId) q.set("category_id", categoryId);
    if (tag) q.set("tag", tag);
    return this.request(`/search?${q.toString()}`, {
      method: "GET",
    });
  }

  async getSearchSuggestions(prefix) {
    const q = new URLSearchParams({ q: prefix });
    return this.request(`/search/suggestions?${q.toString()}`, {
      method: "GET",
    });
  }

  // --- User & Reputation Endpoints ---

  async getUserReputation(userId) {
    return this.request(`/users/${userId}/reputation`, {
      method: "GET",
    });
  }

  // --- Admin & Moderation Endpoints ---

  async getAdminUsers(limit = 20) {
    return this.request(`/admin/users?limit=${limit}`, {
      method: "GET",
    });
  }

  async changeUserRole(userId, newRole) {
    return this.request(`/admin/users/${userId}/role`, {
      method: "PATCH",
      body: { role: newRole },
    });
  }

  async getModerationReports(status = "pending", limit = 20) {
    return this.request(`/moderation/reports?status=${status}&limit=${limit}`, {
      method: "GET",
    });
  }

  async getReportDossier(reportId) {
    return this.request(`/moderation/reports/${reportId}`, {
      method: "GET",
    });
  }

  async claimReport(reportId) {
    return this.request(`/moderation/reports/${reportId}/review`, {
      method: "PATCH",
    });
  }

  async resolveReport(reportId, action, reasonNotes = "") {
    return this.request(`/moderation/reports/${reportId}/actions`, {
      method: "POST",
      body: { action, reason: reasonNotes },
    });
  }

  async createReport(targetType, targetId, reason, details = "") {
    return this.request("/reports", {
      method: "POST",
      body: {
        target_type: targetType,
        target_id: targetId,
        reason,
        details,
      },
    });
  }
}
