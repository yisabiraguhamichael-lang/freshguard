import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import {
  DEFAULT_LANGUAGE,
  MAX_MESSAGE_LENGTH,
  SUGGESTIONS,
  languageOption,
} from "../chat/options";
import { Icon } from "../components/Icon";
import { useToast } from "../components/ToastProvider";
import { Card, EmptyState, ErrorBanner, Notice, PageHeader, Spinner } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { formatDateTime } from "../utils/format";
import type { ChatMessage } from "../types";

export function ChatPage() {
  const { notify } = useToast();
  const loader = useCallback(() => api.chat.list(), []);
  const { data, error, loading, reload } = useAsync(loader);

  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [localHistory, setLocalHistory] = useState<ChatMessage[]>([]);
  const scrollRef = useRef<HTMLDivElement>(null);

  const history = useMemo(() => {
    const stored = [...(data ?? [])].reverse();
    const seen = new Set(stored.map((entry) => entry.id));
    return [...stored, ...localHistory.filter((entry) => !seen.has(entry.id))];
  }, [data, localHistory]);

  useEffect(() => {
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [history.length, sending]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = message.trim();
    if (!trimmed) return;

    setSending(true);
    setSendError(null);
    try {
      const chat = await api.chat.send(trimmed);
      setLocalHistory((current) => [...current, chat]);
      setMessage("");
    } catch (caught) {
      setSendError(errorMessage(caught));
    } finally {
      setSending(false);
    }
  }

  function useSuggestion(text: string) {
    setMessage(text);
  }

  return (
    <>
      <PageHeader
        title="Food assistant"
        subtitle="Ask about storage, shelf life and food safety in English."
        actions={
          <button type="button" className="btn btn-ghost" onClick={async () => {
                  if (!window.confirm("Delete the entire conversation history?")) return;
                  try {
                    await api.chat.clear();
                    notify("Conversation cleared.", "success");
                    reload();
                  } catch (caught) {
                    notify(errorMessage(caught), "error");
                  }
                }} disabled={loading}>
            <Icon name="trash" size={17} />
            Clear all
          </button>
        }
      />

      <div className="chat-layout">
        <Card
          className="chat-card"
          title="Conversation"
          subtitle="Answers use built-in storage guidance; a language-model endpoint is optional."
        >
          {error && <ErrorBanner message={error} onRetry={reload} />}

          <div className="chat-scroll" ref={scrollRef}>
            {loading && !data ? (
              <div className="page-loading">
                <Spinner size={22} />
                <span>Loading your conversation…</span>
              </div>
            ) : history.length === 0 ? (
              <EmptyState
                icon="chat"
                title="Ask your first question"
                description="Try one of the suggestions below, or type anything about storing and preserving food."
              />
            ) : (
              <ul className="chat-thread">
                {history.map((entry) => (
                  <li key={entry.id} className="chat-exchange">
                    <div className="chat-bubble chat-user">
                      <span className="chat-meta">{entry.username} · {formatDateTime(entry.timestamp)}</span>
                      <p>{entry.user_message}</p>
                    </div>
                    <div className="chat-bubble chat-bot">
                      <span className="chat-avatar">
                        <Icon name="leaf" size={15} />
                      </span>
                      <div>
                        <span className="chat-meta">
                          FreshGuard assistant · English
                        </span>
                        <p>{entry.bot_response}</p>
                      </div>
                    </div>
                  </li>
                ))}
                {sending && (
                  <li className="chat-exchange">
                    <div className="chat-bubble chat-user">
                      <span className="chat-meta">You</span>
                      <p>{message || "Sending…"}</p>
                    </div>
                    <div className="chat-bubble chat-bot is-typing">
                      <span className="chat-avatar">
                        <Icon name="leaf" size={15} />
                      </span>
                      <div className="typing-dots" aria-label="Assistant is typing">
                        <span />
                        <span />
                        <span />
                      </div>
                    </div>
                  </li>
                )}
              </ul>
            )}
          </div>

          {sendError && <ErrorBanner message={sendError} />}

          <form className="chat-composer" onSubmit={handleSubmit}>
            <textarea
              value={message}
              onChange={(event) => setMessage(event.target.value)}
              placeholder="Ask about shelf life, storage or food safety…"
              rows={3}
              maxLength={MAX_MESSAGE_LENGTH}
              required
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
            />
            <div className="chat-composer-foot">
              <span className="muted small">{message.length}/{MAX_MESSAGE_LENGTH} · Enter to send, Shift+Enter for a new line</span>
              <button type="submit" className="btn btn-primary" disabled={sending || !message.trim()}>
                {sending ? <Spinner size={15} /> : <Icon name="arrowRight" size={16} />}
                {sending ? "Thinking…" : "Send"}
              </button>
            </div>
          </form>
        </Card>

        <div className="stack">
          <Card title="Try asking" subtitle="Tap a prompt to put it in the composer">
            <ul className="suggestion-list">
              {SUGGESTIONS.map((suggestion) => (
                <li key={suggestion}>
                  <button type="button" onClick={() => useSuggestion(suggestion)}>
                    <Icon name="chat" size={15} />
                    <span>{suggestion}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="muted small">
              English sample: <em>{languageOption(DEFAULT_LANGUAGE).sample}</em>
            </p>
          </Card>

          <Card title="How answers work" subtitle="Offline-first by design">
            <Notice tone="info" icon="info">
              FreshGuard first tries the configured assistant model. If that endpoint is unavailable, it falls
              back to a curated storage guide, so the chat keeps working offline.
            </Notice>
            <ul className="feature-list">
              <li>
                <Icon name="check" size={15} /> Answers are saved to your account.
              </li>
              <li>
                <Icon name="check" size={15} /> English-only storage guidance.
              </li>
              <li>
                <Icon name="check" size={15} /> Advice is general guidance, not medical advice.
              </li>
            </ul>
          </Card>

          <Card title="Need inventory advice?" subtitle="FreshGuard can use your actual shelf data">
            <p className="muted small">
              Add items with accurate expiry dates, then ask things like “what should I eat first?”. The
              dashboard highlights the nearest expiry dates automatically.
            </p>
            <Link to="/inventory" className="btn btn-secondary btn-block btn-sm">
              <Icon name="box" size={16} />
              Open inventory
            </Link>
          </Card>
        </div>
      </div>
    </>
  );
}
