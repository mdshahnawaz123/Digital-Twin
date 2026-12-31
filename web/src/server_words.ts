// What the server says, in the language of the screen. The server answers in English; the messages that people of the web version meet most
// (credits, signing in, permissions, confidential) are looked up here. Others are shown as they come.
import { getLang, t } from "./i18n";

export const SERVER_WORDS: ReadonlyArray<readonly [string, string]> = [
  ["server.usedUp", "Your {n} free credits are used up. Subscribe to keep using ArchiTwin Concept and ArchiTwin Hub."],
  ["server.usedUpAny", "Your free credits are used up. Subscribe to keep using ArchiTwin Concept and ArchiTwin Hub."],
  ["server.usedUpShort", "Your free credits are used up."],
  ["server.signInAgain", "Please sign in again."],
  ["server.notSignedIn", "Authentication required"],
  ["server.creditsUnknown", "Credits could not be checked. Try again."],
  ["server.tooOld", "Invalid or missing CSRF token"],
  ["server.viewOnly", "This is a view-only link"],
  ["server.notAllowed", "Forbidden: role '{n})"],
  ["server.noProject", "Project not found"],
  ["server.noModel", "Model not found"],
  ["server.confidential", "This design is from a confidential project. Choose a project that was made as confidential."],
  ["server.already", "This package is already in the project"],
  ["server.noPrices", "Your role cannot see sales values"],
];

export function serverWords(detail: string): string {
  if (getLang() !== "ar" || !detail) return detail;
  for (const [key, english] of SERVER_WORDS) {
    const [before, after] = english.split("{n}");
    if (after === undefined ? detail === english : detail.startsWith(before) && detail.endsWith(after)) {
      return t(key, after === undefined ? undefined : { n: detail.slice(before.length, detail.length - after.length) });
    }
  }
  return detail;
}
