const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

class TestNode {
    constructor(tagName, text) {
        this.tagName = tagName;
        this.children = [];
        this.attributes = {};
        this.className = '';
        this._text = text || '';
    }

    appendChild(child) {
        this.children.push(child);
        return child;
    }

    setAttribute(name, value) {
        this.attributes[name] = value;
    }

    set textContent(value) {
        this._text = String(value);
        this.children = [];
    }

    get textContent() {
        return this._text + this.children.map(function (child) {
            return child.textContent;
        }).join('');
    }
}

function loadRenderer() {
    const document = {
        createElement(tagName) {
            return new TestNode(tagName);
        },
        createTextNode(text) {
            return new TestNode('#text', text);
        }
    };
    const window = {};
    const sourcePath = path.join(__dirname, '..', 'static', 'attendance', 'dgai-markdown.js');
    vm.runInNewContext(fs.readFileSync(sourcePath, 'utf8'), { document, window });
    return window.DigiAIMarkdown.render;
}

function findNodes(node, tagName) {
    const matches = node.tagName === tagName ? [node] : [];
    return matches.concat(node.children.flatMap(function (child) {
        return findNodes(child, tagName);
    }));
}

test('renders markdown tables in a labelled horizontal-scroll region', function () {
    const result = loadRenderer()('| Name | Status |\n| --- | --- |\n| Ada | Present |');
    assert.equal(findNodes(result, 'table').length, 1);
    assert.equal(findNodes(result, 'th').length, 2);
    assert.equal(findNodes(result, 'td').length, 2);
    const scroller = findNodes(result, 'div').find(function (node) {
        return node.className === 'dgai-rich__table-scroll';
    });
    assert.equal(scroller.attributes.role, 'region');
    assert.equal(scroller.attributes.tabindex, '0');
});

test('renders bold and inline code as text-only elements', function () {
    const result = loadRenderer()('**Bold** and `code`');
    assert.equal(findNodes(result, 'strong')[0].textContent, 'Bold');
    assert.equal(findNodes(result, 'code')[0].textContent, 'code');
    assert.equal(result.textContent, 'Bold and code');
});

test('renders bullet and numbered lists', function () {
    const result = loadRenderer()('- First\n- Second\n\n1. Third');
    assert.equal(findNodes(result, 'ul').length, 1);
    assert.equal(findNodes(result, 'ol').length, 1);
    assert.equal(findNodes(result, 'li').length, 3);
    assert.equal(result.textContent, 'FirstSecondThird');
});

test('preserves ordered-list numbers across interleaved paragraphs', function () {
    const result = loadRenderer()(
        '1. First item\nA paragraph between items.\n2. Second item\nAnother paragraph.\n3. Third item'
    );
    const lists = findNodes(result, 'ol');
    assert.deepEqual(lists.map(function (list) {
        return list.attributes.start;
    }), ['1', '2', '3']);
    assert.equal(result.textContent, 'First itemA paragraph between items.Second itemAnother paragraph.Third item');
});

test('shows HTML and script markup as inert text', function () {
    const text = '<script>alert(1)</script><b>hello</b>';
    const result = loadRenderer()(text);
    assert.equal(result.textContent, text);
    assert.equal(findNodes(result, 'script').length, 0);
    assert.equal(findNodes(result, 'b').length, 0);
});

test('renders user content without innerHTML', function () {
    const sourcePath = path.join(__dirname, '..', 'static', 'attendance', 'dgai-markdown.js');
    assert.equal(fs.readFileSync(sourcePath, 'utf8').includes('innerHTML'), false);
});
