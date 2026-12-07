import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { z } from "zod";
import "./App.css";

type Citation = {
  kind?: string;
  title?: string;
  document_id?: string;
  chunk_index?: number;
  excerpt?: string;
  sku?: string;
  order_number?: string;
};

type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "agent";
  content: string;
  citations?: Citation[];
  pending?: boolean;
  retryMessageId?: string;
};

type WidgetSession = {
  conversation_id: string;
  visitor_token: string;
  welcome_message: string;
  assistant_name: string;
};

type StreamEvent = { event: string; data: Record<string, unknown> };

const WidgetSessionSchema = z.object({
  conversation_id: z.string().uuid(),
  visitor_token: z.string().min(20).max(120),
  welcome_message: z.string(),
  assistant_name: z.string(),
});

const WidgetHistorySchema = z.object({
  conversation_id: z.string().uuid(),
  conversation_status: z.string(),
  messages: z.array(z.object({
    message_id: z.string().uuid(),
    role: z.string(),
    content: z.string(),
    citations: z.unknown().optional(),
  })),
});

const query = new URLSearchParams(window.location.search);
const widgetId = query.get("widgetId") ?? "";
const apiBase = (query.get("apiBase") ?? (import.meta.env.DEV ? "http://127.0.0.1:8000" : "")).replace(/\/+$/, "");
const parentOrigin = (() => {
  try {
    return document.referrer ? new URL(document.referrer).origin : "";
  } catch {
    return "";
  }
})();
const storageKey = `urban-threads-widget-session:v1:${widgetId}:${parentOrigin}`;

function asCitationList(value: unknown): Citation[] {
  return Array.isArray(value)
    ? value.filter((item): item is Citation => typeof item === "object" && item !== null)
    : [];
}

function toMessageRole(value: string): ChatMessage["role"] {
  if (value === "user" || value === "agent") return value;
  return "assistant";
}

async function parseSse(
  response: Response,
  onEvent: (event: StreamEvent) => void,
): Promise<void> {
  if (!response.body) throw new Error("Streaming is not available in this browser.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const dispatchBlock = (block: string) => {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue;
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (!data.length) return;
    try {
      const parsed: unknown = JSON.parse(data.join("\n"));
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        throw new Error("invalid event object");
      }
      onEvent({ event, data: parsed as Record<string, unknown> });
    } catch {
      throw new Error("The assistant returned an invalid streaming event.");
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      // Normalize CRLF after joining the latest chunk so a CRLF pair split
      // across network chunks is still treated as one line ending.
      buffer = buffer.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        dispatchBlock(block);
        boundary = buffer.indexOf("\n\n");
      }
      if (done) break;
    }
    if (buffer.trim()) dispatchBlock(buffer);
  } finally {
    reader.releaseLock();
  }
}

async function createSession(): Promise<WidgetSession> {
  const response = await fetch(`${apiBase}/api/v1/widget/${encodeURIComponent(widgetId)}/sessions`, {
    method: "POST",
    headers: { Accept: "application/json", "X-Widget-Host-Origin": parentOrigin },
    credentials: "omit",
  });
  if (!response.ok) throw new Error("This chat installation is unavailable from the current website.");
  const result = WidgetSessionSchema.safeParse(await response.json());
  if (!result.success) throw new Error("The Automation API returned an invalid chat session.");
  window.sessionStorage.setItem(storageKey, JSON.stringify(result.data));
  return result.data;
}

async function loadHistory(session: WidgetSession): Promise<{ messages: ChatMessage[]; status: string }> {
  const response = await fetch(`${apiBase}/api/v1/widget/sessions/${session.conversation_id}/messages`, {
    headers: {
      Accept: "application/json",
      "X-Widget-Session": session.visitor_token,
      "X-Widget-Host-Origin": parentOrigin,
    },
    credentials: "omit",
  });
  if (!response.ok) throw new Error("The saved chat session has expired.");
  const parsed = WidgetHistorySchema.safeParse(await response.json());
  if (!parsed.success) throw new Error("The saved chat history is invalid.");
  return {
    status: parsed.data.conversation_status,
    messages: parsed.data.messages.map((message) => ({
      id: message.message_id,
      role: toMessageRole(message.role),
      content: message.content,
      citations: asCitationList(message.citations),
    })),
  };
}

function closeWidget() {
  if (window.parent !== window && parentOrigin) {
    window.parent.postMessage({ type: "UT_WIDGET_CLOSE" }, parentOrigin);
  }
}

function App() {
  const [session, setSession] = useState<WidgetSession | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [status, setStatus] = useState("open");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [language, setLanguage] = useState<"en" | "bn">("en");
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const strings = useMemo(() => language === "en" ? {
    title: "How can we help?",
    hint: "Ask about products, orders or store policies…",
    send: "Send",
    note: "AI support · Synthetic demo store",
    handed: "Your conversation has been handed to the store team. A team member can reply here.",
    restart: "Start a new chat",
    powered: "Urban Threads AI · Demo environment",
    retry: "Retry response",
  } : {
    title: "কীভাবে সাহায্য করতে পারি?",
    hint: "পণ্য, অর্ডার বা নীতিমালা সম্পর্কে জিজ্ঞাসা করুন…",
    send: "পাঠান",
    note: "AI সহায়তা · ডেমো স্টোর",
    handed: "আপনার কথোপকথনটি স্টোর টিমের কাছে পাঠানো হয়েছে। একজন প্রতিনিধি এখানে উত্তর দিতে পারবেন।",
    restart: "নতুন চ্যাট শুরু করুন",
    powered: "Urban Threads AI · ডেমো পরিবেশ",
    retry: "আবার চেষ্টা করুন",
  }, [language]);

  useEffect(() => {
    let active = true;
    async function initialise() {
      if (!widgetId || !parentOrigin || !apiBase) {
        setError("Open this assistant from an approved Urban Threads website. The widget cannot be used as a standalone page.");
        setLoading(false);
        return;
      }
      try {
        let current: WidgetSession | null = null;
        const saved = window.sessionStorage.getItem(storageKey);
        if (saved) {
          try {
            const parsed = WidgetSessionSchema.safeParse(JSON.parse(saved));
            if (parsed.success) current = parsed.data;
            else window.sessionStorage.removeItem(storageKey);
          } catch {
            window.sessionStorage.removeItem(storageKey);
          }
        }
        if (current) {
          try {
            const history = await loadHistory(current);
            if (!active) return;
            setSession(current);
            setMessages(history.messages);
            setStatus(history.status);
            setLoading(false);
            return;
          } catch {
            window.sessionStorage.removeItem(storageKey);
          }
        }
        current = await createSession();
        if (!active) return;
        setSession(current);
        setMessages([{ id: `welcome-${current.conversation_id}`, role: "assistant", content: current.welcome_message }]);
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : "The assistant could not be started.");
      } finally {
        if (active) setLoading(false);
      }
    }
    void initialise();
    return () => { active = false; };
  }, []);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, sending]);

  const startNewConversation = useCallback(async () => {
    if (sending) return;
    setLoading(true);
    setError("");
    setMessages([]);
    setStatus("open");
    setSession(null);
    window.sessionStorage.removeItem(storageKey);
    try {
      const next = await createSession();
      setSession(next);
      setMessages([{ id: `welcome-${next.conversation_id}`, role: "assistant", content: next.welcome_message }]);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to start a new chat.");
    } finally {
      setLoading(false);
    }
  }, [sending]);

  const updatePendingAssistant = useCallback((assistantId: string, updater: (message: ChatMessage) => ChatMessage) => {
    setMessages((current) => current.map((message) => message.id === assistantId ? updater(message) : message));
  }, []);

  const deliverMessage = useCallback(async (
    content: string,
    clientMessageId: string,
    assistantId: string,
  ) => {
    if (!session) return;
    setSending(true);
    setError("");
    updatePendingAssistant(assistantId, (message) => ({
      ...message,
      content: "",
      pending: true,
      retryMessageId: undefined,
    }));

    try {
      const headers = {
        "X-Widget-Session": session.visitor_token,
        "X-Widget-Host-Origin": parentOrigin,
      };
      const response = await fetch(
        `${apiBase}/api/v1/widget/sessions/${session.conversation_id}/messages/stream`,
        {
          method: "POST",
          headers: { ...headers, Accept: "text/event-stream", "Content-Type": "application/json" },
          body: JSON.stringify({ client_message_id: clientMessageId, message: content }),
          credentials: "omit",
        },
      );

      if (response.status === 404 || response.status === 405) {
        // Compatibility fallback for deployments that still expose only M5 sync chat.
        const fallback = await fetch(
          `${apiBase}/api/v1/widget/sessions/${session.conversation_id}/messages`,
          {
            method: "POST",
            headers: { ...headers, "Content-Type": "application/json" },
            body: JSON.stringify({ client_message_id: clientMessageId, message: content }),
            credentials: "omit",
          },
        );
        if (!fallback.ok) throw new Error("Your message could not be sent. Please try again.");
        const data = await fallback.json() as {
          message_id: string;
          content: string;
          citations?: unknown;
          conversation_status: string;
        };
        updatePendingAssistant(assistantId, (message) => ({
          ...message,
          id: data.message_id,
          content: data.content,
          citations: asCitationList(data.citations),
          pending: false,
          retryMessageId: undefined,
        }));
        setStatus(data.conversation_status);
        return;
      }

      if (!response.ok) {
        let detail = "Your message could not be sent. Please try again.";
        try {
          const body = await response.json() as { detail?: string };
          if (body.detail) detail = body.detail;
        } catch {
          // Keep the safe message if the response is not JSON.
        }
        throw new Error(detail);
      }

      let completed = false;
      await parseSse(response, (event) => {
        if (event.event === "delta" && typeof event.data.delta === "string") {
          updatePendingAssistant(assistantId, (message) => ({
            ...message,
            content: message.content + String(event.data.delta),
            pending: true,
          }));
        } else if (event.event === "replace" && typeof event.data.content === "string") {
          updatePendingAssistant(assistantId, (message) => ({
            ...message,
            content: event.data.content as string,
            pending: true,
          }));
        } else if (event.event === "done") {
          completed = true;
          updatePendingAssistant(assistantId, (message) => ({
            ...message,
            id: String(event.data.message_id),
            citations: asCitationList(event.data.citations),
            pending: false,
            retryMessageId: undefined,
          }));
          if (typeof event.data.conversation_status === "string") setStatus(event.data.conversation_status);
        } else if (event.event === "error") {
          throw new Error(typeof event.data.message === "string"
            ? event.data.message
            : "The assistant could not complete the response.");
        }
      });
      if (!completed) {
        throw new Error("The assistant connection ended before the reply was complete. Retry to recover the saved response.");
      }
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : "The assistant is temporarily unavailable.";
      updatePendingAssistant(assistantId, (current) => ({
        ...current,
        content: message,
        pending: false,
        retryMessageId: clientMessageId,
      }));
      setError(message);
    } finally {
      setSending(false);
      inputRef.current?.focus();
    }
  }, [session, updatePendingAssistant]);

  async function sendMessage(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || !session || sending || status !== "open") return;
    const clientMessageId = crypto.randomUUID();
    const assistantId = `pending-${clientMessageId}`;
    setMessages((current) => [
      ...current,
      { id: clientMessageId, role: "user", content },
      { id: assistantId, role: "assistant", content: "", pending: true },
    ]);
    setDraft("");
    await deliverMessage(content, clientMessageId, assistantId);
  }

  async function retryMessage(clientMessageId: string) {
    if (sending || !session) return;
    const original = messages.find((message) => message.id === clientMessageId && message.role === "user");
    if (!original) return;
    await deliverMessage(original.content, clientMessageId, `pending-${clientMessageId}`);
  }

  const disabled = loading || sending || !session || status !== "open";

  return (
    <div className="widget-shell">
      <header className="widget-header">
        <div className="widget-brand">
          <span className="widget-brand-mark">UT</span>
          <div><strong>{session?.assistant_name ?? "Urban Threads Assistant"}</strong><small>Customer care · Demo store</small></div>
        </div>
        <div className="widget-header-actions">
          <button className="language-button" type="button" onClick={() => setLanguage((value) => value === "en" ? "bn" : "en")} aria-label="Change language">
            {language === "en" ? "বাংলা" : "EN"}
          </button>
          <button className="close-button" type="button" onClick={closeWidget} aria-label="Close chat">×</button>
        </div>
      </header>

      <section className="widget-intro">
        <span className="online-dot" />
        <span>{strings.note}</span>
        <h1>{strings.title}</h1>
        <p>Product questions, order updates and store guidance — all in one place.</p>
      </section>

      <main className="widget-messages" ref={scrollRef} aria-live="polite" aria-label="Conversation messages">
        {loading && <div className="widget-state">Connecting to Urban Threads…</div>}
        {error && !session && <div className="widget-error" role="alert">{error}<button type="button" onClick={() => window.location.reload()}>Retry connection</button></div>}
        {messages.map((message) => (
          <article key={message.id} className={`message-row message-${message.role}`}>
            <div className="message-bubble">
              {message.pending && !message.content
                ? <span className="typing-dots" aria-label="Assistant is typing"><i/><i/><i/></span>
                : <p>{message.content}</p>}
              {message.citations && message.citations.length > 0 && (
                <div className="citation-list">
                  {message.citations.map((citation, index) => (
                    <span className="citation-chip" key={`${citation.title ?? citation.kind ?? "source"}-${index}`}>
                      {citation.kind === "knowledge" ? "SOURCE" : citation.kind === "order" ? "ORDER" : "CATALOG"} · {citation.title ?? citation.order_number ?? "Verified record"}
                    </span>
                  ))}
                </div>
              )}
              {message.retryMessageId && (
                <button className="widget-retry" type="button" disabled={sending} onClick={() => void retryMessage(message.retryMessageId!)}>
                  {strings.retry}
                </button>
              )}
            </div>
            {message.role !== "user" && <small className="message-source">{message.role === "agent" ? "Store team" : "AI assistant"}</small>}
          </article>
        ))}
        {status === "handed_off" && <div className="handoff-banner">{strings.handed}</div>}
      </main>

      <footer className="widget-footer">
        {status === "handed_off" || status === "resolved"
          ? <div className="handoff-actions"><p>{strings.handed}</p><button type="button" onClick={() => void startNewConversation()}>{strings.restart}</button></div>
          : <form className="widget-composer" onSubmit={sendMessage}>
              <textarea
                ref={inputRef}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    event.currentTarget.form?.requestSubmit();
                  }
                }}
                placeholder={strings.hint}
                rows={1}
                maxLength={8000}
                disabled={disabled}
                aria-label="Your message"
              />
              <button type="submit" disabled={disabled || !draft.trim()} aria-label={strings.send}>↑</button>
            </form>}
        <div className="widget-footer-meta"><span>{strings.powered}</span><span>Never share passwords or card details.</span></div>
      </footer>
    </div>
  );
}

export default App;
