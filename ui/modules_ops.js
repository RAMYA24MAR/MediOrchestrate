/* ==========================================================================
   MediOrchestrate — Operations & Governance Modules
   Modules: Appointments, New Booking, Rebooking, Approvals,
            Resource Management, Knowledge Base, Audit Logs,
            System Status, Settings
   All actions connect directly to real FastAPI endpoints. Zero mock data.
   ========================================================================== */

(function () {
  "use strict";

  window.MediModules = window.MediModules || {};
  const MO = () => window.MediOrchestrate;
  const el = (id) => document.getElementById(id);

  function dateTimingBadge(dateStr) {
    if (!dateStr) return "";
    const d = String(dateStr).slice(0, 10);
    const today = MO().todayIso();
    if (d < today) return `<span class="badge badge-neutral">Historical</span>`;
    if (d === today) return `<span class="badge badge-primary">Today</span>`;
    return `<span class="badge badge-info">Upcoming</span>`;
  }

  /* ========================================================================
     MODULE: APPOINTMENTS (Upcoming / Historical / All + filters)
     ======================================================================== */
  window.MediModules.appointments = async function renderAppointments(container) {
    const esc = MO().escapeHtml;
    const today = MO().todayIso();
    let viewScope = "all"; // upcoming | historical | all
    let offset = 0;
    const limit = 25;

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Live appointment directory from PostgreSQL. Historical past-dated records are preserved and clearly tagged.</p>
        <button type="button" class="btn btn-primary btn-sm" id="apptNewBookingBtn">New Booking</button>
      </div>
      <div class="tabs" id="apptScopeTabs">
        <button type="button" class="tab-btn" data-scope="upcoming">Upcoming &amp; Today</button>
        <button type="button" class="tab-btn" data-scope="historical">Historical (Past-Dated)</button>
        <button type="button" class="tab-btn active" data-scope="all">All Records</button>
      </div>
      <div class="filter-bar">
        <div class="filter-group">
          <label class="label" for="apptSearch">Search ID / Patient / Doctor</label>
          <input id="apptSearch" type="text" class="input" placeholder="Search…">
        </div>
        <div class="filter-group" style="max-width:170px;">
          <label class="label" for="apptStatus">Status</label>
          <select id="apptStatus" class="select">
            <option value="">All statuses</option>
            <option value="proposed">Proposed</option>
            <option value="waiting_for_approval">Waiting for approval</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="rebooked">Rebooked</option>
            <option value="confirmed">Confirmed</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </div>
        <div class="filter-group" style="max-width:180px;">
          <label class="label" for="apptDept">Department</label>
          <select id="apptDept" class="select"><option value="">All departments</option></select>
        </div>
        <div class="filter-group" style="max-width:155px;">
          <label class="label" for="apptFrom">From date</label>
          <input id="apptFrom" type="date" class="input">
        </div>
        <div class="filter-group" style="max-width:155px;">
          <label class="label" for="apptTo">To date</label>
          <input id="apptTo" type="date" class="input">
        </div>
        <div class="filter-actions">
          <button type="button" class="btn btn-primary btn-sm" id="apptApplyBtn">Filter</button>
          <button type="button" class="btn btn-ghost btn-sm" id="apptResetBtn">Reset</button>
        </div>
      </div>
      <div class="card" id="apptTableCard"><div class="loading-state"><span class="spinner"></span><span>Loading appointments…</span></div></div>
    `;

    el("apptNewBookingBtn").addEventListener("click", () => MO().navigate("booking"));

    try {
      const depts = await MO().apiFetch("/departments");
      (depts.departments || []).forEach((d) => {
        const opt = document.createElement("option");
        opt.value = d.department_id;
        opt.textContent = d.department_name;
        el("apptDept").appendChild(opt);
      });
    } catch {
      // keep default option
    }

    function applyScopeDates(scope) {
      if (scope === "upcoming") {
        el("apptFrom").value = today;
        el("apptTo").value = "";
      } else if (scope === "historical") {
        const y = new Date();
        y.setDate(y.getDate() - 1);
        const ys = `${y.getFullYear()}-${String(y.getMonth() + 1).padStart(2, "0")}-${String(y.getDate()).padStart(2, "0")}`;
        el("apptFrom").value = "";
        el("apptTo").value = ys;
      } else {
        el("apptFrom").value = "";
        el("apptTo").value = "";
      }
    }

    async function load() {
      const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
      const search = el("apptSearch").value.trim();
      const status = el("apptStatus").value;
      const dept = el("apptDept").value;
      const df = el("apptFrom").value;
      const dt = el("apptTo").value;
      if (search) params.set("search", search);
      if (status) params.set("status_code", status);
      if (dept) params.set("department_id", dept);
      if (df) params.set("date_from", df);
      if (dt) params.set("date_to", dt);

      el("apptTableCard").innerHTML = `<div class="loading-state"><span class="spinner"></span><span>Loading appointments…</span></div>`;
      try {
        const data = await MO().apiFetch(`/appointments?${params.toString()}`);
        const rows = data.appointments || [];
        if (!rows.length) {
          el("apptTableCard").innerHTML = `<div class="empty-state"><h3>No matching appointments</h3><p>Try switching between Upcoming, Historical, and All Records, or clear filters.</p></div>`;
          return;
        }
        el("apptTableCard").innerHTML = `
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Patient</th>
                  <th>Doctor</th>
                  <th>Department</th>
                  <th>Date &amp; Time</th>
                  <th>Timeline</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                ${rows.map((a) => `
                  <tr>
                    <td class="mono"><strong>#${esc(a.appointment_id)}</strong></td>
                    <td class="mono">${esc(a.subject_id)}${a.patient_name ? `<div style="font-family:var(--font-sans); font-size:11.5px; color:var(--muted);">${esc(a.patient_name)}</div>` : ""}</td>
                    <td>${esc(a.doctor_name || "—")}</td>
                    <td>${esc(a.department_name || "—")}</td>
                    <td class="mono">${esc(a.appointment_date)}<div style="font-size:11.5px; color:var(--muted);">${esc(String(a.start_time || "").slice(0, 5))}–${esc(String(a.end_time || "").slice(0, 5))}</div></td>
                    <td>${dateTimingBadge(a.appointment_date)}</td>
                    <td><span class="badge ${MO().badgeClassForStatus(a.status_code)}">${esc(a.status_code)}</span></td>
                    <td class="action-row">
                      <button type="button" class="btn btn-ghost btn-sm" data-act="detail" data-id="${esc(a.appointment_id)}">Details</button>
                      ${["proposed", "waiting_for_approval", "approved", "confirmed"].includes(a.status_code)
                        ? `<button type="button" class="btn btn-secondary btn-sm" data-act="rebook" data-id="${esc(a.appointment_id)}">Rebook</button>` : ""}
                    </td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
          <div class="pagination">
            <span>Showing ${offset + 1}–${offset + rows.length} of ${data.total}</span>
            <div class="pagination-controls">
              <button type="button" class="btn btn-ghost btn-sm" id="apptPrev" ${offset === 0 ? "disabled" : ""}>Previous</button>
              <button type="button" class="btn btn-ghost btn-sm" id="apptNext" ${offset + limit >= data.total ? "disabled" : ""}>Next</button>
            </div>
          </div>
        `;
        const prev = el("apptPrev");
        const next = el("apptNext");
        if (prev) prev.addEventListener("click", () => { offset = Math.max(0, offset - limit); load(); });
        if (next) next.addEventListener("click", () => { offset += limit; load(); });

        el("apptTableCard").querySelectorAll("[data-act]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const id = Number(btn.dataset.id);
            if (btn.dataset.act === "rebook") {
              MO().setRebookTargetId(id);
              MO().navigate("rebooking");
              return;
            }
            try {
              const detail = await MO().apiFetch(`/appointments/${id}`);
              const a = detail.appointment;
              const hist = detail.approval_history || [];
              MO().openModal({
                title: `Appointment #${a.appointment_id}`,
                hideConfirm: true,
                wide: true,
                bodyHtml: `
                  <div class="kv-grid">
                    <div class="kv-item"><div class="k">Patient</div><div class="v mono">${esc(a.subject_id)}${a.patient_name ? ` (${esc(a.patient_name)})` : ""}</div></div>
                    <div class="kv-item"><div class="k">Status</div><div class="v"><span class="badge ${MO().badgeClassForStatus(a.status_code)}">${esc(a.status_code)}</span></div></div>
                    <div class="kv-item"><div class="k">Doctor</div><div class="v">${esc(a.doctor_name || "—")}</div></div>
                    <div class="kv-item"><div class="k">Department</div><div class="v">${esc(a.department_name || "—")}</div></div>
                    <div class="kv-item"><div class="k">Date &amp; Time</div><div class="v mono">${esc(a.appointment_date)} · ${esc(String(a.start_time).slice(0, 5))}–${esc(String(a.end_time).slice(0, 5))}</div></div>
                    <div class="kv-item"><div class="k">Created By</div><div class="v mono">${esc(a.created_by || "—")}</div></div>
                    <div class="kv-item"><div class="k">Resource</div><div class="v">${esc(a.resource_name || "None")}</div></div>
                    <div class="kv-item"><div class="k">Reason</div><div class="v">${esc(a.reason || "—")}</div></div>
                  </div>
                  <h4 style="margin:16px 0 6px; font-size:12px; text-transform:uppercase; color:var(--muted);">Approval History</h4>
                  ${hist.length
                    ? `<div class="table-wrap"><table class="table"><thead><tr><th>Action</th><th>Status</th><th>Reviewer</th><th>Reviewed At</th></tr></thead><tbody>
                        ${hist.map((h) => `<tr><td class="mono">${esc(h.action_type)}</td><td><span class="badge ${MO().badgeClassForStatus(h.status)}">${esc(h.status)}</span></td><td class="mono">${esc(h.reviewed_by || "—")}</td><td>${esc(MO().formatDateTime(h.reviewed_at))}</td></tr>`).join("")}
                      </tbody></table></div>`
                    : `<p style="margin:0; font-size:12.5px; color:var(--muted);">No human approval decisions recorded yet for this appointment.</p>`}
                `,
              });
            } catch (err) {
              MO().toast(err.message, "error");
            }
          });
        });
      } catch (err) {
        el("apptTableCard").innerHTML = `<div class="card-body"><div class="alert alert-danger">${esc(err.message)}</div></div>`;
      }
    }

    el("apptScopeTabs").querySelectorAll(".tab-btn").forEach((b) => {
      b.addEventListener("click", () => {
        viewScope = b.dataset.scope;
        el("apptScopeTabs").querySelectorAll(".tab-btn").forEach((x) => x.classList.toggle("active", x === b));
        applyScopeDates(viewScope);
        offset = 0;
        load();
      });
    });

    el("apptApplyBtn").addEventListener("click", () => { offset = 0; load(); });
    el("apptResetBtn").addEventListener("click", () => {
      el("apptSearch").value = "";
      el("apptStatus").value = "";
      el("apptDept").value = "";
      viewScope = "all";
      el("apptScopeTabs").querySelectorAll(".tab-btn").forEach((x) => x.classList.toggle("active", x.dataset.scope === "all"));
      applyScopeDates("all");
      offset = 0;
      load();
    });

    load();
  };

  /* ========================================================================
     MODULE: NEW BOOKING (Real live availability + explicit slot selection)
     ======================================================================== */
  window.MediModules.booking = async function renderBooking(container) {
    const esc = MO().escapeHtml;
    const active = MO().getActivePatient();
    const today = MO().todayIso();
    let selectedSlot = null;

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Select a verified patient, department, and exact real-time availability slot to create a <strong>proposed</strong> appointment.</p>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-header"><h2 class="card-title">1. Appointment Criteria</h2></div>
          <div class="card-body">
            <div class="field">
              <label class="label" for="bkPatientId">Patient ID *</label>
              <input id="bkPatientId" type="number" class="input" placeholder="e.g. 10000032" value="${esc(active?.subject_id || "")}">
            </div>
            <div class="field">
              <label class="label" for="bkDept">Department</label>
              <select id="bkDept" class="select"><option value="">Any department</option></select>
            </div>
            <div class="field">
              <label class="label" for="bkDoctor">Doctor (optional)</label>
              <select id="bkDoctor" class="select"><option value="">Any active doctor</option></select>
            </div>
            <div class="field">
              <label class="label" for="bkDate">Preferred Date</label>
              <input id="bkDate" type="date" class="input" min="${esc(today)}" value="${esc(today)}">
            </div>
            <div class="field">
              <label class="label" for="bkResource">Hospital Resource (optional)</label>
              <select id="bkResource" class="select"><option value="">No specific resource</option></select>
            </div>
            <div class="field">
              <label class="label" for="bkReason">Reason for Visit</label>
              <textarea id="bkReason" class="textarea" style="min-height:66px;" placeholder="Patient-provided reason or visit purpose…"></textarea>
            </div>
            <button type="button" class="btn btn-secondary btn-block" id="bkFindSlotsBtn">Find Available Slots</button>
          </div>
        </div>

        <div class="card">
          <div class="card-header"><h2 class="card-title">2. Select Slot &amp; Submit Proposal</h2></div>
          <div class="card-body">
            <div id="bkSlotsArea">
              <div class="empty-state" style="padding:28px 12px;">
                <p>Click <strong>Find Available Slots</strong> to query live conflict-free openings from PostgreSQL.</p>
              </div>
            </div>
            <div id="bkReviewArea" class="mt-md hidden"></div>
            <div id="bkSubmitResult" class="mt-md"></div>
          </div>
        </div>
      </div>
    `;

    let allDoctors = [];
    try {
      const [deptsData, docsData, resData] = await Promise.all([
        MO().apiFetch("/departments"),
        MO().apiFetch("/doctors"),
        MO().apiFetch("/resources"),
      ]);
      allDoctors = docsData.doctors || [];
      (deptsData.departments || []).forEach((d) => {
        const o = document.createElement("option");
        o.value = d.department_name;
        o.textContent = d.department_name;
        el("bkDept").appendChild(o);
      });
      (resData.resources || []).filter((r) => r.is_available).forEach((r) => {
        const o = document.createElement("option");
        o.value = r.resource_id;
        o.textContent = `${r.resource_name} (${r.department_name || r.resource_type})`;
        el("bkResource").appendChild(o);
      });
    } catch (err) {
      MO().toast(`Could not load reference data: ${err.message}`, "error");
    }

    function refreshDoctors() {
      const dept = el("bkDept").value;
      const sel = el("bkDoctor");
      sel.innerHTML = `<option value="">Any active doctor</option>`;
      allDoctors
        .filter((d) => !dept || d.department_name === dept)
        .forEach((d) => {
          const o = document.createElement("option");
          o.value = d.doctor_id;
          o.textContent = `${d.full_name} — ${d.department_name}`;
          sel.appendChild(o);
        });
    }
    refreshDoctors();
    el("bkDept").addEventListener("change", refreshDoctors);

    function drawReview() {
      const box = el("bkReviewArea");
      if (!selectedSlot) {
        box.classList.add("hidden");
        box.innerHTML = "";
        return;
      }
      box.classList.remove("hidden");
      box.innerHTML = `
        <div class="sub-card muted-bg">
          <strong style="display:block; margin-bottom:6px;">Review Appointment Proposal</strong>
          <div class="kv-row"><span class="k">Patient ID</span><span class="v mono">${esc(el("bkPatientId").value.trim() || "Required")}</span></div>
          <div class="kv-row"><span class="k">Doctor</span><span class="v">${esc(selectedSlot.doctor_name)}</span></div>
          <div class="kv-row"><span class="k">Department</span><span class="v">${esc(selectedSlot.department_name)}</span></div>
          <div class="kv-row"><span class="k">Date &amp; Time</span><span class="v mono">${esc(selectedSlot.slot_date)} · ${esc(String(selectedSlot.start_time).slice(0, 5))}–${esc(String(selectedSlot.end_time).slice(0, 5))}</span></div>
          <div class="kv-row"><span class="k">Availability ID</span><span class="v mono">#${esc(selectedSlot.availability_id)}</span></div>
          <div class="kv-row"><span class="k">Resulting Status</span><span class="v"><span class="badge badge-warning">proposed</span> (requires human approval)</span></div>
          <button type="button" class="btn btn-primary btn-block mt-sm" id="bkSubmitProposalBtn">Submit Appointment Proposal</button>
        </div>
      `;

      el("bkSubmitProposalBtn").addEventListener("click", async () => {
        const pid = Number(el("bkPatientId").value.trim());
        if (!pid || pid <= 0) {
          MO().toast("Enter a valid Patient ID before submitting.", "warning");
          return;
        }
        const btn = el("bkSubmitProposalBtn");
        btn.disabled = true;
        btn.innerHTML = `<span class="spinner"></span> Validating &amp; saving…`;
        try {
          const payload = {
            subject_id: pid,
            department_name: selectedSlot.department_name,
            doctor_id: selectedSlot.doctor_id,
            preferred_date: selectedSlot.slot_date,
            availability_id: selectedSlot.availability_id,
            reason: el("bkReason").value.trim() || null,
          };
          const rid = el("bkResource").value;
          if (rid) payload.resource_id = Number(rid);

          const res = await MO().apiFetch("/appointments/book", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          if (res.status === "proposed" && res.appointment) {
            el("bkSubmitResult").innerHTML = `
              <div class="alert alert-success">
                <div>
                  <strong>Proposal #${esc(res.appointment.appointment_id)} created</strong> (status: <span class="mono">${esc(res.appointment.status_code)}</span>, audit logged: ${res.appointment.audit_logged ? "verified" : "no"}).
                  <div style="margin-top:6px;">This appointment is not final until reviewed in Approvals.</div>
                </div>
              </div>
              <button type="button" class="btn btn-secondary btn-sm" id="bkGoApprovals">Open Approvals Queue</button>
            `;
            el("bkGoApprovals").addEventListener("click", () => MO().navigate("approvals"));
            selectedSlot = null;
            drawReview();
            findSlots(true);
          } else {
            el("bkSubmitResult").innerHTML = `<div class="alert alert-danger">${esc(res.message || "Booking failed.")}</div>`;
          }
        } catch (err) {
          el("bkSubmitResult").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
        } finally {
          if (el("bkSubmitProposalBtn")) {
            el("bkSubmitProposalBtn").disabled = false;
            el("bkSubmitProposalBtn").textContent = "Submit Appointment Proposal";
          }
        }
      });
    }

    async function findSlots(silentEmpty = false) {
      const dept = el("bkDept").value;
      const docId = el("bkDoctor").value;
      const prefDate = el("bkDate").value;
      const params = new URLSearchParams({ limit: "60" });
      if (dept) params.set("department_name", dept);
      if (docId) params.set("doctor_id", docId);
      if (prefDate) {
        params.set("date_from", prefDate);
        params.set("date_to", prefDate);
      }

      if (!silentEmpty) {
        selectedSlot = null;
        drawReview();
        el("bkSubmitResult").innerHTML = "";
      }
      el("bkSlotsArea").innerHTML = `<div class="loading-state"><span class="spinner"></span><span>Checking live slots…</span></div>`;

      try {
        let data = await MO().apiFetch(`/availability?${params.toString()}`);
        let usedAlt = false;

        if (!(data.slots || []).length && prefDate) {
          const altParams = new URLSearchParams({ limit: "24", date_from: prefDate });
          if (dept) altParams.set("department_name", dept);
          if (docId) altParams.set("doctor_id", docId);
          data = await MO().apiFetch(`/availability?${altParams.toString()}`);
          usedAlt = true;
        }

        const slots = data.slots || [];
        if (!slots.length) {
          el("bkSlotsArea").innerHTML = `<div class="alert alert-warning">No conflict-free slots found for the selected criteria. Try another department, doctor, or date.</div>`;
          return;
        }

        el("bkSlotsArea").innerHTML = `
          ${usedAlt ? `<div class="alert alert-warning">No open slots on <strong>${esc(prefDate)}</strong>. Showing nearest available alternatives—explicitly select one to proceed.</div>` : ""}
          <div class="slot-grid">
            ${slots.map((s) => `
              <button type="button" class="slot-btn" data-slot-id="${esc(s.availability_id)}">
                <span class="slot-time">${esc(String(s.start_time).slice(0, 5))}–${esc(String(s.end_time).slice(0, 5))}</span>
                <span class="slot-meta mono">${esc(s.slot_date)}</span>
                <span class="slot-meta">${esc(s.doctor_name)}</span>
              </button>
            `).join("")}
          </div>
        `;
        el("bkSlotsArea").querySelectorAll(".slot-btn").forEach((btn) => {
          btn.addEventListener("click", () => {
            el("bkSlotsArea").querySelectorAll(".slot-btn").forEach((x) => x.classList.remove("selected"));
            btn.classList.add("selected");
            selectedSlot = slots.find((s) => String(s.availability_id) === btn.dataset.slotId) || null;
            drawReview();
          });
        });
      } catch (err) {
        el("bkSlotsArea").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    el("bkFindSlotsBtn").addEventListener("click", () => findSlots(false));
  };

  /* ========================================================================
     MODULE: REBOOKING (Atomic replacement + preserved original)
     ======================================================================== */
  window.MediModules.rebooking = async function renderRebooking(container) {
    const esc = MO().escapeHtml;
    const preselectedId = MO().consumeRebookTargetId();
    const today = MO().todayIso();
    let scope = "all";
    let selectedAppt = null;
    let selectedOption = null;

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Atomic rescheduling workflow: creates a replacement proposal and transitions the original appointment to <span class="mono">rebooked</span> in a single database transaction. Original records are never deleted.</p>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h2 class="card-title">1. Select Active Appointment</h2>
            <div class="action-row">
              <button type="button" class="btn btn-ghost btn-sm" id="rbScopeUpcoming">Upcoming</button>
              <button type="button" class="btn btn-secondary btn-sm" id="rbScopeAll">All Active</button>
            </div>
          </div>
          <div class="card-body">
            <div class="field">
              <label class="label" for="rbSearch">Filter by Appointment ID or Patient ID</label>
              <input id="rbSearch" type="text" class="input" placeholder="e.g. 10000032">
            </div>
            <div id="rbApptList" style="max-height:360px; overflow-y:auto;">
              <div class="loading-state"><span class="spinner"></span><span>Loading active appointments…</span></div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-header"><h2 class="card-title">2. Choose Replacement Slot</h2></div>
          <div class="card-body" id="rbRightPane">
            <div class="empty-state" style="padding:28px 12px;"><p>Select an active appointment from the left to load real replacement slots.</p></div>
          </div>
        </div>
      </div>
    `;

    async function loadActiveAppointments() {
      const params = new URLSearchParams({ active_only: "true", limit: "120" });
      if (scope === "upcoming") params.set("date_from", today);
      const q = el("rbSearch").value.trim();
      if (q) params.set("search", q);

      el("rbApptList").innerHTML = `<div class="loading-state"><span class="spinner"></span><span>Loading…</span></div>`;
      try {
        const data = await MO().apiFetch(`/appointments?${params.toString()}`);
        const rows = data.appointments || [];
        if (!rows.length) {
          el("rbApptList").innerHTML = `<div class="empty-state" style="padding:24px 10px;"><p>No active appointments found for this filter.</p></div>`;
          return;
        }
        el("rbApptList").innerHTML = rows.map((a) => `
          <button type="button" class="slot-btn mb-sm ${selectedAppt && selectedAppt.appointment_id === a.appointment_id ? "selected" : ""}" style="width:100%;" data-rb-appt="${esc(a.appointment_id)}">
            <div style="display:flex; width:100%; justify-content:space-between; align-items:center; gap:6px;">
              <span class="slot-time">#${esc(a.appointment_id)} · Patient ${esc(a.subject_id)}</span>
              <span>${dateTimingBadge(a.appointment_date)} <span class="badge ${MO().badgeClassForStatus(a.status_code)}">${esc(a.status_code)}</span></span>
            </div>
            <span class="slot-meta">${esc(a.doctor_name || "—")} · ${esc(a.department_name || "—")} · ${esc(a.appointment_date)} ${esc(String(a.start_time || "").slice(0, 5))}</span>
          </button>
        `).join("");

        el("rbApptList").querySelectorAll("[data-rb-appt]").forEach((btn) => {
          btn.addEventListener("click", () => {
            selectedAppt = rows.find((r) => String(r.appointment_id) === btn.dataset.rbAppt) || null;
            selectedOption = null;
            el("rbApptList").querySelectorAll("[data-rb-appt]").forEach((x) => x.classList.toggle("selected", x === btn));
            loadOptions();
          });
        });

        if (preselectedId && !selectedAppt) {
          const match = rows.find((r) => r.appointment_id === preselectedId);
          if (match) {
            selectedAppt = match;
            loadOptions();
          }
        }
      } catch (err) {
        el("rbApptList").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    async function loadOptions(prefDate = "") {
      if (!selectedAppt) return;
      const pane = el("rbRightPane");
      pane.innerHTML = `<div class="loading-state"><span class="spinner"></span><span>Fetching replacement slots…</span></div>`;
      try {
        const params = new URLSearchParams({ limit: "30" });
        if (prefDate) params.set("preferred_date", prefDate);
        const data = await MO().apiFetch(`/appointments/${selectedAppt.appointment_id}/rebook-options?${params.toString()}`);
        const opts = data.options || [];

        pane.innerHTML = `
          <div class="sub-card muted-bg mb-md">
            <div class="kv-row"><span class="k">Original Appointment</span><span class="v mono">#${esc(selectedAppt.appointment_id)} (${esc(selectedAppt.status_code)})</span></div>
            <div class="kv-row"><span class="k">Original Date</span><span class="v mono">${esc(selectedAppt.appointment_date)} · ${esc(String(selectedAppt.start_time).slice(0, 5))}</span></div>
            <div class="kv-row"><span class="k">Doctor / Dept</span><span class="v">${esc(selectedAppt.doctor_name || "—")} · ${esc(selectedAppt.department_name || "—")}</span></div>
          </div>
          <div class="action-row mb-md" style="align-items:flex-end;">
            <div class="filter-group" style="max-width:200px;">
              <label class="label" for="rbOptDate">Search From Date</label>
              <input id="rbOptDate" type="date" class="input" min="${esc(today)}" value="${esc(prefDate || today)}">
            </div>
            <button type="button" class="btn btn-secondary btn-sm" id="rbRefreshOptsBtn">Update Options</button>
          </div>
          ${opts.length
            ? `<div class="slot-grid" id="rbOptGrid">
                ${opts.map((o) => `
                  <button type="button" class="slot-btn" data-opt-id="${esc(o.availability_id)}">
                    <span class="slot-time">${esc(String(o.start_time).slice(0, 5))}–${esc(String(o.end_time).slice(0, 5))}</span>
                    <span class="slot-meta mono">${esc(o.slot_date)}</span>
                    <span class="slot-meta">${esc(o.doctor_name)}</span>
                  </button>
                `).join("")}
              </div>`
            : `<div class="alert alert-warning">No conflict-free replacement slots found starting from that date.</div>`}
          <div id="rbConfirmBox" class="mt-md"></div>
          <div id="rbOutcomeBox" class="mt-md"></div>
        `;

        el("rbRefreshOptsBtn").addEventListener("click", () => loadOptions(el("rbOptDate").value));

        const grid = el("rbOptGrid");
        if (grid) {
          grid.querySelectorAll(".slot-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
              grid.querySelectorAll(".slot-btn").forEach((x) => x.classList.remove("selected"));
              btn.classList.add("selected");
              selectedOption = opts.find((o) => String(o.availability_id) === btn.dataset.optId) || null;
              el("rbConfirmBox").innerHTML = selectedOption ? `
                <div class="sub-card muted-bg">
                  <div class="kv-row"><span class="k">Replacement Slot</span><span class="v mono">${esc(selectedOption.slot_date)} · ${esc(String(selectedOption.start_time).slice(0, 5))}–${esc(String(selectedOption.end_time).slice(0, 5))}</span></div>
                  <div class="kv-row"><span class="k">Old Appointment</span><span class="v">#${esc(selectedAppt.appointment_id)} → <span class="mono">rebooked</span></span></div>
                  <div class="kv-row"><span class="k">New Proposal</span><span class="v">Created as <span class="mono">proposed</span></span></div>
                  <button type="button" class="btn btn-primary btn-block mt-sm" id="rbExecuteBtn">Confirm Atomic Rebooking</button>
                </div>
              ` : "";
              const execBtn = el("rbExecuteBtn");
              if (execBtn) {
                execBtn.addEventListener("click", async () => {
                  execBtn.disabled = true;
                  execBtn.innerHTML = `<span class="spinner"></span> Rebooking…`;
                  try {
                    const res = await MO().apiFetch(`/appointments/${selectedAppt.appointment_id}/rebook`, {
                      method: "POST",
                      body: JSON.stringify({
                        subject_id: selectedAppt.subject_id,
                        preferred_date: selectedOption.slot_date,
                        availability_id: selectedOption.availability_id,
                      }),
                    });
                    if (res.status === "rebooked") {
                      el("rbOutcomeBox").innerHTML = `
                        <div class="alert alert-success">
                          <div>
                            <strong>Rebooking completed atomically.</strong>
                            <div>Original <strong>#${esc(res.old_appointment.appointment_id)}</strong> → <span class="mono">${esc(res.old_appointment.status_code)}</span> (audit: ${res.old_appointment.audit_logged ? "verified" : "no"})</div>
                            <div>New Proposal <strong>#${esc(res.new_appointment.appointment_id)}</strong> → <span class="mono">${esc(res.new_appointment.status_code)}</span> (audit: ${res.new_appointment.audit_logged ? "verified" : "no"})</div>
                          </div>
                        </div>
                      `;
                      selectedAppt = null;
                      selectedOption = null;
                      loadActiveAppointments();
                    } else {
                      el("rbOutcomeBox").innerHTML = `<div class="alert alert-danger">${esc(res.message || "Rebooking failed.")}</div>`;
                    }
                  } catch (err) {
                    el("rbOutcomeBox").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
                  } finally {
                    if (el("rbExecuteBtn")) {
                      el("rbExecuteBtn").disabled = false;
                      el("rbExecuteBtn").textContent = "Confirm Atomic Rebooking";
                    }
                  }
                });
              }
            });
          });
        }
      } catch (err) {
        pane.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    el("rbScopeUpcoming").addEventListener("click", () => {
      scope = "upcoming";
      el("rbScopeUpcoming").className = "btn btn-secondary btn-sm";
      el("rbScopeAll").className = "btn btn-ghost btn-sm";
      loadActiveAppointments();
    });
    el("rbScopeAll").addEventListener("click", () => {
      scope = "all";
      el("rbScopeAll").className = "btn btn-secondary btn-sm";
      el("rbScopeUpcoming").className = "btn btn-ghost btn-sm";
      loadActiveAppointments();
    });
    el("rbSearch").addEventListener("keydown", (e) => { if (e.key === "Enter") loadActiveAppointments(); });

    loadActiveAppointments();
  };

  /* ========================================================================
     MODULE: APPROVALS (Upcoming vs Historical strictly separated!)
     ======================================================================== */
  window.MediModules.approvals = async function renderApprovals(container) {
    const esc = MO().escapeHtml;
    const today = MO().todayIso();
    let tab = "upcoming"; // upcoming | historical | all | history

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Human-in-the-loop approval queue. Actor identity is always enforced server-side from your authenticated session (<strong>${esc(MO().getUser()?.username || "")}</strong>).</p>
        <button type="button" class="btn btn-ghost btn-sm" id="apprRefreshBtn">Refresh Queue</button>
      </div>
      <div id="apprTabsArea"></div>
      <div class="card" id="apprContent"><div class="loading-state"><span class="spinner"></span><span>Loading approvals…</span></div></div>
    `;

    async function load() {
      el("apprContent").innerHTML = `<div class="loading-state"><span class="spinner"></span><span>Loading approvals…</span></div>`;
      try {
        const data = await MO().apiFetch("/approvals?status=all&limit=500");
        const pendingAll = data.pending || [];
        const history = data.history || [];
        const upcoming = pendingAll.filter((a) => !a.appointment_date || String(a.appointment_date).slice(0, 10) >= today);
        const historical = pendingAll.filter((a) => a.appointment_date && String(a.appointment_date).slice(0, 10) < today);

        el("apprTabsArea").innerHTML = `
          <div class="tabs">
            <button type="button" class="tab-btn ${tab === "upcoming" ? "active" : ""}" data-atab="upcoming">Upcoming &amp; Today <span class="tab-count">${upcoming.length}</span></button>
            <button type="button" class="tab-btn ${tab === "historical" ? "active" : ""}" data-atab="historical">Historical (Past-Dated) <span class="tab-count">${historical.length}</span></button>
            <button type="button" class="tab-btn ${tab === "all" ? "active" : ""}" data-atab="all">All Pending <span class="tab-count">${pendingAll.length}</span></button>
            <button type="button" class="tab-btn ${tab === "history" ? "active" : ""}" data-atab="history">Decision History <span class="tab-count">${history.length}</span></button>
          </div>
        `;
        el("apprTabsArea").querySelectorAll(".tab-btn").forEach((b) => {
          b.addEventListener("click", () => { tab = b.dataset.atab; load(); });
        });

        if (tab === "history") {
          el("apprContent").innerHTML = history.length
            ? `<div class="table-wrap"><table class="table">
                <thead><tr><th>Approval ID</th><th>Appt</th><th>Patient</th><th>Action</th><th>Decision</th><th>Reviewer</th><th>Reviewed At</th></tr></thead>
                <tbody>
                  ${history.map((h) => `
                    <tr>
                      <td class="mono">#${esc(h.approval_id)}</td>
                      <td class="mono">#${esc(h.appointment_id)}</td>
                      <td class="mono">${esc(h.subject_id ?? "—")}</td>
                      <td class="mono">${esc(h.action_type)}</td>
                      <td><span class="badge ${MO().badgeClassForStatus(h.status)}">${esc(h.status)}</span></td>
                      <td class="mono">${esc(h.reviewed_by || "—")}</td>
                      <td>${esc(MO().formatDateTime(h.reviewed_at))}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table></div>`
            : `<div class="empty-state"><h3>No decision history yet</h3></div>`;
          return;
        }

        const list = tab === "upcoming" ? upcoming : (tab === "historical" ? historical : pendingAll);
        const noticeHtml = tab === "historical"
          ? `<div class="alert alert-info" style="margin:14px 18px 0;">These <strong>${historical.length}</strong> proposals have past appointment dates (before ${esc(today)}). They are preserved for traceability and are <strong>not</strong> current actionable tasks.</div>`
          : (tab === "upcoming" && !upcoming.length && historical.length
              ? `<div class="alert alert-info" style="margin:14px 18px 0;">No upcoming proposals await action right now. ${historical.length} past-dated historical record(s) are separated under the <strong>Historical (Past-Dated)</strong> tab.</div>`
              : "");

        if (!list.length) {
          el("apprContent").innerHTML = `${noticeHtml}<div class="empty-state"><h3>No proposals in this view</h3><p>${tab === "upcoming" ? "All today and future proposals have been reviewed." : "No matching pending records found."}</p></div>`;
          return;
        }

        el("apprContent").innerHTML = `
          ${noticeHtml}
          <div class="table-wrap mt-sm">
            <table class="table">
              <thead>
                <tr>
                  <th>Appt ID</th>
                  <th>Patient</th>
                  <th>Doctor / Dept</th>
                  <th>Date &amp; Time</th>
                  <th>Timeline</th>
                  <th>Created By</th>
                  <th>Status</th>
                  <th>Decision</th>
                </tr>
              </thead>
              <tbody>
                ${list.slice(0, 150).map((a) => `
                  <tr>
                    <td class="mono"><strong>#${esc(a.appointment_id)}</strong></td>
                    <td class="mono">${esc(a.subject_id)}${a.patient_name ? `<div style="font-family:var(--font-sans); font-size:11.5px; color:var(--muted);">${esc(a.patient_name)}</div>` : ""}</td>
                    <td>${esc(a.doctor_name || "—")}<div style="font-size:11.5px; color:var(--muted);">${esc(a.department_name || "—")}</div></td>
                    <td class="mono">${esc(a.appointment_date)}<div style="font-size:11.5px; color:var(--muted);">${esc(String(a.start_time || "").slice(0, 5))}–${esc(String(a.end_time || "").slice(0, 5))}</div></td>
                    <td>${dateTimingBadge(a.appointment_date)}</td>
                    <td class="mono" style="font-size:12px;">${esc(a.created_by || "—")}</td>
                    <td><span class="badge ${MO().badgeClassForStatus(a.status_code)}">${esc(a.status_code)}</span></td>
                    <td class="action-row">
                      <button type="button" class="btn btn-success btn-sm" data-dec="approve" data-id="${esc(a.appointment_id)}" data-sid="${esc(a.subject_id)}" data-date="${esc(a.appointment_date)}">Approve</button>
                      <button type="button" class="btn btn-danger btn-sm" data-dec="reject" data-id="${esc(a.appointment_id)}" data-sid="${esc(a.subject_id)}" data-date="${esc(a.appointment_date)}">Reject</button>
                    </td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        `;

        el("apprContent").querySelectorAll("[data-dec]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const action = btn.dataset.dec;
            const id = Number(btn.dataset.id);
            const sid = Number(btn.dataset.sid);
            const past = MO().isPastDate(btn.dataset.date);
            MO().openModal({
              title: `${action === "approve" ? "Approve" : "Reject"} Appointment #${id}`,
              bodyHtml: `
                ${past ? `<div class="alert alert-warning"><strong>Note:</strong> This is a <strong>historical past-dated</strong> proposal (${esc(btn.dataset.date)}).</div>` : ""}
                <p style="margin:0;">Confirm you want to <strong>${esc(action)}</strong> proposal <strong>#${esc(id)}</strong> for patient <strong class="mono">${esc(sid)}</strong>. Recorded reviewer: <strong class="mono">${esc(MO().getUser()?.username || "")}</strong>.</p>
              `,
              confirmLabel: action === "approve" ? "Approve" : "Reject",
              confirmClass: action === "approve" ? "btn-success" : "btn-danger",
              onConfirm: async () => {
                MO().closeModal();
                try {
                  const res = await MO().apiFetch(`/appointments/${id}/${action}`, {
                    method: "POST",
                    body: JSON.stringify({ subject_id: sid }),
                  });
                  if (res.status === "approved" || res.status === "rejected") {
                    MO().toast(`Appointment #${id} ${res.status}. Audit verified: ${res.appointment?.audit_logged ? "yes" : "no"}.`, "success");
                    load();
                  } else {
                    MO().toast(res.message || "Decision rejected by server.", "error");
                  }
                } catch (err) {
                  MO().toast(err.message, "error");
                }
              },
            });
          });
        });
      } catch (err) {
        el("apprContent").innerHTML = `<div class="card-body"><div class="alert alert-danger">${esc(err.message)}</div></div>`;
      }
    }

    el("apprRefreshBtn").addEventListener("click", load);
    load();
  };

  /* ========================================================================
     MODULE: RESOURCE MANAGEMENT
     ======================================================================== */
  window.MediModules.resources = async function renderResources(container) {
    const esc = MO().escapeHtml;
    const today = MO().todayIso();

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Live hospital rooms and equipment status, overlapping conflict detection, and alternative-resource checks.</p>
        <button type="button" class="btn btn-ghost btn-sm" id="resRefreshBtn">Refresh</button>
      </div>
      <div id="resAlerts"></div>
      <div class="grid-2">
        <div class="card">
          <div class="card-header"><h2 class="card-title">Hospital Resources</h2></div>
          <div class="card-body" style="padding:0;" id="resTableWrap"><div class="loading-state"><span class="spinner"></span><span>Loading resources…</span></div></div>
        </div>
        <div class="card">
          <div class="card-header"><h2 class="card-title">Check Resource Availability</h2></div>
          <div class="card-body">
            <form id="resCheckForm">
              <div class="field"><label class="label" for="rcResource">Resource *</label><select id="rcResource" class="select" required></select></div>
              <div class="field"><label class="label" for="rcDate">Date *</label><input id="rcDate" type="date" class="input" value="${esc(today)}" required></div>
              <div class="grid-2">
                <div class="field"><label class="label" for="rcStart">Start Time *</label><input id="rcStart" type="time" class="input" value="10:00" required></div>
                <div class="field"><label class="label" for="rcEnd">End Time *</label><input id="rcEnd" type="time" class="input" value="10:30" required></div>
              </div>
              <button type="submit" class="btn btn-primary btn-block">Check Conflict</button>
            </form>
            <div id="rcResult" class="mt-md"></div>
          </div>
        </div>
      </div>
    `;

    async function load() {
      try {
        const [resData, confData] = await Promise.all([
          MO().apiFetch("/resources"),
          MO().apiFetch("/resources/conflicts"),
        ]);
        const resources = resData.resources || [];
        const conflicts = confData.conflicts || [];

        el("resAlerts").innerHTML = conflicts.length
          ? `<div class="alert alert-danger"><strong>${conflicts.length} Active Overlap Conflict(s):</strong> ${conflicts.map((c) => `${esc(c.resource_name)} on ${esc(c.appointment_date)} (Appt #${esc(c.appointment_a_id)} vs #${esc(c.appointment_b_id)})`).join(" · ")}</div>`
          : `<div class="alert alert-success">No active overlapping resource conflicts detected in PostgreSQL.</div>`;

        el("resTableWrap").innerHTML = `
          <div class="table-wrap">
            <table class="table">
              <thead><tr><th>Resource</th><th>Type</th><th>Department</th><th>Active Uses</th><th>Status</th></tr></thead>
              <tbody>
                ${resources.map((r) => `
                  <tr>
                    <td><strong>${esc(r.resource_name)}</strong><div class="mono" style="font-size:11px; color:var(--muted);">ID #${esc(r.resource_id)}</div></td>
                    <td>${esc(r.resource_type)}</td>
                    <td>${esc(r.department_name || "—")}</td>
                    <td class="mono">${esc(r.active_assignments ?? 0)}</td>
                    <td><span class="badge ${r.is_available ? "badge-success" : "badge-danger"}">${r.is_available ? "Available" : "Unavailable"}</span></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        `;
        const sel = el("rcResource");
        sel.innerHTML = resources.map((r) => `<option value="${esc(r.resource_id)}">${esc(r.resource_name)} (${esc(r.department_name || r.resource_type)})</option>`).join("");
      } catch (err) {
        el("resTableWrap").innerHTML = `<div class="card-body"><div class="alert alert-danger">${esc(err.message)}</div></div>`;
      }
    }

    el("resCheckForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await MO().apiFetch("/resources/check-conflict", {
          method: "POST",
          body: JSON.stringify({
            resource_id: Number(el("rcResource").value),
            appointment_date: el("rcDate").value,
            start_time: el("rcStart").value,
            end_time: el("rcEnd").value,
          }),
        });
        if (res.status === "error") {
          el("rcResult").innerHTML = `<div class="alert alert-danger">${esc(res.message)}</div>`;
          return;
        }
        el("rcResult").innerHTML = `
          <div class="alert alert-${res.conflict ? "danger" : "success"}">
            <div>
              <strong>${res.conflict ? "Conflict Detected" : "Resource Free"}</strong> — ${esc(res.resource?.resource_name || "")}
              <div>${esc(res.reason || "No overlapping active appointments for this time window.")}</div>
              ${(res.alternatives || []).length ? `<div style="margin-top:6px;"><strong>Free Alternatives:</strong> ${res.alternatives.map((a) => esc(a.resource_name)).join(", ")}</div>` : ""}
            </div>
          </div>
        `;
      } catch (err) {
        el("rcResult").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    });

    el("resRefreshBtn").addEventListener("click", load);
    load();
  };

  /* ========================================================================
     MODULE: KNOWLEDGE BASE & RAG
     ======================================================================== */
  window.MediModules.knowledge = async function renderKnowledge(container) {
    const esc = MO().escapeHtml;
    const isAdmin = MO().hasRole("admin");

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Semantic RAG powered by Ollama <span class="mono">nomic-embed-text</span> retrieval and grounded <span class="mono">llama3.1</span> responses.</p>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-header"><h2 class="card-title">Ask Knowledge Assistant</h2></div>
          <div class="card-body">
            <form id="kbAskForm">
              <div class="field">
                <label class="label" for="kbQuestion">Question</label>
                <textarea id="kbQuestion" class="textarea" placeholder="e.g. What documents are required for an MRI scan?"></textarea>
              </div>
              <div class="chip-row mb-md">
                <button type="button" class="chip" data-kbq="What does the Cardiology department handle?">Cardiology scope</button>
                <button type="button" class="chip" data-kbq="What documents are required for an MRI scan?">MRI documents</button>
                <button type="button" class="chip" data-kbq="What is the cancellation policy?">Cancellation policy</button>
              </div>
              <button type="submit" id="kbAskBtn" class="btn btn-primary btn-block">Search &amp; Answer</button>
            </form>
            <div id="kbAnswerArea" class="mt-md"></div>
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Indexed Documents</h2>
              <p class="card-subtitle" id="kbIndexMeta">Loading index status…</p>
            </div>
            ${isAdmin ? `<button type="button" class="btn btn-secondary btn-sm" id="kbReindexBtn">Rebuild Index</button>` : ""}
          </div>
          <div class="card-body">
            <div id="kbDocsList"><div class="loading-state"><span class="spinner"></span><span>Loading documents…</span></div></div>
            ${isAdmin ? `
              <div class="sub-card muted-bg mt-md">
                <strong style="display:block; margin-bottom:8px;">Upload Knowledge Document (.md or .txt)</strong>
                <form id="kbUploadForm">
                  <div class="field"><input type="file" id="kbFile" class="file-input" accept=".md,.txt"></div>
                  <button type="submit" id="kbUploadBtn" class="btn btn-primary btn-sm">Upload &amp; Reindex</button>
                </form>
              </div>
            ` : `<p class="section-note">Document upload, deletion, and index rebuild require the <strong>admin</strong> role.</p>`}
          </div>
        </div>
      </div>
    `;

    async function loadDocs() {
      try {
        const data = await MO().apiFetch("/knowledge/documents");
        const st = data.index_status || {};
        el("kbIndexMeta").textContent = `Status: ${st.status} · ${st.chunk_count ?? 0} chunks · ${st.embedding_dimension ?? "—"} dims · stale: ${st.is_stale}`;
        const docs = data.documents || [];
        el("kbDocsList").innerHTML = docs.length
          ? `<div class="table-wrap"><table class="table">
              <thead><tr><th>Document</th><th>Chunks</th><th>Size</th>${isAdmin ? "<th>Action</th>" : ""}</tr></thead>
              <tbody>
                ${docs.map((d) => `
                  <tr>
                    <td class="mono">${esc(d.filename)}</td>
                    <td class="mono">${esc(d.chunk_count)}</td>
                    <td>${esc((d.size_bytes / 1024).toFixed(1))} KB</td>
                    ${isAdmin ? `<td><button type="button" class="btn btn-danger btn-sm" data-del-doc="${esc(d.filename)}">Delete</button></td>` : ""}
                  </tr>
                `).join("")}
              </tbody>
            </table></div>`
          : `<div class="empty-state"><p>No knowledge documents found.</p></div>`;

        if (isAdmin) {
          el("kbDocsList").querySelectorAll("[data-del-doc]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const fname = btn.dataset.delDoc;
              MO().openModal({
                title: "Delete Knowledge Document",
                bodyHtml: `<p style="margin:0;">Delete <strong class="mono">${esc(fname)}</strong> and rebuild the RAG vector index?</p>`,
                confirmLabel: "Delete",
                confirmClass: "btn-danger",
                onConfirm: async () => {
                  MO().closeModal();
                  try {
                    await MO().apiFetch(`/knowledge/documents/${encodeURIComponent(fname)}`, { method: "DELETE" });
                    MO().toast(`Deleted ${fname} and updated index.`, "success");
                    loadDocs();
                  } catch (err) {
                    MO().toast(err.message, "error");
                  }
                },
              });
            });
          });
        }
      } catch (err) {
        el("kbDocsList").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    container.querySelectorAll("[data-kbq]").forEach((c) => {
      c.addEventListener("click", () => { el("kbQuestion").value = c.dataset.kbq; });
    });

    el("kbAskForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = el("kbQuestion").value.trim();
      if (!q) { MO().toast("Enter a question first.", "warning"); return; }
      const btn = el("kbAskBtn");
      btn.disabled = true;
      btn.innerHTML = `<span class="spinner"></span> Retrieving &amp; answering…`;
      try {
        const res = await MO().apiFetch("/knowledge/ask", {
          method: "POST",
          body: JSON.stringify({ question: q, top_k: 3 }),
        });
        const sources = (res.sources || []).map((s) => `
          <div class="source-item">
            <strong>${esc(s.heading)}</strong>
            <div class="mono" style="font-size:11.5px; color:var(--muted);">${esc(s.source)} · similarity ${Number(s.score).toFixed(3)}</div>
          </div>
        `).join("");
        el("kbAnswerArea").innerHTML = `
          <div class="sub-card">
            <span class="badge ${MO().badgeClassForStatus(res.status)}">${esc(res.status)}</span>
            <p style="margin:10px 0 0;">${esc(res.answer || res.message || "")}</p>
            ${sources ? `<div class="mt-sm"><strong style="font-size:12px;">Source Citations</strong>${sources}</div>` : ""}
            ${res.disclaimer ? `<p class="section-note">${esc(res.disclaimer)}</p>` : ""}
          </div>
        `;
      } catch (err) {
        el("kbAnswerArea").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      } finally {
        btn.disabled = false;
        btn.textContent = "Search & Answer";
      }
    });

    if (isAdmin) {
      el("kbReindexBtn").addEventListener("click", async () => {
        const btn = el("kbReindexBtn");
        btn.disabled = true;
        btn.innerHTML = `<span class="spinner"></span> Indexing…`;
        try {
          const res = await MO().apiFetch("/knowledge/reindex", { method: "POST" });
          if (res.status === "ok") {
            MO().toast(`Reindexed ${res.chunk_count} chunks across ${res.document_count} documents.`, "success");
          } else {
            MO().toast(res.message || "Reindex failed.", "error");
          }
          loadDocs();
        } catch (err) {
          MO().toast(err.message, "error");
        } finally {
          btn.disabled = false;
          btn.textContent = "Rebuild Index";
        }
      });

      el("kbUploadForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const file = el("kbFile").files?.[0];
        if (!file) { MO().toast("Choose a .md or .txt file first.", "warning"); return; }
        const btn = el("kbUploadBtn");
        btn.disabled = true;
        btn.innerHTML = `<span class="spinner"></span> Uploading…`;
        try {
          const text = await file.text();
          await MO().apiFetch("/knowledge/documents", {
            method: "POST",
            body: JSON.stringify({ filename: file.name, content: text, reindex: true }),
          });
          MO().toast(`Uploaded and indexed ${file.name}.`, "success");
          el("kbFile").value = "";
          loadDocs();
        } catch (err) {
          MO().toast(err.message, "error");
        } finally {
          btn.disabled = false;
          btn.textContent = "Upload & Reindex";
        }
      });
    }

    loadDocs();
  };

  /* ========================================================================
     MODULE: AUDIT LOGS (Read-only)
     ======================================================================== */
  window.MediModules.audit = async function renderAudit(container) {
    const esc = MO().escapeHtml;
    let offset = 0;
    const limit = 30;

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Strictly read-only audit trail persisted in PostgreSQL <span class="mono">audit_logs</span>.</p>
      </div>
      <div class="filter-bar">
        <div class="filter-group"><label class="label" for="auActor">Actor</label><input id="auActor" type="text" class="input" placeholder="e.g. clinician"></div>
        <div class="filter-group"><label class="label" for="auAgent">Agent</label><input id="auAgent" type="text" class="input" placeholder="e.g. booking_agent"></div>
        <div class="filter-group" style="max-width:160px;">
          <label class="label" for="auStatus">Status</label>
          <select id="auStatus" class="select">
            <option value="">All</option>
            <option value="proposed">proposed</option>
            <option value="approved">approved</option>
            <option value="rejected">rejected</option>
            <option value="rebooked">rebooked</option>
            <option value="registered">registered</option>
          </select>
        </div>
        <div class="filter-group" style="max-width:150px;"><label class="label" for="auSubject">Patient ID</label><input id="auSubject" type="number" class="input" placeholder="Optional"></div>
        <div class="filter-group" style="max-width:150px;"><label class="label" for="auFrom">From</label><input id="auFrom" type="date" class="input"></div>
        <div class="filter-group" style="max-width:150px;"><label class="label" for="auTo">To</label><input id="auTo" type="date" class="input"></div>
        <div class="filter-actions">
          <button type="button" class="btn btn-primary btn-sm" id="auApplyBtn">Filter</button>
          <button type="button" class="btn btn-ghost btn-sm" id="auResetBtn">Reset</button>
        </div>
      </div>
      <div class="card" id="auTableCard"><div class="loading-state"><span class="spinner"></span><span>Loading audit logs…</span></div></div>
    `;

    async function load() {
      const p = new URLSearchParams({ limit: String(limit), offset: String(offset) });
      if (el("auActor").value.trim()) p.set("actor", el("auActor").value.trim());
      if (el("auAgent").value.trim()) p.set("agent_name", el("auAgent").value.trim());
      if (el("auStatus").value) p.set("approval_status", el("auStatus").value);
      if (el("auSubject").value.trim()) p.set("subject_id", el("auSubject").value.trim());
      if (el("auFrom").value) p.set("date_from", el("auFrom").value);
      if (el("auTo").value) p.set("date_to", el("auTo").value);

      try {
        const data = await MO().apiFetch(`/audit-logs?${p.toString()}`);
        const rows = data.audit_logs || [];
        if (!rows.length) {
          el("auTableCard").innerHTML = `<div class="empty-state"><h3>No matching audit records</h3></div>`;
          return;
        }
        el("auTableCard").innerHTML = `
          <div class="table-wrap">
            <table class="table">
              <thead><tr><th>ID</th><th>Timestamp</th><th>Actor</th><th>Patient</th><th>Tool</th><th>Status</th><th>Result</th><th>Action</th></tr></thead>
              <tbody>
                ${rows.map((l) => `
                  <tr>
                    <td class="mono">#${esc(l.audit_id)}</td>
                    <td>${esc(MO().formatDateTime(l.event_time))}</td>
                    <td class="mono">${esc(l.actor || "—")}</td>
                    <td class="mono">${esc(l.subject_id ?? "—")}</td>
                    <td class="mono" style="font-size:12px;">${esc(l.tool_invoked || "—")}</td>
                    <td><span class="badge ${MO().badgeClassForStatus(l.approval_status)}">${esc(l.approval_status || "—")}</span></td>
                    <td><span class="badge ${MO().badgeClassForStatus(l.result)}">${esc(l.result || "—")}</span></td>
                    <td style="max-width:260px; font-size:12px;">${esc(l.action_proposed || "—")}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
          <div class="pagination">
            <span>Showing ${offset + 1}–${offset + rows.length} of ${data.total}</span>
            <div class="pagination-controls">
              <button type="button" class="btn btn-ghost btn-sm" id="auPrev" ${offset === 0 ? "disabled" : ""}>Previous</button>
              <button type="button" class="btn btn-ghost btn-sm" id="auNext" ${offset + limit >= data.total ? "disabled" : ""}>Next</button>
            </div>
          </div>
        `;
        if (el("auPrev")) el("auPrev").addEventListener("click", () => { offset = Math.max(0, offset - limit); load(); });
        if (el("auNext")) el("auNext").addEventListener("click", () => { offset += limit; load(); });
      } catch (err) {
        el("auTableCard").innerHTML = `<div class="card-body"><div class="alert alert-danger">${esc(err.message)}</div></div>`;
      }
    }

    el("auApplyBtn").addEventListener("click", () => { offset = 0; load(); });
    el("auResetBtn").addEventListener("click", () => {
      ["auActor", "auAgent", "auStatus", "auSubject", "auFrom", "auTo"].forEach((id) => { el(id).value = ""; });
      offset = 0;
      load();
    });
    load();
  };

  /* ========================================================================
     MODULE: SYSTEM STATUS
     ======================================================================== */
  window.MediModules.status = async function renderStatus(container) {
    const esc = MO().escapeHtml;
    container.innerHTML = `
      <div class="page-toolbar">
        <p>Live subsystem probes from <span class="mono">GET /system/health</span>. No secrets or credentials are exposed.</p>
        <button type="button" class="btn btn-primary btn-sm" id="stRefreshBtn">Run Health Checks</button>
      </div>
      <div id="stGrid"><div class="card"><div class="loading-state"><span class="spinner"></span><span>Probing services…</span></div></div></div>
    `;

    async function load() {
      el("stGrid").innerHTML = `<div class="card"><div class="loading-state"><span class="spinner"></span><span>Probing services…</span></div></div>`;
      try {
        const h = await MO().apiFetch("/system/health");
        const c = h.components || {};
        const cards = [
          { name: "FastAPI Backend", status: c.fastapi?.status, detail: "HTTP API & static SPA host" },
          { name: "PostgreSQL Database", status: c.postgresql?.status, detail: c.postgresql?.error || "Operational & clinical source of truth" },
          { name: "Ollama Local Server", status: c.ollama?.status, detail: c.ollama?.error || "Local REST inference endpoint" },
          { name: `LLM (${c.llm_model?.model || "llama3.1"})`, status: c.llm_model?.status, detail: "Intent parsing & grounded generation" },
          { name: `Embeddings (${c.embedding_model?.model || "nomic-embed-text"})`, status: c.embedding_model?.status, detail: "Semantic vector generation" },
          { name: "RAG Vector Index", status: c.rag_index?.status, detail: `${c.rag_index?.document_count ?? 0} docs · ${c.rag_index?.chunk_count ?? 0} chunks · ${c.rag_index?.embedding_dimension ?? "—"} dims` },
        ];
        el("stGrid").innerHTML = `
          <div class="alert alert-${h.status === "healthy" ? "success" : "warning"}">
            <strong>Overall System Status:</strong> <span class="mono">${esc(h.status)}</span>
          </div>
          <div class="health-grid">
            ${cards.map((item) => `
              <div class="health-card">
                <div class="health-card-top">
                  <strong>${esc(item.name)}</strong>
                  <span class="badge ${MO().badgeClassForStatus(item.status)}">${esc(item.status || "unknown")}</span>
                </div>
                <div style="font-size:12.5px; color:var(--muted);">${esc(item.detail)}</div>
              </div>
            `).join("")}
          </div>
        `;
        MO().refreshHeaderHealth();
      } catch (err) {
        el("stGrid").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    el("stRefreshBtn").addEventListener("click", load);
    load();
  };

  /* ========================================================================
     MODULE: SETTINGS
     ======================================================================== */
  window.MediModules.settings = function renderSettings(container) {
    const esc = MO().escapeHtml;
    const user = MO().getUser() || {};
    const role = user.role || "staff";
    const perms = [
      ["View Dashboard, Appointments, Resources, Status", true],
      ["Use AI Assistant & RAG Knowledge Q&A", true],
      ["Register Patients & Book / Rebook Appointments", ["admin", "clinician", "coordinator"].includes(role)],
      ["View Clinical History, Prescription Safety & Care Coordination", ["admin", "clinician", "coordinator"].includes(role)],
      ["Approve / Reject Appointment Proposals (Human Review)", ["admin", "clinician", "coordinator"].includes(role)],
      ["Read Audit Logs", ["admin", "clinician", "coordinator"].includes(role)],
      ["Upload / Delete Knowledge Documents & Rebuild RAG Index", role === "admin"],
    ];

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Authenticated session details, server-enforced role permissions, and runtime configuration overview.</p>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-header"><h2 class="card-title">Session Profile</h2></div>
          <div class="card-body">
            <div class="kv-row"><span class="k">Username</span><span class="v mono">${esc(user.username || "—")}</span></div>
            <div class="kv-row"><span class="k">Full Name</span><span class="v">${esc(user.full_name || "—")}</span></div>
            <div class="kv-row"><span class="k">Role</span><span class="v"><span class="badge badge-primary">${esc(role)}</span></span></div>
            <div class="kv-row"><span class="k">Session Expires</span><span class="v">${esc(MO().formatDateTime(user.expires_at))}</span></div>
            <div class="kv-row"><span class="k">API Origin</span><span class="v mono">${esc(window.location.origin)}</span></div>
            <button type="button" class="btn btn-danger btn-sm mt-md" id="settingsLogoutBtn">Sign out &amp; Revoke Session</button>
          </div>
        </div>
        <div class="card">
          <div class="card-header"><h2 class="card-title">Role Permissions Matrix</h2></div>
          <div class="card-body" style="padding:0;">
            <div class="table-wrap">
              <table class="table">
                <thead><tr><th>Capability</th><th>Access</th></tr></thead>
                <tbody>
                  ${perms.map(([label, allowed]) => `
                    <tr>
                      <td>${esc(label)}</td>
                      <td><span class="badge ${allowed ? "badge-success" : "badge-neutral"}">${allowed ? "Allowed" : "Restricted"}</span></td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    `;

    el("settingsLogoutBtn").addEventListener("click", () => {
      MO().openModal({
        title: "Sign out",
        bodyHtml: "<p style='margin:0;'>Revoke your active session token and return to the sign-in screen?</p>",
        confirmLabel: "Sign out",
        confirmClass: "btn-danger",
        onConfirm: async () => {
          MO().closeModal();
          await MO().performLogout();
        },
      });
    });
  };
})();
