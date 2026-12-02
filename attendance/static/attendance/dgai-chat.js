(function () {
    'use strict';

    var root = document.getElementById('dgaiRoot');
    if (!root) {
        return;
    }

    var list = document.getElementById('dgaiMessages');
    var form = document.getElementById('dgaiForm');
    var input = document.getElementById('dgaiInput');
    var sendButton = document.getElementById('dgaiSend');
    var newChatButton = document.getElementById('dgaiNewChat');
    var header = document.getElementById('dgaiHeader');
    var welcome = document.getElementById('dgaiWelcome');
    var statusLabel = document.getElementById('dgaiStatus');
    var capabilities = document.getElementById('dgaiCapabilities');
    var chatUrl = root.getAttribute('data-chat-url');
    var confirmUrl = root.getAttribute('data-confirm-url');
    var cancelUrl = root.getAttribute('data-cancel-url');
    var pendingActions = document.getElementById('dgaiPendingActions');
    var toolsEnabled = root.getAttribute('data-tools-enabled') === 'true';
    var widgetMode = root.getAttribute('data-mode') === 'widget';

    var history = [];
    var busy = false;
    var historyKeyPrefix = 'digi02hr.dgai.history.v1:';
    var historyKey = historyKeyPrefix + (root.getAttribute('data-chat-scope') || 'global');

    var CAPABILITIES = [
        {
            title: "Today's attendance",
            detail: 'Get a summary of attendance today.',
            question: "Summarize today's attendance.",
            icon: 'bi-calendar-check'
        },
        {
            title: 'Who is late',
            detail: 'See who arrived after their start time.',
            question: 'Who is late today?',
            icon: 'bi-clock-history'
        },
        {
            title: 'Who is absent',
            detail: 'Check who has not attended today.',
            question: 'Who is absent today?',
            icon: 'bi-person-x'
        },
        {
            title: 'Who is on leave',
            detail: 'Review employees on leave today.',
            question: 'Who is on leave today?',
            icon: 'bi-calendar2-check'
        },
        {
            title: 'Employee history',
            detail: 'Review an employee’s attendance history.',
            question: 'Show an employee’s recent attendance history.',
            icon: 'bi-person-lines-fill'
        },
        {
            title: 'Pending leave',
            detail: 'See leave requests awaiting review.',
            question: 'List the pending leave requests.',
            icon: 'bi-inbox'
        },
        {
            title: 'Leave balance',
            detail: 'Check available leave days.',
            question: 'Show an employee’s leave balance.',
            icon: 'bi-calendar2-week'
        },
        {
            title: 'Review a leave request',
            detail: 'Prepare an approval or rejection for confirmation.',
            question: 'Review a pending leave request.',
            icon: 'bi-clipboard-check'
        },
        {
            title: 'Letters',
            detail: 'Prepare a DigiDoc draft for your review.',
            question: 'Write a confirmation letter for Ngozi Eze.',
            icon: 'bi-file-earmark-text'
        }
    ];

    var GENERAL_CAPABILITIES = [
        {
            title: 'HR guidance',
            detail: 'Ask about workplace policies and HR practice.',
            question: 'What should an employee handbook cover?',
            icon: 'bi-chat-square-text'
        }
    ];

    var QUICK_SUGGESTIONS = [
        { question: 'Who is late today?' },
        { question: 'Who is on leave?' },
        { question: 'Pending leave requests' },
        { question: "Today's attendance" }
    ];

    var ERROR_LIMIT = "You have reached today's Digi AI limit. Please try again tomorrow.";
    var ERROR_FORBIDDEN = 'You do not have access to Digi AI.';
    var ERROR_UNAVAILABLE = 'Digi AI is not available right now.';
    var ERROR_INVALID = 'That message could not be sent. Please shorten it and try again.';
    var ERROR_PROVIDER = 'Digi AI is unavailable right now. Please try again.';
    var ERROR_GENERIC = 'Digi AI could not answer right now. Please try again.';

    function readCookie(name) {
        var prefix = '; ' + name + '=';
        var parts = ('; ' + document.cookie).split(prefix);
        if (parts.length === 2) {
            return parts.pop().split(';').shift();
        }
        return '';
    }

    function csrfToken() {
        var cookieToken = readCookie('csrftoken');
        if (cookieToken) {
            return cookieToken;
        }
        var field = form ? form.querySelector('input[name="csrfmiddlewaretoken"]') : null;
        return field ? field.value : '';
    }

    function setStatus(text) {
        if (statusLabel) {
            statusLabel.textContent = text;
        }
        root.classList.toggle('is-thinking', text === 'Thinking...');
        window.dispatchEvent(new CustomEvent('dgai:thinking', {
            detail: { thinking: text === 'Thinking...' }
        }));
    }

    function setConversationState(hasMessages) {
        root.classList.toggle('has-messages', hasMessages);
        if (header) {
            header.hidden = !hasMessages && !widgetMode;
        }
        if (welcome) {
            welcome.hidden = hasMessages;
        }
        if (list) {
            list.hidden = !hasMessages;
        }
        window.dispatchEvent(new CustomEvent('dgai:chat-state', {
            detail: { hasMessages: hasMessages }
        }));
    }

    function scrollToEnd() {
        if (list) {
            list.scrollTop = list.scrollHeight;
        }
    }

    function removeNode(node) {
        if (node && node.parentNode) {
            node.parentNode.removeChild(node);
        }
    }

    function addMessage(role, text, extraClass) {
        var row = document.createElement('div');
        row.className = 'dgai-msg dgai-msg--' + role + (extraClass ? ' ' + extraClass : '');

        var meta = document.createElement('div');
        meta.className = 'dgai-msg__meta';
        meta.textContent = role === 'user' ? 'You' : 'Digi AI';

        var bubble = document.createElement('div');
        bubble.className = 'dgai-msg__bubble';
        if (role === 'assistant' && !extraClass) {
            bubble.appendChild(window.DigiAIMarkdown.render(text));
        } else {
            bubble.textContent = text;
        }

        row.appendChild(meta);
        row.appendChild(bubble);
        list.appendChild(row);
        scrollToEnd();
        return row;
    }

    function renderCapabilities() {
        if (!capabilities) {
            return;
        }
        var cards = widgetMode
            ? QUICK_SUGGESTIONS
            : (toolsEnabled ? CAPABILITIES : GENERAL_CAPABILITIES);
        cards.forEach(function (item) {
            var button = document.createElement('button');
            button.type = 'button';
            button.className = widgetMode ? 'dgai-suggestion' : 'dgai-capability';

            if (widgetMode) {
                button.textContent = item.question;
                button.addEventListener('click', function () {
                    if (input) {
                        input.value = item.question;
                        resizeInput();
                        input.focus();
                    }
                });
                capabilities.appendChild(button);
                return;
            }

            var icon = document.createElement('span');
            icon.className = 'dgai-capability__icon';
            icon.setAttribute('aria-hidden', 'true');
            var glyph = document.createElement('i');
            glyph.className = 'bi ' + item.icon;
            glyph.setAttribute('aria-hidden', 'true');
            icon.appendChild(glyph);

            var copy = document.createElement('span');
            copy.className = 'dgai-capability__copy';
            var title = document.createElement('strong');
            title.textContent = item.title;
            var detail = document.createElement('span');
            detail.textContent = item.detail;
            copy.appendChild(title);
            copy.appendChild(detail);
            button.appendChild(icon);
            button.appendChild(copy);
            button.addEventListener('click', function () {
                if (input) {
                    input.value = item.question;
                    resizeInput();
                    input.focus();
                }
            });
            capabilities.appendChild(button);
        });
    }

    function resizeInput() {
        if (!input) {
            return;
        }
        input.style.height = 'auto';
        input.style.height = Math.min(input.scrollHeight, 140) + 'px';
    }

    function setBusy(value) {
        busy = value;
        if (sendButton) {
            sendButton.disabled = value;
        }
        if (newChatButton) {
            newChatButton.disabled = value;
        }
        if (form) {
            form.setAttribute('aria-busy', value ? 'true' : 'false');
        }
        setStatus(value ? 'Thinking...' : 'Ready');
    }

    function errorMessage(statusCode) {
        if (statusCode === 429) {
            return ERROR_LIMIT;
        }
        if (statusCode === 403) {
            return ERROR_FORBIDDEN;
        }
        if (statusCode === 404) {
            return ERROR_UNAVAILABLE;
        }
        if (statusCode === 400) {
            return ERROR_INVALID;
        }
        if (statusCode === 502) {
            return ERROR_PROVIDER;
        }
        return ERROR_GENERIC;
    }

    function resetChat(focusInput) {
        while (list.firstChild) {
            list.removeChild(list.firstChild);
        }
        if (pendingActions) {
            while (pendingActions.firstChild) {
                pendingActions.removeChild(pendingActions.firstChild);
            }
        }
        history = [];
        clearStoredHistory();
        setConversationState(false);
        setStatus('Ready');
        if (input) {
            input.value = '';
            resizeInput();
        }
        if (focusInput && input) {
            input.focus();
        }
    }

    function readStoredHistory() {
        var storage;
        try {
            storage = window.sessionStorage;
            var stored = storage.getItem(historyKey);
            if (!stored) {
                return [];
            }
            var parsed = JSON.parse(stored);
            if (!Array.isArray(parsed)) {
                throw new TypeError('Digi AI history must be a list.');
            }
            return parsed.filter(function (item) {
                return item && (
                    (item.role === 'user' || item.role === 'assistant')
                    && typeof item.content === 'string'
                );
            }).slice(-10);
        } catch (error) {
            if (storage) {
                try {
                    storage.removeItem(historyKey);
                } catch (storageError) {
                    console.warn('Digi AI session history could not be cleared.', storageError);
                }
            }
            console.warn('Digi AI session history could not be restored.', error);
            return [];
        }
    }

    function persistHistory() {
        try {
            window.sessionStorage.setItem(historyKey, JSON.stringify(history.slice(-10)));
        } catch (error) {
            console.warn('Digi AI session history could not be saved.', error);
        }
    }

    function clearStoredHistory() {
        try {
            window.sessionStorage.removeItem(historyKey);
        } catch (error) {
            console.warn('Digi AI session history could not be cleared.', error);
        }
    }

    function clearAllStoredHistory() {
        try {
            var storage = window.sessionStorage;
            for (var index = storage.length - 1; index >= 0; index -= 1) {
                var key = storage.key(index);
                if (key && key.indexOf(historyKeyPrefix) === 0) {
                    storage.removeItem(key);
                }
            }
        } catch (error) {
            console.warn('Digi AI session history could not be cleared on logout.', error);
        }
    }

    function restoreHistory() {
        history = readStoredHistory();
        setConversationState(history.length > 0);
        history.forEach(function (item) {
            addMessage(item.role, item.content);
        });
    }

    function submitAction(url, token, card, button) {
        button.disabled = true;
        fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'Accept': 'application/json',
                'X-CSRFToken': csrfToken()
            },
            body: JSON.stringify({ token: token })
        })
            .then(function (response) {
                return response.json()
                    .catch(function () { return {}; })
                    .then(function (data) {
                        return { ok: response.ok, status: response.status, data: data };
                    });
            })
            .then(function (result) {
                if (result.ok && result.data && typeof result.data.reply === 'string') {
                    removeNode(card);
                    if (result.data.document) {
                        addDocumentResultMessage(result.data.document);
                    } else {
                        addMessage('assistant', result.data.reply);
                    }
                    history.push({ role: 'assistant', content: result.data.reply });
                    history = history.slice(-10);
                    persistHistory();
                } else {
                    button.disabled = false;
                    addMessage('assistant', errorMessage(result.status), 'is-error');
                }
            })
            .catch(function () {
                button.disabled = false;
                addMessage('assistant', ERROR_GENERIC, 'is-error');
            });
    }

    function addDocumentResultMessage(documentResult) {
        var url = documentResult && documentResult.url;
        var title = documentResult && documentResult.title;
        if (
            typeof url !== 'string' ||
            url.charAt(0) !== '/' ||
            url.indexOf('//') === 0 ||
            typeof title !== 'string'
        ) {
            addMessage('assistant', 'The draft was created.');
            return;
        }

        var row = document.createElement('div');
        row.className = 'dgai-msg dgai-msg--assistant';
        var meta = document.createElement('div');
        meta.className = 'dgai-msg__meta';
        meta.textContent = 'Digi AI';
        var bubble = document.createElement('div');
        bubble.className = 'dgai-msg__bubble';
        bubble.textContent = 'Draft created: ' + title + ' ';
        var link = document.createElement('a');
        link.href = url;
        link.textContent = 'Open in DigiDoc';
        bubble.appendChild(link);
        row.appendChild(meta);
        row.appendChild(bubble);
        list.appendChild(row);
        scrollToEnd();
    }

    function appendPreviewField(container, label, value) {
        var field = document.createElement('p');
        var name = document.createElement('strong');
        name.textContent = label + ': ';
        field.appendChild(name);
        field.appendChild(document.createTextNode(String(value)));
        container.appendChild(field);
    }

    function addPendingAction(action) {
        if (!pendingActions || !action || typeof action.token !== 'string') {
            return;
        }
        var card = document.createElement('section');
        card.className = 'dgai-pending';
        card.setAttribute('aria-label', 'Action confirmation');

        var heading = document.createElement('strong');
        heading.textContent = 'Review before continuing';
        card.appendChild(heading);

        var preview = action.preview || {};
        if (preview.kind === 'digidoc_document') {
            appendPreviewField(card, 'Title', preview.title || '');
            appendPreviewField(card, 'Document type', preview.document_type || '');
            appendPreviewField(card, 'Letterhead', preview.letterhead || 'None');
            appendPreviewField(card, 'Blocks', preview.block_count || 0);
            var firstLinesLabel = document.createElement('strong');
            firstLinesLabel.textContent = 'First lines:';
            card.appendChild(firstLinesLabel);
            var firstLines = document.createElement('ul');
            (Array.isArray(preview.first_lines) ? preview.first_lines : [])
                .forEach(function (line) {
                    var item = document.createElement('li');
                    item.textContent = String(line);
                    firstLines.appendChild(item);
                });
            card.appendChild(firstLines);
        } else {
            var genericPreview = document.createElement('pre');
            genericPreview.textContent = JSON.stringify(preview, null, 2);
            card.appendChild(genericPreview);
        }

        var buttons = document.createElement('div');
        buttons.className = 'dgai-pending__actions';
        var confirmButton = document.createElement('button');
        confirmButton.type = 'button';
        confirmButton.textContent = 'Confirm';
        confirmButton.addEventListener('click', function () {
            submitAction(confirmUrl, action.token, card, confirmButton);
        });
        var cancelButton = document.createElement('button');
        cancelButton.type = 'button';
        cancelButton.textContent = 'Cancel';
        cancelButton.addEventListener('click', function () {
            submitAction(cancelUrl, action.token, card, cancelButton);
        });
        buttons.appendChild(confirmButton);
        buttons.appendChild(cancelButton);
        card.appendChild(buttons);
        pendingActions.appendChild(card);
    }

    function sendMessage() {
        if (busy) {
            return;
        }

        var text = (input.value || '').trim();
        if (!text) {
            input.focus();
            return;
        }

        var previous = history.slice(-10);
        setConversationState(true);
        addMessage('user', text);
        history.push({ role: 'user', content: text });
        history = history.slice(-10);
        persistHistory();

        input.value = '';
        resizeInput();
        setBusy(true);

        var thinking = addMessage('assistant', 'Thinking...', 'is-thinking');

        fetch(chatUrl, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'Accept': 'application/json',
                'X-CSRFToken': csrfToken()
            },
            body: JSON.stringify({ message: text, history: previous })
        })
            .then(function (response) {
                return response.json()
                    .catch(function () { return {}; })
                    .then(function (data) {
                        return { ok: response.ok, status: response.status, data: data };
                    });
            })
            .then(function (result) {
                removeNode(thinking);
                var reply = result.data && result.data.reply;
                if (result.ok && typeof reply === 'string' && reply) {
                    addMessage('assistant', reply);
                    history.push({ role: 'assistant', content: reply });
                    history = history.slice(-10);
                    persistHistory();
                    var actions = result.data && result.data.pending_actions;
                    if (Array.isArray(actions)) {
                        actions.forEach(addPendingAction);
                    }
                } else {
                    addMessage('assistant', errorMessage(result.status), 'is-error');
                }
            })
            .catch(function () {
                removeNode(thinking);
                addMessage('assistant', errorMessage(0), 'is-error');
            })
            .then(function () {
                setBusy(false);
                if (input) {
                    input.focus();
                }
            });
    }

    if (form) {
        form.addEventListener('submit', function (event) {
            event.preventDefault();
            sendMessage();
        });
    }

    if (input) {
        input.addEventListener('keydown', function (event) {
            if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                sendMessage();
            }
        });
        input.addEventListener('input', resizeInput);
    }

    if (newChatButton) {
        newChatButton.addEventListener('click', function () {
            resetChat(true);
        });
    }

    var logoutForm = document.querySelector('form[action$="/logout/"]');
    if (logoutForm) {
        logoutForm.addEventListener('submit', clearAllStoredHistory);
    }

    renderCapabilities();
    restoreHistory();
    resizeInput();
})();
