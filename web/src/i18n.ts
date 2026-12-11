/**
 * T-023: Lightweight zero-dependency i18n, RTL direction, and Intl formatting layer.
 *
 * - Supports English ("en") and Arabic ("ar") with <html lang dir>.
 * - Persists choice per user on the server via GET/PATCH /api/preferences (both in-house & web),
 *   falling back to browser language when no server preference has been saved.
 * - Uses Intl.NumberFormat / Intl.DateTimeFormat with Western digits by default and an optional
 *   Arabic-Indic digits toggle. Units (m², AED) are preserved.
 * - Never sends strings or data to any external translation service.
 */
import enLocale from "./locales/en.json";
import arLocale from "./locales/ar.json";
import { getAuthHeaders } from "./api";

export type Lang = "en" | "ar";

type LocaleTree = Record<string, any>;

const LOCALES: Record<Lang, LocaleTree> = {
  en: enLocale as LocaleTree,
  ar: arLocale as LocaleTree,
};

let currentLang: Lang = "en";
let arabicIndicDigits = false;

export function flattenKeys(tree: LocaleTree, prefix = ""): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(tree)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) {
      Object.assign(out, flattenKeys(v as LocaleTree, key));
    } else if (typeof v === "string") {
      out[key] = v;
    }
  }
  return out;
}

const FLAT: Record<Lang, Record<string, string>> = {
  en: flattenKeys(LOCALES.en),
  ar: flattenKeys(LOCALES.ar),
};

export function getLang(): Lang {
  return currentLang;
}

export function isRtl(): boolean {
  return currentLang === "ar";
}

export function getArabicIndicDigits(): boolean {
  return arabicIndicDigits;
}

export function t(key: string, params?: Record<string, string | number>): string {
  const raw = FLAT[currentLang][key] ?? FLAT.en[key] ?? key;
  if (!params) return raw;
  return raw.replace(/\{(\w+)\}/g, (_, name: string) =>
    params[name] !== undefined && params[name] !== null ? String(params[name]) : `{${name}}`
  );
}

function intlLocaleFor(lang: Lang, useArabicIndic: boolean): string {
  if (lang === "ar") {
    return useArabicIndic ? "ar-AE-u-nu-arab" : "ar-AE-u-nu-latn";
  }
  return "en-GB";
}

export function formatNumber(
  value: number,
  options?: Intl.NumberFormatOptions,
  lang: Lang = currentLang,
  useArabicIndic: boolean = arabicIndicDigits
): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return new Intl.NumberFormat(intlLocaleFor(lang, useArabicIndic), options).format(value);
}

export function formatArea(
  m2: number,
  decimals = 2,
  lang: Lang = currentLang,
  useArabicIndic: boolean = arabicIndicDigits
): string {
  if (typeof m2 !== "number" || !Number.isFinite(m2)) return "—";
  const formatted = formatNumber(
    m2,
    { minimumFractionDigits: decimals, maximumFractionDigits: decimals },
    lang,
    useArabicIndic
  );
  return `${formatted} m²`;
}

export function formatCurrency(
  amount: number,
  currency = "AED",
  lang: Lang = currentLang,
  useArabicIndic: boolean = arabicIndicDigits
): string {
  if (typeof amount !== "number" || !Number.isFinite(amount)) return "—";
  const formatted = formatNumber(
    amount,
    { maximumFractionDigits: 0 },
    lang,
    useArabicIndic
  );
  return `${currency} ${formatted}`;
}

export function formatDate(
  value: Date | string | number,
  options: Intl.DateTimeFormatOptions = { year: "numeric", month: "short", day: "numeric" },
  lang: Lang = currentLang,
  useArabicIndic: boolean = arabicIndicDigits
): string {
  const dt = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(dt.getTime())) return String(value ?? "");
  return new Intl.DateTimeFormat(intlLocaleFor(lang, useArabicIndic), options).format(dt);
}

export function detectBrowserLang(): Lang {
  if (typeof navigator === "undefined") return "en";
  const langs = Array.isArray(navigator.languages) && navigator.languages.length
    ? navigator.languages
    : [navigator.language || "en"];
  for (const l of langs) {
    if (String(l || "").toLowerCase().startsWith("ar")) return "ar";
    if (String(l || "").toLowerCase().startsWith("en")) return "en";
  }
  return "en";
}

export function applyDocumentDirection(): void {
  if (typeof document === "undefined") return;
  const html = document.documentElement;
  html.lang = currentLang;
  html.dir = currentLang === "ar" ? "rtl" : "ltr";
  html.dataset.lang = currentLang;
  document.title = t("header.appTitle");
}

export function applyI18nToDom(root?: ParentNode): void {
  if (typeof document === "undefined") return;
  const target: ParentNode = root ?? document;
  applyDocumentDirection();

  target.querySelectorAll<HTMLElement>("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    if (!key) return;
    // Preserve child <kbd> / <span class="badge"> if element uses data-i18n-text-node
    if (el.dataset.i18nMode === "first-text") {
      for (const node of Array.from(el.childNodes)) {
        if (node.nodeType === Node.TEXT_NODE && node.textContent && node.textContent.trim()) {
          node.textContent = `${t(key)} `;
          return;
        }
      }
      el.insertBefore(document.createTextNode(`${t(key)} `), el.firstChild);
    } else {
      el.textContent = t(key);
    }
  });

  target.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("[data-i18n-placeholder]").forEach((el) => {
    const key = el.dataset.i18nPlaceholder;
    if (key) el.placeholder = t(key);
  });

  target.querySelectorAll<HTMLElement>("[data-i18n-title]").forEach((el) => {
    const key = el.dataset.i18nTitle;
    if (key) el.title = t(key);
  });

  target.querySelectorAll<HTMLElement>("[data-i18n-aria]").forEach((el) => {
    const key = el.dataset.i18nAria;
    if (key) el.setAttribute("aria-label", t(key));
  });

  const switchBtn = document.getElementById("lang-switch-btn");
  if (switchBtn) {
    switchBtn.textContent = currentLang === "ar" ? t("language.shortEnglish") : t("language.shortArabic");
    switchBtn.title = t("language.switchTooltip");
    switchBtn.setAttribute("aria-label", t("language.switchTooltip"));
  }
  const menuSwitchBtn = document.getElementById("menu-lang-switch-btn");
  if (menuSwitchBtn) {
    menuSwitchBtn.textContent = currentLang === "ar"
      ? `🌐 ${t("language.switchToEnglish")}`
      : `🌐 ${t("language.switchToArabic")}`;
  }
  const digitsCb = document.getElementById("arabic-indic-digits-cb") as HTMLInputElement | null;
  if (digitsCb) {
    digitsCb.checked = arabicIndicDigits;
  }
}

async function persistPreferences(): Promise<void> {
  if (typeof fetch === "undefined") return;
  try {
    await fetch("/api/preferences", {
      method: "PATCH",
      headers: getAuthHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        lang: currentLang,
        arabic_indic_digits: arabicIndicDigits,
      }),
    });
  } catch {
    /* non-fatal when offline or unauthenticated */
  }
}

export async function setLang(
  lang: Lang,
  opts: { persist?: boolean; arabicIndicDigits?: boolean } = {}
): Promise<void> {
  currentLang = lang === "ar" ? "ar" : "en";
  if (opts.arabicIndicDigits !== undefined) {
    arabicIndicDigits = !!opts.arabicIndicDigits;
  }
  applyI18nToDom();
  if (typeof window !== "undefined") {
    window.dispatchEvent(
      new CustomEvent("mt:lang-change", {
        detail: { lang: currentLang, dir: isRtl() ? "rtl" : "ltr", arabicIndicDigits },
      })
    );
  }
  if (opts.persist !== false) {
    await persistPreferences();
  }
}

export async function setArabicIndicDigits(enabled: boolean, persist = true): Promise<void> {
  arabicIndicDigits = !!enabled;
  applyI18nToDom();
  if (typeof window !== "undefined") {
    window.dispatchEvent(
      new CustomEvent("mt:lang-change", {
        detail: { lang: currentLang, dir: isRtl() ? "rtl" : "ltr", arabicIndicDigits },
      })
    );
  }
  if (persist) {
    await persistPreferences();
  }
}

export async function initI18n(): Promise<Lang> {
  let serverLang: Lang | null = null;
  let serverDigits = false;
  if (typeof fetch !== "undefined") {
    try {
      const r = await fetch("/api/preferences", { headers: getAuthHeaders() });
      if (r.ok) {
        const data = await r.json();
        if (data?.lang === "ar" || data?.lang === "en") {
          serverLang = data.lang;
        }
        serverDigits = !!data?.arabic_indic_digits;
      }
    } catch {
      /* fallback to browser language */
    }
  }
  currentLang = serverLang ?? detectBrowserLang();
  arabicIndicDigits = serverDigits;
  applyI18nToDom();

  if (typeof window !== "undefined") {
    (window as any).__mtI18n = {
      t,
      getLang,
      setLang,
      isRtl,
      getArabicIndicDigits,
      setArabicIndicDigits,
      formatNumber,
      formatArea,
      formatCurrency,
      formatDate,
    };
  }
  return currentLang;
}
