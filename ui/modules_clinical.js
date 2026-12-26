/* ==========================================================================
   MediOrchestrate — Clinical & AI Modules
   Modules: AI Assistant, Patients, Clinical History,
            Prescription Safety, Care Coordination
   All actions connect directly to real FastAPI endpoints. Zero mock data.
   ========================================================================== */

(function () {
  "use strict";

  window.MediModules = window.MediModules || {};
  const MO = () => window.MediOrchestrate;

  /* Persistent in-session assistant conversation state */
  const chatState = {
    messages: [],
    pendingText: "",
    pendingPatientId: null,
    lastEnvelope: null,
    sending: false,
  };

  function el(id) {
    return document.getElementById(id);
  }

  function renderPatientBannerHtml(patient) {
    if (!patient) return "";
    const esc = MO().escapeHtml;
    return `
      <div class="patient-banner">
        <div>
          <strong>Active Patient Context:</strong>
          <span class="mono">${esc(patient.subject_id)}</span>
          ${patient.full_name ? ` — ${esc(patient.full_name)}` : ""}
          <span class="badge badge-neutral" style="margin-left:6px;">
            ${esc(patient.patient_type === "registered" ? "Registered" : "MIMIC Reference")}
          </span>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" id="clearActivePatientBtn">Clear context</button>
      </div>
    `;
  }

  function bindClearBanner(onClear) {
    const btn = el("clearActivePatientBtn");
    if (btn) {
      btn.addEventListener("click", () => {
        MO().setActivePatient(null);
        if (onClear) onClear();
      });
    }
  }

  function renderPipelinePanel(envelope) {
    const esc = MO().escapeHtml;
    if (!envelope) {
      return `
        <div class="empty-state" style="padding:24px 12px;">
          <p>Submit a request to inspect the live Intent Parser, Planner, Orchestrator, and Agent trace.</p>
        </div>
      `;
    }

    const ctx = envelope.execution_context;
    if (!ctx) {
      return `
        <div class="sub-card muted-bg">
          <div class="kv-row">
            <span class="k">Stage reached</span>
            <span class="v">${esc(envelope.patient_identification_required ? "Patient Identification" : "Intent Parser")}</span>
          </div>
          <div class="kv-row">
            <span class="k">Outcome</span>
            <span class="v"><span class="badge ${MO().badgeClassForStatus(envelope.status)}">${esc(envelope.status || "unknown")}</span></span>
          </div>
          ${envelope.intent || envelope.intent_guess ? `
          <div class="kv-row">
            <span class="k">Detected intent</span>
            <span class="v mono">${esc(envelope.intent || envelope.intent_guess)}</span>
          </div>` : ""}
        </div>
        <p class="section-note">
          ${esc(envelope.patient_identification_required
            ? "Request understood; patient must be verified before executing hospital workflows."
            : (envelope.message || "Request did not proceed to the Orchestrator."))}
        </p>
      `;
    }

    const planned = (ctx.planned_agents || []).map((p) => `
      <li>
        <span class="pipe-dot" aria-hidden="true"></span>
        <div>
          <strong class="mono">${esc(p.agent)}</strong>
          <div style="color:var(--muted);">${esc(p.purpose || "")}</div>
        </div>
      </li>
    `).join("");

    const executed = (ctx.executed_agents || []).map((a) => {
      const s = String(a.status || "").toLowerCase();
      const dot = s.includes("error") || s.includes("conflict")
        ? "err"
        : (a.requires_human_review || s.includes("alternative")) ? "warn" : "ok";
      return `
        <li>
          <span class="pipe-dot ${dot}" aria-hidden="true"></span>
          <div style="flex:1;">
            <div style="display:flex; align-items:center; justify-content:space-between; gap:6px; flex-wrap:wrap;">
              <strong class="mono">${esc(a.agent)}</strong>
              <span class="badge ${MO().badgeClassForStatus(a.status)}">${esc(a.status || "")}</span>
            </div>
            <div style="color:var(--muted); margin-top:2px;">${esc(a.summary || a.purpose || "")}</div>
          </div>
        </li>
      `;
    }).join("");

    const findings = (ctx.findings || []).map((f) => `
      <li>
        <span class="pipe-dot ${f.finding_type === "error" ? "err" : "ok"}" aria-hidden="true"></span>
        <div><strong class="mono">${esc(f.finding_type)}</strong> — ${esc(f.source_agent)}</div>
      </li>
    `).join("");

    return `
      <div class="sub-card muted-bg">
        <div class="kv-row"><span class="k">Intent</span><span class="v mono">${esc(ctx.intent || "—")}</span></div>
        <div class="kv-row"><span class="k">Patient ID</span><span class="v mono">${esc(ctx.subject_id ?? "—")}</span></div>
        <div class="kv-row"><span class="k">Planner source</span><span class="v mono">${esc(envelope.planning_source || "—")}</span></div>
        <div class="kv-row"><span class="k">Human review</span><span class="v">${ctx.requires_human_review ? "Required" : "No"}</span></div>
        <div class="kv-row"><span class="k">Final status</span><span class="v"><span class="badge ${MO().badgeClassForStatus(ctx.final_status)}">${esc(ctx.final_status || "—")}</span></span></div>
      </div>
      <h4 style="font-size:11.5px; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); margin:14px 0 4px;">Planned Agents</h4>
      <ul class="pipeline-list">${planned || "<li>None</li>"}</ul>
      <h4 style="font-size:11.5px; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); margin:14px 0 4px;">Executed Agents</h4>
      <ul class="pipeline-list">${executed || "<li>None executed</li>"}</ul>
      ${findings ? `<h4 style="font-size:11.5px; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); margin:14px 0 4px;">Findings</h4><ul class="pipeline-list">${findings}</ul>` : ""}
      ${MO().renderJsonDetails(envelope, "Show raw API response JSON")}
    `;
  }

  function renderAssistantEnvelopeHtml(envelope, msgIndex) {
    const esc = MO().escapeHtml;
    if (!envelope) return "";

    if (["needs_clarification", "needs_patient_identification", "llm_unavailable", "error", "patient_not_found", "invalid_patient_id", "invalid_availability_id", "invalid_appointment_date"].includes(envelope.status)) {
      const tone = ["needs_clarification", "needs_patient_identification"].includes(envelope.status) ? "warning" : "danger";
      return `
        <div class="alert alert-${tone}" style="margin-bottom:0;">
          <div>
            <strong>${esc(envelope.status.replace(/_/g, " "))}</strong>
            <div>${esc(envelope.message || "More information is needed to continue.")}</div>
          </div>
        </div>
        ${envelope.params && Object.keys(envelope.params).length ? `
          <div class="sub-card muted-bg">
            <div style="font-size:11.5px; color:var(--muted); font-weight:600; margin-bottom:4px;">Extracted parameters</div>
            <div class="mono" style="font-size:12px;">${esc(JSON.stringify(envelope.params))}</div>
          </div>` : ""}
        ${envelope.patient_identification_required ? `
          <div class="sub-card" data-identify-host="${msgIndex}">
            <div style="font-weight:600; margin-bottom:8px;">Identify or register a patient to continue</div>
            <div class="action-row" style="align-items:flex-end;">
              <div class="filter-group" style="min-width:190px;">
                <label class="label">Existing Patient ID</label>
                <input type="number" class="input" data-role="id-input" placeholder="e.g. 10000032">
              </div>
              <button type="button" class="btn btn-secondary btn-sm" data-action="continue-existing" data-msg="${msgIndex}">Use Patient</button>
              <button type="button" class="btn btn-ghost btn-sm" data-action="toggle-reg" data-msg="${msgIndex}">Register New</button>
            </div>
            <div class="hidden sub-card muted-bg" data-role="reg-box">
              <div class="grid-2">
                <div class="field"><label class="label">Full name *</label><input type="text" class="input" data-role="reg-name" placeholder="Full legal name"></div>
                <div class="field"><label class="label">Date of birth</label><input type="date" class="input" data-role="reg-dob"></div>
                <div class="field"><label class="label">Phone</label><input type="text" class="input" data-role="reg-phone" placeholder="Contact phone"></div>
                <div class="field"><label class="label">Gender</label>
                  <select class="select" data-role="reg-gender">
                    <option value="">Select</option>
                    <option value="Female">Female</option>
                    <option value="Male">Male</option>
                    <option value="Other">Other</option>
                  </select>
                </div>
              </div>
              <button type="button" class="btn btn-primary btn-sm" data-action="register-continue" data-msg="${msgIndex}">Register &amp; Continue Request</button>
            </div>
          </div>` : ""}
      `;
    }

    const result = envelope.result || {};

    /* Alternative slots (explicit user selection required) */
    if (result.status === "alternative_slots_available" && Array.isArray(result.alternatives)) {
      const blocks = result.alternatives.map((opt) => `
        <div class="sub-card">
          <div class="kv-row"><span class="k">Date</span><span class="v mono">${esc(opt.date)}</span></div>
          <div class="kv-row"><span class="k">Doctor</span><span class="v">${esc(opt.doctor?.full_name || "—")} (${esc(opt.doctor?.specialty || "")})</span></div>
          <div class="kv-row"><span class="k">Department</span><span class="v">${esc(opt.department_name || "—")}</span></div>
          <div class="slot-grid mt-sm">
            ${(opt.slots || []).map((slot) => `
              <button type="button" class="slot-btn"
                data-action="select-alt-slot"
                data-requested-date="${esc(result.requested_date || "")}"
                data-selected-date="${esc(opt.date)}"
                data-doctor-id="${esc(opt.doctor?.doctor_id || "")}"
                data-availability-id="${esc(slot.availability_id)}"
                data-patient-id="${esc(envelope.execution_context?.subject_id || "")}">
                <span class="slot-time">${esc(String(slot.start_time).slice(0, 5))}–${esc(String(slot.end_time).slice(0, 5))}</span>
                <span class="slot-meta">Slot #${esc(slot.availability_id)}</span>
              </button>
            `).join("")}
          </div>
        </div>
      `).join("");

      return `
        <div class="alert alert-warning" style="margin-bottom:8px;">
          <div>
            <strong>Requested date unavailable (${esc(result.requested_date || "—")})</strong>
            <div>${esc(result.message || "Select an alternative slot below. No appointment has been created yet.")}</div>
          </div>
        </div>
        ${blocks}
      `;
    }

    /* Appointment proposal / rebooking result */
    if (result.appointment && result.appointment.appointment_id) {
      const appt = result.appointment;
      const isApprovable = ["proposed", "waiting_for_approval"].includes(appt.status_code);
      const isRebooked = Boolean(result.old_appointment);
      const auditYes = Boolean(appt.audit_logged || result.audit_logged);
      return `
        <div class="sub-card">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:8px;">
            <strong>${isRebooked ? "Rebooked — Replacement Proposal" : "Appointment Proposal"} #${esc(appt.appointment_id)}</strong>
            <span class="badge ${MO().badgeClassForStatus(appt.status_code)}">${esc(appt.status_code)}</span>
          </div>
          <div class="kv-row"><span class="k">Agent</span><span class="v">${esc(envelope.agent_used || "—")}</span></div>
          <div class="kv-row"><span class="k">Patient</span><span class="v mono">${esc(appt.subject_id)}</span></div>
          <div class="kv-row"><span class="k">Date &amp; Time</span><span class="v mono">${esc(appt.appointment_date)} · ${esc(String(appt.start_time).slice(0, 5))}–${esc(String(appt.end_time).slice(0, 5))}</span></div>
          ${result.doctor ? `<div class="kv-row"><span class="k">Doctor</span><span class="v">${esc(result.doctor.full_name)}</span></div>` : ""}
          ${result.department_name ? `<div class="kv-row"><span class="k">Department</span><span class="v">${esc(result.department_name)}</span></div>` : ""}
          <div class="kv-row"><span class="k">Audit logged</span><span class="v">${auditYes ? "Verified (yes)" : "Not reported"}</span></div>
          ${isRebooked ? `
            <div class="alert alert-info mt-sm" style="margin-bottom:0;">
              Original appointment <strong>#${esc(result.old_appointment.appointment_id)}</strong> preserved with status <strong>${esc(result.old_appointment.status_code)}</strong> (audit verified: ${result.old_appointment.audit_logged ? "yes" : "no"}).
            </div>
          ` : ""}
          ${isApprovable ? `
            <div class="action-row mt-sm" data-decision-row="${esc(appt.appointment_id)}">
              <button type="button" class="btn btn-success btn-sm" data-action="decide-appt" data-decision="approve" data-appt-id="${esc(appt.appointment_id)}" data-subject-id="${esc(appt.subject_id)}">Approve Proposal</button>
              <button type="button" class="btn btn-danger btn-sm" data-action="decide-appt" data-decision="reject" data-appt-id="${esc(appt.appointment_id)}" data-subject-id="${esc(appt.subject_id)}">Reject Proposal</button>
              <span style="font-size:12px; color:var(--muted);">Reviewer: ${esc(MO().getUser()?.username || "session user")}</span>
            </div>
          ` : ""}
        </div>
      `;
    }

    /* Knowledge / RAG answer */
    if (result.answer !== undefined || result.status === "no_relevant_context") {
      const sources = (result.sources || []).map((s) => `
        <div class="source-item">
          <strong>${esc(s.heading)}</strong>
          <div class="mono" style="font-size:11.5px; color:var(--muted);">
            ${esc(s.source)} · similarity ${Number(s.score).toFixed(3)}
          </div>
        </div>
      `).join("");
      return `
        <div class="sub-card">
          <span class="badge ${MO().badgeClassForStatus(result.status)}">${esc(result.status || "answered")}</span>
          <p style="margin:10px 0 0;">${esc(result.answer || result.message || "")}</p>
          ${sources ? `<div class="mt-sm"><strong style="font-size:12px;">Retrieved Sources</strong>${sources}</div>` : ""}
          ${result.disclaimer ? `<p class="section-note">${esc(result.disclaimer)}</p>` : ""}
        </div>
      `;
    }

    /* Care coordination summary */
    if (result.coordination_observations) {
      const obs = result.coordination_observations;
      return `
        <div class="sub-card">
          <span class="badge badge-success">${esc(result.status || "coordinated")}</span>
          <div class="kv-row mt-sm"><span class="k">Pending appointments</span><span class="v">${esc(obs.pending_appointment_count)}</span></div>
          <div class="kv-row"><span class="k">Active appointments</span><span class="v">${esc(obs.active_appointment_count)}</span></div>
          <div class="kv-row"><span class="k">Human review required</span><span class="v">${obs.requires_human_review ? "Yes" : "No"}</span></div>
          <ul style="margin:10px 0 0; padding-left:18px; font-size:13px;">
            ${(obs.notes || []).map((n) => `<li>${esc(n)}</li>`).join("")}
          </ul>
          ${result.disclaimer ? `<p class="section-note">${esc(result.disclaimer)}</p>` : ""}
        </div>
      `;
    }

    /* Clinical history summary */
    if (result.summary_stats && result.patient) {
      const s = result.summary_stats;
      return `
        <div class="sub-card">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
            <strong>Clinical History — Patient ${esc(result.patient.subject_id)}</strong>
            <button type="button" class="btn btn-secondary btn-sm" data-action="open-history" data-subject-id="${esc(result.patient.subject_id)}">Open Full Profile</button>
          </div>
          <div class="kv-grid mt-sm">
            <div class="kv-item"><div class="k">Admissions</div><div class="v">${esc(s.admissions_count)}</div></div>
            <div class="kv-item"><div class="k">Diagnoses</div><div class="v">${esc(s.diagnoses_count)}</div></div>
            <div class="kv-item"><div class="k">Procedures</div><div class="v">${esc(s.procedures_count)}</div></div>
            <div class="kv-item"><div class="k">Prescriptions</div><div class="v">${esc(s.prescriptions_count)}</div></div>
            <div class="kv-item"><div class="k">Lab Events</div><div class="v">${esc(s.lab_events_count)} (${esc(s.abnormal_lab_count)} abnormal)</div></div>
          </div>
          <p class="section-note">${esc(result.data_availability?.note || "")}</p>
        </div>
      `;
    }

    /* Prescription safety review */
    if (Array.isArray(result.safety_flags)) {
      return `
        <div class="sub-card">
          <span class="badge ${result.requires_human_review ? "badge-warning" : "badge-info"}">
            ${esc(result.safety_flags.length)} flag(s) · ${result.requires_human_review ? "Clinician review required" : "No rule flags triggered"}
          </span>
          <div class="mt-sm">
            ${result.safety_flags.slice(0, 5).map((f) => `
              <div class="severity-card severity-${esc(f.severity || "info")}">
                <strong class="mono">${esc(f.type)}</strong>
                <div style="font-size:12.5px; margin-top:3px;">${esc(f.description)}</div>
              </div>
            `).join("")}
          </div>
          ${result.disclaimer ? `<p class="section-note">${esc(result.disclaimer)}</p>` : ""}
        </div>
      `;
    }

    /* Resource conflict check */
    if (result.resource !== undefined || result.conflict !== undefined) {
      return `
        <div class="sub-card">
          <span class="badge ${result.conflict ? "badge-danger" : "badge-success"}">${result.conflict ? "Conflict Detected" : "Available"}</span>
          <div class="kv-row mt-sm"><span class="k">Resource</span><span class="v">${esc(result.resource?.resource_name || "—")}</span></div>
          <div class="kv-row"><span class="k">Reason</span><span class="v">${esc(result.reason || "No overlapping booking")}</span></div>
          ${(result.alternatives || []).length ? `<p class="section-note">Alternatives: ${result.alternatives.map((a) => esc(a.resource_name)).join(", ")}</p>` : ""}
        </div>
      `;
    }

    /* Generic error/result fallback */
    if (result.status === "error") {
      return `
        <div class="alert alert-danger" style="margin-bottom:0;">
          <div><strong>${esc(result.error_type || "error")}</strong><div>${esc(result.message || "Operation failed.")}</div></div>
        </div>
      `;
    }

    return `<div class="sub-card"><span class="badge badge-neutral">${esc(result.status || envelope.status || "done")}</span><p class="section-note">Inspect the execution trace panel for full JSON details.</p></div>`;
  }

  /* ========================================================================
     MODULE: AI ASSISTANT
     ======================================================================== */
  window.MediModules.assistant = function renderAssistant(container) {
    const esc = MO().escapeHtml;
    const activePatient = MO().getActivePatient();

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Natural-language orchestration across all seven specialized agents with real PostgreSQL &amp; Ollama execution.</p>
        <button type="button" class="btn btn-ghost btn-sm" id="clearChatBtn">Clear conversation</button>
      </div>
      ${renderPatientBannerHtml(activePatient)}
      <div class="assistant-layout">
        <section class="card chat-card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Conversational Care Coordinator</h2>
              <p class="card-subtitle">Connected to POST /requests · Approval actions remain strictly human-confirmed</p>
            </div>
            <span class="badge badge-primary">Live Orchestrator</span>
          </div>
          <div id="chatMessages" class="chat-messages" role="log" aria-live="polite"></div>
          <div class="chat-composer">
            <div class="chip-row" aria-label="Example prompts">
              <button type="button" class="chip" data-prompt="Book an Orthopedics appointment for patient 10000032">Book Orthopedics</button>
              <button type="button" class="chip" data-prompt="Give me a care coordination summary for patient 10000032">Care coordination</button>
              <button type="button" class="chip" data-prompt="Check prescription safety for patient 10000032">Safety review</button>
              <button type="button" class="chip" data-prompt="What documents are required for an MRI scan?">MRI documents (RAG)</button>
              <button type="button" class="chip" data-prompt="Book an appointment">Incomplete request</button>
            </div>
            <form id="chatForm" class="chat-composer-row">
              <textarea id="chatInput" class="textarea" placeholder="Ask a hospital question or describe an administrative care-coordination task…"></textarea>
              <button type="submit" id="chatSendBtn" class="btn btn-primary" style="height:44px;">Send</button>
            </form>
          </div>
        </section>

        <aside class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Execution Pipeline</h2>
              <p class="card-subtitle">Intent Parser → Planner → Orchestrator → Agents</p>
            </div>
          </div>
          <div class="card-body" id="assistantPipelineBox"></div>
        </aside>
      </div>
    `;

    bindClearBanner(() => renderAssistant(container));

    function drawMessages() {
      const box = el("chatMessages");
      if (!box) return;
      if (!chatState.messages.length) {
        box.innerHTML = `
          <div class="empty-state">
            <h3>Start a care-coordination request</h3>
            <p>Ask to check medical history, book or rebook an appointment, inspect resource conflicts, review medication safety, or ask a hospital-policy question.</p>
          </div>
        `;
      } else {
        box.innerHTML = chatState.messages.map((m, idx) => {
          if (m.role === "user") {
            return `
              <div class="chat-msg user">
                <div class="chat-msg-meta"><span>You</span><span>${esc(m.time)}</span></div>
                <div>${esc(m.text)}</div>
              </div>
            `;
          }
          return `
            <div class="chat-msg assistant">
              <div class="chat-msg-meta">
                <span>MediOrchestrate${m.envelope?.agent_used ? ` · ${esc(m.envelope.agent_used)}` : ""}</span>
                <span>${esc(m.time)}</span>
              </div>
              ${m.error ? `<div class="alert alert-danger" style="margin:0;">${esc(m.error)}</div>` : renderAssistantEnvelopeHtml(m.envelope, idx)}
            </div>
          `;
        }).join("");
      }
      if (el("assistantPipelineBox")) {
        el("assistantPipelineBox").innerHTML = renderPipelinePanel(chatState.lastEnvelope);
      }
      box.scrollTop = box.scrollHeight;
      bindMessageActions();
    }

    async function sendToBackend(text, knownContext = null) {
      if (chatState.sending) return;
      chatState.sending = true;
      const sendBtn = el("chatSendBtn");
      if (sendBtn) {
        sendBtn.disabled = true;
        sendBtn.innerHTML = `<span class="spinner" aria-hidden="true"></span> Working…`;
      }

      try {
        const payload = { text };
        const ctx = knownContext ? { ...knownContext } : {};
        const active = MO().getActivePatient();
        if (!ctx.subject_id && active && active.subject_id) {
          ctx.subject_id = active.subject_id;
        }
        if (Object.keys(ctx).length) payload.known_context = ctx;

        const data = await MO().apiFetch("/requests", {
          method: "POST",
          body: JSON.stringify(payload),
        });

        chatState.lastEnvelope = data;
        if (data.execution_context?.subject_id) {
          chatState.pendingPatientId = Number(data.execution_context.subject_id);
        }
        chatState.messages.push({
          role: "assistant",
          envelope: data,
          time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        });
      } catch (err) {
        chatState.messages.push({
          role: "assistant",
          error: err.message || "Request failed.",
          time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        });
      } finally {
        chatState.sending = false;
        if (sendBtn) {
          sendBtn.disabled = false;
          sendBtn.textContent = "Send";
        }
        if (MO().getCurrentView() === "assistant") drawMessages();
      }
    }

    function bindMessageActions() {
      const box = el("chatMessages");
      if (!box) return;

      box.querySelectorAll('[data-action="toggle-reg"]').forEach((btn) => {
        btn.addEventListener("click", () => {
          const host = btn.closest("[data-identify-host]");
          const regBox = host && host.querySelector('[data-role="reg-box"]');
          if (regBox) regBox.classList.toggle("hidden");
        });
      });

      box.querySelectorAll('[data-action="continue-existing"]').forEach((btn) => {
        btn.addEventListener("click", async () => {
          const host = btn.closest("[data-identify-host]");
          const rawId = host.querySelector('[data-role="id-input"]').value.trim();
          if (!rawId || Number(rawId) <= 0) {
            MO().toast("Enter a valid numeric patient ID.", "warning");
            return;
          }
          try {
            const ident = await MO().apiFetch("/patients/identify", {
              method: "POST",
              body: JSON.stringify({ subject_id: Number(rawId) }),
            });
            if (ident.status !== "identified" || !ident.patient) {
              MO().toast(ident.message || "Patient not found.", "error");
              return;
            }
            MO().setActivePatient(ident.patient);
            chatState.pendingPatientId = ident.patient.subject_id;
            MO().toast(`Verified patient ${ident.patient.subject_id}. Continuing…`, "success");
            await sendToBackend(chatState.pendingText, { subject_id: ident.patient.subject_id });
          } catch (err) {
            MO().toast(err.message, "error");
          }
        });
      });

      box.querySelectorAll('[data-action="register-continue"]').forEach((btn) => {
        btn.addEventListener("click", async () => {
          const host = btn.closest("[data-identify-host]");
          const fullName = host.querySelector('[data-role="reg-name"]').value.trim();
          if (!fullName) {
            MO().toast("Full name is required to register a patient.", "warning");
            return;
          }
          try {
            const reg = await MO().apiFetch("/patients/register", {
              method: "POST",
              body: JSON.stringify({
                full_name: fullName,
                date_of_birth: host.querySelector('[data-role="reg-dob"]').value || null,
                phone: host.querySelector('[data-role="reg-phone"]').value.trim() || null,
                gender: host.querySelector('[data-role="reg-gender"]').value || null,
              }),
            });
            if (reg.patient) {
              MO().setActivePatient(reg.patient);
              chatState.pendingPatientId = reg.patient.subject_id;
              MO().toast(`${reg.status === "registered" ? "Registered" : "Matched"} patient ID ${reg.patient.subject_id}.`, "success");
              await sendToBackend(chatState.pendingText, { subject_id: reg.patient.subject_id });
            }
          } catch (err) {
            MO().toast(err.message, "error");
          }
        });
      });

      box.querySelectorAll('[data-action="select-alt-slot"]').forEach((btn) => {
        btn.addEventListener("click", async () => {
          const availId = Number(btn.dataset.availabilityId);
          const pid = Number(btn.dataset.patientId) || chatState.pendingPatientId;
          if (!pid || !availId) {
            MO().toast("Missing patient or slot ID.", "error");
            return;
          }
          await sendToBackend(chatState.pendingText, {
            subject_id: pid,
            selected_availability_id: availId,
            selected_date: btn.dataset.selectedDate,
            selected_doctor_id: Number(btn.dataset.doctorId) || undefined,
            requested_date: btn.dataset.requestedDate || undefined,
          });
        });
      });

      box.querySelectorAll('[data-action="open-history"]').forEach((btn) => {
        btn.addEventListener("click", () => {
          MO().setActivePatient({ subject_id: Number(btn.dataset.subjectId) });
          MO().navigate("history");
        });
      });

      box.querySelectorAll('[data-action="decide-appt"]').forEach((btn) => {
        btn.addEventListener("click", () => {
          const action = btn.dataset.decision;
          const apptId = Number(btn.dataset.apptId);
          const subjectId = Number(btn.dataset.subjectId);
          MO().openModal({
            title: `${action === "approve" ? "Approve" : "Reject"} Appointment #${apptId}`,
            bodyHtml: `<p style="margin:0;">Confirm that you want to <strong>${esc(action)}</strong> appointment proposal <strong>#${esc(apptId)}</strong> for patient <strong class="mono">${esc(subjectId)}</strong>. Actor will be recorded as <strong class="mono">${esc(MO().getUser()?.username || "")}</strong>.</p>`,
            confirmLabel: action === "approve" ? "Approve" : "Reject",
            confirmClass: action === "approve" ? "btn-success" : "btn-danger",
            onConfirm: async () => {
              MO().closeModal();
              try {
                const res = await MO().apiFetch(`/appointments/${apptId}/${action}`, {
                  method: "POST",
                  body: JSON.stringify({ subject_id: subjectId }),
                });
                const auditOk = Boolean(res.appointment?.audit_logged);
                if (res.status === "approved" || res.status === "rejected") {
                  MO().toast(`Appointment #${apptId} ${res.status}. Audit logged: ${auditOk ? "yes" : "no"}.`, "success");
                  chatState.messages.push({
                    role: "assistant",
                    envelope: { agent_used: "Approval Agent", result: res },
                    time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
                  });
                  chatState.lastEnvelope = res;
                  drawMessages();
                } else {
                  MO().toast(res.message || "Decision failed.", "error");
                }
              } catch (err) {
                MO().toast(err.message, "error");
              }
            },
          });
        });
      });
    }

    container.querySelectorAll("[data-prompt]").forEach((chip) => {
      chip.addEventListener("click", () => {
        el("chatInput").value = chip.dataset.prompt;
        el("chatInput").focus();
      });
    });

    el("clearChatBtn").addEventListener("click", () => {
      chatState.messages = [];
      chatState.pendingText = "";
      chatState.lastEnvelope = null;
      drawMessages();
    });

    el("chatForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const text = el("chatInput").value.trim();
      if (!text) {
        MO().toast("Enter a request first.", "warning");
        return;
      }
      el("chatInput").value = "";
      chatState.pendingText = text;
      chatState.messages.push({
        role: "user",
        text,
        time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      });
      drawMessages();
      await sendToBackend(text);
    });

    drawMessages();
  };

  /* ========================================================================
     MODULE: PATIENTS
     ======================================================================== */
  window.MediModules.patients = function renderPatients(container) {
    const esc = MO().escapeHtml;
    const canRegister = MO().hasRole("admin", "clinician", "coordinator");
    let currentTab = "directory";
    let offset = 0;
    const limit = 25;

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Unified directory across operational patient_registry (IDs ≥ 100,000,000) and MIMIC-IV reference records.</p>
      </div>
      <div class="tabs">
        <button type="button" class="tab-btn active" data-ptab="directory">Patient Directory</button>
        <button type="button" class="tab-btn" data-ptab="identify">Verify Returning Patient</button>
        <button type="button" class="tab-btn" data-ptab="register">Register New Patient</button>
      </div>
      <div id="patientsTabBody"></div>
    `;

    container.querySelectorAll("[data-ptab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        currentTab = btn.dataset.ptab;
        container.querySelectorAll("[data-ptab]").forEach((b) => b.classList.toggle("active", b === btn));
        renderTab();
      });
    });

    async function renderDirectory() {
      const host = el("patientsTabBody");
      host.innerHTML = `
        <div class="filter-bar">
          <div class="filter-group">
            <label class="label" for="ptSearch">Search ID / Name / Phone</label>
            <input id="ptSearch" type="text" class="input" placeholder="Search patients…">
          </div>
          <div class="filter-group" style="max-width:200px;">
            <label class="label" for="ptType">Registry Source</label>
            <select id="ptType" class="select">
              <option value="all">All sources</option>
              <option value="registered">Registered patients</option>
              <option value="mimic">MIMIC reference</option>
            </select>
          </div>
          <div class="filter-actions">
            <button type="button" class="btn btn-primary btn-sm" id="ptFilterBtn">Apply</button>
          </div>
        </div>
        <div class="card" id="ptTableCard"><div class="loading-state"><span class="spinner"></span><span>Loading patients…</span></div></div>
      `;

      async function load() {
        const search = el("ptSearch").value.trim();
        const type = el("ptType").value;
        const params = new URLSearchParams({ patient_type: type, limit: String(limit), offset: String(offset) });
        if (search) params.set("search", search);
        try {
          const data = await MO().apiFetch(`/patients?${params.toString()}`);
          const rows = data.patients || [];
          const tableHtml = rows.length
            ? `
              <div class="table-wrap">
                <table class="table">
                  <thead>
                    <tr>
                      <th>Patient ID</th>
                      <th>Source</th>
                      <th>Name</th>
                      <th>Gender</th>
                      <th>Age / DOB</th>
                      <th>Phone</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${rows.map((p) => `
                      <tr>
                        <td class="mono"><strong>${esc(p.subject_id)}</strong></td>
                        <td><span class="badge ${p.patient_type === "registered" ? "badge-primary" : "badge-neutral"}">${esc(p.patient_type)}</span></td>
                        <td>${esc(p.full_name || "—")}</td>
                        <td>${esc(p.gender || "—")}</td>
                        <td>${esc(p.date_of_birth || (p.anchor_age ? `${p.anchor_age} yrs` : "—"))}</td>
                        <td class="mono">${esc(p.phone || "—")}</td>
                        <td class="action-row">
                          <button type="button" class="btn btn-ghost btn-sm" data-act="history" data-id="${esc(p.subject_id)}">History</button>
                          <button type="button" class="btn btn-secondary btn-sm" data-act="book" data-id="${esc(p.subject_id)}">Book</button>
                        </td>
                      </tr>
                    `).join("")}
                  </tbody>
                </table>
              </div>
              <div class="pagination">
                <span>Showing ${rows.length ? offset + 1 : 0}–${offset + rows.length} of ${data.total} (${data.registered_count} registered · ${data.mimic_count} MIMIC)</span>
                <div class="pagination-controls">
                  <button type="button" class="btn btn-ghost btn-sm" id="ptPrevBtn" ${offset === 0 ? "disabled" : ""}>Previous</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="ptNextBtn" ${offset + limit >= data.total ? "disabled" : ""}>Next</button>
                </div>
              </div>
            `
            : `<div class="empty-state"><h3>No matching patients</h3><p>Try adjusting the search term or registry source filter.</p></div>`;

          el("ptTableCard").innerHTML = tableHtml;
          const prev = el("ptPrevBtn");
          const next = el("ptNextBtn");
          if (prev) prev.addEventListener("click", () => { offset = Math.max(0, offset - limit); load(); });
          if (next) next.addEventListener("click", () => { offset += limit; load(); });
          el("ptTableCard").querySelectorAll("[data-act]").forEach((b) => {
            b.addEventListener("click", () => {
              const id = Number(b.dataset.id);
              const found = rows.find((r) => r.subject_id === id) || { subject_id: id };
              MO().setActivePatient(found);
              MO().navigate(b.dataset.act === "history" ? "history" : "booking");
            });
          });
        } catch (err) {
          el("ptTableCard").innerHTML = `<div class="card-body"><div class="alert alert-danger">${esc(err.message)}</div></div>`;
        }
      }

      el("ptFilterBtn").addEventListener("click", () => { offset = 0; load(); });
      el("ptSearch").addEventListener("keydown", (e) => { if (e.key === "Enter") { offset = 0; load(); } });
      el("ptType").addEventListener("change", () => { offset = 0; load(); });
      await load();
    }

    function renderIdentify() {
      el("patientsTabBody").innerHTML = `
        <div class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Verify Returning Patient</h2>
              <p class="card-subtitle">Identify by Patient ID, Phone, or Full Name + Date of Birth (name alone is never sufficient).</p>
            </div>
          </div>
          <div class="card-body">
            <form id="identifyForm">
              <div class="grid-2">
                <div class="field"><label class="label" for="idSubject">Patient ID</label><input id="idSubject" type="number" class="input" placeholder="e.g. 10000032"></div>
                <div class="field"><label class="label" for="idPhone">Phone number</label><input id="idPhone" type="text" class="input" placeholder="Registered phone"></div>
                <div class="field"><label class="label" for="idName">Full name</label><input id="idName" type="text" class="input" placeholder="Full legal name (pair with DOB)"></div>
                <div class="field"><label class="label" for="idDob">Date of birth</label><input id="idDob" type="date" class="input"></div>
              </div>
              <button type="submit" class="btn btn-primary">Verify Patient</button>
            </form>
            <div id="identifyResult" class="mt-md"></div>
          </div>
        </div>
      `;

      el("identifyForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const payload = {};
        const sid = el("idSubject").value.trim();
        const phone = el("idPhone").value.trim();
        const name = el("idName").value.trim();
        const dob = el("idDob").value;
        if (sid) payload.subject_id = Number(sid);
        if (phone) payload.phone = phone;
        if (name) payload.full_name = name;
        if (dob) payload.date_of_birth = dob;

        try {
          const res = await MO().apiFetch("/patients/identify", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          if (res.status === "identified" && res.patient) {
            const p = res.patient;
            el("identifyResult").innerHTML = `
              <div class="alert alert-success"><div><strong>${esc(res.message)}</strong> — Patient ID <span class="mono">${esc(p.subject_id)}</span>${p.full_name ? ` (${esc(p.full_name)})` : ""}</div></div>
              <div class="action-row">
                <button type="button" class="btn btn-primary btn-sm" id="identGoBook">Continue to Booking</button>
                <button type="button" class="btn btn-secondary btn-sm" id="identGoHistory">View Clinical History</button>
                <button type="button" class="btn btn-ghost btn-sm" id="identGoAssistant">Use in AI Assistant</button>
              </div>
            `;
            el("identGoBook").addEventListener("click", () => { MO().setActivePatient(p); MO().navigate("booking"); });
            el("identGoHistory").addEventListener("click", () => { MO().setActivePatient(p); MO().navigate("history"); });
            el("identGoAssistant").addEventListener("click", () => { MO().setActivePatient(p); MO().navigate("assistant"); });
          } else {
            el("identifyResult").innerHTML = `<div class="alert alert-warning">${esc(res.message || "No matching patient verified.")}</div>`;
          }
        } catch (err) {
          el("identifyResult").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
        }
      });
    }

    function renderRegister() {
      if (!canRegister) {
        el("patientsTabBody").innerHTML = `<div class="alert alert-warning">Your role does not have permission to register new patients.</div>`;
        return;
      }
      el("patientsTabBody").innerHTML = `
        <div class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Register New Operational Patient</h2>
              <p class="card-subtitle">Unique ID is generated atomically by PostgreSQL sequence (mediorchestrate_patient_id_seq) with audit logging.</p>
            </div>
          </div>
          <div class="card-body">
            <form id="registerForm">
              <div class="grid-2">
                <div class="field"><label class="label" for="regFullName">Full Name *</label><input id="regFullName" type="text" class="input" required placeholder="Full legal name"></div>
                <div class="field"><label class="label" for="regDob">Date of Birth</label><input id="regDob" type="date" class="input"></div>
                <div class="field"><label class="label" for="regPhone">Phone Number</label><input id="regPhone" type="text" class="input" placeholder="Contact phone"></div>
                <div class="field"><label class="label" for="regGender">Gender</label>
                  <select id="regGender" class="select">
                    <option value="">Select</option>
                    <option value="Female">Female</option>
                    <option value="Male">Male</option>
                    <option value="Other">Other</option>
                  </select>
                </div>
              </div>
              <button type="submit" id="regSubmitBtn" class="btn btn-primary">Register Patient</button>
            </form>
            <div id="registerResult" class="mt-md"></div>
          </div>
        </div>
      `;

      el("registerForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const fullName = el("regFullName").value.trim();
        if (!fullName) {
          MO().toast("Full name is required.", "warning");
          return;
        }
        const btn = el("regSubmitBtn");
        btn.disabled = true;
        btn.innerHTML = `<span class="spinner"></span> Registering…`;
        try {
          const res = await MO().apiFetch("/patients/register", {
            method: "POST",
            body: JSON.stringify({
              full_name: fullName,
              date_of_birth: el("regDob").value || null,
              phone: el("regPhone").value.trim() || null,
              gender: el("regGender").value || null,
            }),
          });
          const p = res.patient;
          const isNew = res.status === "registered";
          el("registerResult").innerHTML = `
            <div class="alert alert-${isNew ? "success" : "info"}">
              <div>
                <strong>${esc(res.message)}</strong>
                <div>Patient ID: <strong class="mono">${esc(p.subject_id)}</strong>${isNew ? ` · Audit logged: ${p.audit_logged ? "verified" : "no"}` : ""}</div>
              </div>
            </div>
            <div class="action-row">
              <button type="button" class="btn btn-primary btn-sm" id="regGoBook">Book Appointment</button>
              <button type="button" class="btn btn-secondary btn-sm" id="regGoAssistant">Open AI Assistant</button>
            </div>
          `;
          el("regGoBook").addEventListener("click", () => { MO().setActivePatient(p); MO().navigate("booking"); });
          el("regGoAssistant").addEventListener("click", () => { MO().setActivePatient(p); MO().navigate("assistant"); });
        } catch (err) {
          el("registerResult").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
        } finally {
          btn.disabled = false;
          btn.textContent = "Register Patient";
        }
      });
    }

    function renderTab() {
      if (currentTab === "directory") renderDirectory();
      else if (currentTab === "identify") renderIdentify();
      else renderRegister();
    }

    renderTab();
  };

  /* ========================================================================
     MODULE: CLINICAL HISTORY
     ======================================================================== */
  window.MediModules.history = function renderHistory(container) {
    const esc = MO().escapeHtml;
    const active = MO().getActivePatient();

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Structured medical history retrieved from PostgreSQL, clearly separating recorded facts from optional AI summaries.</p>
      </div>
      <div class="filter-bar">
        <div class="filter-group" style="max-width:240px;">
          <label class="label" for="histPatientId">Patient ID</label>
          <input id="histPatientId" type="number" class="input" placeholder="e.g. 10000032" value="${esc(active?.subject_id || "")}">
        </div>
        <label style="display:flex; align-items:center; gap:7px; font-size:13px; cursor:pointer; padding-bottom:8px;">
          <input type="checkbox" id="histAiSummary">
          <span>Include grounded AI summary (Llama 3.1)</span>
        </label>
        <div class="filter-actions">
          <button type="button" class="btn btn-primary btn-sm" id="histLoadBtn">Load History</button>
        </div>
      </div>
      <div id="historyContent">
        <div class="card"><div class="empty-state"><h3>Enter a Patient ID</h3><p>Retrieve diagnoses, admissions, procedures, prescriptions, and lab events from the database.</p></div></div>
      </div>
    `;

    async function load() {
      const pid = el("histPatientId").value.trim();
      if (!pid || Number(pid) <= 0) {
        MO().toast("Enter a valid numeric Patient ID.", "warning");
        return;
      }
      const includeAi = el("histAiSummary").checked;
      el("historyContent").innerHTML = `<div class="card"><div class="loading-state"><span class="spinner"></span><span>Retrieving clinical history…</span></div></div>`;
      try {
        const data = await MO().apiFetch(`/patients/${Number(pid)}/medical-history?include_ai_summary=${includeAi}`);
        const p = data.patient || {};
        const s = data.summary_stats || {};
        const avail = data.data_availability || {};
        MO().setActivePatient(p);

        const aiBlock = data.ai_summary
          ? `
            <div class="card mb-md">
              <div class="card-header">
                <div><h2 class="card-title">AI-Generated Pre-Appointment Summary</h2><p class="card-subtitle">Separate from recorded clinical facts</p></div>
                <span class="badge ${MO().badgeClassForStatus(data.ai_summary.status)}">${esc(data.ai_summary.status)}</span>
              </div>
              <div class="card-body">
                <p style="margin:0; white-space:pre-line;">${esc(data.ai_summary.summary || data.ai_summary.message || "")}</p>
                ${data.ai_summary.disclaimer ? `<p class="section-note">${esc(data.ai_summary.disclaimer)}</p>` : ""}
              </div>
            </div>
          `
          : "";

        el("historyContent").innerHTML = `
          <div class="card mb-md">
            <div class="card-header">
              <div>
                <h2 class="card-title">Patient <span class="mono">${esc(p.subject_id)}</span>${p.full_name ? ` — ${esc(p.full_name)}` : ""}</h2>
                <p class="card-subtitle">Source: ${esc(avail.patient_source || "Database")}</p>
              </div>
              <div class="action-row">
                <button type="button" class="btn btn-ghost btn-sm" id="histGoSafety">Prescription Safety</button>
                <button type="button" class="btn btn-secondary btn-sm" id="histGoCoord">Care Coordination</button>
              </div>
            </div>
            <div class="card-body">
              <div class="kv-grid">
                <div class="kv-item"><div class="k">Gender</div><div class="v">${esc(p.gender || "—")}</div></div>
                <div class="kv-item"><div class="k">Age / DOB</div><div class="v">${esc(p.date_of_birth || (p.anchor_age ? `${p.anchor_age} yrs` : "—"))}</div></div>
                <div class="kv-item"><div class="k">Admissions</div><div class="v">${esc(s.admissions_count ?? 0)}</div></div>
                <div class="kv-item"><div class="k">Diagnoses</div><div class="v">${esc(s.diagnoses_count ?? 0)}</div></div>
                <div class="kv-item"><div class="k">Procedures</div><div class="v">${esc(s.procedures_count ?? 0)}</div></div>
                <div class="kv-item"><div class="k">Prescriptions</div><div class="v">${esc(s.prescriptions_count ?? 0)}</div></div>
                <div class="kv-item"><div class="k">Lab Events</div><div class="v">${esc(s.lab_events_count ?? 0)} (${esc(s.abnormal_lab_count ?? 0)} abnormal)</div></div>
              </div>
              ${(avail.missing_sections || []).length ? `<div class="alert alert-info mt-md" style="margin-bottom:0;"><strong>Missing Data:</strong> ${esc(avail.note)}</div>` : ""}
            </div>
          </div>
          ${aiBlock}
          <div class="tabs" id="histTabs">
            <button type="button" class="tab-btn active" data-htab="diagnoses">Diagnoses <span class="tab-count">${s.diagnoses_count ?? 0}</span></button>
            <button type="button" class="tab-btn" data-htab="admissions">Admissions <span class="tab-count">${s.admissions_count ?? 0}</span></button>
            <button type="button" class="tab-btn" data-htab="prescriptions">Prescriptions <span class="tab-count">${s.prescriptions_count ?? 0}</span></button>
            <button type="button" class="tab-btn" data-htab="procedures">Procedures <span class="tab-count">${s.procedures_count ?? 0}</span></button>
            <button type="button" class="tab-btn" data-htab="labs">Lab Events <span class="tab-count">${s.lab_events_count ?? 0}</span></button>
          </div>
          <div class="card" id="histTabPanel"></div>
        `;

        el("histGoSafety").addEventListener("click", () => MO().navigate("safety"));
        el("histGoCoord").addEventListener("click", () => MO().navigate("coordination"));

        function showHistTab(tab) {
          el("histTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.htab === tab));
          const panel = el("histTabPanel");
          let rows = [];
          let headers = [];
          let rowMapper = () => "";

          if (tab === "diagnoses") {
            rows = (data.diagnoses || []).slice(0, 100);
            headers = ["Admission", "ICD", "Ver", "Description"];
            rowMapper = (d) => `<tr><td class="mono">${esc(d.hadm_id)}</td><td class="mono">${esc(d.icd_code)}</td><td>${esc(d.icd_version)}</td><td>${esc(d.long_title || "—")}</td></tr>`;
          } else if (tab === "admissions") {
            rows = data.admissions || [];
            headers = ["Admission ID", "Admit Time", "Discharge Time", "Type", "Location"];
            rowMapper = (a) => `<tr><td class="mono">${esc(a.hadm_id)}</td><td>${esc(MO().formatDateTime(a.admittime))}</td><td>${esc(MO().formatDateTime(a.dischtime))}</td><td>${esc(a.admission_type || "—")}</td><td>${esc(a.admission_location || "—")}</td></tr>`;
          } else if (tab === "prescriptions") {
            rows = (data.prescriptions || []).slice(0, 100);
            headers = ["Drug", "Dose", "Route", "Start", "Stop"];
            rowMapper = (r) => `<tr><td><strong>${esc(r.drug || "—")}</strong></td><td>${esc([r.dose_val_rx, r.dose_unit_rx].filter(Boolean).join(" ") || "—")}</td><td>${esc(r.route || "—")}</td><td>${esc(MO().formatDateTime(r.starttime))}</td><td>${esc(MO().formatDateTime(r.stoptime))}</td></tr>`;
          } else if (tab === "procedures") {
            rows = (data.procedures || []).slice(0, 100);
            headers = ["Admission", "Date", "ICD Code", "Version"];
            rowMapper = (pr) => `<tr><td class="mono">${esc(pr.hadm_id)}</td><td>${esc(pr.chartdate || "—")}</td><td class="mono">${esc(pr.icd_code)}</td><td>${esc(pr.icd_version)}</td></tr>`;
          } else {
            rows = (data.lab_events || []).slice(0, 100);
            headers = ["Item ID", "Time", "Value", "Ref Range", "Flag"];
            rowMapper = (l) => `<tr><td class="mono">${esc(l.itemid)}</td><td>${esc(MO().formatDateTime(l.charttime))}</td><td class="mono">${esc([l.value, l.valueuom].filter(Boolean).join(" ") || "—")}</td><td>${esc((l.ref_range_lower !== null || l.ref_range_upper !== null) ? `${l.ref_range_lower ?? ""}–${l.ref_range_upper ?? ""}` : "—")}</td><td>${l.flag ? `<span class="badge badge-danger">${esc(l.flag)}</span>` : "—"}</td></tr>`;
          }

          panel.innerHTML = rows.length
            ? `<div class="table-wrap"><table class="table"><thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(rowMapper).join("")}</tbody></table></div>`
            : `<div class="empty-state"><p>No recorded ${esc(tab)} found for this patient.</p></div>`;
        }

        el("histTabs").querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => showHistTab(b.dataset.htab)));
        showHistTab("diagnoses");
      } catch (err) {
        el("historyContent").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    el("histLoadBtn").addEventListener("click", load);
    el("histPatientId").addEventListener("keydown", (e) => { if (e.key === "Enter") load(); });
    if (active?.subject_id) load();
  };

  /* ========================================================================
     MODULE: PRESCRIPTION SAFETY
     ======================================================================== */
  window.MediModules.safety = function renderSafety(container) {
    const esc = MO().escapeHtml;
    const active = MO().getActivePatient();

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Decision-support medication review checking duplicate therapies, known interaction pairs, and abnormal labs.</p>
      </div>
      <div class="alert alert-info">
        <strong>Decision Support Only:</strong> This tool does not prescribe, alter, or discontinue medications and is not a substitute for clinician or pharmacist review.
      </div>
      <div class="filter-bar">
        <div class="filter-group" style="max-width:220px;">
          <label class="label" for="safPatientId">Patient ID *</label>
          <input id="safPatientId" type="number" class="input" placeholder="e.g. 10000032" value="${esc(active?.subject_id || "")}">
        </div>
        <div class="filter-group" style="max-width:220px;">
          <label class="label" for="safHadmId">Admission ID (optional)</label>
          <input id="safHadmId" type="number" class="input" placeholder="All admissions if blank">
        </div>
        <div class="filter-actions">
          <button type="button" class="btn btn-primary btn-sm" id="safRunBtn">Run Safety Check</button>
        </div>
      </div>
      <div id="safetyContent">
        <div class="card"><div class="empty-state"><h3>Ready for review</h3><p>Enter a Patient ID to check retrieved prescription and laboratory records.</p></div></div>
      </div>
    `;

    async function run() {
      const pid = el("safPatientId").value.trim();
      const hadm = el("safHadmId").value.trim();
      if (!pid || Number(pid) <= 0) {
        MO().toast("Enter a valid numeric Patient ID.", "warning");
        return;
      }
      el("safetyContent").innerHTML = `<div class="card"><div class="loading-state"><span class="spinner"></span><span>Running deterministic safety checks…</span></div></div>`;
      try {
        const body = { subject_id: Number(pid) };
        if (hadm) body.hadm_id = Number(hadm);
        const res = await MO().apiFetch("/safety/check", { method: "POST", body: JSON.stringify(body) });
        if (res.status === "error") {
          el("safetyContent").innerHTML = `<div class="alert alert-danger">${esc(res.message)}</div>`;
          return;
        }
        const flags = res.safety_flags || [];
        const missing = res.missing_information || [];
        const rx = res.retrieved_facts?.prescriptions_reviewed || [];
        const labs = res.retrieved_facts?.abnormal_labs_reviewed || [];

        el("safetyContent").innerHTML = `
          <div class="kpi-grid">
            <div class="kpi-card ${flags.length ? "tone-warning" : ""}">
              <span class="kpi-label">Safety Flags</span>
              <span class="kpi-value">${flags.length}</span>
              <span class="kpi-meta">${res.requires_human_review ? "Clinician review required" : "No automated rule flags"}</span>
            </div>
            <div class="kpi-card">
              <span class="kpi-label">Prescriptions Reviewed</span>
              <span class="kpi-value">${rx.length}</span>
              <span class="kpi-meta">From prescriptions table</span>
            </div>
            <div class="kpi-card">
              <span class="kpi-label">Abnormal Labs</span>
              <span class="kpi-value">${labs.length}</span>
              <span class="kpi-meta">Source flag column</span>
            </div>
            <div class="kpi-card">
              <span class="kpi-label">Data Gaps Noted</span>
              <span class="kpi-value">${missing.length}</span>
              <span class="kpi-meta">See missing information</span>
            </div>
          </div>

          <div class="card mb-md">
            <div class="card-header">
              <h2 class="card-title">Findings &amp; Warnings</h2>
              <span class="badge ${res.requires_human_review ? "badge-warning" : "badge-info"}">${res.requires_human_review ? "Review Required" : "No Rule Flags (Check Gaps)"}</span>
            </div>
            <div class="card-body">
              ${flags.length
                ? flags.map((f) => `
                  <div class="severity-card severity-${esc(f.severity || "info")}">
                    <div style="display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap;">
                      <strong class="mono">${esc(f.type)}</strong>
                      <span class="badge ${f.severity === "high" ? "badge-danger" : (f.severity === "moderate" ? "badge-warning" : "badge-info")}">${esc(f.severity || "info")}</span>
                    </div>
                    <p style="margin:6px 0 4px;">${esc(f.description)}</p>
                    <div style="font-size:12px; color:var(--muted);"><strong>Source:</strong> ${esc(f.source || "Rule check")} · <strong>Action:</strong> ${esc(f.recommendation || "Refer to clinician")}</div>
                  </div>
                `).join("")
                : `<div class="alert alert-info" style="margin-bottom:0;">No duplicate therapy, static-list interaction, or abnormal-lab flags were triggered. This does <strong>not</strong> guarantee clinical safety because allergies and dosage ranges are not configured.</div>`}
              <div class="mt-md">
                <strong style="font-size:12.5px;">Checks Performed:</strong>
                <div class="chip-row mt-sm">
                  ${(res.checks_performed || []).map((c) => `<span class="badge badge-neutral mono">${esc(c)}</span>`).join("")}
                </div>
              </div>
              <div class="mt-md">
                <strong style="font-size:12.5px;">Missing Information / Limitations:</strong>
                <ul style="margin:6px 0 0; padding-left:18px; font-size:12.5px; color:var(--muted);">
                  ${missing.map((m) => `<li>${esc(m)}</li>`).join("")}
                </ul>
              </div>
              <p class="section-note">${esc(res.disclaimer || "")}</p>
            </div>
          </div>
        `;
      } catch (err) {
        el("safetyContent").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    el("safRunBtn").addEventListener("click", run);
    if (active?.subject_id) run();
  };

  /* ========================================================================
     MODULE: CARE COORDINATION
     ======================================================================== */
  window.MediModules.coordination = function renderCoordination(container) {
    const esc = MO().escapeHtml;
    const active = MO().getActivePatient();

    container.innerHTML = `
      <div class="page-toolbar">
        <p>Run the real multi-agent workflow (History Agent → Safety Agent → Care Coordination Agent) via the Orchestrator.</p>
      </div>
      <div class="filter-bar">
        <div class="filter-group" style="max-width:240px;">
          <label class="label" for="coordPatientId">Patient ID *</label>
          <input id="coordPatientId" type="number" class="input" placeholder="e.g. 10000032" value="${esc(active?.subject_id || "")}">
        </div>
        <div class="filter-actions">
          <button type="button" class="btn btn-primary btn-sm" id="coordRunBtn">Run Care Coordination</button>
        </div>
      </div>
      <div id="coordContent">
        <div class="card"><div class="empty-state"><h3>Ready to coordinate</h3><p>Enter a Patient ID to execute the full three-agent coordination pipeline.</p></div></div>
      </div>
    `;

    async function run() {
      const pid = el("coordPatientId").value.trim();
      if (!pid || Number(pid) <= 0) {
        MO().toast("Enter a valid numeric Patient ID.", "warning");
        return;
      }
      el("coordContent").innerHTML = `<div class="card"><div class="loading-state"><span class="spinner"></span><span>Executing multi-agent care coordination pipeline…</span></div></div>`;
      try {
        const envelope = await MO().apiFetch(`/care-coordination/${Number(pid)}`, { method: "POST" });
        const result = envelope.result || {};
        const obs = result.coordination_observations || {};
        const ctx = envelope.execution_context || {};

        if (result.status === "error") {
          el("coordContent").innerHTML = `<div class="alert alert-danger">${esc(result.message)}</div>`;
          return;
        }

        el("coordContent").innerHTML = `
          <div class="grid-2">
            <div class="card">
              <div class="card-header">
                <div><h2 class="card-title">Coordinated Summary</h2><p class="card-subtitle">Patient <span class="mono">${esc(result.subject_id)}</span></p></div>
                <span class="badge ${MO().badgeClassForStatus(result.status)}">${esc(result.status)}</span>
              </div>
              <div class="card-body">
                <div class="kv-row"><span class="k">Pending Appointments</span><span class="v">${esc(obs.pending_appointment_count ?? 0)}</span></div>
                <div class="kv-row"><span class="k">Active Appointments</span><span class="v">${esc(obs.active_appointment_count ?? 0)}</span></div>
                <div class="kv-row"><span class="k">Total Appointments</span><span class="v">${esc(obs.total_appointment_count ?? 0)}</span></div>
                <div class="kv-row"><span class="k">Human Review Required</span><span class="v">${obs.requires_human_review ? "Yes" : "No"}</span></div>
                <ul style="margin:12px 0 0; padding-left:18px; font-size:13px;">
                  ${(obs.notes || []).map((n) => `<li>${esc(n)}</li>`).join("")}
                </ul>
                <p class="section-note">${esc(result.disclaimer || "")}</p>
              </div>
            </div>
            <div class="card">
              <div class="card-header">
                <div><h2 class="card-title">Multi-Agent Execution Trace</h2><p class="card-subtitle">Request ID: <span class="mono">${esc((ctx.request_id || "").slice(0, 12))}</span></p></div>
              </div>
              <div class="card-body">${renderPipelinePanel(envelope)}</div>
            </div>
          </div>
        `;
      } catch (err) {
        el("coordContent").innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    el("coordRunBtn").addEventListener("click", run);
    if (active?.subject_id) run();
  };
})();
