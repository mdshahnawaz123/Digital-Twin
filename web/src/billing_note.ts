// Web version: says in the user menu when something is up with the person's own subscription (a failed payment, an end date, a pause).
// Nothing is said while all is well, and no price or limit is written here: the link goes to the account pages.
import type { Billing } from "./api";
import { formatDate, getLang, t } from "./i18n";
import { toast } from "./ui";

/** The words for a state, or null when there is nothing to say. */
export function billingWords(b: Billing | null | undefined): { text: string; link: string; urgent: boolean } | null {
  if (!b) return null;
  if (b.state === "past_due") return { text: t(b.active ? "billing.pastDue" : "billing.pastDueStopped"), link: t("billing.updateCard"), urgent: true };
  if (b.state === "paused") return { text: t("billing.paused"), link: t("billing.manage"), urgent: true };
  if (b.state === "ending") return { text: b.ends_at ? t("billing.ending", { day: formatDate(b.ends_at) }) : t("billing.endingSoon"), link: t("billing.manage"), urgent: false };
  if (b.state === "ended") return { text: t("billing.ended"), link: t("billing.plans"), urgent: false };
  return null;
}

/** The account pages in the language of the screen (the page with the plans is in English only). */
export function accountLink(url: string): string {
  return getLang() === "ar" && !/\/pricing\b/.test(url) ? `${url}${url.includes("?") ? "&" : "?"}lang=ar` : url;
}

let last: Billing | null = null;
let told = "";

export function showBilling(b: Billing | null | undefined): void {
  last = b || null;
  const words = billingWords(last);
  const box = document.getElementById("billing-note");
  const button = document.getElementById("menu-user-btn");
  if (!box || !button) return;
  box.hidden = !words;
  button.classList.toggle("needs-look", !!words?.urgent);
  button.setAttribute("aria-label", words?.urgent ? `${t("header.systemUserTitle")}. ${words.text}` : t("header.systemUserTitle"));
  if (!words || !last) return;
  const text = document.createElement("span");
  text.textContent = words.text;
  const link = document.createElement("a");
  link.href = accountLink(last.url);
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = words.link;
  box.replaceChildren(text, link);
  if (words.urgent && told !== last.state) {
    told = last.state;          // said once per visit; the menu keeps showing it
    toast(words.text, "warn");
  }
}

if (typeof window !== "undefined") window.addEventListener("mt:lang-change", () => showBilling(last));
