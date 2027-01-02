import * as lame from "@breezystack/lamejs";
import "./style.css";

document.documentElement.classList.add("app-styles-ready");

const $ = (selector) => document.querySelector(selector);
const MAX_SCRIPT_CHARACTERS = 12000;
const OWNER_SESSION_MARKER = "mixam-owner-session";
let routePath = "/";
let isLandingRoute = false;
let isLoginRoute = false;
let isStudioRoute = false;
let isGuideRoute = false;
let isOwnerRoute = false;
let ownerView = "overview";
let ownerLinkKey = "";

function resolveRoute() {
  routePath = window.location.pathname.replace(/\/+$/, "") || "/";
  isLandingRoute = routePath === "/";
  isLoginRoute = routePath === "/login";
  isStudioRoute = routePath === "/studio";
  isGuideRoute = routePath === "/guide";
  isOwnerRoute = ["/owner", "/owner/users", "/owner/jobs"].includes(routePath);
  ownerView = routePath === "/owner/users"
    ? "users"
    : routePath === "/owner/jobs"
      ? "jobs"
      : "overview";
  ownerLinkKey = routePath === "/owner" ? window.location.hash.slice(1) : "";
}

resolveRoute();
const elements = {
  app: $("#app"),
  topbar: $(".topbar"),
  badge: $("#workspace-badge"),
  avatar: $("#workspace-avatar"),
  ownerLink: $("#owner-link"),
  signOut: $("#sign-out-button"),
  routeLoading: $("#route-loading"),
  guideView: $("#guide-view"),
  authPanel: $("#auth-panel"),
  authForm: $("#auth-form"),
  authName: $("#auth-name"),
  authNameLabel: $(".auth-name-label"),
  authCode: $("#auth-code"),
  authSubmit: $("#auth-submit"),
  authModeToggle: $("#auth-mode-toggle"),
  authHome: $(".auth-home"),
  authError: $("#auth-error"),
  ownerAuthForm: $("#owner-auth-form"),
  ownerAuthCode: $("#owner-auth-code"),
  ownerAuthSubmit: $("#owner-auth-submit"),
  ownerAuthError: $("#owner-auth-error"),
  studioShell: $("#studio-shell"),
  ownerPanel: $("#owner-panel"),
  notFoundPanel: $("#not-found-panel"),
  ownerError: $("#owner-error"),
  ownerTotals: $("#owner-totals"),
  ownerOverview: $("#owner-overview-view"),
  ownerOverviewActivity: $("#owner-overview-activity"),
  ownerUsersView: $("#owner-users-view"),
  ownerJobsView: $("#owner-jobs-view"),
  ownerNav: $(".owner-menu"),
  ownerSignOut: $("#owner-sign-out-button"),
  ownerUsers: $("#owner-users-body"),
  ownerJobs: $("#owner-recent-jobs"),
  kaggleSettings: $("#kaggle-settings"),
  kaggleStatus: $("#kaggle-connection-status"),
  kaggleTokenForm: $("#kaggle-token-form"),
  kaggleToken: $("#kaggle-token"),
  kaggleTokenError: $("#kaggle-token-error"),
  connectKaggle: $("#connect-kaggle-button"),
  removeKaggle: $("#remove-kaggle-button"),
  deleteAccountToggle: $("#delete-account-toggle"),
  deleteAccountForm: $("#delete-account-form"),
  deleteAccountCode: $("#delete-account-code"),
  deleteAccountConfirm: $("#delete-account-confirm"),
  deleteAccountSubmit: $("#delete-account-submit"),
  deleteAccountError: $("#delete-account-error"),
  consent: $("#consent-to-kaggle"),
  dashboardVoiceTotal: $("#dashboard-voice-total"),
  dashboardActiveTotal: $("#dashboard-active-total"),
  dashboardReadyTotal: $("#dashboard-ready-total"),
  readinessList: $("#run-readiness-list"),
  project: $("#project-select"),
  voiceSelect: $("#voice-profile-select"),
  voiceCount: $("#voice-count"),
  addVoiceToggle: $("#add-voice-toggle"),
  addVoicePanel: $("#voice-add-panel"),
  voiceName: $("#voice-name"),
  saveVoice: $("#save-voice-button"),
  voiceSaveError: $("#voice-save-error"),
  selectedVoiceDetails: $("#selected-voice-details"),
  selectedVoiceName: $("#selected-voice-name"),
  selectedVoiceMeta: $("#selected-voice-meta"),
  selectedVoiceTranscript: $("#selected-voice-transcript"),
  savedVoicePlayer: $("#saved-voice-player"),
  deleteVoice: $("#delete-voice-button"),
  form: $("#generation-form"),
  fileInput: $("#reference-input"),
  upload: $("#upload-button"),
  record: $("#record-button"),
  stopRecord: $("#stop-record-button"),
  recording: $("#recording-indicator"),
  recordingTime: $("#recording-time"),
  voiceEmpty: $("#voice-empty"),
  voiceSelected: $("#voice-selected"),
  voiceFilename: $("#voice-filename"),
  voiceMeta: $("#voice-file-meta"),
  voicePlayer: $("#reference-player"),
  removeVoice: $("#remove-voice-button"),
  referenceText: $("#reference-text"),
  script: $("#script-input"),
  scriptCount: $("#script-count"),
  scriptProgress: $("#script-progress-bar"),
  scriptEstimate: $("#script-estimate"),
  scriptWordCount: $("#script-word-count"),
  scriptTimeEstimate: $("#script-time-estimate"),
  scriptPartEstimate: $("#script-part-estimate"),
  scriptDraftStatus: $("#script-draft-status"),
  scriptTemplateButton: $("#script-template-button"),
  scriptCleanButton: $("#script-clean-button"),
  scriptPauseButton: $("#script-pause-button"),
  scriptCopyButton: $("#script-copy-button"),
  scriptSpeechButton: $("#script-speech-button"),
  scriptClearButton: $("#script-clear-button"),
  scriptFind: $("#script-find"),
  scriptReplacement: $("#script-replacement"),
  scriptReplaceButton: $("#script-replace-button"),
  jobSearch: $("#job-search"),
  jobStatusFilter: $("#job-status-filter"),
  jobSort: $("#job-sort"),
  generate: $("#generate-button"),
  formError: $("#form-error"),
  jobs: $("#jobs-list"),
  jobTotal: $("#job-total"),
  footerStatus: $("#footer-status"),
  toast: $("#toast"),
};

const state = {
  config: null,
  workspace: null,
  account: null,
  kaggleStatus: null,
  authMode: "signin",
  projects: [],
  voiceProfiles: [],
  jobs: [],
  favoriteJobIds: new Set(),
  scriptSaveTimer: null,
  scriptDraftKey: null,
  favoriteStorageKey: null,
  playbackRate: 1,
  selectedVoiceId: null,
  referenceFile: null,
  mediaRecorder: null,
  mediaStream: null,
  recordingStartedAt: 0,
  recordingTimer: null,
  pollTimers: new Map(),
  audioUrls: new Set(),
};

const customSelects = new Map();
let activeCustomSelect = null;
let customSelectSequence = 0;

const escapeHtml = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);

function setupCustomSelect(select) {
  const wrapper = document.createElement("div");
  wrapper.className = "custom-select";
  select.parentNode.insertBefore(wrapper, select);
  wrapper.append(select);
  select.classList.add("native-select-hidden");
  select.setAttribute("aria-hidden", "true");
  select.tabIndex = -1;

  const sequence = ++customSelectSequence;
  const listId = `custom-select-options-${sequence}`;
  const label = Array.from(document.querySelectorAll("label[for]"))
    .find((candidate) => candidate.htmlFor === select.id);
  if (label && !label.id) label.id = `custom-select-label-${sequence}`;

  const trigger = document.createElement("button");
  trigger.className = "custom-select-trigger";
  trigger.type = "button";
  trigger.setAttribute("role", "combobox");
  trigger.setAttribute("aria-haspopup", "listbox");
  trigger.setAttribute("aria-expanded", "false");
  trigger.setAttribute("aria-controls", listId);
  if (label) trigger.setAttribute("aria-labelledby", label.id);
  else trigger.setAttribute("aria-label", select.getAttribute("aria-label") || "Choose an option");
  const value = document.createElement("span");
  value.className = "custom-select-value";
  const chevron = document.createElement("span");
  chevron.className = "custom-select-chevron";
  chevron.setAttribute("aria-hidden", "true");
  chevron.textContent = "⌄";
  trigger.append(value, chevron);

  const list = document.createElement("div");
  list.className = "custom-select-list";
  list.id = listId;
  list.setAttribute("role", "listbox");
  list.hidden = true;
  wrapper.append(trigger, list);

  let activeIndex = -1;
  const optionButtons = () => Array.from(list.querySelectorAll('[role="option"]'));
  const close = (restoreFocus = false) => {
    list.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    trigger.removeAttribute("aria-activedescendant");
    window.removeEventListener("scroll", updatePosition, true);
    window.removeEventListener("resize", updatePosition);
    if (activeCustomSelect?.wrapper === wrapper) activeCustomSelect = null;
    if (restoreFocus) trigger.focus();
  };
  const updatePosition = () => {
    const bounds = trigger.getBoundingClientRect();
    const availableBelow = window.innerHeight - bounds.bottom - 8;
    const availableAbove = bounds.top - 8;
    const naturalHeight = Math.min(list.scrollHeight, 320);
    const above = availableBelow < naturalHeight && availableAbove > availableBelow;
    list.style.left = `${Math.max(8, Math.min(bounds.left, window.innerWidth - bounds.width - 8))}px`;
    list.style.width = `${bounds.width}px`;
    list.style.maxHeight = `${Math.max(80, Math.min(320, above ? availableAbove : availableBelow))}px`;
    list.style.top = above
      ? `${Math.max(8, bounds.top - Math.min(naturalHeight, availableAbove) - 6)}px`
      : `${bounds.bottom + 6}px`;
  };
  const focusOption = (index) => {
    const buttons = optionButtons();
    if (!buttons.length) return;
    let next = Math.max(0, Math.min(index, buttons.length - 1));
    const direction = index < 0 ? -1 : 1;
    while (buttons[next]?.disabled) {
      next += direction;
      if (next < 0 || next >= buttons.length) return;
    }
    activeIndex = next;
    trigger.setAttribute("aria-activedescendant", buttons[next].id);
    buttons[next].focus();
    buttons[next].scrollIntoView({ block: "nearest" });
  };
  const open = (initialIndex = select.selectedIndex) => {
    if (activeCustomSelect && activeCustomSelect.wrapper !== wrapper) {
      activeCustomSelect.close();
    }
    list.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    activeCustomSelect = { wrapper, close };
    updatePosition();
    window.addEventListener("scroll", updatePosition, true);
    window.addEventListener("resize", updatePosition);
    focusOption(initialIndex);
  };
  const refresh = () => {
    if (activeCustomSelect?.wrapper === wrapper) close();
    list.replaceChildren();
    Array.from(select.options).forEach((option, index) => {
      const button = document.createElement("button");
      button.className = "custom-select-option";
      button.type = "button";
      button.id = `${listId}-option-${index}`;
      button.setAttribute("role", "option");
      button.setAttribute("aria-selected", String(option.selected));
      button.disabled = option.disabled;
      button.textContent = option.textContent.trim();
      button.addEventListener("click", () => {
        if (option.disabled) return;
        select.value = option.value;
        select.dispatchEvent(new Event("change", { bubbles: true }));
        close(true);
      });
      button.addEventListener("keydown", (event) => {
        const buttons = optionButtons();
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          const direction = event.key === "ArrowDown" ? 1 : -1;
          let next = index + direction;
          while (next >= 0 && next < buttons.length && buttons[next].disabled) next += direction;
          if (next >= 0 && next < buttons.length) focusOption(next);
        } else if (event.key === "Home" || event.key === "End") {
          event.preventDefault();
          focusOption(event.key === "Home" ? 0 : buttons.length - 1);
        } else if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          button.click();
        } else if (event.key === "Escape") {
          event.preventDefault();
          close(true);
        } else if (event.key === "Tab") {
          close();
        }
      });
      list.append(button);
    });
    const selected = select.selectedOptions[0];
    value.textContent = selected?.textContent.trim() || "Choose an option";
    optionButtons().forEach((button, index) => {
      button.setAttribute("aria-selected", String(index === select.selectedIndex));
    });
  };

  trigger.addEventListener("click", () => {
    if (list.hidden) open();
    else close();
  });
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp" || event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      const initialIndex = event.key === "ArrowUp" && select.selectedIndex <= 0
        ? select.options.length - 1
        : select.selectedIndex;
      open(initialIndex);
    } else if (event.key === "Escape") {
      close();
    }
  });
  select.addEventListener("change", refresh);
  select.addEventListener("invalid", (event) => {
    event.preventDefault();
    open();
    trigger.focus();
  });
  label?.addEventListener("click", (event) => {
    event.preventDefault();
    trigger.focus();
    open();
  });
  document.addEventListener("pointerdown", (event) => {
    if (activeCustomSelect && !activeCustomSelect.wrapper.contains(event.target)) {
      activeCustomSelect.close();
    }
  });
  const observer = new MutationObserver(refresh);
  observer.observe(select, { childList: true, subtree: true, characterData: true, attributes: true });

  const control = { wrapper, trigger, list, refresh, observer };
  customSelects.set(select, control);
  refresh();
}

function syncCustomSelect(select) {
  customSelects.get(select)?.refresh();
}

function setupRouteCustomSelects(root = document) {
  if (isLandingRoute) return;
  root.querySelectorAll("select").forEach((select) => {
    if (customSelects.has(select)) return;
    if (select.matches("[data-audio-rate-control]")) {
      select.value = String(state.playbackRate);
    }
    setupCustomSelect(select);
  });
}

function showToast(message, isError = false) {
  elements.toast.textContent = message;
  elements.toast.classList.toggle("toast-error", isError);
  elements.toast.classList.remove("hidden");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => elements.toast.classList.add("hidden"), 4200);
}

function setFormError(message) {
  elements.formError.textContent = message;
  elements.formError.classList.toggle("hidden", !message);
}

function setBadge(label, online = true) {
  elements.badge.innerHTML = `<span class="status-dot ${online ? "" : "offline"}"></span>${escapeHtml(label)}`;
}

function redirectAfterSessionEnd() {
  const ownerSession = state.account?.isOwner === true;
  if (ownerSession) {
    sessionStorage.setItem(OWNER_SESSION_MARKER, "ended");
  }
  state.account = null;
  state.workspace = null;
  window.location.replace(ownerSession ? "/owner" : "/login");
}

async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const response = await fetch(path, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  if (!response.ok) {
    let message = "We couldn't complete that request. Please try again.";
    try {
      const body = await response.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      // Keep the HTTP status as the user-facing fallback for non-JSON errors.
    }
    const error = new Error(message);
    error.status = response.status;
    if (response.status === 401 && state.account) {
      redirectAfterSessionEnd();
    }
    throw error;
  }
  return response;
}

async function loadConfig() {
  const response = await apiFetch("/api/config");
  state.config = await response.json();
}

function setAuthMode(mode) {
  state.authMode = mode;
  const creating = mode === "signup";
  elements.authName.required = true;
  elements.authCode.minLength = creating ? 8 : 0;
  elements.authCode.autocomplete = creating ? "new-password" : "current-password";
  elements.authSubmit.textContent = creating ? "Create account" : "Sign in";
  elements.authModeToggle.textContent = creating
    ? "I already have an account"
    : "Create an account";
  elements.authError.textContent = "";
}

async function signIn() {
  const body = {
    name: elements.authName.value.trim(),
    code: elements.authCode.value.trim(),
  };
  const response = await apiFetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  await activateWorkspace(await response.json());
}

async function signInOwner() {
  if (!ownerLinkKey) throw new Error("This private owner link is unavailable.");
  const response = await apiFetch("/api/auth/owner-login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      key: ownerLinkKey,
      code: elements.ownerAuthCode.value,
    }),
  });
  const session = await response.json();
  if (session.account?.isOwner !== true) {
    throw new Error("Owner access could not be verified.");
  }
  ownerLinkKey = "";
  window.location.replace("/studio");
}

async function signUp() {
  const response = await apiFetch("/api/auth/signup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: elements.authName.value.trim(),
      code: elements.authCode.value.trim(),
    }),
  });
  await activateWorkspace(await response.json());
}

async function openWorkspace(session) {
  state.workspace = session.workspace;
  state.account = session.account || null;
  loadLocalWorkspaceState(session.workspace.id);
  if (state.account?.isOwner) {
    sessionStorage.setItem(OWNER_SESSION_MARKER, "active");
  } else {
    sessionStorage.removeItem(OWNER_SESSION_MARKER);
  }
  elements.app.classList.remove("auth-pending", "workspace-locked");
  elements.authPanel.classList.add("hidden");
  elements.form.classList.remove("form-disabled");
  elements.kaggleSettings.classList.toggle(
    "hidden",
    !state.config?.supabase.enabled || state.account?.isOwner,
  );
  elements.ownerLink.classList.toggle("hidden", !state.account?.isOwner);
  const initial = String(state.account?.name || state.workspace.name || "M")
    .trim()
    .charAt(0)
    .toUpperCase();
  elements.avatar.textContent = initial || "M";
  elements.avatar.setAttribute(
    "aria-label",
    state.account?.name ? `Signed in as ${state.account.name}` : "Your workspace",
  );
  setBadge(state.account?.name || "PRIVATE WORKSPACE");
  elements.footerStatus.textContent = `${state.account?.name || state.workspace.name} · private workspace`;
  elements.notFoundPanel.classList.add("hidden");
  elements.app.classList.toggle("owner-open", isOwnerRoute);
  elements.app.classList.toggle("studio-open", !isOwnerRoute);
  elements.app.classList.remove("guide-open");
  elements.topbar.classList.toggle("hidden", isOwnerRoute);
  elements.guideView.classList.add("hidden");
  if (isOwnerRoute) {
    if (state.account?.isOwner !== true) {
      showNotFound();
      return;
    }
    elements.app.dataset.route = `owner-${ownerView}`;
    elements.studioShell.classList.add("hidden");
    elements.ownerPanel.classList.remove("hidden");
    elements.ownerNav.querySelectorAll("[data-owner-nav]").forEach((link) => {
      if (link.dataset.ownerNav === ownerView) {
        link.setAttribute("aria-current", "page");
      } else {
        link.removeAttribute("aria-current");
      }
    });
    try {
      await loadOwnerDashboard();
    } catch (error) {
      if (error.status !== 404) throw error;
      showNotFound();
    }
    elements.routeLoading.classList.add("hidden");
    return;
  }
  elements.app.dataset.route = "studio";
  elements.signOut.classList.remove("hidden");
  elements.studioShell.classList.remove("hidden");
  elements.ownerPanel.classList.add("hidden");
  await loadWorkspaceData();
  updateStudioDashboard();
  elements.routeLoading.classList.add("hidden");
  if (state.account?.isOwner && !state.config?.generationAvailable) {
    elements.generate.disabled = true;
    setFormError("The server-managed Kaggle worker is not configured.");
  }
}

async function activateWorkspace(session) {
  elements.authCode.value = "";
  elements.authError.textContent = "";
  if (session.account?.setupRequired) {
    elements.authError.textContent = "This account needs setup before it can sign in.";
    return;
  }
  elements.authName.value = "";
  window.location.assign(session.account?.isOwner ? "/owner" : "/studio");
}

async function signOut() {
  const ownerSession = state.account?.isOwner === true;
  try {
    await apiFetch("/api/auth/logout", { method: "POST" });
  } catch (error) {
    if (error.status === 401) return;
    showToast(`Could not close workspace session: ${error.message}`, true);
    return;
  }
  if (ownerSession) {
    sessionStorage.setItem(OWNER_SESSION_MARKER, "ended");
  }
  window.location.replace(ownerSession ? "/owner" : "/login");
}

async function loadProjects() {
  const response = await apiFetch("/api/projects");
  state.projects = await response.json();
  elements.project.innerHTML = state.projects
    .map((project) => `<option value="${escapeHtml(project.id)}">${escapeHtml(project.name)}</option>`)
    .join("");
  syncCustomSelect(elements.project);
}

async function loadWorkspaceData() {
  const requests = [loadProjects(), loadVoiceProfiles(), loadJobs()];
  if (state.config?.supabase.enabled && !state.account?.isOwner) {
    requests.push(loadKaggleStatus());
  }
  await Promise.all(requests);
  updateStudioDashboard();
}

function loadLocalWorkspaceState(workspaceId) {
  state.scriptDraftKey = `mixam-script-draft:${workspaceId}`;
  state.favoriteStorageKey = `mixam-pinned-jobs:${workspaceId}`;
  try {
    const savedDraft = localStorage.getItem(state.scriptDraftKey);
    if (!elements.script.value && savedDraft) {
      elements.script.value = savedDraft.slice(0, MAX_SCRIPT_CHARACTERS);
      updateScriptMetrics();
      elements.scriptDraftStatus.textContent = "Recovered your local draft from this browser.";
    }
    const savedFavorites = localStorage.getItem(state.favoriteStorageKey);
    const favoriteIds = savedFavorites ? JSON.parse(savedFavorites) : [];
    if (!Array.isArray(favoriteIds) || favoriteIds.some((id) => typeof id !== "string")) {
      throw new Error("Saved pinned jobs are not in a valid format.");
    }
    state.favoriteJobIds = new Set(favoriteIds);
    const playbackRate = Number(localStorage.getItem(`mixam-playback-rate:${workspaceId}`) || 1);
    state.playbackRate = [0.75, 1, 1.25, 1.5].includes(playbackRate) ? playbackRate : 1;
    document.querySelectorAll("[data-audio-rate-control]").forEach((control) => {
      control.value = String(state.playbackRate);
      syncCustomSelect(control);
    });
  } catch (error) {
    elements.scriptDraftStatus.textContent = `Local browser data could not be loaded: ${error.message}`;
  }
}

function updateScriptMetrics() {
  const text = elements.script.value;
  const trimmed = text.trim();
  const wordCount = trimmed ? (trimmed.match(/\S+/gu) || []).length : 0;
  const estimatedMinutes = Math.ceil(wordCount / 150);
  const normalized = trimmed.replace(/\s+/gu, " ");
  const sentenceParts = normalized.match(/[^.!?]+(?:[.!?]+(?=\s|$)|$)/gu) || [];
  let estimatedParts = 0;
  let currentLength = 0;
  for (const sentence of sentenceParts) {
    const length = sentence.trim().length;
    if (!length) continue;
    if (length > 400) {
      if (currentLength) estimatedParts += 1;
      estimatedParts += Math.ceil(length / 400);
      currentLength = 0;
    } else if (currentLength && currentLength + 1 + length > 400) {
      estimatedParts += 1;
      currentLength = length;
    } else {
      currentLength += (currentLength ? 1 : 0) + length;
    }
  }
  if (currentLength) estimatedParts += 1;

  elements.scriptCount.textContent =
    `${text.length.toLocaleString()} / ${MAX_SCRIPT_CHARACTERS.toLocaleString()}`;
  elements.scriptProgress.style.width =
    `${Math.min(100, text.length / MAX_SCRIPT_CHARACTERS * 100)}%`;
  elements.scriptWordCount.textContent = `${wordCount.toLocaleString()} ${wordCount === 1 ? "word" : "words"}`;
  elements.scriptTimeEstimate.textContent =
    `About ${estimatedMinutes} min at 150 words/min`;
  elements.scriptPartEstimate.textContent =
    `About ${estimatedParts} worker ${estimatedParts === 1 ? "part" : "parts"}`;
  elements.scriptEstimate.textContent =
    "Approximate counts; the Kaggle worker makes the final sentence-based split.";
}

function saveLocalDraft() {
  if (!state.scriptDraftKey) return;
  if (state.scriptSaveTimer) window.clearTimeout(state.scriptSaveTimer);
  state.scriptDraftStatus.textContent = "Saving draft on this device…";
  state.scriptSaveTimer = window.setTimeout(() => {
    try {
      localStorage.setItem(state.scriptDraftKey, elements.script.value);
      state.scriptDraftStatus.textContent = "Draft saved in this browser on this device.";
    } catch (error) {
      state.scriptDraftStatus.textContent = `Draft could not be saved locally: ${error.message}`;
    }
  }, 250);
}

function updateStudioDashboard() {
  if (!elements.dashboardVoiceTotal) return;
  const activeJobs = state.jobs.filter(
    (job) => !["completed", "failed"].includes(job.status),
  );
  const readyJobs = state.jobs.filter((job) => job.manualReady);
  const kaggleReady = state.account?.isOwner
    ? Boolean(state.config?.generationAvailable)
    : Boolean(state.kaggleStatus?.connected);
  const checks = {
    voice: Boolean(
      state.selectedVoiceId
      && state.voiceProfiles.some((voice) => voice.id === state.selectedVoiceId),
    ),
    script: Boolean(elements.script.value.trim()),
    consent: elements.consent.checked,
    kaggle: kaggleReady,
  };
  elements.dashboardVoiceTotal.textContent = String(state.voiceProfiles.length);
  elements.dashboardActiveTotal.textContent = String(activeJobs.length);
  elements.dashboardReadyTotal.textContent = String(readyJobs.length);
  elements.readinessList.querySelectorAll("[data-readiness]").forEach((item) => {
    const ready = checks[item.dataset.readiness];
    item.classList.toggle("is-ready", ready);
    item.querySelector("span").textContent = ready ? "✓" : "○";
    if (item.dataset.readiness === "kaggle") {
      item.lastChild.textContent = kaggleReady
        ? (state.account?.isOwner ? "Server-managed Kaggle is ready" : "Kaggle is connected")
        : "Connect Kaggle";
    }
  });
}

function renderJobs() {
  const search = elements.jobSearch.value.trim().toLocaleLowerCase();
  const filter = elements.jobStatusFilter.value;
  const jobs = [...state.jobs]
    .filter((job) => {
      if (filter === "active" && ["completed", "failed"].includes(job.status)) return false;
      if (filter === "completed" && job.status !== "completed") return false;
      if (filter === "failed" && job.status !== "failed") return false;
      if (filter === "favorites" && !state.favoriteJobIds.has(job.id)) return false;
      const searchable = `${job.script} ${job.status} ${job.phase || ""}`.toLocaleLowerCase();
      return !search || searchable.includes(search);
    })
    .sort((a, b) => {
      const difference = new Date(b.createdAt) - new Date(a.createdAt);
      return elements.jobSort.value === "oldest" ? -difference : difference;
    });

  elements.jobTotal.textContent = String(state.jobs.length).padStart(2, "0");
  if (!jobs.length) {
    elements.jobs.innerHTML = state.jobs.length
      ? '<div class="empty-jobs"><strong>No jobs match these filters.</strong><p>Try another search or status.</p></div>'
      : '<div class="empty-jobs"><strong>Your latest narration will appear here.</strong><p>Prepare a job to see its manual Kaggle handoff and audio in this space.</p></div>';
    updateStudioDashboard();
    return;
  }
  elements.jobs.innerHTML = jobs.map(renderJob).join("");
  setupRouteCustomSelects(elements.jobs);
  for (const job of jobs) {
    const card = elements.jobs.querySelector(`[data-job-id="${CSS.escape(job.id)}"]`);
    if (job.status === "completed" && card) void attachAudio(job, card);
  }
  updateStudioDashboard();
}

function formatOwnerDate(value) {
  if (!value) return "Never";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown" : date.toLocaleString();
}

function showNotFound(message = "") {
  elements.routeLoading.classList.add("hidden");
  elements.app.dataset.route = "not-found";
  elements.app.classList.remove(
    "auth-pending",
    "workspace-locked",
    "studio-open",
    "owner-open",
    "guide-open",
  );
  elements.topbar.classList.add("hidden");
  elements.authPanel.classList.add("hidden");
  elements.studioShell.classList.add("hidden");
  elements.ownerPanel.classList.add("hidden");
  elements.guideView.classList.add("hidden");
  elements.notFoundPanel.classList.remove("hidden");
  elements.notFoundPanel.querySelector("h1").textContent = message
    ? "Session closed"
    : "Page not found";
  elements.notFoundPanel.querySelector("p:last-child").textContent =
    message || "This page is unavailable.";
  elements.ownerLink.classList.add("hidden");
  elements.signOut.classList.add("hidden");
}

function showGuideRoute() {
  elements.routeLoading.classList.add("hidden");
  elements.app.dataset.route = "guide";
  elements.app.classList.remove(
    "auth-pending",
    "workspace-locked",
    "studio-open",
    "owner-open",
  );
  elements.app.classList.add("guide-open");
  elements.topbar.classList.add("hidden");
  elements.studioShell.classList.add("hidden");
  elements.ownerPanel.classList.add("hidden");
  elements.authPanel.classList.add("hidden");
  elements.notFoundPanel.classList.add("hidden");
  elements.guideView.classList.remove("hidden");
}

async function loadOwnerDashboard() {
  const viewTitles = { overview: "Overview", users: "Users", jobs: "Jobs" };
  $("#owner-title").textContent = viewTitles[ownerView];
  const response = await apiFetch("/api/owner/overview");
  const overview = await response.json();
  const totals = overview.totals || {};
  elements.ownerError.textContent = "";
  elements.ownerError.classList.add("hidden");
  elements.ownerTotals.innerHTML = [
    ["Users", totals.users],
    ["Voice profiles", totals.voices],
    ["Generation jobs", totals.jobs],
    ["Recent errors", totals.recentErrors],
  ].map(([label, value]) => `
    <article class="owner-total">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value ?? 0)}</strong>
    </article>`).join("");

  const users = Array.isArray(overview.users) ? overview.users : [];
  elements.ownerUsers.innerHTML = users.length
    ? users.map((user) => `
      <tr>
        <td>${escapeHtml(user.name)}</td>
        <td>${escapeHtml(formatOwnerDate(user.joinedAt))}</td>
        <td>${escapeHtml(formatOwnerDate(user.lastActiveAt))}</td>
        <td>${user.kaggleConnected ? "Connected" : "No"}</td>
        <td>${escapeHtml(user.voiceCount ?? 0)}</td>
        <td>${escapeHtml(user.jobCount ?? 0)}</td>
      </tr>`).join("")
    : '<tr><td colspan="6" class="owner-empty">No user accounts.</td></tr>';

  const jobs = Array.isArray(overview.recentJobs) ? overview.recentJobs : [];
  elements.ownerJobs.innerHTML = jobs.length
    ? jobs.map((job) => `
      <article class="owner-job">
        <div class="owner-job-heading">
          <strong>${escapeHtml(job.userName || "Unknown user")}</strong>
          <span>${escapeHtml(job.status || "Unknown")} · ${escapeHtml(formatOwnerDate(job.createdAt))}</span>
        </div>
        <p>${escapeHtml(job.error || job.phase || "No error reported.")}</p>
      </article>`).join("")
    : '<p class="owner-empty">No recent jobs.</p>';
  const recentErrors = jobs.filter((job) => job.error).slice(0, 5);
  elements.ownerOverviewActivity.innerHTML = recentErrors.length
    ? recentErrors.map((job) => `
      <article class="owner-job">
        <div class="owner-job-heading">
          <strong>${escapeHtml(job.userName || "Unknown user")}</strong>
          <span>${escapeHtml(job.status || "Unknown")} · ${escapeHtml(formatOwnerDate(job.createdAt))}</span>
        </div>
        <p>${escapeHtml(job.error)}</p>
      </article>`).join("")
    : '<p class="owner-empty">No recent job errors.</p>';
  elements.ownerOverview.classList.toggle("hidden", ownerView !== "overview");
  elements.ownerUsersView.classList.toggle("hidden", ownerView !== "users");
  elements.ownerJobsView.classList.toggle("hidden", ownerView !== "jobs");
}

async function loadKaggleStatus() {
  try {
    const response = await apiFetch("/api/account/kaggle");
    state.kaggleStatus = await response.json();
    const { connected, username, managedByServer } = state.kaggleStatus;
    elements.kaggleStatus.textContent = connected
      ? `CONNECTED${username ? ` · ${username}` : managedByServer ? " · SERVER MANAGED" : ""}`
      : "NOT CONNECTED";
    elements.kaggleStatus.classList.toggle("connected", connected);
    elements.removeKaggle.classList.toggle("hidden", !connected || managedByServer);
    elements.generate.disabled = !connected;
    if (connected) {
      setFormError("");
      elements.footerStatus.textContent = `${state.account?.name || state.workspace.name} · Kaggle connected`;
    } else {
      setFormError("Connect your Kaggle token above before starting a generation. Get one from Kaggle API settings.");
    }
    updateStudioDashboard();
  } catch (error) {
    elements.kaggleStatus.textContent = "STATUS UNAVAILABLE";
    elements.kaggleStatus.classList.remove("connected");
    elements.generate.disabled = true;
    setFormError(`Kaggle connection status unavailable: ${error.message}`);
    updateStudioDashboard();
  }
}

async function loadVoiceProfiles() {
  const response = await apiFetch("/api/voices");
  state.voiceProfiles = await response.json();
  elements.voiceCount.textContent = `${state.voiceProfiles.length} SAVED`;
  if (!state.voiceProfiles.length) {
    elements.voiceSelect.innerHTML = '<option value="">No saved voices yet</option>';
    syncCustomSelect(elements.voiceSelect);
    state.selectedVoiceId = null;
    elements.selectedVoiceDetails.classList.add("hidden");
    elements.addVoicePanel.classList.remove("hidden");
    elements.addVoiceToggle.textContent = "Cancel";
    updateStudioDashboard();
    return;
  }
  elements.voiceSelect.innerHTML = [
    '<option value="">Choose a voice profile</option>',
    ...state.voiceProfiles.map(
      (profile) =>
        `<option value="${escapeHtml(profile.id)}">${escapeHtml(profile.name)}</option>`,
    ),
  ].join("");
  syncCustomSelect(elements.voiceSelect);
  const selected = state.voiceProfiles.find((profile) => profile.id === state.selectedVoiceId);
  if (selected) {
    elements.voiceSelect.value = selected.id;
    showSelectedVoice(selected);
  } else {
    state.selectedVoiceId = null;
    elements.selectedVoiceDetails.classList.add("hidden");
  }
  updateStudioDashboard();
}

function showSelectedVoice(profile) {
  state.selectedVoiceId = profile.id;
  syncCustomSelect(elements.voiceSelect);
  elements.selectedVoiceName.textContent = profile.name;
  elements.selectedVoiceMeta.textContent =
    `${Number(profile.durationSeconds).toFixed(1)} sec · ${profile.sampleRate} Hz · saved ${new Date(profile.createdAt).toLocaleDateString()}`;
  elements.selectedVoiceTranscript.textContent = `Transcript: ${profile.transcript}`;
  elements.savedVoicePlayer.src = profile.audioUrl;
  elements.savedVoicePlayer.playbackRate = state.playbackRate;
  elements.selectedVoiceDetails.classList.remove("hidden");
  elements.addVoicePanel.classList.add("hidden");
  elements.addVoiceToggle.textContent = "+ Add voice";
  updateStudioDashboard();
}

function statusLabel(status) {
  return ({
    queued: "Queued",
    preparing: "Preparing",
    running: "Running",
    retrieving: "Retrieving audio",
    completed: "Done",
    failed: "Failed",
  })[status] || status;
}

function renderJob(job) {
  const finished = job.status === "completed";
  const failed = job.status === "failed";
  const created = new Date(job.createdAt).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
  const metric = job.metrics?.audio_duration_seconds;
  const duration = Number.isFinite(Number(metric)) ? `${Number(metric).toFixed(1)} sec` : "WAV";
  const inputNeedsRemount = job.phase?.startsWith("Kaggle input repaired.") ?? false;
  return `
    <article class="job-item ${failed ? "job-failed" : ""}" data-job-id="${escapeHtml(job.id)}">
      <div class="job-item-top">
        <div class="job-status ${escapeHtml(job.status)}"><span></span>${escapeHtml(statusLabel(job.status))}</div>
        <div class="job-card-controls">
          <time>${escapeHtml(created)}</time>
          <button class="job-favorite" type="button" data-job-favorite="${escapeHtml(job.id)}" aria-pressed="${state.favoriteJobIds.has(job.id)}" aria-label="${state.favoriteJobIds.has(job.id) ? "Unpin" : "Pin"} this job">${state.favoriteJobIds.has(job.id) ? "★" : "☆"}</button>
        </div>
      </div>
      <p class="job-script">${escapeHtml(job.script)}</p>
      ${job.phase ? `<p class="job-phase">${escapeHtml(job.phase)}</p>` : ""}
      ${job.error ? `<p class="job-error">${escapeHtml(job.error)}</p>` : ""}
      ${job.warning ? `<p class="job-warning">${escapeHtml(job.warning)}</p>` : ""}
      ${job.manualReady && !finished ? `
        <div class="manual-job-actions">
          <ol class="manual-kaggle-steps">
            <li>Open this job's Kaggle notebook.</li>
            <li>${inputNeedsRemount ? "Restart the notebook session, then tap" : "Tap"} <strong>Run All</strong>.</li>
            <li>Return here for your audio.</li>
          </ol>
          <a class="logs-button open-kaggle-button" href="${escapeHtml(job.kaggleNotebookUrl)}" target="_blank" rel="noopener noreferrer">Open Kaggle notebook ↗</a>
          ${job.status === "queued" ? `<button class="logs-button" data-action="started" type="button">I started Run All</button>` : ""}
          ${job.status === "running" ? `<button class="logs-button" data-action="stopped" type="button">Kaggle stopped — keep job</button>` : ""}
          ${job.manualInputRepairAvailable ? `<button class="logs-button" data-action="repair-input" type="button">Repair Kaggle input</button>` : ""}
          <label class="logs-button upload-wav-button" for="manual-wav-${escapeHtml(job.id)}">Upload this job's WAV</label>
          <input id="manual-wav-${escapeHtml(job.id)}" class="visually-hidden manual-wav-input" data-job-id="${escapeHtml(job.id)}" type="file" accept=".wav,audio/wav,audio/x-wav">
        </div>
      ` : ""}
      ${job.manualRetryAvailable ? `
        <div class="manual-job-actions">
          <p>Your private dataset is kept. Retry checks Kaggle again without uploading or pushing.</p>
          <button class="logs-button" data-action="retry-check" type="button">Retry check</button>
        </div>
      ` : ""}
      ${finished ? `
        <audio class="generated-player" controls preload="none" aria-label="Generated narration audio"></audio>
        <div class="output-row">
          <span class="output-meta">${escapeHtml(duration)} <span>·</span> WAV</span>
          <div class="audio-rate-control"><span>Speed</span>
            <select data-audio-rate-control aria-label="Generated audio playback speed">
              <option value="0.75">0.75×</option><option value="1">1×</option><option value="1.25">1.25×</option><option value="1.5">1.5×</option>
            </select>
          </div>
          <button class="download-button" data-action="wav" type="button">↓ WAV</button>
          <button class="download-button" data-action="mp3" type="button">↓ MP3</button>
        </div>
      ` : ""}
      ${failed ? `<button class="logs-button" data-action="logs" type="button">View run log</button>` : ""}
      ${job.canMarkFailed ? `<button class="logs-button fail-job-button" data-action="fail" type="button">Mark stopped run failed</button>` : ""}
    </article>`;
}

async function attachAudio(job, card) {
  if (!job.audioUrl || card.dataset.audioReady === "true") return;
  const player = card.querySelector(".generated-player");
  if (!player) return;
  try {
    const response = await apiFetch(job.audioUrl);
    const objectUrl = URL.createObjectURL(await response.blob());
    state.audioUrls.add(objectUrl);
    player.src = objectUrl;
    player.playbackRate = state.playbackRate;
    card.dataset.audioReady = "true";
  } catch (error) {
    const errorNode = document.createElement("p");
    errorNode.className = "job-error";
    errorNode.textContent = `Audio could not be loaded: ${error.message}`;
    player.replaceWith(errorNode);
  }
}

async function loadJobs() {
  try {
    const response = await apiFetch("/api/jobs");
    state.jobs = await response.json();
    renderJobs();
    state.jobs
      .filter((job) => !["completed", "failed"].includes(job.status))
      .forEach(startPolling);
  } catch (error) {
    if (state.config?.supabase.enabled && !state.workspace) return;
    elements.jobs.innerHTML = `<div class="empty-jobs empty-error"><strong>Creations could not load.</strong><p>${escapeHtml(error.message)}</p></div>`;
  }
}

function startPolling(job) {
  if (state.pollTimers.has(job.id)) return;
  const timer = window.setInterval(async () => {
    try {
      const response = await apiFetch(`/api/jobs/${encodeURIComponent(job.id)}`);
      const updated = await response.json();
      const card = elements.jobs.querySelector(`[data-job-id="${CSS.escape(job.id)}"]`);
      if (card) {
        const replacement = document.createElement("div");
        replacement.innerHTML = renderJob(updated);
        card.replaceWith(replacement.firstElementChild);
        if (updated.status === "completed") {
          const updatedCard = elements.jobs.querySelector(`[data-job-id="${CSS.escape(job.id)}"]`);
          if (updatedCard) void attachAudio(updated, updatedCard);
        }
      } else {
        await loadJobs();
      }
      if (["completed", "failed"].includes(updated.status)) {
        await loadJobs();
        window.clearInterval(timer);
        state.pollTimers.delete(job.id);
        if (updated.status === "completed") showToast("Your narration is ready to preview.");
        else showToast(updated.error || "Narration generation failed.", true);
      }
    } catch (error) {
      window.clearInterval(timer);
      state.pollTimers.delete(job.id);
      showToast(`Could not check generation status: ${error.message}`, true);
    }
  }, 4000);
  state.pollTimers.set(job.id, timer);
}

function setReferenceFile(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".wav") || file.size > 40 * 1024 * 1024) {
    showToast("Choose a WAV file under 40 MB.", true);
    return;
  }
  state.referenceFile = file;
  elements.voiceFilename.textContent = file.name;
  elements.voiceMeta.textContent = `${(file.size / (1024 * 1024)).toFixed(1)} MB · WAV`;
  elements.voicePlayer.src = URL.createObjectURL(file);
  elements.voiceEmpty.classList.add("hidden");
  elements.voiceSelected.classList.remove("hidden");
  elements.saveVoice.disabled = false;
  elements.referenceText.focus();
}

function encodeWav(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeText = (offset, text) => [...text].forEach((character, index) => view.setUint8(offset + index, character.charCodeAt(0)));
  writeText(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeText(8, "WAVE");
  writeText(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeText(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let index = 0; index < samples.length; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(44 + index * 2, value < 0 ? value * 0x8000 : value * 0x7fff, true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

async function recordingToWav(recordingBlob) {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await recordingBlob.arrayBuffer());
    const sourceRate = decoded.sampleRate;
    const targetRate = 24000;
    const outputLength = Math.ceil(decoded.length * targetRate / sourceRate);
    const mono = new Float32Array(outputLength);
    const channels = Array.from({ length: decoded.numberOfChannels }, (_, index) => decoded.getChannelData(index));
    for (let outIndex = 0; outIndex < outputLength; outIndex += 1) {
      const position = outIndex * sourceRate / targetRate;
      const leftIndex = Math.floor(position);
      const mix = position - leftIndex;
      let sum = 0;
      for (const channel of channels) {
        const a = channel[Math.min(leftIndex, channel.length - 1)] || 0;
        const b = channel[Math.min(leftIndex + 1, channel.length - 1)] || a;
        sum += a + (b - a) * mix;
      }
      mono[outIndex] = sum / channels.length;
    }
    return new File([encodeWav(mono, targetRate)], `mixam-voice-${Date.now()}.wav`, { type: "audio/wav" });
  } finally {
    await context.close();
  }
}

async function beginRecording() {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    showToast("Voice recording is not supported in this browser. Upload a WAV instead.", true);
    return;
  }
  try {
    state.mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mimeType = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus"]
      .find((candidate) => MediaRecorder.isTypeSupported(candidate));
    state.mediaRecorder = mimeType
      ? new MediaRecorder(state.mediaStream, { mimeType })
      : new MediaRecorder(state.mediaStream);
    const chunks = [];
    state.mediaRecorder.addEventListener("dataavailable", (event) => {
      if (event.data.size) chunks.push(event.data);
    });
    state.mediaRecorder.addEventListener("stop", async () => {
      window.clearInterval(state.recordingTimer);
      elements.recording.classList.add("hidden");
      elements.record.disabled = false;
      state.mediaStream?.getTracks().forEach((track) => track.stop());
      state.mediaStream = null;
      try {
        const wav = await recordingToWav(new Blob(chunks, { type: state.mediaRecorder.mimeType }));
        setReferenceFile(wav);
        showToast("Voice recording ready.");
      } catch (error) {
        elements.voiceEmpty.classList.remove("hidden");
        showToast(`Could not prepare recording: ${error.message}`, true);
      }
    }, { once: true });
    state.mediaRecorder.start();
    state.recordingStartedAt = Date.now();
    elements.voiceEmpty.classList.add("hidden");
    elements.recording.classList.remove("hidden");
    elements.record.disabled = true;
    state.recordingTimer = window.setInterval(() => {
      const seconds = Math.floor((Date.now() - state.recordingStartedAt) / 1000);
      elements.recordingTime.textContent = `00:${String(seconds).padStart(2, "0")}`;
      if (seconds >= 30) state.mediaRecorder?.stop();
    }, 250);
  } catch (error) {
    state.mediaStream?.getTracks().forEach((track) => track.stop());
    state.mediaStream = null;
    elements.record.disabled = false;
    showToast(`Microphone access failed: ${error.message}`, true);
  }
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function floatToPcm16(samples) {
  const pcm = new Int16Array(samples.length);
  for (let index = 0; index < samples.length; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index]));
    pcm[index] = value < 0 ? value * 0x8000 : value * 0x7fff;
  }
  return pcm;
}

async function exportMp3(jobId, button) {
  button.disabled = true;
  button.textContent = "Encoding…";
  try {
    const response = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/audio`);
    const audioContext = new AudioContext();
    let decoded;
    try {
      decoded = await audioContext.decodeAudioData(await response.arrayBuffer());
    } finally {
      await audioContext.close();
    }
    const targetRate = 24000;
    const outLength = Math.ceil(decoded.length * targetRate / decoded.sampleRate);
    const mono = new Float32Array(outLength);
    const channels = Array.from({ length: decoded.numberOfChannels }, (_, index) => decoded.getChannelData(index));
    for (let outIndex = 0; outIndex < outLength; outIndex += 1) {
      const position = outIndex * decoded.sampleRate / targetRate;
      const index = Math.floor(position);
      const fraction = position - index;
      let sum = 0;
      for (const channel of channels) {
        const a = channel[Math.min(index, channel.length - 1)] || 0;
        const b = channel[Math.min(index + 1, channel.length - 1)] || a;
        sum += a + (b - a) * fraction;
      }
      mono[outIndex] = sum / channels.length;
    }
    if (typeof lame.Mp3Encoder !== "function") throw new Error("MP3 encoder is unavailable.");
    const encoder = new lame.Mp3Encoder(1, targetRate, 128);
    const pcm = floatToPcm16(mono);
    const chunks = [];
    for (let offset = 0; offset < pcm.length; offset += 1152) {
      const encoded = encoder.encodeBuffer(pcm.subarray(offset, offset + 1152));
      if (encoded.length) chunks.push(encoded);
    }
    const finalChunk = encoder.flush();
    if (finalChunk.length) chunks.push(finalChunk);
    downloadBlob(new Blob(chunks, { type: "audio/mpeg" }), `mixam-${jobId}.mp3`);
  } catch (error) {
    showToast(`MP3 export failed: ${error.message}`, true);
  } finally {
    button.disabled = false;
    button.textContent = "↓ MP3";
  }
}

elements.upload.addEventListener("click", () => elements.fileInput.click());
elements.fileInput.addEventListener("change", (event) => {
  setReferenceFile(event.target.files?.[0]);
  event.target.value = "";
});
elements.removeVoice.addEventListener("click", () => {
  state.referenceFile = null;
  elements.saveVoice.disabled = true;
  elements.voicePlayer.pause();
  elements.voicePlayer.removeAttribute("src");
  elements.voiceSelected.classList.add("hidden");
  elements.voiceEmpty.classList.remove("hidden");
});
elements.addVoiceToggle.addEventListener("click", () => {
  const opening = elements.voiceAddPanel.classList.contains("hidden");
  elements.voiceAddPanel.classList.toggle("hidden", !opening);
  elements.addVoiceToggle.textContent = opening ? "Cancel" : "+ Add voice";
  if (opening) elements.voiceName.focus();
});
elements.voiceSelect.addEventListener("change", () => {
  const profile = state.voiceProfiles.find(
    (voice) => voice.id === elements.voiceSelect.value,
  );
  if (profile) {
    showSelectedVoice(profile);
    return;
  }
  state.selectedVoiceId = null;
  elements.selectedVoiceDetails.classList.add("hidden");
  updateStudioDashboard();
});
elements.saveVoice.addEventListener("click", async () => {
  elements.voiceSaveError.textContent = "";
  elements.voiceSaveError.classList.add("hidden");
  if (!state.referenceFile) {
    elements.voiceSaveError.textContent = "Record or upload a WAV sample first.";
    elements.voiceSaveError.classList.remove("hidden");
    return;
  }
  const payload = new FormData();
  payload.set("name", elements.voiceName.value.trim());
  payload.set("transcript", elements.referenceText.value.trim());
  payload.set("reference_audio", state.referenceFile, state.referenceFile.name);
  elements.saveVoice.disabled = true;
  elements.saveVoice.textContent = "Saving privately…";
  try {
    const response = await apiFetch("/api/voices", { method: "POST", body: payload });
    const profile = await response.json();
    const temporaryAudioUrl = elements.voicePlayer.src;
    await loadVoiceProfiles();
    elements.voiceSelect.value = profile.id;
    showSelectedVoice(profile);
    state.referenceFile = null;
    elements.voicePlayer.pause();
    elements.voicePlayer.removeAttribute("src");
    if (temporaryAudioUrl.startsWith("blob:")) URL.revokeObjectURL(temporaryAudioUrl);
    elements.voiceName.value = "";
    elements.referenceText.value = "";
    elements.voiceEmpty.classList.remove("hidden");
    elements.voiceSelected.classList.add("hidden");
    elements.addVoiceToggle.textContent = "+ Add voice";
    showToast("Voice profile saved to your private workspace.");
  } catch (error) {
    elements.voiceSaveError.textContent = error.message;
    elements.voiceSaveError.classList.remove("hidden");
  } finally {
    elements.saveVoice.textContent = "Save voice profile";
    elements.saveVoice.disabled = !state.referenceFile;
  }
});
elements.deleteVoice.addEventListener("click", async () => {
  const profile = state.voiceProfiles.find((voice) => voice.id === state.selectedVoiceId);
  if (!profile || !window.confirm(`Delete the saved voice “${profile.name}”?`)) return;
  elements.deleteVoice.disabled = true;
  try {
    await apiFetch(`/api/voices/${encodeURIComponent(profile.id)}`, { method: "DELETE" });
    state.selectedVoiceId = null;
    elements.savedVoicePlayer.pause();
    elements.savedVoicePlayer.removeAttribute("src");
    await loadVoiceProfiles();
    showToast("Voice profile deleted.");
  } catch (error) {
    showToast(`Could not delete voice profile: ${error.message}`, true);
  } finally {
    elements.deleteVoice.disabled = false;
  }
});
elements.record.addEventListener("click", beginRecording);
elements.stopRecord.addEventListener("click", () => {
  if (state.mediaRecorder?.state === "recording") state.mediaRecorder.stop();
});
elements.script.addEventListener("input", () => {
  updateScriptMetrics();
  saveLocalDraft();
  updateStudioDashboard();
});
elements.consent.addEventListener("change", updateStudioDashboard);
elements.scriptTemplateButton.addEventListener("click", () => {
  const templates = {
    video: "Hi, I’m [your name]. In this video, I’ll show you [topic]. Let’s get started.",
    tutorial: "Welcome. In this guide, we’ll walk through [task] step by step. First, [step one]. Next, [step two].",
    product: "Here’s what’s new with [product]. You can now [benefit]. Try it today and let us know what you think.",
  };
  const template = templates[$("#script-template").value];
  if (!template) {
    showToast("Choose a starter script first.", true);
    return;
  }
  if (elements.script.value.trim() && !window.confirm("Add this starter after your current script?")) return;
  const current = elements.script.value.trimEnd();
  elements.script.value = `${current ? `${current}\n\n` : ""}${template}`.slice(0, MAX_SCRIPT_CHARACTERS);
  elements.script.focus();
  elements.script.setSelectionRange(elements.script.value.length, elements.script.value.length);
  updateScriptMetrics();
  saveLocalDraft();
  updateStudioDashboard();
});
elements.scriptCleanButton.addEventListener("click", () => {
  elements.script.value = elements.script.value
    .replace(/\t/gu, " ")
    .replace(/[ ]{2,}/gu, " ")
    .replace(/ *\n */gu, "\n")
    .replace(/\n{3,}/gu, "\n\n")
    .trim();
  updateScriptMetrics();
  saveLocalDraft();
  updateStudioDashboard();
});
elements.scriptPauseButton.addEventListener("click", () => {
  const start = elements.script.selectionStart;
  const end = elements.script.selectionEnd;
  const value = elements.script.value;
  elements.script.value = `${value.slice(0, start)}\n\n${value.slice(end)}`.slice(0, MAX_SCRIPT_CHARACTERS);
  const caret = Math.min(start + 2, elements.script.value.length);
  elements.script.focus();
  elements.script.setSelectionRange(caret, caret);
  updateScriptMetrics();
  saveLocalDraft();
  updateStudioDashboard();
});
elements.scriptCopyButton.addEventListener("click", async () => {
  if (!elements.script.value) {
    showToast("Write a script before copying it.", true);
    return;
  }
  try {
    await navigator.clipboard.writeText(elements.script.value);
    showToast("Script copied.");
  } catch (error) {
    showToast(`Could not copy the script: ${error.message}`, true);
  }
});
elements.scriptSpeechButton.addEventListener("click", () => {
  if (!("speechSynthesis" in window)) {
    showToast("Device read-aloud is not available in this browser.", true);
    return;
  }
  if (!elements.script.value.trim()) {
    showToast("Write a script before reading it aloud.", true);
    return;
  }
  if (window.speechSynthesis.speaking) {
    window.speechSynthesis.cancel();
    elements.scriptSpeechButton.textContent = "Read aloud";
    return;
  }
  const utterance = new SpeechSynthesisUtterance(elements.script.value);
  utterance.onend = () => { elements.scriptSpeechButton.textContent = "Read aloud"; };
  utterance.onerror = (event) => {
    elements.scriptSpeechButton.textContent = "Read aloud";
    showToast(`Device read-aloud failed: ${event.error}`, true);
  };
  elements.scriptSpeechButton.textContent = "Stop read-aloud";
  window.speechSynthesis.speak(utterance);
});
elements.scriptClearButton.addEventListener("click", () => {
  if (!elements.script.value) return;
  if (!window.confirm("Clear the narration script? The local draft will be updated too.")) return;
  elements.script.value = "";
  updateScriptMetrics();
  saveLocalDraft();
  updateStudioDashboard();
});
elements.scriptReplaceButton.addEventListener("click", () => {
  const find = elements.scriptFind.value;
  if (!find) {
    showToast("Enter text to find.", true);
    return;
  }
  const escaped = find.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&");
  const matches = elements.script.value.match(new RegExp(escaped, "gu")) || [];
  if (!matches.length) {
    showToast("No matches found.", true);
    return;
  }
  elements.script.value = elements.script.value
    .replace(new RegExp(escaped, "gu"), () => elements.scriptReplacement.value)
    .slice(0, MAX_SCRIPT_CHARACTERS);
  updateScriptMetrics();
  saveLocalDraft();
  updateStudioDashboard();
  showToast(`Replaced ${matches.length} ${matches.length === 1 ? "match" : "matches"}.`);
});
elements.jobSearch.addEventListener("input", renderJobs);
elements.jobStatusFilter.addEventListener("change", renderJobs);
elements.jobSort.addEventListener("change", renderJobs);
document.addEventListener("change", (event) => {
  const control = event.target.closest("[data-audio-rate-control]");
  if (!control) return;
  const rate = Number(control.value);
  if (![0.75, 1, 1.25, 1.5].includes(rate)) return;
  state.playbackRate = rate;
  document.querySelectorAll("audio").forEach((audio) => { audio.playbackRate = rate; });
  if (state.workspace?.id) {
    try {
      localStorage.setItem(`mixam-playback-rate:${state.workspace.id}`, String(rate));
    } catch (error) {
      showToast(`Playback speed could not be saved on this device: ${error.message}`, true);
    }
  }
  document.querySelectorAll("[data-audio-rate-control]").forEach((item) => {
    item.value = String(rate);
    syncCustomSelect(item);
  });
});
elements.authForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.authError.textContent = "";
  const submitButton = elements.authForm.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  submitButton.textContent = state.authMode === "signup"
    ? "Creating account…"
    : "Signing in…";
  try {
    if (state.authMode === "signup") await signUp();
    else await signIn();
  } catch (error) {
    elements.authError.textContent = error.message;
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = state.authMode === "signup"
      ? "Create account"
      : "Sign in";
  }
});
elements.authModeToggle.addEventListener("click", () => {
  setAuthMode(state.authMode === "signup" ? "signin" : "signup");
});
elements.ownerAuthForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.ownerAuthError.textContent = "";
  elements.ownerAuthSubmit.disabled = true;
  elements.ownerAuthSubmit.textContent = "Checking access…";
  try {
    await signInOwner();
  } catch (error) {
    elements.ownerAuthError.textContent = error.status === 404
      ? "This private owner link is unavailable."
      : error.message;
  } finally {
    elements.ownerAuthSubmit.disabled = !ownerLinkKey;
    elements.ownerAuthSubmit.textContent = "Sign in";
  }
});
elements.kaggleTokenForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.kaggleTokenError.textContent = "";
  elements.connectKaggle.disabled = true;
  elements.connectKaggle.textContent = "Verifying token…";
  try {
    const response = await apiFetch("/api/account/kaggle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: elements.kaggleToken.value }),
    });
    const result = await response.json();
    elements.kaggleToken.value = "";
    showToast(`Kaggle connected as ${result.username}.`);
    await loadKaggleStatus();
  } catch (error) {
    elements.kaggleTokenError.textContent = error.message;
  } finally {
    elements.connectKaggle.disabled = false;
    elements.connectKaggle.textContent = "Verify and connect";
  }
});
elements.removeKaggle.addEventListener("click", async () => {
  elements.removeKaggle.disabled = true;
  try {
    await apiFetch("/api/account/kaggle", { method: "DELETE" });
    showToast("Saved Kaggle token removed.");
    await loadKaggleStatus();
  } catch (error) {
    showToast(`Could not remove Kaggle token: ${error.message}`, true);
  } finally {
    elements.removeKaggle.disabled = false;
  }
});
elements.deleteAccountToggle.addEventListener("click", () => {
  elements.deleteAccountForm.classList.toggle("hidden");
  elements.deleteAccountError.textContent = "";
});
elements.deleteAccountForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.deleteAccountError.textContent = "";
  elements.deleteAccountSubmit.disabled = true;
  try {
    await apiFetch("/api/account", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code: elements.deleteAccountCode.value,
        confirm: elements.deleteAccountConfirm.checked,
      }),
    });
    try {
      if (state.scriptDraftKey) localStorage.removeItem(state.scriptDraftKey);
      if (state.favoriteStorageKey) localStorage.removeItem(state.favoriteStorageKey);
      if (state.workspace?.id) {
        localStorage.removeItem(`mixam-playback-rate:${state.workspace.id}`);
      }
    } catch (error) {
      showToast(`Account data was deleted, but local preferences could not be cleared: ${error.message}`, true);
    }
    showToast("Your Mixam account data has been deleted.");
    window.location.reload();
  } catch (error) {
    elements.deleteAccountError.textContent = error.message;
  } finally {
    elements.deleteAccountSubmit.disabled = false;
  }
});
elements.signOut.addEventListener("click", () => void signOut());
elements.ownerSignOut.addEventListener("click", () => void signOut());

elements.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  setFormError("");
  if (!state.selectedVoiceId) {
    setFormError("Choose a saved voice profile before you generate.");
    return;
  }
  if (!elements.project.value) {
    setFormError("Choose a project before generating.");
    return;
  }
  if (!elements.consent.checked) {
    setFormError("Confirm you have permission to use this voice before generating.");
    return;
  }
  const formData = new FormData();
  formData.set("project_id", elements.project.value);
  formData.set("voice_profile_id", state.selectedVoiceId);
  formData.set("script", elements.script.value.trim());
  formData.set("consent_to_kaggle", elements.consent.checked ? "true" : "false");
  elements.generate.disabled = true;
  elements.generate.querySelector("span:nth-child(2)").textContent = "Sending to Kaggle…";
  try {
    const response = await apiFetch("/api/jobs", { method: "POST", body: formData });
    const job = await response.json();
    await loadJobs();
    startPolling(job);
    showToast("Preparing your private Kaggle job. Wait for the Open Kaggle notebook button on this job before starting Run All.");
  } catch (error) {
    setFormError(error.message);
  } finally {
    elements.generate.disabled = state.config?.supabase.enabled
      ? !state.kaggleStatus?.connected
      : !state.config?.generationAvailable;
    elements.generate.querySelector("span:nth-child(2)").textContent = "Generate voice";
  }
});

elements.jobs.addEventListener("click", async (event) => {
  const favoriteButton = event.target.closest("button[data-job-favorite]");
  if (favoriteButton) {
    const jobId = favoriteButton.dataset.jobFavorite;
    if (state.favoriteJobIds.has(jobId)) state.favoriteJobIds.delete(jobId);
    else state.favoriteJobIds.add(jobId);
    try {
      localStorage.setItem(
        state.favoriteStorageKey,
        JSON.stringify([...state.favoriteJobIds]),
      );
    } catch (error) {
      showToast(`Pinned jobs could not be saved on this device: ${error.message}`, true);
      return;
    }
    renderJobs();
    return;
  }
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const card = button.closest("[data-job-id]");
  if (!card) return;
  const jobId = card.dataset.jobId;
  const action = button.dataset.action;
  if (action === "retry-check") {
    button.disabled = true;
    try {
      await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/retry-check`, { method: "POST" });
      await loadJobs();
      showToast("Kaggle check passed. The job is Ready for Kaggle.");
    } catch (error) {
      showToast(error.message, true);
      button.disabled = false;
    }
    return;
  }
  if (action === "repair-input") {
    if (!window.confirm("Mixam will verify that the previous Kaggle run has stopped, then re-publish this job's notebook with its existing private dataset. It will not start the GPU run.")) {
      return;
    }
    button.disabled = true;
    try {
      await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/repair-input`, { method: "POST" });
      await loadJobs();
      showToast("Input repaired. Restart this Kaggle notebook session, then click Run All.");
    } catch (error) {
      showToast(error.message, true);
      button.disabled = false;
    }
    return;
  }
  if (action === "started") {
    button.disabled = true;
    try {
      await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/started`, { method: "POST" });
      await loadJobs();
      startPolling({ id: jobId });
      showToast("Job marked running. Mixam will watch for its WAV.");
    } catch (error) {
      showToast(error.message, true);
      button.disabled = false;
    }
    return;
  }
  if (action === "stopped") {
    if (!window.confirm("Use this only after Kaggle visibly shows the run has stopped or been cancelled. Mixam will keep the job, dataset, and worker reservation; it will not mark the job failed.")) {
      return;
    }
    button.disabled = true;
    try {
      await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/stopped`, { method: "POST" });
      await loadJobs();
      showToast("Job returned to queued. Its dataset is still available.");
    } catch (error) {
      showToast(error.message, true);
      button.disabled = false;
    }
    return;
  }
  if (action === "mp3") {
    await exportMp3(jobId, button);
    return;
  }
  if (action === "wav") {
    button.disabled = true;
    try {
      const response = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/audio`);
      downloadBlob(await response.blob(), `mixam-${jobId}.wav`);
    } catch (error) {
      showToast(`WAV download failed: ${error.message}`, true);
    } finally {
      button.disabled = false;
    }
  }
  if (action === "logs") {
    try {
      const response = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/logs`);
      const log = await response.text();
      downloadBlob(new Blob([log], { type: "text/plain" }), `mixam-${jobId}.log`);
    } catch (error) {
      showToast(`Could not retrieve run log: ${error.message}`, true);
    }
    return;
  }
  if (action === "fail") {
    if (!window.confirm("Mixam will mark this job failed only if Kaggle confirms this exact run has stopped. If it is still queued or running, the worker stays reserved.")) {
      return;
    }
    button.disabled = true;
    try {
      await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/fail`, { method: "POST" });
      await loadJobs();
      showToast("The stopped Kaggle run was marked failed.");
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  }
});

elements.jobs.addEventListener("change", async (event) => {
  const input = event.target.closest(".manual-wav-input");
  if (!input?.files?.[0]) return;
  const jobId = input.dataset.jobId;
  const file = input.files[0];
  input.value = "";
  if (!file.name.toLowerCase().endsWith(".wav") || file.size > 52_428_800) {
    showToast("Choose a WAV file under 50 MB.", true);
    return;
  }
  const formData = new FormData();
  formData.set("audio", file);
  try {
    await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/upload-audio`, {
      method: "POST",
      body: formData,
    });
    await loadJobs();
    showToast("WAV saved to this job. Your narration is ready.");
  } catch (error) {
    showToast(`Could not upload WAV: ${error.message}`, true);
  }
});

window.addEventListener("beforeunload", () => {
  state.audioUrls.forEach((url) => URL.revokeObjectURL(url));
  state.mediaStream?.getTracks().forEach((track) => track.stop());
  state.pollTimers.forEach((timer) => window.clearInterval(timer));
});

function showAuthRoute(ownerRoute = false) {
  elements.routeLoading.classList.add("hidden");
  elements.app.dataset.route = ownerRoute ? "owner" : "login";
  elements.app.classList.add("auth-pending", "workspace-locked");
  elements.app.classList.remove("studio-open", "owner-open", "guide-open");
  elements.topbar.classList.add("hidden");
  elements.studioShell.classList.remove("hidden");
  elements.ownerPanel.classList.add("hidden");
  elements.guideView.classList.add("hidden");
  elements.notFoundPanel.classList.add("hidden");
  elements.authPanel.classList.remove("hidden");
  elements.authForm.classList.toggle("hidden", ownerRoute);
  elements.ownerAuthForm.classList.toggle("hidden", !ownerRoute);
  elements.authNameLabel.classList.toggle("hidden", ownerRoute);
  elements.authName.classList.toggle("hidden", ownerRoute);
  elements.authModeToggle.classList.toggle("hidden", ownerRoute);
  elements.authHome.classList.toggle("hidden", ownerRoute);
  $("#auth-title").textContent = ownerRoute ? "Owner access" : "Enter the studio";
  elements.authError.textContent = "";
  elements.ownerAuthError.textContent = "";
  setAuthMode("signin");

  if (ownerRoute) {
    elements.ownerAuthCode.disabled = !state.config?.supabase.enabled;
    elements.ownerAuthSubmit.disabled = !state.config?.supabase.enabled;
    setBadge("PRIVATE OWNER ACCESS", false);
    elements.footerStatus.textContent = "Enter your access code to continue";
    return;
  }

  elements.authName.required = true;
  elements.authCode.required = true;
  setBadge("WORKSPACE LOCKED", false);
  elements.footerStatus.textContent = "Enter your access code to open your workspace";
}

async function getCurrentSession() {
  try {
    const response = await apiFetch("/api/auth/session");
    return await response.json();
  } catch (error) {
    if (error.status === 401) return null;
    throw error;
  }
}

async function initialize() {
  resolveRoute();
  setupRouteCustomSelects();
  if (isGuideRoute) {
    showGuideRoute();
    return;
  }
  if (isLandingRoute) {
    elements.app.dataset.route = "landing";
    if (document.querySelector("#landing-root .public-landing")) {
      elements.routeLoading.classList.add("hidden");
    } else {
      window.addEventListener(
        "mixam:landing-ready",
        () => elements.routeLoading.classList.add("hidden"),
        { once: true },
      );
    }
    return;
  }
  try {
    let session = null;
    if (isStudioRoute || (isOwnerRoute && !ownerLinkKey)) {
      const results = await Promise.all([loadConfig(), getCurrentSession()]);
      session = results[1];
    } else {
      await loadConfig();
    }
    if (isLoginRoute) {
      showAuthRoute(false);
      return;
    }
    if (isOwnerRoute) {
      if (!state.config.supabase.enabled) {
        showNotFound();
        return;
      }
      if (ownerLinkKey) {
        showAuthRoute(true);
        return;
      }
      if (session) {
        if (session.account?.isOwner === true) {
          await openWorkspace(session);
        } else {
          showNotFound();
        }
        return;
      }
      const ownerSessionEnded =
        sessionStorage.getItem(OWNER_SESSION_MARKER) !== null;
      sessionStorage.removeItem(OWNER_SESSION_MARKER);
      showNotFound(
        ownerSessionEnded ? "Open your private link to sign in again." : "",
      );
      return;
    }
    if (isStudioRoute) {
      if (!state.config.supabase.enabled) {
        window.location.replace("/login");
        return;
      }
      if (!session) {
        window.location.replace("/login");
        return;
      }
      elements.app.dataset.route = "studio";
      await openWorkspace(session);
      return;
    }
    showNotFound();
  } catch (error) {
    if (isOwnerRoute) {
      showNotFound();
    } else if (isLoginRoute) {
      showAuthRoute(false);
      elements.authError.textContent = `Mixam API unavailable: ${error.message}`;
    } else {
      window.location.replace("/login");
    }
  }
}

void initialize();
