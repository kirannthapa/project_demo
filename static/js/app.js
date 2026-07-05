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

    const regForm = $("#regForm");
    if (regForm) {
      const stopWith = (e, msg) => { e.preventDefault(); showFormError($("#regError"), msg); };
      regForm.addEventListener("submit", e => {
        const email     = $("#regEmail")?.value  || "";
        const pass1     = $("#regPass1")?.value  || "";
        const pass2     = $("#regPass2")?.value  || "";
        const role      = $("#role")?.value;
        const adminCode = $("#adminCode")?.value || "";
        if (!email.includes("@"))                  return stopWith(e, "⚠ Invalid email format.");
        if (pass1 !== pass2) { $("#regPass2")?.classList.add("error"); return stopWith(e, "⚠ Passwords do not match."); }
        if (pass1.length < 8)                      return stopWith(e, "⚠ Password must be at least 8 characters.");
        if (role === "admin" && !adminCode.trim()) return stopWith(e, "⚠ Admin code is required.");
        setButtonLoading("#registerBtn", "Creating account…");
      });
      $("#regPass2")?.addEventListener("input", function () {
        const pass1 = $("#regPass1")?.value || "";
        this.classList.toggle("error", this.value.length > 0 && this.value !== pass1);
      });
    }

    const roleSelect = $("#role");
    if (roleSelect) {
      const adminField = $("#adminCodeField");
      const adminCode  = $("#adminCode");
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
  const initModeButtons = () => {
    const onDashboard = !!$("#questionCard");
    $$(".mode-btn").forEach(btn => btn.addEventListener("click", () => {
      const mode = btn.dataset.mode;
      if (isLoggedIn) {
        if (!onDashboard) {
          const url = new URL(URLS.dashboard, window.location.origin);
          url.searchParams.set("mode", mode);
          window.location.href = url.toString();
        }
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
      showFeedback(
        isCorrect ? "✅ Correct! Well done." : "❌ Incorrect. See the right answer above.",
        isCorrect ? "feedback-correct" : "feedback-wrong"
      );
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
        if (!ui.lbPanel?.classList.contains("hidden")) loadLeaderboard();
      } catch { /* ignore */ }
    };

    // ── Leaderboard ───────────────────────────────────────────────────────────
    const loadLeaderboard = async () => {
      const rowsEl = $("#leaderboardRows");
      if (!rowsEl) return;
      rowsEl.innerHTML = `<div style="text-align:center;padding:2rem;color:var(--text-3);">Loading…</div>`;
      try {
        const res = await apiFetch(URLS.leaderboard);
        if (isAuthError(res.status)) { redirectToLogin(); return; }
        const data = await res.json();
        if (!Array.isArray(data) || data.length === 0) {
          rowsEl.innerHTML = `<div style="text-align:center;padding:2rem;color:var(--text-3);">No registered learners yet.</div>`;
          return;
        }
        const rankEmoji = r => r === 1 ? "🥇" : r === 2 ? "🥈" : r === 3 ? "🥉" : `#${r}`;
        const rows = data.map(entry => {
          const highlight = entry.is_me
            ? "background:var(--primary-soft);font-weight:600;" : "";
          return `
            <tr style="border-bottom:1px solid var(--border);${highlight}">
              <td style="padding:0.6rem 1rem;font-size:1.1rem;text-align:center;">${rankEmoji(entry.rank)}</td>
              <td style="padding:0.6rem 1rem;color:var(--text);">
                ${escapeHtml(entry.username)}${entry.is_me ? ' <span style="color:var(--primary);font-size:0.78rem;">(you)</span>' : ""}
              </td>
              <td style="padding:0.6rem 1rem;text-align:right;color:var(--color-green);font-weight:700;">${entry.score ?? 0}</td>
              <td style="padding:0.6rem 1rem;text-align:right;color:var(--color-amber);font-weight:600;">🔥 ${entry.streak ?? 0}</td>
            </tr>`;
        }).join("");
        rowsEl.innerHTML = `
          <table style="width:100%;border-collapse:collapse;">
            <thead>
              <tr style="border-bottom:2px solid var(--border);background:var(--surface-2);">
                <th style="padding:0.5rem 1rem;text-align:center;font-size:0.78rem;color:var(--text-3);font-weight:700;text-transform:uppercase;">Rank</th>
                <th style="padding:0.5rem 1rem;text-align:left;font-size:0.78rem;color:var(--text-3);font-weight:700;text-transform:uppercase;">User</th>
                <th style="padding:0.5rem 1rem;text-align:right;font-size:0.78rem;color:var(--text-3);font-weight:700;text-transform:uppercase;">Score</th>
                <th style="padding:0.5rem 1rem;text-align:right;font-size:0.78rem;color:var(--text-3);font-weight:700;text-transform:uppercase;">Streak</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>`;
      } catch {
        rowsEl.innerHTML = `<div style="text-align:center;padding:2rem;color:var(--color-red);">⚠ Failed to load leaderboard.</div>`;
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
        updateModeLabel();
        updateStats();
        setTimeout(() => window._uploadRefreshBtn?.(), 50);
        return;
      }
      showPanel("quiz");
      setVisible(ui.timerBlock, mode === "timer");
      updateModeLabel();
      updateStats();
      loadQuestion();
    };

    $$(".mode-btn", $("#sidebar")).forEach(btn =>
      btn.addEventListener("click", () => switchMode(btn.dataset.mode))
    );
    ui.nextBtn?.addEventListener("click", () => { setVisible(ui.nextWrap, false); loadQuestion(); });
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
    $("#backFromLeaderboard")?.addEventListener("click", () => { showPanel("quiz"); switchMode(state.mode); });
    $("#viewPerformance")?.addEventListener("click", () => alert("Analytics coming soon!"));
    $("#viewAdmin")?.addEventListener("click", () => alert("Admin panel coming soon!"));

    loadPerformance().then(() => switchMode(state.mode));
  };

  // ── Upload ────────────────────────────────────────────────────────────────
  const initUpload = () => {
    const textarea   = $("#pasteTextarea");
    const fileInput  = $("#fileInput");
    const submitBtn  = $("#uploadSubmit");
    const feedback   = $("#uploadFeedback");
    const wordCount  = $("#wordCount");
    const mcqCard    = $("#uploadMcqCard");
    const shortCard  = $("#uploadShortCard");
    const mcqRadio   = $("#uploadTypeMcq");
    const shortRadio = $("#uploadTypeShort");
    const slider     = $("#uploadNumSlider");
    const sliderVal  = $("#uploadSliderValue");

    if (!submitBtn) return;

    // ── Question type card toggle ─────────────────────────────────────────
    const updateTypeCards = () => {
      const isMcq = document.querySelector('input[name="question_type"]:checked')?.value === "mcq";
      if (mcqCard && shortCard) {
        mcqCard.style.borderColor   = isMcq ? "var(--primary)" : "var(--border)";
        mcqCard.style.background    = isMcq ? "var(--primary-soft)" : "var(--surface-2)";
        shortCard.style.borderColor = isMcq ? "var(--border)" : "var(--primary)";
        shortCard.style.background  = isMcq ? "var(--surface-2)" : "var(--primary-soft)";
      }
    };

    mcqRadio?.addEventListener("change",   updateTypeCards);
    shortRadio?.addEventListener("change", updateTypeCards);
    updateTypeCards();

    // ── Slider live update ────────────────────────────────────────────────
    slider?.addEventListener("input", () => {
      if (sliderVal) sliderVal.textContent = slider.value;
    });

    // ── Enable/disable submit + word count ────────────────────────────────
    const refreshBtn = () => {
      const text    = textarea ? textarea.value : "";
      const hasText = text.trim().length > 0;
      const hasFile = fileInput ? fileInput.files.length > 0 : false;
      submitBtn.disabled = !(hasText || hasFile);
      const wordNum = hasText ? text.trim().split(/\s+/).filter(Boolean).length : 0;
      if (wordCount) wordCount.textContent = wordNum;
      if (textarea && fileInput) {
        if (hasText && !hasFile) {
          fileInput.style.opacity = "0.4";
          fileInput.title = "Text provided — file is optional";
        } else if (hasFile && !hasText) {
          textarea.style.opacity = "0.4";
          textarea.placeholder = "File selected — paragraph optional";
        } else {
          fileInput.style.opacity = "1";
          fileInput.title = "";
          textarea.style.opacity = "1";
          textarea.placeholder = "Paste your notes, paragraph, or topic description here…";
        }
      }
    };

    window._uploadRefreshBtn = refreshBtn;

    if (textarea) {
      textarea.addEventListener("input",  refreshBtn);
      textarea.addEventListener("keyup",  refreshBtn);
      textarea.addEventListener("paste",  () => setTimeout(refreshBtn, 0));
    }
    fileInput?.addEventListener("change", refreshBtn);
    refreshBtn();

    // ── Feedback helpers ──────────────────────────────────────────────────
    const showFb = (msg, type) => {
      if (!feedback) return;
      feedback.textContent = msg;
      feedback.style.display = "block";
      feedback.style.background = type === "success" ? "rgba(34,197,94,0.12)" : "rgba(239,68,68,0.1)";
      feedback.style.color  = type === "success" ? "#4ade80" : "#f87171";
      feedback.style.border = type === "success"
        ? "1px solid rgba(34,197,94,0.25)" : "1px solid rgba(239,68,68,0.2)";
    };
    const hideFb = () => { if (feedback) feedback.style.display = "none"; };

    // ── Parse a raw MCQ string like:
    // "Question text? | A) opt1 | B) opt2 | C) opt3 | D) opt4 | Answer: C"
    // into { questionText, options: ["A) opt1", ...] }.
    // If the string has no "|" separators, it's treated as a plain
    // (non-MCQ / short answer) question and returned as-is.
    const parseMcqString = raw => {
      const str = String(raw);
      if (!str.includes("|")) {
        return { questionText: str, options: [] };
      }
      const parts = str.split("|").map(p => p.trim()).filter(Boolean);
      const questionText = parts[0] || "";
      const options = parts.slice(1).filter(p => !/^answer\s*:/i.test(p));
      return { questionText, options };
    };

    // ── Render results — question above, options stacked vertically,
    //    correct answer highlighted at the bottom ──────────────────────────
    const renderPairs = (questions, answers, qListEl, aWrapEl, qWrapEl) => {
      if (!qListEl || !Array.isArray(questions) || !questions.length) return;

      // Hide the separate answers section — no longer needed
      if (aWrapEl) aWrapEl.style.display = "none";

      qListEl.innerHTML = questions.map((rawQ, i) => {
        const answer = answers[i] || "";
        const { questionText, options } = parseMcqString(rawQ);

        const optionsHtml = options.length
          ? `<div style="display:flex;flex-direction:column;gap:0.5rem;margin-bottom:var(--sp-3);">
              ${options.map(opt => {
                // Highlight the option that matches the correct answer
                const isCorrect = answer && (
                  opt.trim() === answer.trim() ||
                  opt.trim().toLowerCase().startsWith(answer.trim().charAt(0).toLowerCase() + ")")
                );
                return `
                  <div style="
                    padding: 0.55rem 0.9rem;
                    border-radius: var(--radius-md);
                    border: 1px solid ${isCorrect ? 'rgba(5,150,105,0.35)' : 'var(--border)'};
                    background: ${isCorrect ? 'rgba(5,150,105,0.08)' : 'var(--surface-1)'};
                    font-size: 0.88rem;
                    color: var(--text);
                    line-height: 1.5;
                  ">${escapeHtml(opt)}${isCorrect ? ' ✅' : ''}</div>`;
              }).join("")}
            </div>`
          : "";

        return `
          <div style="
            padding: var(--sp-5);
            margin-bottom: var(--sp-3);
            background: var(--surface-2);
            border: 1px solid var(--border);
            border-radius: var(--radius-lg);
            animation: fadeInUp 0.3s ease both;
            animation-delay: ${i * 0.04}s;
          ">
            <div style="
              display: flex;
              align-items: flex-start;
              gap: var(--sp-3);
              margin-bottom: var(--sp-3);
            ">
              <span style="
                flex-shrink: 0;
                min-width: 26px;
                height: 26px;
                display: flex;
                align-items: center;
                justify-content: center;
                background: var(--primary-soft);
                border: 1px solid rgba(37,99,235,0.2);
                border-radius: var(--radius-pill);
                font-size: 0.75rem;
                font-weight: 700;
                color: var(--primary);
              ">${i + 1}</span>
              <span style="
                font-size: 0.92rem;
                font-weight: 600;
                color: var(--text);
                line-height: 1.5;
              ">${escapeHtml(questionText)}</span>
            </div>

            ${optionsHtml}

            <div style="
              display: flex;
              align-items: flex-start;
              gap: var(--sp-3);
              padding: var(--sp-3) var(--sp-4);
              background: rgba(5,150,105,0.06);
              border: 1px solid rgba(5,150,105,0.2);
              border-radius: var(--radius-md);
            ">
              <span style="
                flex-shrink: 0;
                font-size: 0.78rem;
                font-weight: 700;
                color: var(--color-green);
                margin-top: 1px;
                white-space: nowrap;
              ">✅ Answer</span>
              <span style="
                font-size: 0.88rem;
                color: var(--text);
                line-height: 1.5;
              ">${escapeHtml(answer)}</span>
            </div>
          </div>`;
      }).join("");

      if (qWrapEl) qWrapEl.style.display = "block";
    };

    // ── Submit handler ────────────────────────────────────────────────────
    submitBtn.addEventListener("click", async () => {
      const text    = textarea ? textarea.value : "";
      const hasText = text.trim().length > 0;
      const hasFile = fileInput ? fileInput.files.length > 0 : false;

      const questionType = document.querySelector('input[name="question_type"]:checked')?.value || "mcq";
      const numQuestions = slider ? parseInt(slider.value, 10) : 5;

      if (!hasText && !hasFile) {
        showFb("⚠ Please paste some text or choose a file.", "error");
        return;
      }

      const fd = new FormData();
      fd.append("csrfmiddlewaretoken", getCsrfToken());
      fd.append("question_type", questionType);
      fd.append("num_questions", numQuestions);
      if (hasText) fd.append("paste_text", text.trim());
      if (hasFile) fd.append("file", fileInput.files[0]);

      submitBtn.disabled = true;
      submitBtn.textContent = "⏳ Generating…";
      hideFb();

      const qDiv = $("#generatedQuestions");
      const aDiv = $("#generatedAnswers");
      if (qDiv) qDiv.style.display = "none";
      if (aDiv) aDiv.style.display = "none";

      try {
        let res;
        try {
          res = await fetch(URLS.upload, {
            method: "POST",
            credentials: "same-origin",
            headers: { "X-CSRFToken": getCsrfToken() },
            body: fd
          });
        } catch {
          showFb("⚠ Network error — check your connection and try again.", "error");
          return;
        }

        if (isAuthError(res.status)) {
          showFb("⚠ Session expired. Please log in again.", "error");
          return;
        }

        let data;
        try {
          data = await res.json();
        } catch {
          showFb(`⚠ Server error (${res.status}). Please try again.`, "error");
          return;
        }

        if (data.success) {
          showFb(`✅ ${data.message || "Generated successfully!"}`, "success");
          // Render each question paired with its answer — aDiv is hidden inside
          renderPairs(
            data.questions,
            data.answers,
            $("#questionsList"),
            aDiv,
            qDiv
          );
          if (textarea)  textarea.value  = "";
          if (fileInput) fileInput.value = "";
        } else {
          showFb(`⚠ ${data.message || "Something went wrong. Please try again."}`, "error");
        }

      } finally {
        submitBtn.textContent = "✨ Generate Quiz Questions";
        refreshBtn();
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