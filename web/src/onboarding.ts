/**
 * T-022: Hosted demo project bootstrap, server-persisted 7-step first-run guide,
 * and "Sample project, sample figures" badge.
 *
 * - Guide state (dismissed + current step) is stored per user on the server (/api/onboarding/guide),
 *   never in localStorage.
 * - Keyboard accessible (Escape closes, ArrowRight/ArrowLeft navigate, focus managed).
 * - Respects prefers-reduced-motion.
 */
import { getAuthHeaders } from "./api";
import { t } from "./i18n";

export interface OnboardingState {
  hosted: boolean;
  demo_seeded: boolean;
  demo_project_id: number | null;
  demo_exists: boolean;
  demo_outdated?: boolean;
  guide_dismissed: boolean;
  guide_step: number;
}

export interface OnboardingOptions {
  isHosted: () => boolean;
  canEdit: () => boolean;
  getProjectId: () => number | null;
  getProjectName: () => string;
  reloadProjects: (preferredId?: number) => Promise<void>;
  openUpload: () => void;
}

interface GuideStep {
  id: string;
  titleKey: string;
  bodyKey: string;
  target: string;
}

export const GUIDE_STEPS: GuideStep[] = [
  {
    id: "model",
    titleKey: "onboarding.steps.modelTitle",
    bodyKey: "onboarding.steps.modelBody",
    target: "#viewer-container",
  },
  {
    id: "filter",
    titleKey: "onboarding.steps.filterTitle",
    bodyKey: "onboarding.steps.filterBody",
    target: "#menu-data-btn",
  },
  {
    id: "schedule",
    titleKey: "onboarding.steps.scheduleTitle",
    bodyKey: "onboarding.steps.scheduleBody",
    target: "#menu-project-btn",
  },
  {
    id: "issue",
    titleKey: "onboarding.steps.issueTitle",
    bodyKey: "onboarding.steps.issueBody",
    target: "#menu-project-btn",
  },
  {
    id: "progress4d",
    titleKey: "onboarding.steps.progress4dTitle",
    bodyKey: "onboarding.steps.progress4dBody",
    target: "#menu-project-btn",
  },
  {
    id: "boq",
    titleKey: "onboarding.steps.boqTitle",
    bodyKey: "onboarding.steps.boqBody",
    target: "#menu-project-btn",
  },
  {
    id: "render",
    titleKey: "onboarding.steps.renderTitle",
    bodyKey: "onboarding.steps.renderBody",
    target: "#render-toggle-btn",
  },
];

export interface OnboardingController {
  bootstrap: () => Promise<number | null>;
  maybeStartGuide: () => void;
  startTour: (step?: number) => void;
  closeTour: (persistDismiss?: boolean) => Promise<void>;
  openDemoProject: (recreate?: boolean) => Promise<number | null>;
  onProjectChanged: () => void;
  getState: () => OnboardingState;
}

export function setupOnboarding(opts: OnboardingOptions): OnboardingController {
  let state: OnboardingState = {
    hosted: opts.isHosted(),
    demo_seeded: false,
    demo_project_id: null,
    demo_exists: false,
    guide_dismissed: true,
    guide_step: 0,
  };

  let active = false;
  let stepIndex = 0;

  injectStyles();
  const spotlight = ensureSpotlight();
  const card = ensureGuideCard();
  const demoBanner = ensureDemoBanner();

  const titleEl = card.querySelector("#onboarding-step-title") as HTMLElement;
  const bodyEl = card.querySelector("#onboarding-step-body") as HTMLElement;
  const counterEl = card.querySelector("#onboarding-step-counter") as HTMLElement;
  const backBtn = card.querySelector("#onboarding-back-btn") as HTMLButtonElement;
  const nextBtn = card.querySelector("#onboarding-next-btn") as HTMLButtonElement;
  const skipBtn = card.querySelector("#onboarding-skip-btn") as HTMLButtonElement;
  const dontShowCb = card.querySelector("#onboarding-dont-show") as HTMLInputElement;

  async function fetchState(): Promise<OnboardingState> {
    try {
      const r = await fetch("/api/onboarding", { headers: getAuthHeaders() });
      if (r.ok) {
        state = await r.json();
      }
    } catch {
      /* keep fallback state */
    }
    return state;
  }

  async function saveGuideState(patch: { guide_dismissed?: boolean; guide_step?: number }): Promise<void> {
    if (patch.guide_dismissed !== undefined) state.guide_dismissed = patch.guide_dismissed;
    if (patch.guide_step !== undefined) state.guide_step = patch.guide_step;
    try {
      await fetch("/api/onboarding/guide", {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(patch),
      });
    } catch {
      /* non-fatal */
    }
  }

  async function openDemoProject(recreate = true): Promise<number | null> {
    if (!opts.isHosted() || !opts.canEdit()) return null;
    try {
      const r = await fetch("/api/onboarding/ensure-demo", {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ recreate }),
      });
      if (!r.ok) return null;
      const data = await r.json();
      if (data.project_id) {
        state.demo_seeded = true;
        state.demo_project_id = data.project_id;
        state.demo_exists = true;
        await opts.reloadProjects(data.project_id);
        onProjectChanged();
        return data.project_id;
      }
    } catch {
      /* ignore */
    }
    return null;
  }

  async function bootstrap(): Promise<number | null> {
    await fetchState();
    if (!state.hosted) return null;
    // first visit: make the demo; an account with the old generated demo gets the Duplex Apartment (old one kept)
    const upgrade = Boolean(state.demo_outdated);
    if ((!state.demo_seeded || upgrade) && opts.canEdit()) {
      try {
        const r = await fetch("/api/onboarding/ensure-demo", {
          method: "POST",
          headers: getAuthHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ recreate: false, upgrade }),
        });
        if (r.ok) {
          const data = await r.json();
          state.demo_seeded = true;
          state.demo_project_id = data.project_id ?? null;
          state.demo_exists = Boolean(data.project_id);
          state.demo_outdated = false;
          return state.demo_project_id;
        }
      } catch {
        /* ignore */
      }
    }
    return state.demo_exists ? state.demo_project_id : null;
  }

  function positionSpotlightAndCard(): void {
    const step = GUIDE_STEPS[stepIndex];
    const target = (document.querySelector(step.target) || document.querySelector("#viewer-container")) as HTMLElement | null;
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    if (target && target.offsetWidth > 0 && target.offsetHeight > 0 && step.target !== "#viewer-container") {
      const rect = target.getBoundingClientRect();
      spotlight.style.display = "block";
      spotlight.style.left = `${Math.max(2, rect.left - 4)}px`;
      spotlight.style.top = `${Math.max(2, rect.top - 4)}px`;
      spotlight.style.width = `${Math.min(vw - 4, rect.width + 8)}px`;
      spotlight.style.height = `${Math.min(vh - 4, rect.height + 8)}px`;
    } else {
      spotlight.style.display = "none";
    }

    // Keep card cleanly inside both desktop (1440x900) and phone (390x844) viewports with zero horizontal overflow
    if (vw <= 640) {
      card.style.left = "12px";
      card.style.right = "12px";
      card.style.bottom = "16px";
      card.style.top = "auto";
      card.style.transform = "none";
    } else {
      card.style.left = "50%";
      card.style.right = "auto";
      card.style.bottom = "24px";
      card.style.top = "auto";
      card.style.transform = "translateX(-50%)";
    }
  }

  function renderStep(): void {
    const step = GUIDE_STEPS[stepIndex];
    counterEl.textContent = t("onboarding.stepCounter", { current: stepIndex + 1, total: GUIDE_STEPS.length });
    titleEl.textContent = t(step.titleKey);
    bodyEl.textContent = t(step.bodyKey);
    skipBtn.textContent = t("onboarding.skip");
    backBtn.textContent = t("onboarding.back");
    backBtn.disabled = stepIndex === 0;
    nextBtn.textContent = stepIndex === GUIDE_STEPS.length - 1 ? t("onboarding.done") : t("onboarding.next");
    const dontShowLabel = card.querySelector("#onboarding-dont-show-label");
    if (dontShowLabel) dontShowLabel.textContent = t("onboarding.dontShowAgain");
    dontShowCb.checked = state.guide_dismissed;
    positionSpotlightAndCard();
  }

  window.addEventListener("mt:lang-change", () => {
    demoBanner.textContent = t("onboarding.demoBanner");
    if (active) renderStep();
  });

  function startTour(fromStep = 0): void {
    stepIndex = Math.max(0, Math.min(GUIDE_STEPS.length - 1, fromStep));
    active = true;
    card.style.display = "flex";
    renderStep();
    nextBtn.focus();
  }

  async function closeTour(persistDismiss?: boolean): Promise<void> {
    active = false;
    card.style.display = "none";
    spotlight.style.display = "none";
    const dismiss = persistDismiss !== undefined ? persistDismiss : dontShowCb.checked;
    await saveGuideState({ guide_dismissed: dismiss, guide_step: stepIndex });
  }

  function maybeStartGuide(): void {
    if (!state.hosted) return;
    if (state.guide_dismissed) return;
    startTour(Math.min(state.guide_step || 0, GUIDE_STEPS.length - 1));
  }

  function onProjectChanged(): void {
    const pid = opts.getProjectId();
    const name = opts.getProjectName() || "";
    const isDemo = Boolean(
      (state.demo_project_id && pid === state.demo_project_id) ||
      /sample project,\s*sample figures/i.test(name),
    );
    demoBanner.style.display = isDemo ? "inline-flex" : "none";
  }

  backBtn.addEventListener("click", async () => {
    if (stepIndex > 0) {
      stepIndex -= 1;
      renderStep();
      await saveGuideState({ guide_step: stepIndex });
    }
  });

  nextBtn.addEventListener("click", async () => {
    if (stepIndex < GUIDE_STEPS.length - 1) {
      stepIndex += 1;
      renderStep();
      await saveGuideState({ guide_step: stepIndex });
    } else {
      await closeTour(true);
    }
  });

  skipBtn.addEventListener("click", async () => {
    await closeTour(dontShowCb.checked || true);
  });

  dontShowCb.addEventListener("change", async () => {
    await saveGuideState({ guide_dismissed: dontShowCb.checked, guide_step: stepIndex });
  });

  window.addEventListener("resize", () => {
    if (active) positionSpotlightAndCard();
  });

  window.addEventListener("keydown", (e: KeyboardEvent) => {
    if (!active) return;
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      void closeTour(dontShowCb.checked);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      nextBtn.click();
    } else if (e.key === "ArrowLeft" && stepIndex > 0) {
      e.preventDefault();
      backBtn.click();
    }
  });

  // Wire "Take the tour" inside Help dialog
  const takeTourBtn = document.getElementById("help-take-tour-btn");
  takeTourBtn?.addEventListener("click", () => {
    const helpOverlay = document.getElementById("help-overlay");
    if (helpOverlay) helpOverlay.style.display = "none";
    startTour(0);
  });

  const controller: OnboardingController = {
    bootstrap,
    maybeStartGuide,
    startTour,
    closeTour,
    openDemoProject,
    onProjectChanged,
    getState: () => ({ ...state }),
  };

  (window as any).__mtOnboarding = {
    ...controller,
    isActive: () => active,
    currentStep: () => stepIndex,
    totalSteps: GUIDE_STEPS.length,
    openUpload: opts.openUpload,
  };

  return controller;
}

function injectStyles(): void {
  if (document.getElementById("mt-onboarding-styles")) return;
  const st = document.createElement("style");
  st.id = "mt-onboarding-styles";
  st.textContent = `
    #onboarding-spotlight {
      position: fixed;
      z-index: 230;
      pointer-events: none;
      border: 2px solid #38bdf8;
      border-radius: 8px;
      box-shadow: 0 0 0 4px rgba(56, 189, 248, 0.25);
      transition: all 0.2s ease;
      display: none;
    }
    #onboarding-guide {
      position: fixed;
      z-index: 240;
      display: none;
      flex-direction: column;
      gap: 10px;
      width: min(460px, calc(100vw - 24px));
      max-width: calc(100vw - 24px);
      background: #0f172a;
      color: #f8fafc;
      border: 1px solid #38bdf8;
      border-radius: 12px;
      padding: 16px 18px;
      box-shadow: 0 20px 44px rgba(0, 0, 0, 0.65);
      box-sizing: border-box;
    }
    .ob-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .ob-counter { font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; color: #38bdf8; }
    #onboarding-step-title { margin: 0; font-size: 15px; font-weight: 600; color: #ffffff; }
    #onboarding-step-body { margin: 0; font-size: 13px; line-height: 1.5; color: #cbd5e1; }
    .ob-foot { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-top: 4px; }
    .ob-check { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: #94a3b8; cursor: pointer; }
    .ob-actions { display: flex; align-items: center; gap: 6px; }
    #demo-project-banner {
      position: absolute;
      inset-inline-start: 12px;
      top: 52px;
      z-index: 25;
      display: none;
      align-items: center;
      gap: 6px;
      padding: 5px 10px;
      border-radius: 999px;
      background: rgba(15, 23, 42, 0.88);
      border: 1px solid #f59e0b;
      color: #fde68a;
      font-size: 11px;
      font-weight: 600;
      pointer-events: none;
    }
    #viewer-empty-state {
      display: none;
      position: fixed;
      inset: 60px 0 0 0;
      align-items: center;
      justify-content: center;
      padding: 16px;
      pointer-events: none;
      z-index: 20;
      box-sizing: border-box;
    }
    #viewer-empty-state .empty-state-card {
      pointer-events: auto;
      width: min(320px, calc(100vw - 32px));
      background: rgba(15, 23, 42, 0.92);
      border: 1px solid #334155;
      border-radius: 12px;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.5);
      box-sizing: border-box;
    }
    @media (max-width: 900px) {
      #viewer-empty-state {
        display: flex;
      }
    }
    .empty-state-card {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 8px;
      padding: 24px 16px;
      text-align: center;
      color: #94a3b8;
      font-size: 13px;
      line-height: 1.5;
    }
    .empty-state-card .empty-title { color: #e2e8f0; font-weight: 600; font-size: 14px; }
    .empty-state-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin-top: 4px; }
    @media (prefers-reduced-motion: reduce) {
      #onboarding-spotlight, #onboarding-guide { transition: none !important; animation: none !important; }
    }
  `;
  document.head.appendChild(st);
}

function ensureSpotlight(): HTMLElement {
  let el = document.getElementById("onboarding-spotlight");
  if (!el) {
    el = document.createElement("div");
    el.id = "onboarding-spotlight";
    el.setAttribute("aria-hidden", "true");
    document.body.appendChild(el);
  }
  return el;
}

function ensureGuideCard(): HTMLElement {
  let el = document.getElementById("onboarding-guide");
  if (!el) {
    el = document.createElement("div");
    el.id = "onboarding-guide";
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-modal", "false");
    el.setAttribute("aria-labelledby", "onboarding-step-title");
    el.innerHTML = `
      <div class="ob-top">
        <span id="onboarding-step-counter" class="ob-counter">Step 1 of 7</span>
        <button id="onboarding-skip-btn" type="button" class="app-btn" style="padding: 3px 8px; font-size: 11px;">Skip</button>
      </div>
      <h3 id="onboarding-step-title"></h3>
      <p id="onboarding-step-body"></p>
      <div class="ob-foot">
        <label class="ob-check">
          <input type="checkbox" id="onboarding-dont-show" />
          <span id="onboarding-dont-show-label" data-i18n="onboarding.dontShowAgain">Don't show again</span>
        </label>
        <div class="ob-actions">
          <button id="onboarding-back-btn" type="button" class="app-btn" style="padding: 5px 10px; font-size: 12px;">← Back</button>
          <button id="onboarding-next-btn" type="button" class="app-btn app-btn-primary" style="padding: 5px 12px; font-size: 12px;">Next →</button>
        </div>
      </div>
    `;
    document.body.appendChild(el);
  }
  return el;
}

function ensureDemoBanner(): HTMLElement {
  let el = document.getElementById("demo-project-banner");
  if (!el) {
    el = document.createElement("div");
    el.id = "demo-project-banner";
    el.dataset.i18n = "onboarding.demoBanner";
    el.textContent = t("onboarding.demoBanner");
    const container = document.getElementById("viewer-container") || document.body;
    container.appendChild(el);
  }
  return el;
}
