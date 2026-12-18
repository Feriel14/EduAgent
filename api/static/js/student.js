// Boucle de tutorat côté client — appelle /student/tutor et
// /student/assessment/{session_id} tels qu'exposés par student/router.py.
// Aucune logique pédagogique ici : ce script ne fait qu'afficher fidèlement
// ce que le backend décide (respect du principe XAI "trace-based").

(function () {
  "use strict";

  const API_BASE = window.EDUAGENT_API_BASE || "";

  const SESSION_ID_KEY = "eduagent.session_id";

  function uuid() {
    if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
      const r = (Math.random() * 16) | 0;
      const v = c === "x" ? r : (r & 0x3) | 0x8;
      return v.toString(16);
    });
  }

  function getOrCreate(key) {
    let id = window.localStorage.getItem(key);
    if (!id) {
      id = uuid();
      window.localStorage.setItem(key, id);
    }
    return id;
  }

  const sessionId = getOrCreate(SESSION_ID_KEY);

  const mainSlot = document.getElementById("main-slot");
  const bubbleSlot = document.getElementById("tutor-bubble-slot");
  const masteryRow = document.getElementById("mastery-row");

  let currentExercise = null;
  let currentHintLevel = 0;
  let currentHintText = null;
  let exerciseStartedAt = Date.now();
  let submitting = false;

  async function callTutor(payload) {
    const response = await fetch(API_BASE + "/student/tutor", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ session_id: sessionId }, payload)),
    });
    if (response.status === 401) {
      window.location.href = "/eleve/connexion";
      throw new Error("Session expirée, redirection vers la connexion...");
    }
    if (!response.ok) {
      const detail = await response.text().catch(function () {
        return response.statusText;
      });
      throw new Error(detail || response.statusText);
    }
    return response.json();
  }

  async function fetchAssessment() {
    const response = await fetch(API_BASE + "/student/assessment/" + sessionId, {
      cache: "no-store",
    });
    if (response.status === 401) {
      window.location.href = "/eleve/connexion";
      return null;
    }
    if (!response.ok) return null;
    return response.json();
  }

  function moodClass(tone) {
    return "fox-avatar fox-avatar--" + (tone || "neutre");
  }

  function renderBubble(message, tone) {
    bubbleSlot.innerHTML =
      '<div class="tutor-bubble-row animate-pop">' +
      '<svg class="' + moodClass(tone) + '" viewBox="0 0 64 64" aria-hidden="true">' +
      foxFaceSvg(tone) +
      "</svg>" +
      '<div class="tutor-bubble">' + escapeHtml(message) + "</div>" +
      "</div>";
  }

  function foxFaceSvg(tone) {
    const mouth =
      tone === "felicitations"
        ? "M22 34 Q32 46 42 34"
        : tone === "encourageant"
          ? "M24 36 Q32 42 40 36"
          : "M25 37 Q32 40 39 37";
    let extra = "";
    if (tone === "felicitations") {
      extra =
        '<path d="M14 20 L20 24" stroke="#2B2118" stroke-width="2" stroke-linecap="round"/>' +
        '<path d="M50 20 L44 24" stroke="#2B2118" stroke-width="2" stroke-linecap="round"/>';
    }
    return (
      '<circle cx="32" cy="32" r="26" fill="white"/>' +
      '<circle cx="24" cy="28" r="3.2" fill="#2B2118"/>' +
      '<circle cx="40" cy="28" r="3.2" fill="#2B2118"/>' +
      '<path d="' + mouth + '" stroke="#2B2118" stroke-width="2.4" fill="none" stroke-linecap="round"/>' +
      extra
    );
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
  }

  function ringColor(pKnown) {
    if (pKnown >= 0.7) return "#2A9D8F";
    if (pKnown >= 0.4) return "#FFC94D";
    return "#FF6B5B";
  }

  function renderMasteryRing(topic, pKnown) {
    const size = 88;
    const radius = size / 2 - 8;
    const circumference = 2 * Math.PI * radius;
    const clamped = Math.max(0, Math.min(1, pKnown));
    const offset = circumference * (1 - clamped);
    const color = ringColor(clamped);

    masteryRow.innerHTML =
      '<div class="mastery-ring-wrap animate-pop">' +
      '<div style="position:relative;width:' + size + "px;height:" + size + 'px;">' +
      '<svg width="' + size + '" height="' + size + '" style="transform:rotate(-90deg)">' +
      '<circle cx="' + size / 2 + '" cy="' + size / 2 + '" r="' + radius + '" fill="none" stroke="#EADFC4" stroke-width="8"/>' +
      '<circle cx="' + size / 2 + '" cy="' + size / 2 + '" r="' + radius + '" fill="none" stroke="' + color + '" stroke-width="8" stroke-linecap="round" stroke-dasharray="' + circumference + '" stroke-dashoffset="' + offset + '"/>' +
      "</svg>" +
      '<div class="mastery-ring-value">' + Math.round(clamped * 100) + "%</div>" +
      "</div>" +
      '<span class="mastery-ring-label">' + escapeHtml(topicLabel(topic)) + "</span>" +
      "</div>";
  }

  // Libellés injectés par le serveur (api/web_router.py, source unique :
  // core.curriculum.all_topic_labels) — plus de duplication manuelle ici,
  // ce qui évite toute dérive entre le rendu Jinja2 et ce script.
  function topicLabel(topic) {
    const labels = window.EDUAGENT_TOPIC_LABELS || {};
    return labels[topic] || topic;
  }

  function renderExercise() {
    if (!currentExercise) return;
    const hintBlock = currentHintText
      ? '<div class="hint-box animate-pop">💡 Indice ' + currentHintLevel + "/3 — " + escapeHtml(currentHintText) + "</div>"
      : "";

    mainSlot.innerHTML =
      '<div class="exercise-card animate-pop">' +
      '<p class="exercise-kicker">Ton exercice</p>' +
      '<p class="exercise-statement">' + escapeHtml(currentExercise.problem_statement) + "</p>" +
      hintBlock +
      '<form id="answer-form" class="answer-form">' +
      '<input type="text" inputmode="numeric" id="answer-input" class="answer-input" placeholder="Ta réponse..." aria-label="Ta réponse" autocomplete="off" />' +
      '<div class="btn-row">' +
      '<button type="button" id="hint-btn" class="btn btn-hint"' + (currentHintLevel >= 3 ? " disabled" : "") + ">Indice</button>" +
      '<button type="submit" id="submit-btn" class="btn btn-submit">Valider</button>' +
      "</div>" +
      "</form>" +
      "</div>";

    document.getElementById("answer-form").addEventListener("submit", onSubmitAnswer);
    document.getElementById("hint-btn").addEventListener("click", onAskHint);
  }

  function renderError(message) {
    mainSlot.innerHTML = '<p class="error-line">😕 ' + escapeHtml(message) + "</p>";
  }

  async function requestExercise() {
    mainSlot.innerHTML = '<p class="status-line">Un instant, je prépare ton exercice...</p>';
    try {
      const res = await callTutor({ action: "request_exercise" });
      currentExercise = res.exercise;
      currentHintLevel = 0;
      currentHintText = null;
      exerciseStartedAt = Date.now();
      renderBubble(res.message, res.tone);
      renderExercise();
    } catch (err) {
      renderError("Impossible de charger un exercice (" + err.message + ").");
    }
  }

  async function onAskHint() {
    try {
      const res = await callTutor({ action: "ask_hint", message: "indice" });
      currentHintLevel = res.hint_level;
      currentHintText = res.hint_text;
      renderBubble(res.message, res.tone);
      renderExercise();
    } catch (err) {
      renderError("Impossible d'obtenir un indice (" + err.message + ").");
    }
  }

  async function onSubmitAnswer(event) {
    event.preventDefault();
    if (submitting) return;
    const input = document.getElementById("answer-input");
    const answer = input.value.trim();
    if (!answer) return;

    submitting = true;
    document.getElementById("submit-btn").disabled = true;
    document.getElementById("hint-btn").disabled = true;
    input.disabled = true;

    const timeSpent = Math.max(1, Math.round((Date.now() - exerciseStartedAt) / 1000));

    try {
      await callTutor({
        action: "submit_answer",
        raw_answer: answer,
        time_spent_seconds: timeSpent,
      });
      const assessment = await fetchAssessment();
      renderFeedback(assessment);
    } catch (err) {
      renderError("Impossible d'évaluer ta réponse (" + err.message + ").");
    } finally {
      submitting = false;
    }
  }

  function renderFeedback(assessment) {
    if (!assessment) {
      renderError("Résultat indisponible pour le moment.");
      return;
    }
    const correct = assessment.result.is_correct;
    renderBubble(assessment.child_message, correct ? "felicitations" : "encourageant");

    if (currentExercise) {
      renderMasteryRing(currentExercise.topic, assessment.new_mastery);
    }

    const errorLine =
      !correct && assessment.result.error_details
        ? '<p class="feedback-detail">' + escapeHtml(assessment.result.error_details) + "</p>"
        : "";

    mainSlot.innerHTML =
      '<div class="feedback-panel ' + (correct ? "feedback-panel--correct" : "feedback-panel--incorrect") + ' animate-pop">' +
      '<p class="feedback-title">' + (correct ? "✅ Bonne réponse !" : "❌ Pas tout à fait...") + "</p>" +
      errorLine +
      "</div>" +
      '<button id="next-btn" class="btn btn-primary-wide" style="margin-top:1.25rem;">Exercice suivant</button>';

    document.getElementById("next-btn").addEventListener("click", requestExercise);
  }

  requestExercise();
})();
