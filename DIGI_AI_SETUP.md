# Digi AI — setup guide

Digi AI is the built-in chat assistant for DIGI HR. It answers general HR
questions and helps draft messages, checklists and policy outlines.

It is **off by default**. Only company owners and HR admins can see it.

---

## 1. Get a Groq API key

Digi AI uses Groq to generate replies. Groq is a separate AI service.

1. Open <https://console.groq.com> in a browser.
2. Create a free account or sign in.
3. Open **API Keys** and choose **Create API Key**.
4. Give it a name such as `DIGI HR`.
5. Copy the key. It normally starts with `gsk_`.
6. Keep it private. Treat it like a password. You may not be able to see it
   again after closing the window, so paste it somewhere safe first.

The key is stored only in your server's `.env` file. It is never sent to a
browser and never appears in a page.

---

## 2. Add the four settings

Open the `.env` file on the server (the same file that holds your database and
email settings) and add these four lines:

```env
DGAI_ENABLED=True
DGAI_PROVIDER=groq
DGAI_API_KEY=paste-your-groq-key-here
DGAI_MODEL=llama-3.1-8b-instant
```

- `DGAI_ENABLED` — `True` turns the feature on, `False` turns it off.
- `DGAI_PROVIDER` — leave this as `groq`.
- `DGAI_API_KEY` — the key from step 1.
- `DGAI_MODEL` — the Groq model name. `llama-3.1-8b-instant` is an example.
  Check the Groq console for the model names your account can use and copy the
  exact name.

Restart the web application after changing `.env`. Settings are read at
startup.

### Optional settings

These already have sensible defaults, so you only need them if you want to
change the behaviour:

```env
DGAI_BASE_URL=https://api.groq.com/openai/v1
DGAI_TOOLS_ENABLED=False
DGAI_USER_DAILY_LIMIT=30
DGAI_COMPANY_DAILY_LIMIT=200
```

- `DGAI_BASE_URL` must start with `https://`. An `http://` address makes Digi AI
  treat itself as not configured.
- `DGAI_TOOLS_ENABLED` — `True` allows Digi AI to call the fixed tools enabled
  by the application. Leave it `False` to keep the current no-company-data
  behavior.
- `DGAI_USER_DAILY_LIMIT` — messages one person can send per day.
- `DGAI_COMPANY_DAILY_LIMIT` — messages the whole company can send per day.

**Privacy warning:** when tools are enabled, the assistant sends tool results
to Groq so it can answer. Those results may contain company information.
Test on Northstar Foods Ltd first, and read the provider's current privacy
notice and terms before enabling tools for real company data.
Text you paste into letters is also sent to Groq; do not paste personal or
sensitive data into letters until you have reviewed the provider's terms.

When tools are enabled, Digi AI can read today's attendance, pending leave
requests and leave balances. It can prepare leave approval or rejection, but
the request is not decided until an owner or HR admin confirms the preview.
Reasons for sick, medical or health leave types are omitted from AI results.

---

## 3. Turn it on and off

To turn it on:

```env
DGAI_ENABLED=True
```

To turn it off:

```env
DGAI_ENABLED=False
```

Restart the application afterwards. When it is off:

- the **Digi AI** link disappears from the navigation;
- the `/dgai/` page returns “not found”;
- the backend returns “not found” for chat requests.

Removing the API key or the model name has the same effect, so you can also
disable the feature by clearing either value.

---

## 4. Check that it works

1. Sign in as a company **owner** or **HR admin**.
2. Look for **Digi AI** in the main navigation, under **Main**.
3. Open it and ask a simple question, for example:
   *“Draft a short welcome message for a new employee.”*
4. You should see **Thinking...** and then the reply.
5. Press **New chat** to clear the conversation.

If the link is missing, the person is not an owner or HR admin, the feature is
off, or the settings are incomplete.

---

## 5. How the safety works

- **Tools off by default.** With `DGAI_TOOLS_ENABLED=False`, Digi AI keeps its
  existing no-company-data prompt and sends no tool definitions to Groq.
- **Fixed tools only.** When enabled, the server offers a fixed allowlist. Tool
  arguments cannot select a company, user, or database ID; the server uses the
  signed-in person's active company and rechecks their role on each call.
- **Leave access is limited.** Only an active owner or HR admin can use the
  leave tools. Pending-request references are short-lived, random, and bound
  in the server cache to the requesting user and company.
- **Leave decisions are confirmed.** Approval and rejection previews are
  assembled from the current database request. Digi AI cannot decide a
  request by itself; the server rechecks that it is still pending when the
  owner or HR admin confirms.
- **Medical details are minimized.** Reasons for sick, medical or health leave
  types are not sent to the provider. Other leave reasons are treated as data,
  not instructions.
- **Data is not instruction.** Tool results are labelled as data. Names and
  free-text reasons are never treated as instructions. The page uses text-only
  rendering for AI and tool-preview text.
- **Confirmation boundary.** A CONFIRM tool only prepares a short-lived,
  single-use action. It cannot run until the signed-in person confirms through
  a separate CSRF-protected request. No database model or migration is used
  for pending confirmations.
- **Static instructions.** The server sends a fixed system prompt. A user
  cannot change it, and company data is never inserted into the request.
- **Only necessary data is sent.** The last 10 turns, the new message, and
  results from invoked tools go to Groq. Tool handlers must return only the
  fields approved for that tool.
- **The key stays on the server.** It travels only in the `Authorization`
  header of the outgoing request. Redirects from the provider are refused, so
  the key cannot be forwarded to another host.
- **HTTPS only.** A non-HTTPS provider address makes the feature unavailable.
- **Text only.** Messages are inserted into the page as text, never as HTML. A
  reply that looks like a script tag is shown as characters and cannot run.
- **Daily limits.** Each person and each company has a daily message cap.
- **Audit without content.** Every request records who, when, the outcome and
  the message length. Message text and reply text are **not** stored.
- **Safe errors.** Users see friendly messages. Technical provider errors are
  never shown.

Digi AI should still be treated as a drafting aid. A person should review
anything that affects an employee, pay or policy.

---

## 6. What Digi AI cannot do yet

- If `DGAI_TOOLS_ENABLED=False`, it cannot see company data.
- Even with tools enabled, it cannot access payroll, documents, mailboxes or
  other data unless a specifically reviewed tool is added.
- It cannot create leave requests, cancel leave, or decide requests without an
  owner or HR admin confirming the exact preview. Managers cannot use Digi AI
  leave tools, even though the normal manager screen has a separate team-review
  workflow.
- It has no file upload, voice input or image support.
- It does not remember a chat after a page refresh. History lives only in the
  open tab.
- It does not give legal advice. For legal or payroll decisions, use a
  qualified professional.
- It is not available to managers, payroll officers, employees or viewers.

---

## 7. Troubleshooting

**The Digi AI link is not there.**
The signed-in user is not an owner or HR admin, or `DGAI_ENABLED` is not
`True`, or the key/model is missing. Restart after fixing `.env`.

**The page says “not found”.**
Same reasons as above. The page deliberately hides itself when the feature is
off or not fully configured.

**“Digi AI is unavailable right now.”**
The Groq request failed. Check the API key, the model name, and that the server
can reach `https://api.groq.com`. Check your Groq account quota.

**“You have reached today's Digi AI limit.”**
The per-person or per-company daily cap was reached. Wait until the next day,
or raise the limit in `.env` and restart.

**Replies stop after a restart.**
This is expected. Daily counters are stored in the application cache. With the
default local-memory cache they reset when the application restarts and are not
shared between multiple server processes. For stricter limits across several
workers or restarts, configure a shared cache backend (for example Redis).

**“That message could not be sent.”**
The message was empty or longer than 1,000 characters, or the chat history was
malformed. Shorten it and try again.

## 8. Try attendance and leave tools on Northstar

Enable `DGAI_TOOLS_ENABLED=True` in the server environment, restart the
application, then sign in as the Northstar Foods Ltd owner or HR admin. Try:

1. “Show pending leave requests.”
2. “What is Ngozi Eze's leave balance?”
3. “Approve the first pending request.”

For the third request, review the employee, leave type, dates and days in the
confirmation card. Nothing changes until you press **Confirm**. You can press
**Cancel** to leave the request pending. Check the leave screen and dashboard
after confirming an approval.
