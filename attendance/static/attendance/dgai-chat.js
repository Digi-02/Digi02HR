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
    var statusLabel = document.getElementById('dgaiStatus');
    var chatUrl = root.getAttribute('data-chat-url');

    var history = [];
    var busy = false;

    var WELCOME = 'Hi, I am Digi AI. Ask me about general HR practice, or ask me to draft a message or outline a policy. I cannot see company data yet.';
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
        bubble.textContent = text;

        row.appendChild(meta);
        row.appendChild(bubble);
        list.appendChild(row);
        scrollToEnd();
        return row;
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
        history = [];
        addMessage('assistant', WELCOME);
        setStatus('Ready');
        if (input) {
            input.value = '';
            resizeInput();
        }
        if (focusInput && input) {
            input.focus();
        }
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
        addMessage('user', text);
        history.push({ role: 'user', content: text });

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

    resetChat(false);
    resizeInput();
})();
