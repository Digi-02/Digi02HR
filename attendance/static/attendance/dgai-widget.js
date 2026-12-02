(function () {
    'use strict';

    var widget = document.getElementById('dgaiWidget');
    var bubble = document.getElementById('dgaiWidgetToggle');
    var panel = document.getElementById('dgaiWidgetPanel');
    var closeButton = document.getElementById('dgaiPanelClose');
    var input = document.getElementById('dgaiInput');

    if (!widget || !bubble || !panel || !closeButton || !input) {
        return;
    }

    function setOpen(open) {
        panel.classList.toggle('is-open', open);
        panel.setAttribute('aria-hidden', open ? 'false' : 'true');
        panel.inert = !open;
        bubble.setAttribute('aria-expanded', open ? 'true' : 'false');

        if (open) {
            window.requestAnimationFrame(function () {
                if (panel.classList.contains('is-open')) {
                    input.focus();
                }
            });
        } else {
            bubble.focus();
        }
    }

    bubble.addEventListener('click', function () {
        setOpen(!panel.classList.contains('is-open'));
    });

    closeButton.addEventListener('click', function () {
        setOpen(false);
    });

    panel.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') {
            event.preventDefault();
            setOpen(false);
            return;
        }
        if (event.key !== 'Tab') {
            return;
        }

        var focusable = panel.querySelectorAll(
            'a[href], button:not(:disabled), textarea:not(:disabled), input:not(:disabled), [tabindex]:not([tabindex="-1"])'
        );
        if (!focusable.length) {
            event.preventDefault();
            return;
        }

        var first = focusable[0];
        var last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    });
})();
