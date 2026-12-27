"use strict";

const API = {
  login: "/api/login",
  logout: "/api/logout",
  chat: "/api/chat",
  tickets: "/api/tickets",
};

let sessionToken = null;
let identity = null;
let currentChatId = null;
let pending = false;
let viewEpoch = 0;
let requestSeq = 0;
let ticketRequestSeq = 0;

function byId(id) {
  return document.getElementById(id);
}

function loginView() {
  return byId("login-view");
}

function appView() {
  return byId("app-view");
}

function chatView() {
  return byId("chat-view");
}

function ticketsView() {
  return byId("tickets-view");
}

function setNotice(element, message) {
  if (!element) {
    return;
  }
  element.textContent = message || "";
  element.hidden = !message;
}

function createChatId() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  return (
    "chat-" +
    Date.now().toString(36) +
    "-" +
    Math.random().toString(36).slice(2)
  );
}

function authHeaders() {
  return sessionToken
    ? { Authorization: "Bearer " + sessionToken }
    : {};
}

async function readJson(response) {
  try {
    return await response.json();
  } catch (_error) {
    return {};
  }
}

function safeResponseMessage(data, fallback) {
  if (data && typeof data.detail === "string" && data.detail.trim()) {
    return data.detail;
  }
  return fallback;
}

function appendMessage(role, text) {
  const conversation = byId("conversation");
  const placeholder = byId("conversation-empty");
  if (placeholder) {
    placeholder.remove();
  }
  const article = document.createElement("article");
  article.className =
    "message " + (role === "user" ? "message-user" : "message-assistant");
  const label = document.createElement("span");
  label.className = "message-role";
  label.textContent = role === "user" ? "You" : "QuickBasket Assistant";
  const body = document.createElement("div");
  body.className = "message-text";
  body.textContent = String(text || "");
  article.appendChild(label);
  article.appendChild(body);
  conversation.appendChild(article);
  conversation.scrollTop = conversation.scrollHeight;
  return article;
}

function appendAssistantAnswer(data) {
  const reply =
    data && typeof data.reply === "string"
      ? data.reply
      : "I'm sorry, I could not complete that request.";
  const article = appendMessage("assistant", reply);

  const sources = data && Array.isArray(data.sources) ? data.sources : [];
  if (sources.length > 0) {
    const section = document.createElement("div");
    section.className = "sources";
    const title = document.createElement("p");
    title.className = "sources-title";
    title.textContent = "Sources";
    const list = document.createElement("ul");
    sources.forEach(function (source) {
      const item = document.createElement("li");
      item.textContent = String(source);
      list.appendChild(item);
    });
    section.appendChild(title);
    section.appendChild(list);
    article.appendChild(section);
  }

  const ticket = data && data.ticket;
  if (ticket && typeof ticket === "object" && ticket.ticket_id) {
    const notice = document.createElement("div");
    notice.className = "ticket-notice";
    const number = document.createElement("span");
    number.textContent = "Ticket " + String(ticket.ticket_id) + " — ";
    const ticketStatus = document.createElement("span");
    ticketStatus.textContent =
      "status: " + String(ticket.status === undefined ? "" : ticket.status);
    notice.appendChild(number);
    notice.appendChild(ticketStatus);
    article.appendChild(notice);
  }
}

function clearConversation() {
  const conversation = byId("conversation");
  conversation.textContent = "";
  const empty = document.createElement("p");
  empty.id = "conversation-empty";
  empty.className = "muted empty-note";
  empty.textContent = "Ask about a QuickBasket order or Help Center question.";
  conversation.appendChild(empty);
}

function clearTickets() {
  ticketRequestSeq += 1;
  byId("tickets-list").textContent = "";
  setNotice(byId("tickets-message"), "");
}

function addTicketLine(card, label, value) {
  const line = document.createElement("p");
  line.textContent = label + ": " + String(value);
  card.appendChild(line);
}

function renderTickets(tickets) {
  const list = byId("tickets-list");
  list.textContent = "";
  if (!tickets.length) {
    setNotice(byId("tickets-message"), "No tickets yet.");
    return;
  }
  setNotice(byId("tickets-message"), "");
  tickets.forEach(function (ticket) {
    if (!ticket || typeof ticket !== "object") {
      return;
    }
    const card = document.createElement("li");
    card.className = "ticket-card";
    addTicketLine(card, "Ticket", ticket.ticket_id);
    addTicketLine(card, "Status", ticket.status);
    addTicketLine(card, "Summary", ticket.summary);
    if (ticket.order_id) {
      addTicketLine(card, "Order ID", ticket.order_id);
    }
    if (ticket.staff_reply) {
      addTicketLine(card, "Staff reply", ticket.staff_reply);
    }
    list.appendChild(card);
  });
}

async function loadTickets() {
  if (!sessionToken) {
    return;
  }
  const epoch = viewEpoch;
  const seq = ++ticketRequestSeq;
  byId("tickets-list").textContent = "";
  setNotice(byId("tickets-message"), "Loading tickets…");
  try {
    const response = await apiFetch(API.tickets, {
      method: "GET",
      cache: "no-store",
    });
    if (response.status === 401) {
      return;
    }
    const data = await readJson(response);
    if (!response.ok) {
      if (seq === ticketRequestSeq && epoch === viewEpoch) {
        setNotice(
          byId("tickets-message"),
          "Could not load your tickets. Please try again."
        );
      }
      return;
    }
    if (seq !== ticketRequestSeq || epoch !== viewEpoch || !sessionToken) {
      return;
    }
    const tickets = Array.isArray(data.tickets) ? data.tickets : [];
    renderTickets(tickets);
  } catch (_error) {
    if (seq === ticketRequestSeq && epoch === viewEpoch && sessionToken) {
      setNotice(
        byId("tickets-message"),
        "Could not reach QuickBasket. Please try again."
      );
    }
  }
}

function showTickets() {
  if (!sessionToken) {
    return;
  }
  chatView().hidden = true;
  ticketsView().hidden = false;
  loadTickets();
}

function clearSession(message) {
  viewEpoch += 1;
  requestSeq += 1;
  pending = false;
  sessionToken = null;
  identity = null;
  currentChatId = null;

  clearConversation();
  clearTickets();
  byId("message-input").value = "";
  byId("last4").value = "";
  setNotice(byId("chat-error"), "");
  byId("typing-note").textContent = "typing…";
  setSendingState(false);

  byId("identity-name").textContent = "";
  byId("identity-id").textContent = "";
  chatView().hidden = false;
  ticketsView().hidden = true;
  appView().hidden = true;
  loginView().hidden = false;
  byId("login-button").disabled = false;
  setNotice(byId("login-error"), message);
  byId("customer-id").focus();
}

function showAuthenticatedView() {
  byId("identity-name").textContent = identity ? identity.name : "";
  byId("identity-id").textContent = identity ? identity.customer_id : "";
  loginView().hidden = true;
  appView().hidden = false;
  chatView().hidden = false;
  ticketsView().hidden = true;
  byId("login-error").textContent = "";
  byId("login-error").hidden = true;
  byId("login-button").disabled = false;
  byId("message-input").focus();
}

function setSendingState(isPending) {
  pending = isPending;
  byId("send-button").disabled = isPending;
  byId("talk-button").disabled = isPending;
  const typing = byId("typing-note");
  typing.hidden = !isPending;
}

async function login(event) {
  event.preventDefault();
  const customerId = byId("customer-id").value.trim();
  const last4 = byId("last4").value.trim();
  byId("last4").value = "";
  setNotice(byId("login-error"), "");
  byId("login-button").disabled = true;

  try {
    const response = await fetch(API.login, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ customer_id: customerId, last4: last4 }),
    });
    const data = await readJson(response);
    if (response.ok && data.token && data.customer_id) {
      sessionToken = String(data.token);
      identity = {
        customer_id: String(data.customer_id),
        name: String(data.name || ""),
      };
      viewEpoch += 1;
      requestSeq += 1;
      pending = false;
      currentChatId = createChatId();
      clearConversation();
      clearTickets();
      setNotice(byId("chat-error"), "");
      setSendingState(false);
      showAuthenticatedView();
      return;
    }

    let message = "Could not log in. Please try again.";
    if (response.status === 401) {
      message = safeResponseMessage(data, "Wrong customer ID or digits.");
    } else if (response.status === 429) {
      message = safeResponseMessage(
        data,
        "Too many login attempts. Try again later."
      );
    }
    setNotice(byId("login-error"), message);
  } catch (_error) {
    setNotice(
      byId("login-error"),
      "Could not reach QuickBasket. Please try again."
    );
  } finally {
    byId("login-button").disabled = false;
  }
}

async function logout() {
  const tokenAtStart = sessionToken;
  viewEpoch += 1;
  requestSeq += 1;
  pending = false;
  if (!tokenAtStart) {
    clearSession("");
    return;
  }

  setSendingState(false);
  byId("logout-button").disabled = true;
  try {
    await fetch(API.logout, {
      method: "POST",
      headers: { Authorization: "Bearer " + tokenAtStart },
    });
  } catch (_error) {
    // Local session data is cleared even if the network request fails.
  } finally {
    byId("logout-button").disabled = false;
    clearSession("");
  }
}

function handleUnauthorized() {
  clearSession("Your session has ended. Please log in again.");
}

async function apiFetch(path, options) {
  const settings = options || {};
  const headers = new Headers(settings.headers || {});
  if (sessionToken) {
    headers.set("Authorization", "Bearer " + sessionToken);
  }
  if (settings.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, {
    ...settings,
    headers: headers,
  });
  if (response.status === 401) {
    handleUnauthorized();
  }
  return response;
}

const HANDOVER_MESSAGE = "I want to talk to a person";

async function sendChat(message) {
  const text = String(message || "").trim();
  if (pending || !sessionToken || !currentChatId || !text) {
    return;
  }
  const entry = currentChatId;
  const epoch = viewEpoch;
  const seq = ++requestSeq;
  setNotice(byId("chat-error"), "");
  appendMessage("user", text);
  setSendingState(true);

  try {
    const response = await apiFetch(API.chat, {
      method: "POST",
      body: JSON.stringify({ chat_id: entry, message: text }),
    });
    if (response.status === 401) {
      return;
    }
    const data = await readJson(response);
    if (!response.ok) {
      if (seq === requestSeq && epoch === viewEpoch) {
        const messageText =
          response.status === 429
            ? safeResponseMessage(
                data,
                "Please wait before sending another message."
              )
            : "Could not send your message. Please try again.";
        setNotice(byId("chat-error"), messageText);
      }
      return;
    }
    if (seq !== requestSeq || epoch !== viewEpoch || !sessionToken) {
      return;
    }
    appendAssistantAnswer(data);
  } catch (_error) {
    if (seq === requestSeq && epoch === viewEpoch && sessionToken) {
      setNotice(
        byId("chat-error"),
        "Could not reach QuickBasket. Please try again."
      );
    }
  } finally {
    if (seq === requestSeq) {
      setSendingState(false);
    }
  }
}

function submitChat(event) {
  event.preventDefault();
  if (pending) {
    return;
  }
  const input = byId("message-input");
  const message = input.value.trim();
  if (!message) {
    input.focus();
    return;
  }
  input.value = "";
  sendChat(message);
}

function talkToPerson() {
  if (pending) {
    return;
  }
  sendChat(HANDOVER_MESSAGE);
}

function newChat() {
  if (!sessionToken) {
    return;
  }
  viewEpoch += 1;
  currentChatId = createChatId();
  clearConversation();
  byId("message-input").value = "";
  setNotice(byId("chat-error"), "");
  ticketsView().hidden = true;
  chatView().hidden = false;
  if (!pending) {
    setSendingState(false);
  }
  byId("message-input").focus();
}

document.addEventListener("DOMContentLoaded", function () {
  byId("login-form").addEventListener("submit", login);
  byId("logout-button").addEventListener("click", logout);
  byId("chat-form").addEventListener("submit", submitChat);
  byId("talk-button").addEventListener("click", talkToPerson);
  byId("new-chat-button").addEventListener("click", newChat);
  byId("my-tickets-button").addEventListener("click", showTickets);
  byId("refresh-tickets-button").addEventListener("click", loadTickets);
  byId("back-to-chat-button").addEventListener("click", function () {
    ticketsView().hidden = true;
    chatView().hidden = false;
  });
  clearSession("");
});
