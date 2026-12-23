/**
 * Shared assistant configuration.
 *
 * The assistant is English-only by product decision. Keeping the option list
 * to a single entry means both the full chat page and the floating widget use
 * the same greeting, sample question and request language.
 */

import type { ChatLanguage } from "../types";

export const DEFAULT_LANGUAGE: ChatLanguage = "en";
export const LANGUAGE_STORAGE_KEY = "freshguard.chat.language";
export const MAX_MESSAGE_LENGTH = 500;

export interface LanguageOption {
  value: ChatLanguage;
  label: string;
  /** Short label used in narrow headers. */
  short: string;
  /** A representative question rendered under "Try asking". */
  sample: string;
  /** First message shown in an empty conversation. */
  greeting: string;
}

export const LANGUAGES: LanguageOption[] = [
  {
    value: "en",
    label: "English",
    short: "EN",
    sample: "How long can I keep cooked rice in the fridge?",
    greeting: "Hi! Ask me anything about storing, freezing or rescuing food.",
  },
];

export const SUGGESTIONS = [
  "What is FreshGuard?",
  "Show me the food I have in the fridge",
  "What categories do I have?",
  "How should I store leftovers safely?",
  "Which foods should never go in the fridge?",
  "How do I keep vegetables fresh for longer?",
  "What temperature should my fridge be?",
];

export function languageOption(_value: ChatLanguage = DEFAULT_LANGUAGE): LanguageOption {
  return LANGUAGES[0];
}

export function loadPreferredLanguage(): ChatLanguage {
  return DEFAULT_LANGUAGE;
}

export function savePreferredLanguage(_language: ChatLanguage): void {
  // No-op: there is only one supported language.
}
