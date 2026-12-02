(function () {
    'use strict';

    function appendText(parent, text) {
        var element = document.createElement('span');
        element.textContent = text;
        parent.appendChild(element);
    }

    function appendInline(parent, text) {
        var pattern = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/g;
        var offset = 0;
        var match;

        while ((match = pattern.exec(text)) !== null) {
            if (match.index > offset) {
                appendText(parent, text.slice(offset, match.index));
            }
            var token = match[0];
            var isBold = token.slice(0, 2) === '**';
            var element = document.createElement(isBold ? 'strong' : 'code');
            element.textContent = token.slice(isBold ? 2 : 1, isBold ? -2 : -1);
            parent.appendChild(element);
            offset = match.index + token.length;
        }
        if (offset < text.length) {
            appendText(parent, text.slice(offset));
        }
    }

    function tableCells(line) {
        var trimmed = line.trim();
        if (trimmed.charAt(0) !== '|' || trimmed.charAt(trimmed.length - 1) !== '|') {
            return null;
        }
        return trimmed.slice(1, -1).split('|').map(function (cell) {
            return cell.trim();
        });
    }

    function isTableSeparator(line) {
        var cells = tableCells(line);
        return Boolean(cells && cells.length && cells.every(function (cell) {
            return /^:?-{3,}:?$/.test(cell);
        }));
    }

    function listItem(line) {
        var unordered = line.match(/^\s*[-*+]\s+(.+)$/);
        if (unordered) {
            return { ordered: false, text: unordered[1] };
        }
        var ordered = line.match(/^\s*(\d+)[.)]\s+(.+)$/);
        return ordered ? {
            ordered: true,
            number: parseInt(ordered[1], 10),
            text: ordered[2]
        } : null;
    }

    function render(text) {
        var container = document.createElement('div');
        container.className = 'dgai-rich';
        var lines = text.split(/\r?\n/);
        var index = 0;

        while (index < lines.length) {
            if (!lines[index].trim()) {
                index += 1;
                continue;
            }

            var headerCells = tableCells(lines[index]);
            if (headerCells && index + 1 < lines.length && isTableSeparator(lines[index + 1])) {
                var scroller = document.createElement('div');
                scroller.className = 'dgai-rich__table-scroll';
                scroller.setAttribute('role', 'region');
                scroller.setAttribute('aria-label', 'Scrollable table');
                scroller.setAttribute('tabindex', '0');
                var table = document.createElement('table');
                var thead = document.createElement('thead');
                var headerRow = document.createElement('tr');
                headerCells.forEach(function (cell) {
                    var th = document.createElement('th');
                    appendInline(th, cell);
                    headerRow.appendChild(th);
                });
                thead.appendChild(headerRow);
                table.appendChild(thead);

                var tbody = document.createElement('tbody');
                index += 2;
                while (index < lines.length && tableCells(lines[index])) {
                    var cells = tableCells(lines[index]);
                    var row = document.createElement('tr');
                    for (var cellIndex = 0; cellIndex < headerCells.length; cellIndex += 1) {
                        var td = document.createElement('td');
                        appendInline(td, cells[cellIndex] || '');
                        row.appendChild(td);
                    }
                    tbody.appendChild(row);
                    index += 1;
                }
                table.appendChild(tbody);
                scroller.appendChild(table);
                container.appendChild(scroller);
                continue;
            }

            var firstItem = listItem(lines[index]);
            if (firstItem) {
                var orderedList = firstItem.ordered;
                var listElement = document.createElement(orderedList ? 'ol' : 'ul');
                if (orderedList) {
                    listElement.setAttribute('start', String(firstItem.number));
                }
                while (index < lines.length) {
                    var item = listItem(lines[index]);
                    if (!item || item.ordered !== orderedList) {
                        break;
                    }
                    var li = document.createElement('li');
                    appendInline(li, item.text);
                    listElement.appendChild(li);
                    index += 1;
                }
                container.appendChild(listElement);
                continue;
            }

            var paragraph = document.createElement('p');
            var firstLine = true;
            while (
                index < lines.length
                && lines[index].trim()
                && !listItem(lines[index])
                && !(tableCells(lines[index]) && index + 1 < lines.length && isTableSeparator(lines[index + 1]))
            ) {
                if (firstLine) {
                    firstLine = false;
                } else {
                    paragraph.appendChild(document.createElement('br'));
                }
                appendInline(paragraph, lines[index]);
                index += 1;
            }
            if (!firstLine) {
                container.appendChild(paragraph);
            }
        }
        return container;
    }

    window.DigiAIMarkdown = { render: render };
})();
