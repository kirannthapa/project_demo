document.addEventListener("DOMContentLoaded", () => {
  // ── Constants ─────────────────────────────────────────────────────────────
  const TIMER_SECONDS = 30;
  const OPTION_LABELS = ["A", "B", "C", "D", "E", "F"];
  const STREAK_MEDIUM = 3;
  const STREAK_HARD = 5;
  const MODE_INFO = {
    mcq:    { icon: "🧠", label: "Classic MCQ" },
    timer:  { icon: "⏱", label: "Time Attack" },
    upload: { icon: "📤", label: "Upload Mode" }
  };

  const URLS = {
    login:       "/login/",
    dashboard:   "/dashboard/",
    questions:   "/api/questions/",
    submit:      "/api/submit/",
    performance: "/api/performance/",
    upload:      "/api/upload/",
    leaderboard: "/api/leaderboard/"
  };

  const isLoggedIn = document.body.dataset.authenticated === "true";

  // ── DOM helpers ───────────────────────────────────────────────────────────
  const $ = (sel, parent = document) => parent.querySelector(sel);
  const $$ = (sel, parent = document) => [...parent.querySelectorAll(sel)];
  const setText = (el, text) => el && (el.textContent = text);
  const setVisible = (el, visible) => el?.classList.toggle("hidden", !visible);
  const isAuthError = status => status === 401 || status === 403;

  const escapeHtml = str => String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");

  const getCsrfToken = () => {
    const cookie = document.cookie.split(";")
      .map(c => c.trim())
      .find(c => c.startsWith("csrftoken="));
    return cookie ? cookie.split("=")[1] : $('meta[name="csrf-token"]')?.content || "";
  };

  const apiFetch = (url, options = {}) => fetch(url, {
    credentials: "same-origin",
    ...options,
    headers: { "X-CSRFToken": getCsrfToken(), ...options.headers }
  });

  const redirectToLogin = () => {
    alert("Session expired. Please log in again.");
    window.location.href = URLS.login;
  };

  // ── Theme Toggle ──────────────────────────────────────────────────────────
  const initTheme = () => {
    const btn = $("#themeToggle");
    const applyTheme = theme => {
      document.documentElement.setAttribute("data-theme", theme);
      if (btn) btn.textContent = theme === "dark" ? "☀️" : "🌙";
      localStorage.setItem("theme", theme);
    };
    const saved = localStorage.getItem("theme");
    const prefersDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
    applyTheme(saved || (prefersDark ? "dark" : "light"));
    btn?.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme");
      applyTheme(current === "dark" ? "light" : "dark");
    });
  };

  // ── Auth Forms ────────────────────────────────────────────────────────────
  const showFormError = (el, msg) => {
    if (!el) return;
    el.textContent = msg;
    el.className = msg ? "alert alert-error" : "alert alert-empty";
    if (msg) setTimeout(() => { el.textContent = ""; el.className = "alert alert-empty"; }, 5000);
  };

  const setButtonLoading = (btnId, label) => {
    const btn = $(btnId);
    if (btn) { btn.disabled = true; btn.textContent = label; }
  };

  const initAuthForms = () => {
    // Login
    const loginForm = $("#loginForm");
    loginForm?.addEventListener("submit", e => {
      const email = $("#loginEmail")?.value || "";
      if (!email.includes("@")) {
        e.preventDefault();
        showFormError($("#loginError"), "⚠ Please enter a valid email.");
        return;
      }
      setButtonLoading("#loginBtn", "Logging in…");
    });

    // Register
    const regForm = $("#regForm");
    if (regForm) {
      const stopWith = (e, msg) => { e.preventDefault(); showFormError($("#regError"), msg); };
      regForm.addEventListener("submit", e => {
        const email = $("#regEmail")?.value || "";
        const pass1 = $("#regPass1")?.value || "";
        const pass2 = $("#regPass2")?.value || "";
        const role = $("#role")?.value;
        const adminCode = $("#adminCode")?.value || "";
        if (!email.includes("@")) return stopWith(e, "⚠ Invalid email format.");
        if (pass1 !== pass2) { $("#regPass2")?.classList.add("error"); return stopWith(e, "⚠ Passwords do not match."); }
        if (pass1.length < 8) return stopWith(e, "⚠ Password must be at least 8 characters.");
        if (role === "admin" && !adminCode.trim()) return stopWith(e, "⚠ Admin code is required.");
        setButtonLoading("#registerBtn", "Creating account…");
      });
      $("#regPass2")?.addEventListener("input", function() {
        const pass1 = $("#regPass1")?.value || "";
        this.classList.toggle("error", this.value.length > 0 && this.value !== pass1);
      });
    }

    // Admin code toggle
    const roleSelect = $("#role");
    if (roleSelect) {
      const adminField = $("#adminCodeField");
      const adminCode = $("#adminCode");
      const update = () => {
        const isAdmin = roleSelect.value === "admin";
        setVisible(adminField, isAdmin);
        if (adminCode) { adminCode.required = isAdmin; if (!isAdmin) adminCode.value = ""; }
      };
      roleSelect.addEventListener("change", update);
      update();
    }
  };

  // ── Mode Buttons (Landing page ONLY) ─────────────────────────────────────
  // FIX: `$$(".mode-btn")` was selecting sidebar buttons on the dashboard too,
  // causing a full page redirect on every sidebar click and preventing smooth
  // in-page mode switching for Timer and Upload. Now we skip the redirect when
  // already on the dashboard (detected by presence of #questionCard).
  const initModeButtons = () => {
    const onDashboard = !!$("#questionCard");
    $$(".mode-btn").forEach(btn => btn.addEventListener("click", () => {
      const mode = btn.dataset.mode;
      if (isLoggedIn) {
        if (!onDashboard) {
          // Landing page only — redirect to dashboard with the chosen mode
          const url = new URL(URLS.dashboard, window.location.origin);
          url.searchParams.set("mode", mode);
          window.location.href = url.toString();
        }
        // On dashboard — quiz engine's own sidebar handlers take care of this
      } else {
        alert("Please login or register to continue.");
        window.location.href = URLS.login;
      }
    }));
  };

  // ── Quiz Engine ───────────────────────────────────────────────────────────
  const initQuiz = () => {
    if (!$("#questionCard")) return;

    const state = {
      mode: new URLSearchParams(location.search).get("mode") || "mcq",
      score: 0,
      streak: 0,
      currentQ: null,
      answered: false,
      timerId: null,
      timeLeft: TIMER_SECONDS,
      questionNum: 0
    };

    const ui = {
      questionCard:  $("#questionCard"),
      questionText:  $("#questionText"),
      optionsGrid:   $("#optionsGrid"),
      feedbackBar:   $("#feedbackBar"),
      timerBlock:    $("#timerBlock"),
      timerDisplay:  $("#timerDisplay"),
      timerFill:     $("#timerFill"),
      nextWrap:      $("#nextWrap"),
      nextBtn:       $("#nextQuestionBtn"),
      hardBanner:    $("#hardModeBanner"),
      diffBadge:     $("#difficultyBadge"),
      modeChip:      $("#modeChip"),
      streakChip:    $("#streakDisplay"),
      scoreChip:     $("#scoreDisplay"),
      statScore:     $("#statScore"),
      statStreak:    $("#statStreak"),
      statLevel:     $("#statLevel"),
      statMode:      $("#statMode"),
      qCounter:      $("#questionCounter"),
      quizPanel:     $("#quizPanel"),
      uploadPanel:   $("#uploadPanel"),
      lbPanel:       $("#leaderboardPanel"),
      myScore:       $("#myScore"),
      myStreak:      $("#myStreak")
    };

    const showPanel = name => {
      setVisible(ui.quizPanel,   name === "quiz");
      setVisible(ui.uploadPanel, name === "upload");
      setVisible(ui.lbPanel,     name === "leaderboard");
    };

    const getDifficulty = () => {
      if (state.streak >= STREAK_HARD)   return { text: "Hard 🧠",   css: "difficulty-hard" };
      if (state.streak >= STREAK_MEDIUM) return { text: "Medium ⚡", css: "difficulty-medium" };
      return { text: "Easy ✅", css: "difficulty-easy" };
    };

    const updateStats = () => {
      const { score, streak } = state;
      setText(ui.streakChip, `🔥 ${streak} streak`);
      setText(ui.scoreChip,  `⭐ ${score} pts`);
      setText(ui.statScore,  score);
      setText(ui.statStreak, streak);
      setText(ui.myScore,    score);
      setText(ui.myStreak,   `🔥 ${streak}`);
      const diff = getDifficulty();
      if (ui.diffBadge) {
        ui.diffBadge.textContent = diff.text;
        ui.diffBadge.className   = `difficulty-badge ${diff.css}`;
      }
      setText(ui.statLevel, diff.text.split(" ")[0]);
      setVisible(ui.hardBanner, streak >= STREAK_HARD);
    };

    const stopTimer = () => clearInterval(state.timerId);

    const updateTimerDisplay = () => {
      const t = state.timeLeft;
      setText(ui.timerDisplay, `${t}s`);
      if (ui.timerFill) {
        ui.timerFill.style.width = `${(t / TIMER_SECONDS) * 100}%`;
        ui.timerFill.className = "timer-fill" +
          (t <= 5 ? " danger" : t <= 10 ? " warning" : "");
      }
      if (ui.timerDisplay) {
        ui.timerDisplay.style.color =
          t <= 5 ? "var(--color-red)" : t <= 10 ? "var(--color-amber)" : "var(--text)";
      }
    };

    const startTimer = () => {
      stopTimer();
      state.timeLeft = TIMER_SECONDS;
      updateTimerDisplay();
      state.timerId = setInterval(() => {
        state.timeLeft = Math.max(0, state.timeLeft - 1);
        updateTimerDisplay();
        if (state.timeLeft === 0) { stopTimer(); onTimerExpired(); }
      }, 1000);
    };

    const showFeedback = (msg, cls) => {
      if (!ui.feedbackBar) return;
      ui.feedbackBar.textContent = msg;
      ui.feedbackBar.className   = `quiz-feedback ${cls}`;
      ui.feedbackBar.style.display = "flex";
    };
    const hideFeedback = () => {
      if (ui.feedbackBar) { ui.feedbackBar.style.display = "none"; ui.feedbackBar.textContent = ""; }
    };

    const getCorrectIndex = q => {
      if (Number.isInteger(q.correct_answer_index)) return q.correct_answer_index;
      if (Number.isInteger(q.correct_index))        return q.correct_index;
      if (typeof q.correct_answer === "string")     return (q.options || []).indexOf(q.correct_answer);
      return -1;
    };

    const colorOption = (btn, result, label) => {
      if (!btn) return;
      btn.classList.add(result);
      const tag = btn.querySelector(".option-result");
      if (tag) tag.textContent = label;
    };

    const onTimerExpired = () => {
      if (state.answered) return;
      state.answered = true;
      $$(".option-btn", ui.optionsGrid).forEach(btn => btn.disabled = true);
      showFeedback("⏰ Time's up! Moving on…", "feedback-timeout");
      setVisible(ui.nextWrap, true);
      submitAnswer("", true);
    };

    const displayQuestion = q => {
      state.questionNum++;
      state.answered = false;
      ui.optionsGrid.innerHTML = "";
      hideFeedback();
      setVisible(ui.nextWrap, false);
      setText(ui.qCounter, `Q ${state.questionNum}`);
      setText(ui.questionText, q.question || "No question found.");
      const correctIdx = getCorrectIndex(q);
      (q.options || []).forEach((opt, i) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "option-btn";
        btn.innerHTML = `
          <span class="option-letter">${OPTION_LABELS[i] || "?"}</span>
          <span class="option-text">${escapeHtml(opt)}</span>
          <span class="option-result"></span>`;
        btn.addEventListener("click", () => !state.answered && onAnswerPicked(opt, i, correctIdx));
        ui.optionsGrid.appendChild(btn);
      });
      updateStats();
      state.mode === "timer" ? startTimer() : stopTimer();
    };

    const onAnswerPicked = (selectedOpt, selectedIdx, correctIdx) => {
      state.answered = true;
      stopTimer();
      const btns = $$(".option-btn", ui.optionsGrid);
      btns.forEach(btn => btn.disabled = true);
      const isCorrect = selectedIdx === correctIdx && correctIdx !== -1;
      colorOption(btns[selectedIdx], isCorrect ? "correct" : "wrong", isCorrect ? "Correct!" : "Wrong");
      if (!isCorrect) colorOption(btns[correctIdx], "correct", "Correct");
      if (isCorrect) {
        showFeedback("✅ Correct! Well done.", "feedback-correct");
      } else {
        showFeedback("❌ Incorrect. See the right answer above.", "feedback-wrong");
      }
      setVisible(ui.nextWrap, true);
      submitAnswer(selectedOpt, false);
    };

    const updateModeLabel = () => {
      const info = MODE_INFO[state.mode] || MODE_INFO.mcq;
      setText(ui.modeChip, `${info.icon} ${info.label}`);
      setText(ui.statMode, state.mode.toUpperCase());
      $$(".sidebar-item").forEach(el => el.classList.remove("active"));
      $(`[data-mode="${state.mode}"]`, $("#sidebar"))?.classList.add("active");
    };

    const loadPerformance = async () => {
      try {
        const res = await apiFetch(URLS.performance);
        if (isAuthError(res.status)) return redirectToLogin();
        const data = await res.json();
        state.score  = data.score  ?? 0;
        state.streak = data.streak ?? 0;
        updateStats();
      } catch { /* ignore */ }
    };

    const loadQuestion = async () => {
      if (state.mode === "upload") return;
      state.answered = false;
      ui.optionsGrid.innerHTML = "";
      stopTimer();
      setText(ui.questionText, "Loading question…");
      try {
        const res = await apiFetch(`${URLS.questions}?mode=${encodeURIComponent(state.mode)}`);
        if (isAuthError(res.status)) return redirectToLogin();
        state.currentQ = await res.json();
        displayQuestion(state.currentQ);
        updateModeLabel();
      } catch {
        setText(ui.questionText, "⚠ Failed to load question. Please try again.");
      }
    };

    const submitAnswer = async (answer, timedOut) => {
      if (!state.currentQ) return;
      try {
        const res = await apiFetch(URLS.submit, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question_id: state.currentQ.id, answer, timed_out: timedOut })
        });
        if (isAuthError(res.status)) return redirectToLogin();
        const data = await res.json();
        state.score  = data.score  ?? state.score;
        state.streak = data.streak ?? state.streak;
        updateStats();
        if (!ui.lbPanel?.classList.contains("hidden")) {
          loadLeaderboard();
        }
      } catch { /* ignore */ }
    };

    // ── Leaderboard ──────────────────────────────────────────────────────────
    const loadLeaderboard = async () => {
      const rowsEl = $("#leaderboardRows");
      if (!rowsEl) return;
      rowsEl.innerHTML = `<div style="text-align:center;padding:2rem;color:var(--text-3);">Loading…</div>`;
      try {
        const res = await apiFetch(URLS.leaderboard);
        if (isAuthError(res.status)) { redirectToLogin(); return; }
        const data = await res.json();
        if (!Array.isArray(data) || data.length === 0) {
          rowsEl.innerHTML = `
            <div style="text-align:center;padding:2rem;color:var(--text-3);">
              No registered learners yet.
            </div>`;
          return;
        }

        const rankEmoji = r => r === 1 ? "🥇" : r === 2 ? "🥈" : r === 3 ? "🥉" : `#${r}`;
        const rows = data.map(entry => {
          const highlight = entry.is_me
            ? "background:var(--primary-soft, rgba(37,99,235,0.06)); font-weight:600;"
            : "";
          return `
            <tr style="border-bottom:1px solid var(--border);${highlight}">
              <td style="padding:0.6rem 1rem; font-size:1.1rem; text-align:center;">
                ${rankEmoji(entry.rank)}
              </td>
              <td style="padding:0.6rem 1rem; color:var(--text);">
                ${escapeHtml(entry.username)}${entry.is_me ? ' <span style="color:var(--primary);font-size:0.78rem;">(you)</span>' : ""}
              </td>
              <td style="padding:0.6rem 1rem; text-align:right; color:var(--color-green); font-weight:700;">
                ${entry.score ?? 0}
              </td>
              <td style="padding:0.6rem 1rem; text-align:right; color:var(--color-amber); font-weight:600;">
                🔥 ${entry.streak ?? 0}
              </td>
            </tr>`;
        }).join("");

        rowsEl.innerHTML = `
          <table style="width:100%;border-collapse:collapse;">
            <thead>
              <tr style="border-bottom:2px solid var(--border);background:var(--surface-2);">
                <th style="padding:0.5rem 1rem;text-align:center;font-size:0.78rem;color:var(--text-3);font-weight:700;letter-spacing:0.05em;text-transform:uppercase;">Rank</th>
                <th style="padding:0.5rem 1rem;text-align:left;font-size:0.78rem;color:var(--text-3);font-weight:700;letter-spacing:0.05em;text-transform:uppercase;">User</th>
                <th style="padding:0.5rem 1rem;text-align:right;font-size:0.78rem;color:var(--text-3);font-weight:700;letter-spacing:0.05em;text-transform:uppercase;">Score</th>
                <th style="padding:0.5rem 1rem;text-align:right;font-size:0.78rem;color:var(--text-3);font-weight:700;letter-spacing:0.05em;text-transform:uppercase;">Streak</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>`;
      } catch {
        rowsEl.innerHTML = `
          <div style="text-align:center;padding:2rem;color:var(--color-red);">
            ⚠ Failed to load leaderboard. Please try again.
          </div>`;
      }
    };

    const switchMode = mode => {
      state.mode = mode;
      state.questionNum = 0;
      state.answered = false;
      stopTimer();
      if (mode === "upload") {
        showPanel("upload");
        setVisible(ui.timerBlock, false);
        updateModeLabel();  // FIX: update Active Mode chip + sidebar highlight
        updateStats();      // FIX: refresh stat widgets
        return;
      }
      showPanel("quiz");
      setVisible(ui.timerBlock, mode === "timer");
      updateModeLabel();
      updateStats();
      loadQuestion();
    };

    // ── Event Wiring ──────────────────────────────────────────────────────────
    $$(".mode-btn", $("#sidebar")).forEach(btn =>
      btn.addEventListener("click", () => switchMode(btn.dataset.mode))
    );

    ui.nextBtn?.addEventListener("click", () => {
      setVisible(ui.nextWrap, false);
      loadQuestion();
    });

    $("#endQuizBtn")?.addEventListener("click", () => {
      stopTimer();
      setText(ui.questionText, "Select a mode to start a new quiz.");
      ui.optionsGrid.innerHTML = "";
      hideFeedback();
      setVisible(ui.nextWrap, false);
      alert("Quiz ended. Good work!");
    });

    $("#viewLeaderboard")?.addEventListener("click", () => {
      showPanel("leaderboard");
      $$(".sidebar-item").forEach(el => el.classList.remove("active"));
      $("#viewLeaderboard").classList.add("active");
      loadLeaderboard();
    });

    $("#refreshLeaderboard")?.addEventListener("click", loadLeaderboard);

    $("#backFromLeaderboard")?.addEventListener("click", () => {
      showPanel("quiz");
      switchMode(state.mode);
    });

    $("#viewPerformance")?.addEventListener("click", () => alert("Analytics coming soon!"));
    $("#viewAdmin")?.addEventListener("click", () => alert("Admin panel coming soon!"));

    // Boot
    loadPerformance().then(() => switchMode(state.mode));
  };

  // ── Upload ────────────────────────────────────────────────────────────────
  const initUpload = () => {
    const form = $("#uploadForm");
    if (!form) return;
    const fileInput  = $("#fileInput");
    const submitBtn  = $("#uploadSubmit");
    const feedbackEl = $("#uploadFeedback");

    const getFileIcon = name =>
      /\.pdf$/i.test(name) ? "📕" : /\.(png|jpg|jpeg)$/i.test(name) ? "🖼" : "📄";

    const setUploadFeedback = (msg, type) => {
      if (!feedbackEl) return;
      feedbackEl.textContent = msg;
      feedbackEl.className = msg ? `alert alert-${type || "info"}` : "alert alert-empty";
    };

    fileInput?.addEventListener("change", () => {
      if (submitBtn) submitBtn.disabled = !fileInput.files.length;
    });

    const renderItems = (listEl, wrapEl, items, prefix) => {
      if (!listEl || !Array.isArray(items) || !items.length) return;
      listEl.innerHTML = items.map((item, i) => `
        <div class="generated-item">
          <span class="item-num">${prefix}${i + 1}</span>
          <span>${escapeHtml(item)}</span>
        </div>`).join("");
      if (wrapEl) wrapEl.style.display = "block";
    };

    form.addEventListener("submit", async e => {
      e.preventDefault();
      if (!fileInput?.files.length) return setUploadFeedback("⚠ Please select a file first.", "error");
      setUploadFeedback("Uploading and generating questions…", "info");
      if (submitBtn) { submitBtn.disabled = true; submitBtn.textContent = "Generating…"; }
      const questionsDiv = $("#generatedQuestions");
      const answersDiv   = $("#generatedAnswers");
      if (questionsDiv) questionsDiv.style.display = "none";
      if (answersDiv)   answersDiv.style.display   = "none";
      try {
        const res = await apiFetch(URLS.upload, { method: "POST", body: new FormData(form) });
        if (isAuthError(res.status)) { setUploadFeedback("Please log in to use upload mode.", "error"); return; }
        const data = await res.json();
        if (data.success) {
          setUploadFeedback(`✅ ${data.message || "Generated successfully!"}`, "success");
          renderItems($("#questionsList"), questionsDiv, data.questions, "Q");
          renderItems($("#answersList"),   answersDiv,   data.answers,   "A");
        } else {
          setUploadFeedback(`❌ ${data.message || "Upload failed."}`, "error");
        }
      } catch {
        setUploadFeedback("⚠ Network error. Please try again.", "error");
      } finally {
        if (submitBtn) { submitBtn.disabled = false; submitBtn.textContent = "✨ Generate Quiz Questions"; }
      }
    });
  };

  // ── Start ─────────────────────────────────────────────────────────────────
  initTheme();
  initAuthForms();
  initModeButtons();
  initUpload();
  initQuiz();
});