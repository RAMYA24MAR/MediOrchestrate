/* ==========================================================================
   MediOrchestrate — Application Shell & Auth/API Client (Milestone 2)
   - Secure Bearer token handling (sessionStorage, never logged)
   - Session validation via GET /auth/me
   - Real login (POST /auth/login) & real logout (POST /auth/logout)
   - Responsive 15-module navigation shell
   - Live Dashboard shell connected to GET /dashboard/summary & /system/health
   - Zero mock data, zero fake charts, zero inline event handlers
   ========================================================================== */

(function () {
  "use strict";

  const TOKEN_KEY = "mediorchestrate_session_token";

  const VIEWS = [
    { id: "dashboard",    title: "Dashboard",           section: "Overview" },
    { id: "assistant",    title: "AI Assistant",        section: "Overview" },
    { id: "patients",     title: "Patients",            section: "Clinical & Patients" },
    { id: "history",      title: "Clinical History",    section: "Clinical & Patients" },
    { id: "safety",       title: "Prescription Safety", section: "Clinical & Patients" },
    { id: "coordination", title: "Care Coordination",   section: "Clinical & Patients" },
    { id: "appointments", title: "Appointments",        section: "Scheduling & Operations" },
    { id: "booking",      title: "New Booking",         section: "Scheduling & Operations" },
    { id: "rebooking",    title: "Rebooking",           section: "Scheduling & Operations" },
    { id: "approvals",    title: "Approvals",           section: "Scheduling & Operations" },
    { id: "resources",    title: "Resource Management", section: "Scheduling & Operations" },
    { id: "knowledge",    title: "Knowledge Base",      section: "Knowledge & Governance" },
    { id: "audit",        title: "Audit Logs",          section: "Knowledge & Governance" },
    { id: "status",       title: "System Status",       section: "Knowledge & Governance" },
    { id: "settings",     title: "Settings",            section: "Knowledge & Governance" },
  ];

  const VIEW_MAP = Object.fromEntries(VIEWS.map((v) => [v.id, v]));

  const state = {
    user: null,
    currentView: "dashboard",
    healthTimer: null,
    modalConfirmHandler: null,
    activePatient: null,
    rebookTargetId: null,
    booted: false,
  };

  window.MediModules = window.MediModules || {};

  /* --------------------------------------------------------------------------
     DOM Helpers
     -------------------------------------------------------------------------- */
  const $ = (id) => document.getElementById(id);

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initials(name) {
    const clean = (name || "").trim();
    if (!clean) return "--";
    const parts = clean.split(/\s+/);
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  }

  function toast(message, tone = "info") {
    const container = $("toastContainer");
    const el = document.createElement("div");
    el.className = `toast toast-${tone}`;
    el.textContent = message;
    container.appendChild(el);
    window.setTimeout(() => el.remove(), 4000);
  }

  function badgeClassForStatus(code) {
    const s = String(code || "").toLowerCase();
    if (["approved", "confirmed", "success", "healthy", "online", "ready", "available"].includes(s)) {
      return "badge-success";
    }
    if (["proposed", "waiting_for_approval", "degraded", "stale", "pending"].includes(s)) {
      return "badge-warning";
    }
    if (["rejected", "cancelled", "error", "offline", "unavailable", "failed"].includes(s)) {
      return "badge-danger";
    }
    if (["rebooked"].includes(s)) {
      return "badge-info";
    }
    return "badge-neutral";
  }

  function todayIso() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function isPastDate(dateStr) {
    if (!dateStr) return false;
    return String(dateStr).slice(0, 10) < todayIso();
  }

  function renderJsonDetails(obj, summary = "Show raw API response JSON") {
    return `
      <details class="inline-details">
        <summary>${escapeHtml(summary)}</summary>
        <pre class="raw-json">${escapeHtml(JSON.stringify(obj, null, 2))}</pre>
      </details>
    `;
  }

  function formatDateTime(value) {
    if (!value) return "—";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return String(value);
    return d.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  /* --------------------------------------------------------------------------
     Session Token Storage (never logged to console)
     -------------------------------------------------------------------------- */
  function getToken() {
    try {
      return window.sessionStorage.getItem(TOKEN_KEY) || null;
    } catch {
      return null;
    }
  }

  function setToken(token) {
    try {
      if (token) {
        window.sessionStorage.setItem(TOKEN_KEY, token);
      } else {
        window.sessionStorage.removeItem(TOKEN_KEY);
      }
    } catch {
      // sessionStorage unavailable
    }
  }

  /* --------------------------------------------------------------------------
     Authenticated API Client
     -------------------------------------------------------------------------- */
  async function apiFetch(path, options = {}) {
    const { skipAuthRedirect = false, headers: customHeaders = {}, ...rest } = options;
    const token = getToken();
    const headers = {
      Accept: "application/json",
      ...customHeaders,
    };

    if (rest.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    const response = await fetch(path, { ...rest, headers });

    let data = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      data = await response.json();
    } else {
      data = await response.text();
    }

    if (response.status === 401 && !skipAuthRedirect) {
      handleUnauthorized("Your session has expired or is no longer valid. Please sign in again.");
      const err = new Error((data && data.detail) || "Unauthorized");
      err.status = 401;
      err.data = data;
      throw err;
    }

    if (!response.ok) {
      const msg =
        (data && typeof data === "object" && (data.detail || data.message)) ||
        `Request failed (HTTP ${response.status}).`;
      const err = new Error(msg);
      err.status = response.status;
      err.data = data;
      throw err;
    }

    return data;
  }

  /* --------------------------------------------------------------------------
     Modal Utilities
     -------------------------------------------------------------------------- */
  function openModal({ title, bodyHtml, confirmLabel = "Confirm", confirmClass = "btn-primary", hideConfirm = false, wide = false, onConfirm }) {
    $("modalTitle").textContent = title;
    $("modalBody").innerHTML = bodyHtml;
    const modalEl = $("modalOverlay").querySelector(".modal");
    modalEl.classList.toggle("modal-wide", Boolean(wide));
    const confirmBtn = $("modalConfirmBtn");
    confirmBtn.textContent = confirmLabel;
    confirmBtn.className = `btn ${confirmClass} btn-sm`;
    confirmBtn.classList.toggle("hidden", Boolean(hideConfirm));
    $("modalCancelBtn").textContent = hideConfirm ? "Close" : "Cancel";
    state.modalConfirmHandler = onConfirm || null;
    $("modalOverlay").classList.remove("hidden");
    (hideConfirm ? $("modalCancelBtn") : confirmBtn).focus();
  }

  function closeModal() {
    $("modalOverlay").classList.add("hidden");
    state.modalConfirmHandler = null;
  }

  /* --------------------------------------------------------------------------
     View Switching: Boot / Login / App Shell
     -------------------------------------------------------------------------- */
  function showLogin(message = "") {
    stopHealthPolling();
    $("bootLoader").classList.add("hidden");
    $("appShell").classList.add("hidden");
    $("loginView").classList.remove("hidden");
    setLoginAlert(message);
    probeBasicHealth();
    $("loginUsername").focus();
  }

  function showApp(user) {
    state.user = user;
    $("bootLoader").classList.add("hidden");
    $("loginView").classList.add("hidden");
    $("appShell").classList.remove("hidden");

    const avatarText = initials(user.full_name || user.username);
    $("sidebarAvatar").textContent = avatarText;
    $("sidebarUserName").textContent = user.full_name || user.username;
    $("sidebarUserRole").textContent = user.role || "staff";

    $("headerAvatar").textContent = avatarText;
    $("headerUserName").textContent = user.full_name || user.username;
    $("headerUserRole").textContent = user.role || "staff";

    const hashView = (window.location.hash || "").replace(/^#/, "").trim();
    const initialView = VIEW_MAP[hashView] ? hashView : "dashboard";
    navigate(initialView, { replaceHash: true });
    refreshHeaderHealth();
    startHealthPolling();
  }

  function setLoginAlert(message) {
    const alert = $("loginAlert");
    if (!message) {
      alert.textContent = "";
      alert.classList.add("hidden");
      return;
    }
    alert.textContent = message;
    alert.classList.remove("hidden");
  }

  function handleUnauthorized(message) {
    setToken(null);
    state.user = null;
    showLogin(message);
  }

  async function probeBasicHealth() {
    const el = $("loginApiStatus");
    try {
      const data = await apiFetch("/system/health/basic", { skipAuthRedirect: true });
      if (data && data.status === "ok") {
        el.textContent = "API online";
        el.style.color = "var(--success)";
      } else {
        el.textContent = "API degraded";
        el.style.color = "var(--warning)";
      }
    } catch {
      el.textContent = "API unreachable";
      el.style.color = "var(--danger)";
    }
  }

  async function refreshHeaderHealth() {
    if (!getToken()) return;
    const dot = $("headerStatusDot");
    const text = $("headerStatusText");
    try {
      const health = await apiFetch("/system/health");
      if (health.status === "healthy") {
        dot.className = "status-dot online";
        text.textContent = "All systems online";
      } else {
        dot.className = "status-dot degraded";
        text.textContent = "System degraded";
      }
    } catch {
      dot.className = "status-dot offline";
      text.textContent = "Status unavailable";
    }
  }

  function startHealthPolling() {
    stopHealthPolling();
    state.healthTimer = window.setInterval(refreshHeaderHealth, 45000);
  }

  function stopHealthPolling() {
    if (state.healthTimer) {
      window.clearInterval(state.healthTimer);
      state.healthTimer = null;
    }
  }

  /* --------------------------------------------------------------------------
     Responsive Sidebar
     -------------------------------------------------------------------------- */
  function openSidebar() {
    $("sidebar").classList.add("open");
    $("sidebarBackdrop").classList.add("show");
    $("menuToggleBtn").setAttribute("aria-expanded", "true");
  }

  function closeSidebar() {
    $("sidebar").classList.remove("open");
    $("sidebarBackdrop").classList.remove("show");
    $("menuToggleBtn").setAttribute("aria-expanded", "false");
  }

  /* --------------------------------------------------------------------------
     Navigation & Views
     -------------------------------------------------------------------------- */
  function navigate(viewId, options = {}) {
    const view = VIEW_MAP[viewId] || VIEW_MAP.dashboard;
    state.currentView = view.id;

    document.querySelectorAll(".nav-item").forEach((btn) => {
      if (btn.dataset.view === view.id) {
        btn.setAttribute("aria-current", "page");
      } else {
        btn.removeAttribute("aria-current");
      }
    });

    $("pageTitle").textContent = view.title;
    $("pageBreadcrumb").textContent = `MediOrchestrate / ${view.section}`;

    if (options.replaceHash) {
      window.history.replaceState(null, "", `#${view.id}`);
    } else if (window.location.hash !== `#${view.id}`) {
      window.location.hash = `#${view.id}`;
    }

    closeSidebar();

    if (view.id === "dashboard") {
      renderDashboardView();
    } else if (typeof window.MediModules[view.id] === "function") {
      window.MediModules[view.id]($("mainContent"));
    } else {
      renderModuleShellView(view);
    }
  }

  function renderModuleShellView(view) {
    const main = $("mainContent");
    main.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">${escapeHtml(view.title)}</h2>
            <p class="card-subtitle">${escapeHtml(view.section)}</p>
          </div>
          <span class="badge badge-info">${escapeHtml(view.milestone || "Queued")}</span>
        </div>
        <div class="card-body">
          <div class="empty-state">
            <div class="empty-state-icon" aria-hidden="true">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
                <circle cx="12" cy="12" r="9"/>
                <line x1="12" y1="8" x2="12" y2="12"/>
                <line x1="12" y1="16" x2="12.01" y2="16"/>
              </svg>
            </div>
            <h3>${escapeHtml(view.title)} module shell ready</h3>
            <p>${escapeHtml(view.desc)}</p>
            <div style="margin-top:18px; display:flex; justify-content:center; gap:10px; flex-wrap:wrap;">
              <button type="button" class="btn btn-primary btn-sm" id="backToDashboardBtn">
                Back to Dashboard
              </button>
            </div>
          </div>
        </div>
      </div>
    `;
    const backBtn = $("backToDashboardBtn");
    if (backBtn) {
      backBtn.addEventListener("click", () => navigate("dashboard"));
    }
  }

  async function renderDashboardView() {
    const main = $("mainContent");
    main.innerHTML = `
      <div class="page-toolbar">
        <p>Live operational overview sourced directly from PostgreSQL and local AI health checks.</p>
        <button type="button" class="btn btn-ghost btn-sm" id="refreshDashboardBtn">
          Refresh data
        </button>
      </div>
      <div id="dashboardContent">
        <div class="card">
          <div class="loading-state" role="status" aria-live="polite">
            <span class="spinner" aria-hidden="true"></span>
            <span>Loading live operational summary…</span>
          </div>
        </div>
      </div>
    `;

    $("refreshDashboardBtn").addEventListener("click", () => {
      renderDashboardView();
      refreshHeaderHealth();
    });

    try {
      const [summary, health, approvalsData] = await Promise.all([
        apiFetch("/dashboard/summary"),
        apiFetch("/system/health"),
        apiFetch("/approvals?status=pending&limit=500"),
      ]);

      // Ignore stale render if user navigated away during fetch
      if (state.currentView !== "dashboard") return;

      const c = summary.counts || {};
      const allPending = approvalsData.pending || [];
      const today = summary.date || todayIso();
      const actionablePending = allPending.filter((a) => !a.appointment_date || String(a.appointment_date).slice(0, 10) >= today);
      const historicalPending = allPending.filter((a) => a.appointment_date && String(a.appointment_date).slice(0, 10) < today);
      const previewList = actionablePending.slice(0, 5);
      const activity = summary.recent_activity || [];
      const comps = health.components || {};
      const conflictCount = c.resource_conflicts ?? 0;

      const alertItems = [];
      if (actionablePending.length > 0) {
        alertItems.push(`
          <div class="alert alert-warning">
            <strong>Actionable Approvals:</strong>
            <span>${escapeHtml(actionablePending.length)} appointment proposal(s) dated today or upcoming await human review.</span>
          </div>`);
      }
      if (conflictCount > 0) {
        alertItems.push(`
          <div class="alert alert-danger">
            <strong>Resource Conflict Alert:</strong>
            <span>${escapeHtml(conflictCount)} overlapping hospital resource conflict(s) detected.</span>
          </div>`);
      }
      if (historicalPending.length > 0) {
        alertItems.push(`
          <div class="alert alert-info">
            <strong>Historical Records Notice:</strong>
            <span>${escapeHtml(historicalPending.length)} past-dated pending proposal(s) remain in the database for audit preservation. They are separated from today's actionable queue.</span>
          </div>`);
      }
      if (!alertItems.length) {
        alertItems.push(`<div class="alert alert-success">No actionable pending proposals or active resource conflicts right now.</div>`);
      }
      const alertsHtml = alertItems.join("");

      const pendingRowsHtml = previewList.length
        ? `
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Patient</th>
                  <th>Department</th>
                  <th>Date</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${previewList
                  .map(
                    (a) => `
                      <tr>
                        <td class="mono">#${escapeHtml(a.appointment_id)}</td>
                        <td class="mono">${escapeHtml(a.subject_id)}</td>
                        <td>${escapeHtml(a.department_name || "—")}</td>
                        <td>${escapeHtml(a.appointment_date || "—")}</td>
                        <td><span class="badge ${badgeClassForStatus(a.status_code)}">${escapeHtml(a.status_code)}</span></td>
                      </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>`
        : `<div class="empty-state">
            <p>No upcoming or today-dated proposals awaiting approval.</p>
            ${
              historicalPending.length > 0
                ? `<p style="margin-top:6px;">${escapeHtml(historicalPending.length)} historical past-dated proposal(s) can be inspected in <strong>Approvals → Historical</strong>.</p>`
                : ""
            }
          </div>`;

      const activityRowsHtml = activity.length
        ? `
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Actor</th>
                  <th>Action</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${activity
                  .map(
                    (log) => `
                      <tr>
                        <td>${escapeHtml(formatDateTime(log.event_time))}</td>
                        <td class="mono">${escapeHtml(log.actor || "—")}</td>
                        <td>${escapeHtml(log.tool_invoked || "—")}</td>
                        <td><span class="badge ${badgeClassForStatus(log.approval_status)}">${escapeHtml(log.approval_status || log.result || "—")}</span></td>
                      </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>`
        : `<div class="empty-state"><p>No audit log entries recorded yet.</p></div>`;

      const compList = [
        ["FastAPI Backend", comps.fastapi?.status || "unknown"],
        ["PostgreSQL Database", comps.postgresql?.status || "unknown"],
        ["Ollama Server", comps.ollama?.status || "unknown"],
        [`LLM (${comps.llm_model?.model || "llama3.1"})`, comps.llm_model?.status || "unknown"],
        [`Embeddings (${comps.embedding_model?.model || "nomic-embed-text"})`, comps.embedding_model?.status || "unknown"],
        [`RAG Vector Index (${comps.rag_index?.chunk_count ?? 0} chunks)`, comps.rag_index?.status || "unknown"],
      ];

      $("dashboardContent").innerHTML = `
        ${alertsHtml}

        <div class="kpi-grid">
          <div class="kpi-card tone-primary">
            <span class="kpi-label">Total Patients</span>
            <span class="kpi-value">${escapeHtml(c.total_patients ?? 0)}</span>
            <span class="kpi-meta">${escapeHtml(c.mimic_patients ?? 0)} MIMIC · ${escapeHtml(c.registered_patients ?? 0)} registered</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">Appointments Today</span>
            <span class="kpi-value">${escapeHtml(c.appointments_today ?? 0)}</span>
            <span class="kpi-meta">${escapeHtml(today)}</span>
          </div>
          <div class="kpi-card ${actionablePending.length > 0 ? "tone-warning" : ""}">
            <span class="kpi-label">Actionable Pending</span>
            <span class="kpi-value">${escapeHtml(actionablePending.length)}</span>
            <span class="kpi-meta">Today &amp; upcoming proposals</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">Historical Pending</span>
            <span class="kpi-value">${escapeHtml(historicalPending.length)}</span>
            <span class="kpi-meta">Past-dated · unreviewed (${escapeHtml(c.pending_proposals ?? allPending.length)} total)</span>
          </div>
          <div class="kpi-card tone-success">
            <span class="kpi-label">Approved</span>
            <span class="kpi-value">${escapeHtml(c.approved_appointments ?? 0)}</span>
            <span class="kpi-meta">${escapeHtml(c.rejected_appointments ?? 0)} rejected · ${escapeHtml(c.rebooked_appointments ?? 0)} rebooked</span>
          </div>
          <div class="kpi-card ${conflictCount > 0 ? "tone-danger" : ""}">
            <span class="kpi-label">Resource Conflicts</span>
            <span class="kpi-value">${escapeHtml(conflictCount)}</span>
            <span class="kpi-meta">Active overlap check</span>
          </div>
        </div>

        <div class="card mb-md">
          <div class="card-body action-row" style="justify-content:space-between;">
            <span style="font-size:13px; color:var(--muted); font-weight:600;">Quick Workflows</span>
            <div class="action-row">
              <button type="button" class="btn btn-primary btn-sm" id="dashGoAssistant">Open AI Assistant</button>
              <button type="button" class="btn btn-secondary btn-sm" id="dashGoBooking">New Booking</button>
              <button type="button" class="btn btn-ghost btn-sm" id="dashGoPatients">Patients</button>
              <button type="button" class="btn btn-ghost btn-sm" id="dashGoKnowledge">Knowledge Base</button>
            </div>
          </div>
        </div>

        <div class="grid-2" style="margin-bottom:18px;">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Actionable Approvals Preview</h2>
                <p class="card-subtitle">Today &amp; upcoming proposals only (past-dated separated)</p>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" id="dashGoApprovals">Open Queue</button>
            </div>
            <div class="card-body" style="padding:0;">${pendingRowsHtml}</div>
          </section>

          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">System &amp; AI Health</h2>
                <p class="card-subtitle">Live probe via GET /system/health</p>
              </div>
              <span class="badge ${badgeClassForStatus(health.status)}">${escapeHtml(health.status || "unknown")}</span>
            </div>
            <div class="card-body" style="padding:0;">
              <div class="table-wrap">
                <table class="table">
                  <thead>
                    <tr>
                      <th>Component</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${compList
                      .map(
                        ([label, st]) => `
                          <tr>
                            <td>${escapeHtml(label)}</td>
                            <td><span class="badge ${badgeClassForStatus(st)}">${escapeHtml(st)}</span></td>
                          </tr>`
                      )
                      .join("")}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        </div>

        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Recent Audit Activity</h2>
              <p class="card-subtitle">Most recent persisted entries from audit_logs</p>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" id="dashGoAudit">Open Audit Logs</button>
          </div>
          <div class="card-body" style="padding:0;">${activityRowsHtml}</div>
        </section>
      `;

      $("dashGoAssistant").addEventListener("click", () => navigate("assistant"));
      $("dashGoBooking").addEventListener("click", () => navigate("booking"));
      $("dashGoPatients").addEventListener("click", () => navigate("patients"));
      $("dashGoKnowledge").addEventListener("click", () => navigate("knowledge"));
      $("dashGoApprovals").addEventListener("click", () => navigate("approvals"));
      $("dashGoAudit").addEventListener("click", () => navigate("audit"));
    } catch (err) {
      if (err.status === 401 || state.currentView !== "dashboard") return;
      $("dashboardContent").innerHTML = `
        <div class="alert alert-danger" role="alert">
          <strong>Could not load dashboard data:</strong>
          <span>${escapeHtml(err.message)}</span>
        </div>
      `;
    }
  }

  /* --------------------------------------------------------------------------
     Authentication Flows
     -------------------------------------------------------------------------- */
  async function handleLoginSubmit(event) {
    event.preventDefault();
    const username = $("loginUsername").value.trim();
    const password = $("loginPassword").value;

    if (!username || !password) {
      setLoginAlert("Please enter both your username and password.");
      return;
    }

    const btn = $("loginSubmitBtn");
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" aria-hidden="true"></span> Signing in…`;
    setLoginAlert("");

    try {
      const data = await apiFetch("/auth/login", {
        method: "POST",
        skipAuthRedirect: true,
        body: JSON.stringify({ username, password }),
      });

      if (!data || !data.access_token || !data.user) {
        throw new Error("Unexpected authentication response from server.");
      }

      setToken(data.access_token);
      $("loginPassword").value = "";
      toast(`Signed in as ${data.user.full_name || data.user.username}.`, "success");
      showApp(data.user);
    } catch (err) {
      setLoginAlert(err.message || "Invalid username or password.");
      $("loginPassword").focus();
    } finally {
      btn.disabled = false;
      btn.textContent = "Sign in";
    }
  }

  async function performLogout() {
    try {
      if (getToken()) {
        await apiFetch("/auth/logout", { method: "POST", skipAuthRedirect: true });
      }
    } catch {
      // Clear local session regardless of network outcome
    }
    setToken(null);
    state.user = null;
    window.history.replaceState(null, "", window.location.pathname);
    showLogin("");
    toast("You have been signed out.", "info");
  }

  async function bootstrap() {
    const token = getToken();
    if (!token) {
      showLogin("");
      return;
    }

    try {
      const data = await apiFetch("/auth/me", { skipAuthRedirect: true });
      if (!data || !data.user) {
        throw new Error("Invalid session response.");
      }
      showApp(data.user);
    } catch {
      setToken(null);
      showLogin("Your previous session is no longer valid. Please sign in again.");
    }
  }

  /* --------------------------------------------------------------------------
     Event Wiring
     -------------------------------------------------------------------------- */
  function wireEvents() {
    $("loginForm").addEventListener("submit", handleLoginSubmit);

    $("togglePasswordBtn").addEventListener("click", () => {
      const input = $("loginPassword");
      const btn = $("togglePasswordBtn");
      const showing = input.type === "text";
      input.type = showing ? "password" : "text";
      btn.setAttribute("aria-pressed", String(!showing));
      btn.setAttribute("aria-label", showing ? "Show password" : "Hide password");
    });

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.dataset.view));
    });

    $("menuToggleBtn").addEventListener("click", openSidebar);
    $("sidebarCloseBtn").addEventListener("click", closeSidebar);
    $("sidebarBackdrop").addEventListener("click", closeSidebar);

    const requestLogout = () => {
      openModal({
        title: "Sign out",
        bodyHtml: "<p style='margin:0;'>Are you sure you want to sign out? Your server-side session token will be revoked immediately.</p>",
        confirmLabel: "Sign out",
        confirmClass: "btn-danger",
        onConfirm: async () => {
          closeModal();
          await performLogout();
        },
      });
    };

    $("headerLogoutBtn").addEventListener("click", requestLogout);
    $("sidebarLogoutBtn").addEventListener("click", requestLogout);

    $("modalCloseBtn").addEventListener("click", closeModal);
    $("modalCancelBtn").addEventListener("click", closeModal);
    $("modalOverlay").addEventListener("click", (e) => {
      if (e.target === $("modalOverlay")) closeModal();
    });
    $("modalConfirmBtn").addEventListener("click", async () => {
      if (typeof state.modalConfirmHandler === "function") {
        await state.modalConfirmHandler();
      } else {
        closeModal();
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (!$("modalOverlay").classList.contains("hidden")) {
          closeModal();
        } else if ($("sidebar").classList.contains("open")) {
          closeSidebar();
        }
      }
    });

    window.addEventListener("hashchange", () => {
      if (!state.user) return;
      const hashView = (window.location.hash || "").replace(/^#/, "").trim();
      if (VIEW_MAP[hashView] && hashView !== state.currentView) {
        navigate(hashView, { replaceHash: true });
      }
    });
  }

  // Expose shared helpers for operational UI modules
  window.MediOrchestrate = {
    apiFetch,
    escapeHtml,
    toast,
    openModal,
    closeModal,
    badgeClassForStatus,
    formatDateTime,
    todayIso,
    isPastDate,
    renderJsonDetails,
    navigate,
    refreshHeaderHealth,
    performLogout,
    getUser: () => state.user,
    getCurrentView: () => state.currentView,
    setActivePatient: (p) => { state.activePatient = p || null; },
    getActivePatient: () => state.activePatient,
    setRebookTargetId: (id) => { state.rebookTargetId = id || null; },
    consumeRebookTargetId: () => {
      const v = state.rebookTargetId;
      state.rebookTargetId = null;
      return v;
    },
    hasRole: (...roles) => Boolean(state.user && roles.includes(state.user.role)),
  };

  document.addEventListener("DOMContentLoaded", () => {
    wireEvents();
    bootstrap();
  });
})();
