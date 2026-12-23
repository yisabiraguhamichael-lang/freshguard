import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import {
  DEFAULT_LANGUAGE,
  MAX_MESSAGE_LENGTH,
  SUGGESTIONS,
  languageOption,
} from "../chat/options";
import { formatDateTime } from "../utils/format";
import { Icon } from "./Icon";
import { Spinner, cx } from "./ui";
import type { ChatMessage } from "../types";

const SEEN_KEY = "freshguard.chatWidget.seen";

/**
 * Merge server history with messages already shown locally.
 *
 * The API returns newest-first; the widget renders oldest-first. Sorting by
 * timestamp (then id) keeps a freshly loaded page and a long-open widget in the
 * same order without duplicating a reply.
 */
function mergeMessages(current: ChatMessage[], incoming: ChatMessage[]): ChatMessage[] {
  const byId = new Map<number, ChatMessage>();
  for (const item of [...incoming, ...current]) byId.set(item.id, item);
  return [...byId.values()].sort((a, b) => {
    const delta = new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime();
    return delta !== 0 ? delta : a.id - b.id;
  });
}

/**
 * Enterprise-style floating assistant.
 *
 * Mounted once in AppLayout, so the launcher is available on every authenticated
 * page. The conversation is the same one shown on the full assistant page: both
 * surfaces read and write /api/chat/.
 */
export function ChatWidget() {
  const location = useLocation();
  const onAssistantPage = location.pathname === "/assistant";

  const [open, setOpen] = useState(false);
  const [attention, setAttention] = useState(() => {
    try {
      return localStorage.getItem(SEEN_KEY) !== "1";
    } catch {
      return true;
    }
  });
  const [history, setHistory] = useState<ChatMessage[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [minimized, setMinimized] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [clearing, setClearing] = useState(false);

  const launcherRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const loadedRef = useRef(false);
  const requestInFlightRef = useRef(false);
  const copyTimerRef = useRef<number | null>(null);

  const option = languageOption(DEFAULT_LANGUAGE);

  const loadHistory = useCallback(async (silent = false) => {
    if (requestInFlightRef.current) return;
    requestInFlightRef.current = true;
    if (!silent) setHistoryLoading(true);
    setHistoryError(null);
    try {
      const messages = await api.chat.list();
      setHistory((current) => mergeMessages(current, messages));
    } catch (caught) {
      setHistoryError(errorMessage(caught));
    } finally {
      requestInFlightRef.current = false;
      setHistoryLoading(false);
    }
  }, []);

  const openPanel = useCallback(() => {
    setOpen(true);
    setAttention(false);
    try {
      localStorage.setItem(SEEN_KEY, "1");
    } catch {
      // The badge is a hint, not a requirement.
    }
  }, []);

  const closePanel = useCallback((restoreFocus = true) => {
    setOpen(false);
    if (restoreFocus) {
      window.setTimeout(() => launcherRef.current?.focus(), 0);
    }
  }, []);

  // Refresh history each time the panel opens so it matches the full assistant page.
  useEffect(() => {
    if (!open) return;
    const silent = loadedRef.current;
    loadedRef.current = true;
    void loadHistory(silent);
  }, [open, loadHistory]);

  // Move focus into the composer when the panel opens.
  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => textareaRef.current?.focus(), 80);
    return () => window.clearTimeout(timer);
  }, [open]);

  // Escape closes the panel; clicking outside dismisses it without stealing focus.
  useEffect(() => {
    if (!open) return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        closePanel(true);
      }
    };

    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (panelRef.current?.contains(target)) return;
      if (launcherRef.current?.contains(target)) return;
      closePanel(false);
    };

    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open, closePanel]);

  // Keep the newest exchange in view as messages arrive.
  useEffect(() => {
    if (!open) return;
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [open, history.length, pending, sending]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  function applySuggestion(text: string) {
    setDraft(text);
    setSendError(null);
    textareaRef.current?.focus();
  }

  async function deleteMessage(entry: ChatMessage) {
    try {
      await api.chat.delete(entry.id);
      setHistory((current) => current.filter((item) => item.id !== entry.id));
    } catch (caught) {
      setSendError(errorMessage(caught));
    }
  }

  async function clearHistory() {
    if (history.length === 0 || clearing) return;
    if (!window.confirm("Delete the entire conversation history?")) return;
    setClearing(true);
    setSendError(null);
    try {
      await api.chat.clear();
      setHistory([]);
    } catch (caught) {
      setSendError(errorMessage(caught));
    } finally {
      setClearing(false);
    }
  }

  async function copyAnswer(entry: ChatMessage) {
    try {
      await navigator.clipboard.writeText(entry.bot_response);
      setCopiedId(entry.id);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopiedId(null), 2000);
    } catch {
      // Clipboard access can be denied; the answer is still on screen.
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const message = draft.trim();
    if (!message || sending) return;

    setSending(true);
    setSendError(null);
    setPending(message);
    try {
      const reply = await api.chat.send(message);
      setHistory((current) => mergeMessages(current, [reply]));
      setDraft("");
    } catch (caught) {
      setSendError(errorMessage(caught));
    } finally {
      setSending(false);
      setPending(null);
    }
  }

  const showThread = history.length > 0 || pending !== null;

  return (
    <>
      {open && (
        <div
          ref={panelRef}
          id="fg-assistant-panel"
          className={cx(
            "chat-widget",
            minimized && "is-minimized",
            maximized && "is-maximized",
          )}
          role="dialog"
          aria-modal="false"
          aria-label="FreshGuard food assistant"
        >
          <header className="chat-widget-head">
            <div className="chat-widget-identity">
              <span className="chat-widget-avatar" aria-hidden="true">
                <Icon name="leaf" size={18} />
                <span className="chat-widget-presence" />
              </span>
              <div className="chat-widget-titles">
                <strong>FreshGuard assistant</strong>
                <span>
                  <span className="chat-widget-presence-dot" aria-hidden="true" /> Available ·{" "}
                  {option.label}
                </span>
              </div>
            </div>
            <div className="chat-widget-tools">
              <button
                type="button"
                className="icon-btn icon-btn-sm"
                onClick={() => setMinimized((value) => !value)}
                aria-label={minimized ? "Restore assistant" : "Minimise assistant"}
                title={minimized ? "Restore" : "Minimise"}
              >
                <Icon name={minimized ? "maximize" : "minus"} size={15} />
              </button>
              <button
                type="button"
                className="icon-btn icon-btn-sm"
                onClick={() => {
                  setMaximized((value) => !value);
                  setMinimized(false);
                }}
                aria-label={maximized ? "Restore size" : "Maximise assistant"}
                title={maximized ? "Restore size" : "Maximise"}
              >
                <Icon name={maximized ? "close" : "maximize"} size={15} />
              </button>
              {!onAssistantPage && (
                <Link
                  to="/assistant"
                  className="icon-btn icon-btn-sm"
                  title="Open the full assistant page"
                  aria-label="Open the full assistant page"
                  onClick={() => closePanel(false)}
                >
                  <Icon name="external" size={15} />
                </Link>
              )}
              <button
                type="button"
                className="icon-btn icon-btn-sm"
                onClick={() => void clearHistory()}
                disabled={clearing || history.length === 0}
                aria-label="Clear conversation"
                title="Clear conversation"
              >
                <Icon name="trash" size={15} />
              </button>
              <button
                type="button"
                className="icon-btn icon-btn-sm"
                onClick={() => closePanel(true)}
                aria-label="Close assistant"
                title="Close assistant"
              >
                <Icon name="close" size={16} />
              </button>
            </div>
          </header>

          <div className="chat-widget-context">
            <span className="chat-widget-live">
              <span className="chat-widget-live-dot" aria-hidden="true" /> Working now
            </span>
            <span className="chat-widget-context-text">English storage guide</span>
            <span className="chat-widget-soon" title="Planned: answers that read your live inventory">
              Inventory answers soon
            </span>
          </div>

          <div className="chat-widget-scroll" ref={scrollRef}>
            {historyError && (
              <div className="chat-widget-alert" role="alert">
                <Icon name="alert" size={16} />
                <div>
                  <strong>Could not load the conversation</strong>
                  <p>{historyError}</p>
                </div>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => void loadHistory()}>
                  Retry
                </button>
              </div>
            )}

            {historyLoading && history.length === 0 ? (
              <div className="chat-widget-loading">
                <Spinner size={20} />
                <span>Loading your conversation…</span>
              </div>
            ) : showThread ? (
              <ul className="chat-thread chat-widget-thread" role="log" aria-live="polite">
                {history.map((entry) => (
                  <li key={entry.id} className="chat-exchange">
                    <div className="chat-bubble chat-user">
                      <span className="chat-meta">{formatDateTime(entry.timestamp)}</span>
                      <p>{entry.user_message}</p>
                    </div>
                    <div className="chat-bubble chat-bot">
                      <span className="chat-avatar" aria-hidden="true">
                        <Icon name="leaf" size={14} />
                      </span>
                      <div className="chat-widget-answer">
                        <span className="chat-meta">
                          FreshGuard ·{" "}
                          {languageOption(entry.language).label}
                        </span>
                        <p>{entry.bot_response}</p>
                        <button
                          type="button"
                          className="chat-widget-copy"
                          onClick={() => void copyAnswer(entry)}
                          aria-label={copiedId === entry.id ? "Answer copied" : "Copy answer"}
                          title={copiedId === entry.id ? "Copied" : "Copy answer"}
                        >
                          <Icon name={copiedId === entry.id ? "check" : "copy"} size={12} />
                          {copiedId === entry.id ? "Copied" : "Copy"}
                        </button>
                        <button
                          type="button"
                          className="chat-widget-copy"
                          onClick={() => void deleteMessage(entry)}
                          aria-label="Delete this message"
                          title="Delete this message"
                        >
                          <Icon name="trash" size={12} />
                          Delete
                        </button>
                      </div>
                    </div>
                  </li>
                ))}

                {pending !== null && (
                  <li className="chat-exchange">
                    <div className="chat-bubble chat-user">
                      <span className="chat-meta">Sending…</span>
                      <p>{pending}</p>
                    </div>
                    <div className="chat-bubble chat-bot is-typing">
                      <span className="chat-avatar" aria-hidden="true">
                        <Icon name="leaf" size={14} />
                      </span>
                      <div className="typing-dots" aria-label="FreshGuard is typing">
                        <span />
                        <span />
                        <span />
                      </div>
                    </div>
                  </li>
                )}
              </ul>
            ) : (
              <div className="chat-widget-intro">
                <span className="chat-widget-mark" aria-hidden="true">
                  <Icon name="robot" size={24} />
                </span>
                <h3>{option.greeting}</h3>
                <p>Practical guidance for fridges, freezers and pantries.</p>
                <ul className="chat-widget-prompts">
                  {SUGGESTIONS.slice(0, 3).map((suggestion) => (
                    <li key={suggestion}>
                      <button type="button" onClick={() => applySuggestion(suggestion)}>
                        <span>{suggestion}</span>
                        <Icon name="arrowRight" size={14} />
                      </button>
                    </li>
                  ))}
                </ul>
                <p className="chat-widget-sample">
                  Example: <em>{option.sample}</em>
                </p>
              </div>
            )}
          </div>

          {sendError && (
            <div className="chat-widget-send-error" role="alert">
              <Icon name="alert" size={15} />
              <span>{sendError}</span>
              <button
                type="button"
                className="icon-btn icon-btn-sm"
                onClick={() => setSendError(null)}
                aria-label="Dismiss error"
              >
                <Icon name="close" size={13} />
              </button>
            </div>
          )}

          <form className="chat-widget-composer" onSubmit={handleSubmit}>
            <textarea
              ref={textareaRef}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder={`Ask in ${option.label.toLowerCase()}…`}
              aria-label="Message the FreshGuard assistant"
              rows={2}
              maxLength={MAX_MESSAGE_LENGTH}
            />
            <div className="chat-widget-composer-foot">
              <span className="chat-widget-count">
                {draft.length}/{MAX_MESSAGE_LENGTH}
              </span>
              <button
                type="submit"
                className="chat-widget-send"
                disabled={sending || !draft.trim()}
                aria-label="Send message"
                title="Send message"
              >
                {sending ? <Spinner size={16} /> : <Icon name="arrowRight" size={17} />}
              </button>
            </div>
          </form>

          <p className="chat-widget-footnote">
            <Icon name="shield" size={12} /> General guidance, not medical advice. History is saved
            to your account.
          </p>
        </div>
      )}

      <button
        ref={launcherRef}
        type="button"
        className={cx("chat-launcher", open && "is-open", attention && !open && "has-attention")}
        onClick={() => (open ? closePanel(true) : openPanel())}
        aria-expanded={open}
        aria-controls="fg-assistant-panel"
        aria-label={open ? "Close the FreshGuard assistant" : "Open the FreshGuard assistant"}
        title={open ? "Close assistant" : "Ask the FreshGuard food assistant"}
      >
        <span className="chat-launcher-icon" aria-hidden="true">
          <Icon name={open ? "close" : "chat"} size={22} />
        </span>
        <span className="chat-launcher-text">
          <strong>{open ? "Close chat" : "Ask FreshGuard"}</strong>
          <small>Food storage help</small>
        </span>
        {!open && attention && (
          <span className="chat-launcher-badge" aria-hidden="true">
            1
          </span>
        )}
      </button>
    </>
  );
}
