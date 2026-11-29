/**
 * Lecturer Control Center controller for static/lecturer_dashboard.html.
 */

import { api } from "./api.js";
import {
  buildQrUrl,
  escapeHtml,
  renderEmptyState,
  renderSafeMarkdown,
  showToast,
  validateUploadFile,
} from "./ui.js";
import { SmartClassSocket } from "./ws.js";

// Shown whenever a count comes from the demo (mock) person detector instead of YOLO.
const MOCK_DETECTOR_BADGE = "Demo detector — not a real count";

const currentUser = JSON.parse(localStorage.getItem("smartclass_user") || "null");
if (!currentUser || currentUser.role !== "lecturer") {
  window.location.replace("/");
}

const state = {
  sessionId: null,
  publicBaseUrl: "",
  addressCandidates: [],
  qrPaths: { quiz: null, checkin: null }, // last QR paths, so a new phone address can redraw them
  lecturer: currentUser,
  countdownTimer: null,
  webcamStream: null,
  webcamInterval: null,
  quizChart: null,
  pollChart: null,
  ws: new SmartClassSocket("global"),
};

function initCharts() {
  const quizCtx = document.getElementById("quiz-chart").getContext("2d");
  state.quizChart = new Chart(quizCtx, {
    type: "bar",
    data: {
      labels: ["A", "B", "C", "D"],
      datasets: [
        {
          label: "Responses",
          data: [0, 0, 0, 0],
          backgroundColor: ["#c08552", "#8c5a3c", "#4b2e2b", "#d4a373"],
          borderRadius: 10,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
    },
  });

  const pollCtx = document.getElementById("poll-chart").getContext("2d");
  state.pollChart = new Chart(pollCtx, {
    type: "bar",
    data: {
      labels: ["Option 1", "Option 2"],
      datasets: [
        {
          label: "Votes",
          data: [0, 0],
          backgroundColor: ["#c08552", "#8c5a3c", "#4b2e2b", "#d4a373"],
          borderRadius: 10,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
    },
  });
}

function updateQuizChart(optionCounts, totalResponses) {
  if (!state.quizChart) return;
  state.quizChart.data.datasets[0].data = [
    optionCounts.A || 0,
    optionCounts.B || 0,
    optionCounts.C || 0,
    optionCounts.D || 0,
  ];
  state.quizChart.update();
  document.getElementById("quiz-chart-total").textContent = `${totalResponses} total`;
  document.getElementById("quiz-response-counter").textContent = `${totalResponses} Responses`;
}

function updatePollChart(results, prompt = null) {
  if (!state.pollChart) return;
  const labels = Object.keys(results || {});
  const values = Object.values(results || {});
  const total = values.reduce((acc, v) => acc + v, 0);
  state.pollChart.data.labels = labels.length ? labels : ["Option 1", "Option 2"];
  state.pollChart.data.datasets[0].data = values.length ? values : [0, 0];
  state.pollChart.update();
  if (prompt) {
    document.getElementById("poll-chart-title").textContent = prompt;
  }
  document.getElementById("poll-chart-total").textContent = `${total} votes`;
}

function setupTabs() {
  const buttons = document.querySelectorAll(".tab-btn");
  const panels = document.querySelectorAll(".tab-panel");
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      buttons.forEach((b) => {
        b.classList.remove("border-[#c08552]", "text-[#c08552]", "font-semibold");
        b.classList.add("border-transparent", "text-[#8c5a3c]", "font-medium");
      });
      btn.classList.add("border-[#c08552]", "text-[#c08552]", "font-semibold");
      btn.classList.remove("border-transparent", "text-[#8c5a3c]", "font-medium");
      panels.forEach((p) => p.classList.toggle("hidden", p.id !== `tab-${target}`));
    });
  });
}

function setupAuth() {
  const badge = document.getElementById("lecturer-name-badge");
  const signOutBtn = document.getElementById("lecturer-signout-btn");

  if (badge && state.lecturer) {
    badge.textContent = `${state.lecturer.full_name} (${state.lecturer.id_number || state.lecturer.user_id})`;
  }

  signOutBtn?.addEventListener("click", () => {
    localStorage.removeItem("smartclass_user");
    localStorage.removeItem("smartclass_lecturer");
    window.location.href = "/";
  });
}

function setupWebSocket() {
  const badge = document.getElementById("ws-badge");
  state.ws.onStatusChange = (status) => {
    if (status === "connected") {
      badge.className =
        "inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-[#c08552]/20 text-[#4b2e2b]";
      badge.innerHTML = `<span class="w-1.5 h-1.5 rounded-full bg-[#c08552]"></span>Live`;
    } else {
      badge.className =
        "inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-white border border-[#8c5a3c]/20 text-[#8c5a3c]";
      badge.innerHTML = `<span class="w-1.5 h-1.5 rounded-full bg-[#8c5a3c] animate-pulse"></span>Reconnecting`;
    }
  };

  state.ws.on("QUIZ_UPDATE", (data) => {
    updateQuizChart(data.option_counts || {}, data.total_responses || 0);
  });

  state.ws.on("POLL_UPDATE", (data) => {
    updatePollChart(data.results || {}, data.prompt);
    if (data.is_open === false) {
      document.getElementById("close-poll-btn")?.classList.add("hidden");
    }
  });

  state.ws.on("ATTENDANCE_UPDATE", () => {
    refreshAttendanceTable();
  });

  state.ws.on("STUDENT_MESSAGE_NEW", () => {
    refreshStudentMessages();
    showToast("New student message received!", "info");
  });

  state.ws.on("FORUM_THREAD_NEW", (data) => {
    showToast(`New forum thread: ${data.title || "Discussion"}`, "info", "/forum", "Open");
  });

  state.ws.on("SUMMARY_READY", (data) => {
    document.getElementById("summary-spinner").classList.add("hidden");
    document.getElementById("summary-output").innerHTML = renderSafeMarkdown(data.markdown_summary || "");
    // The tab that uploaded the file already shows a toast from the HTTP response.
    if (state.summaryUploadInFlight) return;
    if (data.transcription_available === false) {
      showToast("Transcription unavailable in this environment (see summary panel).", "warning");
    } else {
      showToast("AI Lecture Summary published to Class Forum!", "success", "/forum", "View Forum");
    }
  });

  state.ws.on("ATTENDANCE_DONE", (data) => {
    showToast(
      `Session complete: ${data.total_present} student(s) present.`,
      "success",
      data.download_url,
      "Download CSV"
    );
  });
}

async function loadSessions() {
  const select = document.getElementById("session-select");
  try {
    let sessions = await api.listSessions();
    if (!sessions.length) {
      const created = await api.startSession({
        course_name: "Intro to Software Engineering",
        lecturer_id: state.lecturer?.id_number || state.lecturer?.user_id || null,
      });
      sessions = [created];
    }
    select.innerHTML = sessions
      .map(
        (s) =>
          `<option value="${escapeHtml(s.id)}">${escapeHtml(s.course_name)} (${escapeHtml(
            s.id.slice(0, 6)
          )})</option>`
      )
      .join("");
    state.sessionId = sessions[0].id;
    select.value = state.sessionId;
    state.ws.connect(state.sessionId);
    renderSessionReportsList(sessions);
    refreshAttendanceTable();
    refreshLatestPoll();
  } catch (err) {
    showToast(err.friendlyMessage || "Unable to load sessions", "error");
  }

  select.addEventListener("change", () => {
    state.sessionId = select.value;
    state.ws.connect(state.sessionId);
    refreshAttendanceTable();
    refreshLatestPoll();
  });

  document.getElementById("start-session-btn").addEventListener("click", async () => {
    const input = document.getElementById("new-course-input");
    const courseName = input.value.trim() || `Lecture ${new Date().toLocaleTimeString()}`;
    try {
      const session = await api.startSession({
        course_name: courseName,
        lecturer_id: state.lecturer?.id_number || state.lecturer?.user_id || null,
      });
      input.value = "";
      await loadSessions();
      state.sessionId = session.id;
      select.value = session.id;
      state.ws.connect(session.id);
      showToast(`Started session: ${session.course_name}`, "success");
    } catch (err) {
      showToast(err.friendlyMessage || "Could not start session", "error");
    }
  });
}

async function refreshQuestions() {
  try {
    const data = await api.listQuestions();
    document.getElementById("question-count-badge").textContent = `${data.remaining}/${data.total} Ready`;
    document
      .getElementById("questions-exhausted-alert")
      .classList.toggle("hidden", !data.questions_exhausted);

    const list = document.getElementById("question-list");
    if (!data.questions.length) {
      list.innerHTML = renderEmptyState({
        title: "No questions loaded yet",
        subtitle: "Select an .xlsx file above and click Upload Question Bank.",
      });
      return;
    }

    list.innerHTML = data.questions
      .map(
        (q) => `
      <div class="flex items-center justify-between gap-2 rounded-xl border border-[#8c5a3c]/15 bg-[#fff8f0]/50 px-3.5 py-2.5 text-xs">
        <span class="font-medium text-[#4b2e2b] truncate">${escapeHtml(q.question_text)}</span>
        <div class="flex items-center gap-2 shrink-0">
          <span class="px-2.5 py-0.5 rounded-full font-semibold ${
            q.is_used ? "bg-[#8c5a3c]/15 text-[#8c5a3c]" : "bg-[#c08552]/20 text-[#4b2e2b]"
          }">${q.is_used ? "Used" : "Ready"}</span>
          <button data-qid="${q.id}" class="launch-specific-btn text-[#c08552] hover:text-[#8c5a3c] font-bold">Launch</button>
        </div>
      </div>`
      )
      .join("");

    list.querySelectorAll(".launch-specific-btn").forEach((btn) => {
      btn.addEventListener("click", () => launchQuestion(Number(btn.dataset.qid)));
    });
  } catch (err) {
    console.error(err);
  }
}

function startCountdown(ttlSeconds) {
  if (state.countdownTimer) clearInterval(state.countdownTimer);
  let remaining = ttlSeconds;
  const el = document.getElementById("quiz-countdown");

  const render = () => {
    const mins = String(Math.floor(remaining / 60)).padStart(2, "0");
    const secs = String(remaining % 60).padStart(2, "0");
    el.textContent = `${mins}:${secs}`;
    if (remaining <= 0) {
      clearInterval(state.countdownTimer);
      el.textContent = "EXPIRED";
    }
    remaining -= 1;
  };
  render();
  state.countdownTimer = setInterval(render, 1000);
}

async function launchQuestion(questionId = null) {
  if (!state.sessionId) return showToast("Start or select a session first.", "warning");
  try {
    const res = await api.triggerQuestion(
      state.sessionId,
      questionId,
      state.lecturer?.id_number || state.lecturer?.user_id || null
    );
    document.getElementById("empty-qr-state").classList.add("hidden");
    document.getElementById("active-qr-panel").classList.remove("hidden");
    document.getElementById("active-question-prompt").textContent = res.question_text;

    state.qrPaths.quiz = res.qr_path;
    renderQr("quiz");

    updateQuizChart({ A: 0, B: 0, C: 0, D: 0 }, 0);
    startCountdown(res.ttl_seconds || 300);
    await refreshQuestions();
    if (res.questions_exhausted) {
      showToast("Heads up: That was the last question in your Excel bank.", "warning");
    } else {
      showToast("5-minute QR question launched!", "success");
    }
  } catch (err) {
    showToast(err.friendlyMessage || "Unable to trigger question", "error");
  }
}

function setupQuizAndPolls() {
  document.getElementById("empty-qr-state").innerHTML = renderEmptyState({
    title: "No active QR challenge",
    subtitle: "Click Launch Next Question to project a 5-minute dynamic QR code.",
  });

  const excelInput = document.getElementById("excel-upload-input");
  const excelLabel = document.getElementById("excel-file-label");
  excelInput.addEventListener("change", () => {
    const file = excelInput.files[0];
    excelLabel.textContent = file
      ? `Selected: ${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB)`
      : "Columns: Question, Option A, Option B, Option C, Option D, Correct";
  });

  document.getElementById("excel-upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = excelInput.files[0];
    if (!validateUploadFile(file, [".xlsx"], "Excel question bank")) return;
    try {
      const res = await api.uploadQuizExcel(file, state.sessionId);
      showToast(`Loaded ${res.loaded_count} question(s) from Excel.`, "success");
      excelInput.value = "";
      excelLabel.textContent = "Columns: Question, Option A, Option B, Option C, Option D, Correct";
      await refreshQuestions();
    } catch (err) {
      showToast(err.friendlyMessage || "Failed to parse Excel workbook", "error");
    }
  });

  document
    .getElementById("launch-next-question-btn")
    .addEventListener("click", () => launchQuestion(null));

  document.getElementById("preset-yesno-btn").addEventListener("click", () => {
    document.getElementById("poll-prompt").value = "Do you understand the current concept?";
    document.getElementById("poll-opt-1").value = "Yes";
    document.getElementById("poll-opt-2").value = "No";
    document.getElementById("poll-opt-3").value = "";
    document.getElementById("poll-opt-4").value = "";
  });

  document.getElementById("poll-create-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.sessionId) return showToast("Start or select a session first.", "warning");
    const prompt = document.getElementById("poll-prompt").value.trim();
    const opt1 = document.getElementById("poll-opt-1").value.trim();
    const opt2 = document.getElementById("poll-opt-2").value.trim();
    if (!prompt || !opt1 || !opt2) {
      showToast("Please enter a poll question and at least two options.", "warning");
      return;
    }
    try {
      const payload = {
        session_id: state.sessionId,
        prompt,
        option_1: opt1,
        option_2: opt2,
        option_3: document.getElementById("poll-opt-3").value.trim() || null,
        option_4: document.getElementById("poll-opt-4").value.trim() || null,
      };
      const poll = await api.createPoll(payload);
      state.activePollId = poll.poll_id;
      document.getElementById("close-poll-btn")?.classList.remove("hidden");
      updatePollChart(poll.results, poll.prompt);
      showToast("Live poll broadcasted!", "success");
    } catch (err) {
      showToast(err.friendlyMessage || "Could not create poll", "error");
    }
  });

  document.getElementById("close-poll-btn")?.addEventListener("click", async () => {
    if (!state.activePollId) return;
    try {
      await api.closePoll(state.activePollId);
      document.getElementById("close-poll-btn").classList.add("hidden");
      showToast("Poll closed!", "info");
    } catch (err) {
      showToast(err.friendlyMessage || "Could not close poll", "error");
    }
  });
}

async function refreshLatestPoll() {
  if (!state.sessionId) return;
  try {
    const polls = await api.listSessionPolls(state.sessionId);
    if (polls.length) {
      state.activePollId = polls[0].is_open ? polls[0].poll_id : null;
      document.getElementById("close-poll-btn")?.classList.toggle("hidden", !polls[0].is_open);
      updatePollChart(polls[0].results, polls[0].prompt);
    }
  } catch (err) {
    console.error(err);
  }
}

function setupAIStudio() {
  document.getElementById("summary-output").innerHTML = renderEmptyState({
    title: "No lecture summary generated yet",
    subtitle: "Choose a recording or transcript above to generate key takeaways and publish to the Class Forum.",
  });
  document.getElementById("hw-review-results").innerHTML = renderEmptyState({
    title: "No homework evaluations yet",
    subtitle: "Paste one or more repository URLs above to generate a comparative OOD/SOLID rubric.",
  });

  const lectureInput = document.getElementById("lecture-upload-input");
  const lectureLabel = document.getElementById("lecture-file-label");
  lectureInput.addEventListener("change", () => {
    const file = lectureInput.files[0];
    lectureLabel.textContent = file
      ? `Selected: ${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB)`
      : "Supports .mp4, .m4a, .mp3, .wav, .vtt, .srt, .txt, .md";
  });

  document.getElementById("lecture-upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = lectureInput.files[0];
    if (!validateUploadFile(file, [".mp4", ".m4a", ".mp3", ".wav", ".vtt", ".srt", ".txt", ".md"], "lecture recording")) {
      return;
    }

    const progressWrap = document.getElementById("upload-progress-wrap");
    const progressBar = document.getElementById("upload-progress-bar");
    const percentLabel = document.getElementById("upload-percent");
    const spinner = document.getElementById("summary-spinner");

    const statusLabel = document.getElementById("upload-status-label");
    // Once the file is uploaded, the wait is the AI itself, so say that instead of "Uploading".
    const showSummarizing = () => {
      statusLabel.textContent = "Summarizing with AI…";
      percentLabel.textContent = "";
      progressBar.style.width = "100%";
      progressBar.classList.add("animate-pulse");
    };
    const summaryOutput = document.getElementById("summary-output");
    summaryOutput.classList.add("hidden"); // the spinner above says what is happening; no "nothing yet" box meanwhile
    progressWrap.classList.remove("hidden");
    spinner.classList.remove("hidden");
    statusLabel.textContent = "Uploading recording...";
    percentLabel.textContent = "0%";
    progressBar.style.width = "0%";
    progressBar.classList.remove("animate-pulse");
    // Transcripts are small: they upload at once, so go straight to the summarizing state.
    if (file.size < 512 * 1024) showSummarizing();
    state.summaryUploadInFlight = true;
    try {
      const courseName =
        document.getElementById("session-select").selectedOptions[0]?.textContent || "Course Forum";
      const res = await api.summarizeLecture(file, state.sessionId, courseName, (evt) => {
        if (evt.total) {
          const pct = Math.round((evt.loaded / evt.total) * 100);
          if (pct >= 100) return showSummarizing();
          progressBar.style.width = `${pct}%`;
          percentLabel.textContent = `${pct}%`;
        }
      });
      spinner.classList.add("hidden");
      summaryOutput.innerHTML = renderSafeMarkdown(res.markdown_summary);
      lectureInput.value = "";
      lectureLabel.textContent = "Supports .mp4, .m4a, .mp3, .wav, .vtt, .srt, .txt, .md";
      if (res.transcription_available === false) {
        showToast("Transcription unavailable (no Whisper/API key configured).", "warning");
      } else if (res.summary_mode === "llm_error") {
        showToast("AI summary failed; the offline summary was posted (see summary panel).", "warning", "/forum", "View Forum");
      } else {
        showToast("Lecture summarized & posted to Class Forum!", "success", "/forum", "View Forum");
      }
    } catch (err) {
      spinner.classList.add("hidden");
      showToast(err.friendlyMessage || "Summary failed", "error");
    } finally {
      state.summaryUploadInFlight = false;
      summaryOutput.classList.remove("hidden");
      progressWrap.classList.add("hidden");
      progressBar.classList.remove("animate-pulse");
    }
  });

  document.getElementById("hw-show-stored")?.addEventListener("click", showStoredHomeworkReviews);

  document.getElementById("hw-review-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const raw = document.getElementById("hw-repo-urls").value;
    const urls = raw
      .split(/[\n,]+/)
      .map((u) => u.trim())
      .filter(Boolean);
    if (!urls.length) {
      showToast("Please paste at least one repository URL before submitting.", "warning");
      return;
    }
    // LLM reviews run one repository at a time and can take minutes: show that work is in progress.
    const submitBtn = e.submitter || e.target.querySelector("button[type=submit]");
    const idleHtml = submitBtn ? submitBtn.innerHTML : "";
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.classList.add("opacity-80", "cursor-wait");
      submitBtn.innerHTML = `<span class="inline-block w-4 h-4 mr-2 align-[-2px] rounded-full border-2 border-white/40 border-t-white animate-spin"></span>Reviewing ${urls.length} repositor${urls.length === 1 ? "y" : "ies"}…`;
    }
    const resultsBox = document.getElementById("hw-review-results");
    const resultsIdleHtml = resultsBox.innerHTML;
    resultsBox.innerHTML = `
      <div class="flex items-center gap-3 p-4 rounded-2xl bg-[#fff8f0] border border-[#8c5a3c]/15 text-sm text-[#4b2e2b]/80">
        <span class="inline-block w-4 h-4 rounded-full border-2 border-[#c08552]/30 border-t-[#c08552] animate-spin shrink-0"></span>
        Cloning each repository and scoring it on the 5-criterion rubric, one at a time…
      </div>`;
    try {
      const res = await api.reviewHomework(urls, state.sessionId);
      renderHomeworkReviews(res.reviews);
      showToast(`Evaluated ${res.count} submission(s).`, "success");
    } catch (err) {
      resultsBox.innerHTML = resultsIdleHtml;
      showToast(err.friendlyMessage || "Homework review failed", "error");
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.classList.remove("opacity-80", "cursor-wait");
        submitBtn.innerHTML = idleHtml;
      }
    }
  });
}

function renderHomeworkReviews(reviews) {
  const callout = document.getElementById("hw-comparative-callout");
  const firstComparative = reviews[0]?.comparative_notes;
  if (firstComparative) {
    callout.textContent = firstComparative;
    callout.classList.remove("hidden");
  }

  const container = document.getElementById("hw-review-results");
  container.innerHTML = `
    <table class="w-full text-left text-xs">
      <thead class="bg-[#fff8f0] border-b border-[#8c5a3c]/20 text-[#8c5a3c] uppercase">
        <tr>
          <th class="py-3 px-3.5">Submission</th>
          <th class="py-3 px-3.5">Score &amp; Rank</th>
          <th class="py-3 px-3.5">Similarity</th>
          <th class="py-3 px-3.5">Rubric &amp; Feedback</th>
        </tr>
      </thead>
      <tbody class="divide-y divide-[#8c5a3c]/10">
        ${reviews
          .map((r) => {
            const sim = r.similarity || {};
            const maxSim = typeof sim.max_similarity === "number" ? sim.max_similarity : 0;
            const flagged = Boolean(sim.flagged);
            const rubricHtml = Object.entries(r.rubric || {})
              .map(
                ([k, v]) =>
                  `<span class="inline-block mr-1.5 mb-1 px-2 py-0.5 rounded bg-[#fff8f0] border border-[#8c5a3c]/20 font-mono text-[10px]">${escapeHtml(k)}: ${escapeHtml(String(v?.score ?? "-"))}/20</span>`
              )
              .join("");
            return `
          <tr class="hover:bg-[#fff8f0]/60">
            <td class="py-3 px-3.5 align-top">
              <div class="font-bold text-[#4b2e2b]">${escapeHtml(r.submission_label)}</div>
              <div class="font-mono text-[11px] text-[#8c5a3c] truncate max-w-[130px]">${escapeHtml(r.repo_url)}</div>
              ${
                ["llm_parse_error", "llm_error"].includes(r.analysis_mode)
                  ? `<div class="mt-1 inline-block px-1.5 py-0.5 rounded bg-rose-100 text-rose-800 text-[10px] font-semibold" title="The LLM reply could not be used; static analysis is shown">⚠ ${escapeHtml(r.analysis_label || r.analysis_mode)}</div>`
                  : `<div class="text-[10px] text-[#8c5a3c] mt-0.5">${escapeHtml(r.analysis_label || r.analysis_mode || "")}</div>`
              }
            </td>
            <td class="py-3 px-3.5 align-top whitespace-nowrap">
              <span class="px-2.5 py-0.5 rounded-full font-bold bg-[#c08552]/20 text-[#4b2e2b]">${r.score}/100</span>
              <div class="text-[11px] text-[#8c5a3c] mt-1">${sim.percentile ?? 100}th pct</div>
            </td>
            <td class="py-3 px-3.5 align-top whitespace-nowrap">
              <span class="px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                flagged
                  ? "bg-rose-100 text-rose-800"
                  : sim.tier === "review"
                    ? "bg-amber-100 text-amber-800"
                    : "bg-[#fff8f0] text-[#8c5a3c]"
              }">${(maxSim * 100).toFixed(0)}%${flagged ? " ⚠" : ""}</span>
              ${
                flagged || sim.tier === "review"
                  ? `<div class="text-[10px] mt-1 ${flagged ? "text-rose-800" : "text-amber-800"}">${
                      flagged ? "Likely copy of" : "Review: similar to"
                    } ${escapeHtml(sim.closest_peer || "another submission")}</div>`
                  : ""
              }
            </td>
            <td class="py-3 px-3.5 text-[#4b2e2b]/90 leading-relaxed">
              <div class="mb-1">${rubricHtml}</div>
              <div>${escapeHtml(r.ood_feedback)}</div>
            </td>
          </tr>`;
          })
          .join("")}
      </tbody>
    </table>`;
}

// Reviews made earlier (e.g. pre-generated before class): the newest batch, one row per repository.
async function showStoredHomeworkReviews() {
  try {
    const all = await api.listHomeworkReviews();
    if (!all.length) {
      showToast("No stored homework reviews yet.", "info");
      return;
    }
    const latest = new Map();
    for (const r of [...all].sort((a, b) => a.created_at.localeCompare(b.created_at))) latest.set(r.repo_url, r);
    const rows = [...latest.values()];
    const newest = Math.max(...rows.map((r) => Date.parse(r.created_at)));
    const batch = rows.filter((r) => newest - Date.parse(r.created_at) <= 5 * 60 * 1000);
    renderHomeworkReviews(batch);
    showToast(`Showing ${batch.length} stored review(s).`, "success");
  } catch (err) {
    showToast(err.friendlyMessage || "Could not load stored reviews", "error");
  }
}

async function refreshAttendanceTable() {
  if (!state.sessionId) return;
  try {
    const data = await api.getAttendanceStatus(state.sessionId);
    const wrap = document.getElementById("attendance-roster-wrap");
    document.getElementById("attendance-detected-badge").textContent = `${data.total_tracked} tracked`;
    if (!data.records.length) {
      wrap.innerHTML = renderEmptyState({
        title: "No attendance records yet",
        subtitle: "Start your webcam stream or process a classroom image/video to log dwell times.",
      });
      return;
    }
    wrap.innerHTML = `
      <table class="w-full text-left text-sm">
        <thead>
          <tr class="border-b border-[#8c5a3c]/20 text-xs uppercase text-[#8c5a3c]">
            <th class="py-2.5 pr-3">Source</th>
            <th class="py-2.5 pr-3">Student ID</th>
            <th class="py-2.5 pr-3">Name</th>
            <th class="py-2.5 pr-3">Dwell / Check-In</th>
            <th class="py-2.5">Status</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-[#8c5a3c]/10">
          ${data.records
            .map(
              (rec) => `
            <tr>
              <td class="py-2.5 pr-3 font-mono text-xs text-[#8c5a3c]">${escapeHtml(rec.source || "camera")}</td>
              <td class="py-2.5 pr-3 font-mono text-xs text-[#4b2e2b]">${escapeHtml(rec.student_id)}</td>
              <td class="py-2.5 pr-3 font-medium text-[#4b2e2b]">${escapeHtml(rec.name || rec.full_name)}</td>
              <td class="py-2.5 pr-3 font-mono text-xs text-[#8c5a3c]">${rec.total_minutes_observed} min${rec.checked_in_at ? " (QR)" : ""}</td>
              <td class="py-2.5">
                <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                  rec.presence_status === "Present"
                    ? "bg-[#c08552]/20 text-[#4b2e2b]"
                    : "bg-rose-100 text-rose-800"
                }">${escapeHtml(rec.presence_status)}</span>
              </td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`;
  } catch (err) {
    console.error(err);
  }
}

function setupAttendance() {
  const video = document.getElementById("webcam-video");
  const canvas = document.getElementById("webcam-canvas");
  const placeholder = document.getElementById("webcam-placeholder");
  const toggleBtn = document.getElementById("toggle-webcam-btn");
  const sendNowBtn = document.getElementById("capture-single-frame-btn");

  const captureAndSend = () => {
    if (!state.sessionId || !video.videoWidth) return;
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    canvas.toBlob(async (blob) => {
      if (!blob) return;
      try {
        await api.uploadAttendanceFrame(state.sessionId, blob, "webcam.jpg", 5);
        await refreshAttendanceTable();
      } catch (err) {
        console.error(err);
      }
    }, "image/jpeg");
  };

  toggleBtn.addEventListener("click", async () => {
    if (state.webcamStream) {
      state.webcamStream.getTracks().forEach((t) => t.stop());
      state.webcamStream = null;
      clearInterval(state.webcamInterval);
      video.classList.add("hidden");
      placeholder.classList.remove("hidden");
      sendNowBtn.classList.add("hidden");
      toggleBtn.textContent = "Start Webcam Stream";
      return;
    }
    try {
      state.webcamStream = await navigator.mediaDevices.getUserMedia({ video: true });
      video.srcObject = state.webcamStream;
      video.classList.remove("hidden");
      placeholder.classList.add("hidden");
      sendNowBtn.classList.remove("hidden");
      toggleBtn.textContent = "Stop Webcam";
      state.webcamInterval = setInterval(captureAndSend, 5000);
    } catch {
      showToast("Webcam unavailable — choose a frame or video file instead.", "warning");
    }
  });

  sendNowBtn.addEventListener("click", captureAndSend);

  const attInput = document.getElementById("attendance-file-input");
  const attLabel = document.getElementById("attendance-file-label");
  attInput.addEventListener("change", () => {
    const file = attInput.files[0];
    attLabel.textContent = file ? file.name : "Choose Frame / Video";
  });

  document.getElementById("attendance-file-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = attInput.files[0];
    if (!state.sessionId) {
      showToast("Start or select a session first.", "warning");
      return;
    }
    if (
      !validateUploadFile(
        file,
        [".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".avi"],
        "classroom frame or video"
      )
    ) {
      return;
    }
    try {
      const res = await api.uploadAttendanceFrame(state.sessionId, file, file.name, 5);
      if (res.detector_mode === "mock") {
        showToast(`${MOCK_DETECTOR_BADGE}: processed ${file.name} with placeholder detections.`, "warning");
      } else {
        showToast(`Processed ${file.name}: ${res.detected_count} person(s) detected.`, "success");
      }
      attInput.value = "";
      attLabel.textContent = "Choose Frame / Video";
      await refreshAttendanceTable();
    } catch (err) {
      showToast(err.friendlyMessage || "Frame processing failed", "error");
    }
  });

  document.getElementById("refresh-attendance-btn").addEventListener("click", refreshAttendanceTable);

  document.getElementById("stop-export-btn").addEventListener("click", async () => {
    if (!state.sessionId) return;
    try {
      await api.stopAttendance(state.sessionId);
      await api.downloadAttendanceCsv(state.sessionId);
      await refreshAttendanceTable();
      const sessions = await api.listSessions();
      renderSessionReportsList(sessions);
      await openSessionReportModal(state.sessionId);
    } catch (err) {
      showToast(err.friendlyMessage || "Export failed", "error");
    }
  });

  document.getElementById("download-xlsx-btn")?.addEventListener("click", async () => {
    if (!state.sessionId) return;
    try {
      await api.downloadAttendanceXlsx(state.sessionId);
      showToast("Excel (.xlsx) attendance downloaded!", "success");
    } catch (err) {
      showToast(err.friendlyMessage || "Excel export failed", "error");
    }
  });

  document.getElementById("trigger-checkin-qr-btn")?.addEventListener("click", async () => {
    if (!state.sessionId) return showToast("Start or select a session first.", "warning");
    try {
      const res = await api.triggerAttendanceCheckIn(
        state.sessionId,
        state.lecturer?.id_number || state.lecturer?.user_id || null,
        300
      );
      document.getElementById("checkin-qr-panel").classList.remove("hidden");
      state.qrPaths.checkin = res.qr_path;
      renderQr("checkin");
      showToast("5-minute self check-in QR is active!", "success");
    } catch (err) {
      showToast(err.friendlyMessage || "Could not create check-in QR", "error");
    }
  });

  const photoInput = document.getElementById("count-photo-input");
  const photoLabel = document.getElementById("count-photo-label");
  photoInput?.addEventListener("change", () => {
    const f = photoInput.files[0];
    photoLabel.textContent = f ? f.name : "Select Class Photo (.jpg / .png)";
  });

  document.getElementById("count-photo-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = photoInput?.files[0];
    if (!validateUploadFile(file, [".jpg", ".jpeg", ".png", ".webp"], "class photo")) return;
    try {
      const res = await api.countAttendancePhoto(file);
      const resultBox = document.getElementById("count-photo-result");
      const img = document.getElementById("count-photo-img");
      document.getElementById("count-photo-summary").textContent = `Detected: ${res.count} student(s)`;
      const modeEl = document.getElementById("count-photo-mode");
      if (res.detector_mode === "mock") {
        // The demo detector runs only when YOLO is unavailable and explicitly allowed: never a real count.
        modeEl.innerHTML = `<span class="px-2 py-0.5 rounded-lg bg-amber-100 text-amber-900 font-sans font-bold">${escapeHtml(MOCK_DETECTOR_BADGE)}</span>`;
      } else {
        modeEl.textContent = res.detector_mode;
      }
      if (res.annotated_image_base64) {
        img.src = res.annotated_image_base64;
        img.classList.remove("hidden");
      } else {
        img.classList.add("hidden");
      }
      resultBox.classList.remove("hidden");
      if (res.detector_mode === "mock") {
        showToast(`${MOCK_DETECTOR_BADGE}: ${res.count} is a placeholder.`, "warning");
      } else {
        showToast(`Counted ${res.count} student(s) in photo.`, "success");
      }
    } catch (err) {
      showToast(err.friendlyMessage || "Photo counting failed", "error");
    }
  });

  document.getElementById("refresh-sessions-report-btn").addEventListener("click", async () => {
    try {
      const sessions = await api.listSessions();
      renderSessionReportsList(sessions);
    } catch (err) {
      showToast(err.friendlyMessage || "Unable to refresh sessions", "error");
    }
  });

  document.getElementById("header-view-report-btn").addEventListener("click", () => {
    if (!state.sessionId) {
      showToast("Please start or select a session first.", "warning");
      return;
    }
    openSessionReportModal(state.sessionId);
  });
}

function renderSessionReportsList(sessions) {
  const container = document.getElementById("session-reports-list");
  if (!container) return;
  if (!sessions.length) {
    container.innerHTML = renderEmptyState({
      title: "No recorded sessions yet",
      subtitle: "Start a session above to track classroom attendance and generate reports.",
    });
    return;
  }

  container.innerHTML = sessions
    .map(
      (s) => `
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-2xl border border-[#8c5a3c]/15 bg-[#fff8f0]/60 px-4 py-3.5">
      <div>
        <div class="flex items-center gap-2">
          <span class="text-sm font-bold text-[#4b2e2b]">${escapeHtml(s.course_name)}</span>
          <span class="px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${
            s.is_active ? "bg-[#c08552]/20 text-[#4b2e2b]" : "bg-[#4b2e2b] text-[#fff8f0]"
          }">${s.is_active ? "Active" : "Completed"}</span>
        </div>
        <p class="text-xs text-[#8c5a3c] mt-0.5">
          Started: ${new Date(s.start_time).toLocaleString()} &middot; ID: <span class="font-mono">${escapeHtml(s.id.slice(0, 8))}</span>
        </p>
      </div>
      <button data-sid="${escapeHtml(s.id)}" class="view-session-report-btn bg-[#c08552] hover:bg-[#8c5a3c] text-white text-xs font-semibold px-4 py-2 rounded-xl transition shadow-sm shrink-0">
        View Report (צפה בדוח)
      </button>
    </div>`
    )
    .join("");

  container.querySelectorAll(".view-session-report-btn").forEach((btn) => {
    btn.addEventListener("click", () => openSessionReportModal(btn.dataset.sid));
  });
}

let activeReportSessionId = null;

async function openSessionReportModal(sessionId) {
  const modal = document.getElementById("session-report-modal");
  try {
    const report = await api.getSessionReport(sessionId);
    activeReportSessionId = report.session_id;

    document.getElementById("report-course-title").textContent = report.course_name;
    document.getElementById("report-status-pill").textContent = report.is_active
      ? "Live Session Report"
      : "Completed Session Report";
    document.getElementById("report-subtitle").textContent = report.is_mock_data
      ? "Preview statistics (DEMO_MODE enabled)"
      : report.no_data
        ? "No attendance frames or check-ins recorded yet for this session"
        : `Session ID: ${report.session_id.slice(0, 8)}`;

    document.getElementById("report-total-detected").textContent = String(report.total_detected);
    document.getElementById("report-left-early").textContent = String(report.students_left_early);
    document.getElementById("report-present-count").textContent = String(report.total_present);
    document.getElementById("report-rate-percent").textContent = `${report.attendance_rate_percent}%`;
    document.getElementById("report-duration-min").textContent = `${report.total_duration_minutes}m`;

    modal.classList.remove("hidden");
  } catch (err) {
    showToast(err.friendlyMessage || "Unable to load session report", "error");
  }
}

function setupReportModal() {
  const modal = document.getElementById("session-report-modal");
  const close = () => modal.classList.add("hidden");

  document.getElementById("close-report-modal-btn").addEventListener("click", close);
  document.getElementById("report-modal-done-btn").addEventListener("click", close);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) close();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) close();
  });

  document.getElementById("report-download-csv-btn").addEventListener("click", async () => {
    if (!activeReportSessionId) return;
    try {
      await api.downloadAttendanceCsv(activeReportSessionId);
      showToast("Attendance CSV downloaded!", "success");
    } catch (err) {
      showToast(err.friendlyMessage || "CSV download failed", "error");
    }
  });
}

async function refreshPendingEnrollments() {
  try {
    const pending = await api.listPendingEnrollments();
    document.getElementById("pending-enroll-count-badge").textContent = String(pending.length);
    const list = document.getElementById("pending-enrollments-list");
    if (!pending.length) {
      list.innerHTML = renderEmptyState({
        title: "No pending enrollments",
        subtitle: "All student course requests have been reviewed.",
      });
      return;
    }

    list.innerHTML = pending
      .map(
        (enr) => `
      <div class="flex items-center justify-between gap-3 rounded-2xl border border-[#8c5a3c]/15 bg-[#fff8f0]/60 px-4 py-3.5">
        <div>
          <p class="text-sm font-bold text-[#4b2e2b]">${escapeHtml(enr.student_name)}</p>
          <p class="text-xs text-[#8c5a3c] mt-0.5">
            ID: <span class="font-mono">${escapeHtml(enr.student_id)}</span> &middot; Course: <strong>${escapeHtml(enr.course_name)}</strong>
          </p>
        </div>
        <button data-eid="${enr.id}" class="approve-enroll-btn bg-[#c08552] hover:bg-[#8c5a3c] text-white text-xs font-semibold px-4 py-2 rounded-xl transition shadow-sm shrink-0">
          Approve
        </button>
      </div>`
      )
      .join("");

    list.querySelectorAll(".approve-enroll-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api.approveEnrollment(Number(btn.dataset.eid));
          showToast("Student enrollment approved!", "success");
          await refreshPendingEnrollments();
        } catch (err) {
          showToast(err.friendlyMessage || "Failed to approve enrollment", "error");
        }
      });
    });
  } catch (err) {
    console.error(err);
  }
}

async function refreshLecturerCourses() {
  try {
    const courses = await api.listCourses();
    const select = document.getElementById("import-roster-course");
    if (select) {
      select.innerHTML = courses
        .map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`)
        .join("");
    }
    const container = document.getElementById("lecturer-courses-list");
    if (!courses.length) {
      container.innerHTML = renderEmptyState({
        title: "No courses found",
        subtitle: "Use the input above to create your first course.",
      });
      return;
    }
    container.innerHTML = courses
      .map(
        (c) => `
      <div class="flex items-center justify-between rounded-xl border border-[#8c5a3c]/15 bg-[#fff8f0]/60 px-4 py-3 text-xs">
        <span class="font-semibold text-[#4b2e2b]">${escapeHtml(c.name)}</span>
        <span class="text-[#8c5a3c]">${escapeHtml(c.lecturer_name || "Instructor")}</span>
      </div>`
      )
      .join("");
  } catch (err) {
    console.error(err);
  }
}

async function refreshStudentMessages() {
  try {
    const msgs = await api.listForumPosts({ post_type: "private_message" });
    const unread = msgs.filter((m) => !m.is_read).length;
    const badge = document.getElementById("unread-msg-badge");
    if (badge) badge.textContent = `${unread} unread`;
    const list = document.getElementById("student-messages-list");
    if (!list) return;
    if (!msgs.length) {
      list.innerHTML = renderEmptyState({
        title: "No student messages yet",
        subtitle: "Private questions and suggestions sent from student dashboards appear here live.",
      });
      return;
    }
    list.innerHTML = msgs
      .map(
        (m) => `
      <div class="flex items-start justify-between gap-3 rounded-2xl border ${
        m.is_read ? "border-[#8c5a3c]/15 bg-[#fff8f0]/40" : "border-[#c08552] bg-[#fff8f0]"
      } px-4 py-3.5">
        <div class="space-y-1 min-w-0">
          <div class="flex items-center gap-2">
            <span class="text-sm font-bold text-[#4b2e2b]">${escapeHtml(m.author_name)}</span>
            ${m.is_read ? "" : `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-[#c08552] text-white">New</span>`}
          </div>
          <p class="text-sm text-[#4b2e2b]/90 break-words">${escapeHtml(m.content)}</p>
        </div>
        ${
          m.is_read
            ? `<span class="text-xs text-[#8c5a3c] shrink-0">Read</span>`
            : `<button data-mid="${m.id}" class="mark-msg-read-btn bg-[#4b2e2b] hover:bg-[#8c5a3c] text-white text-xs font-semibold px-3 py-1.5 rounded-xl transition shrink-0">Mark as Read</button>`
        }
      </div>`
      )
      .join("");

    list.querySelectorAll(".mark-msg-read-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api.markForumPostRead(Number(btn.dataset.mid));
          await refreshStudentMessages();
        } catch (err) {
          showToast(err.friendlyMessage || "Could not mark message as read", "error");
        }
      });
    });
  } catch (err) {
    console.error(err);
  }
}

function setupEnrollments() {
  document.getElementById("refresh-enrollments-btn").addEventListener("click", refreshPendingEnrollments);
  document.getElementById("refresh-messages-btn")?.addEventListener("click", refreshStudentMessages);

  document.getElementById("import-roster-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const courseId = document.getElementById("import-roster-course")?.value;
    const file = document.getElementById("import-roster-file")?.files[0];
    if (!courseId) return showToast("Select a course first.", "warning");
    if (!validateUploadFile(file, [".csv", ".xlsx"], "student roster")) return;
    try {
      const res = await api.importCourseStudents(courseId, file);
      document.getElementById("import-roster-file").value = "";
      showToast(`Imported ${res.imported_count} student(s) into course.`, "success");
    } catch (err) {
      showToast(err.friendlyMessage || "Roster import failed", "error");
    }
  });

  document.getElementById("create-course-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("course-name-input");
    const name = input.value.trim();
    if (!name) {
      showToast("Please enter a course name before creating.", "warning");
      return;
    }
    try {
      await api.createCourse({
        name,
        lecturer_id: state.lecturer?.id_number || state.lecturer?.user_id || null,
      });
      input.value = "";
      showToast(`Course "${name}" created!`, "success");
      await refreshLecturerCourses();
    } catch (err) {
      showToast(err.friendlyMessage || "Could not create course", "error");
    }
  });
}

// ---------------------------------------------------------------- phone address for QR codes
const QR_TARGETS = {
  quiz: { canvas: "qr-canvas", link: "qr-direct-link", size: 164 },
  checkin: { canvas: "checkin-qr-canvas", link: "checkin-direct-link", size: 136 },
};
const LOCAL_HOSTS = ["localhost", "127.0.0.1", "::1", "[::1]"];

function phoneBase() {
  return state.publicBaseUrl || window.location.origin;
}

// Draws (or redraws) a QR code with its exact URL underneath.
function renderQr(kind) {
  const target = QR_TARGETS[kind];
  const path = state.qrPaths[kind];
  if (!target || !path) return;
  const fullUrl = buildQrUrl(phoneBase(), path);
  const canvas = document.getElementById(target.canvas);
  canvas.innerHTML = "";
  new QRCode(canvas, { text: fullUrl, width: target.size, height: target.size });
  const link = document.getElementById(target.link);
  link.href = fullUrl;
  link.textContent = fullUrl;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // navigator.clipboard needs https or localhost; plain-http LAN pages use the legacy path.
    const area = document.createElement("textarea");
    area.value = text;
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  showToast("Address copied.", "success");
}

function renderPhoneAddress() {
  document.getElementById("phone-address-current").textContent =
    state.publicBaseUrl || `${window.location.origin} (this browser's address)`;
  const onLocalhost = LOCAL_HOSTS.includes(window.location.hostname);
  document.getElementById("phone-address-warning").classList.toggle("hidden", !(onLocalhost && !state.publicBaseUrl));
  const select = document.getElementById("phone-address-select");
  const options = [...state.addressCandidates];
  if (state.publicBaseUrl && !options.includes(state.publicBaseUrl)) options.unshift(state.publicBaseUrl);
  select.innerHTML =
    options.map((u) => `<option value="${escapeHtml(u)}">${escapeHtml(u)}</option>`).join("") +
    `<option value="__custom__">Custom address…</option>`;
  select.value = state.publicBaseUrl && options.includes(state.publicBaseUrl) ? state.publicBaseUrl : options[0] || "__custom__";
  document.getElementById("phone-address-custom").classList.toggle("hidden", select.value !== "__custom__");
}

function chosenAddress() {
  const select = document.getElementById("phone-address-select");
  return select.value === "__custom__" ? document.getElementById("phone-address-custom").value.trim() : select.value;
}

async function testAddress(url) {
  const out = document.getElementById("phone-address-test-result");
  if (!url) {
    out.textContent = "Enter an address first.";
    out.className = "font-semibold text-amber-800";
    return;
  }
  out.textContent = "Testing…";
  out.className = "font-semibold text-[#8c5a3c]";
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 4000);
  try {
    const res = await fetch(`${url.replace(/\/+$/, "")}/api/health`, { mode: "cors", cache: "no-store", signal: ctrl.signal });
    const body = await res.json();
    if (!res.ok || body.status !== "ok") throw new Error("not ok");
    out.textContent = "OK — reachable";
    out.className = "font-semibold text-emerald-700";
  } catch {
    out.textContent = "Unreachable from this computer";
    out.className = "font-semibold text-rose-700";
  } finally {
    clearTimeout(timer);
  }
}

async function useAddress(url) {
  try {
    const cfg = await api.setPublicBaseUrl(state.lecturer?.user_id || state.lecturer?.id_number, url);
    state.publicBaseUrl = (cfg.public_base_url || "").replace(/\/+$/, "");
    state.addressCandidates = cfg.candidates || [];
    renderPhoneAddress();
    renderQr("quiz");
    renderQr("checkin");
    showToast(`QR codes now use ${phoneBase()}`, "success");
  } catch (err) {
    showToast(err.friendlyMessage || "Could not change the address", "error");
  }
}

function setupPhoneAddress() {
  renderPhoneAddress();
  const select = document.getElementById("phone-address-select");
  select.addEventListener("change", () => {
    const custom = select.value === "__custom__";
    document.getElementById("phone-address-custom").classList.toggle("hidden", !custom);
    if (!custom) useAddress(select.value); // a detected address applies immediately
  });
  document.getElementById("phone-address-test").addEventListener("click", () => testAddress(chosenAddress()));
  document.getElementById("phone-address-use").addEventListener("click", () => useAddress(chosenAddress()));
  document.getElementById("qr-copy-btn").addEventListener("click", () =>
    copyText(document.getElementById("qr-direct-link").textContent)
  );
  document.getElementById("checkin-copy-btn").addEventListener("click", () =>
    copyText(document.getElementById("checkin-direct-link").textContent)
  );
}

document.addEventListener("DOMContentLoaded", async () => {
  try {
    const cfg = await api.getConfig();
    state.publicBaseUrl = (cfg.public_base_url || "").replace(/\/+$/, "");
    state.addressCandidates = cfg.candidates || [];
  } catch {
    state.publicBaseUrl = "";
  }
  setupPhoneAddress();
  initCharts();
  setupTabs();
  setupAuth();
  setupWebSocket();
  setupQuizAndPolls();
  setupAIStudio();
  setupAttendance();
  setupEnrollments();
  setupReportModal();
  await loadSessions();
  await refreshQuestions();
  await refreshPendingEnrollments();
  await refreshLecturerCourses();
  await refreshStudentMessages();
});
