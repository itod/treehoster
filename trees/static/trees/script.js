(function () {
    'use strict';

    var STORAGE_KEY = 'th-theme';
    var VALID_THEMES = ['light', 'sepia', 'dark'];

    function isValidTheme(val) {
        return VALID_THEMES.indexOf(val) !== -1;
    }

    function readStoredTheme() {
        try {
            var stored = window.localStorage.getItem(STORAGE_KEY);
            return isValidTheme(stored) ? stored : null;
        } catch (err) {
            return null;
        }
    }

    function detectPreferredTheme() {
        try {
            if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
                return 'dark';
            }
        } catch (err) {
            // ignore
        }
        return 'light';
    }

    function syncThemeButtons(theme) {
        var btns = document.querySelectorAll('[data-theme-choice]');
        for (var i = 0; i < btns.length; i++) {
            var isMatch = btns[i].getAttribute('data-theme-choice') === theme;
            btns[i].classList.toggle('is-active', isMatch);
            btns[i].setAttribute('aria-pressed', isMatch ? 'true' : 'false');
            if (btns[i].getAttribute('role') === 'menuitemradio') {
                btns[i].setAttribute('aria-checked', isMatch ? 'true' : 'false');
            }
        }
    }

    function applyTheme(theme, persist) {
        var next = isValidTheme(theme) ? theme : 'light';
        document.documentElement.setAttribute('data-theme', next);
        if (persist) {
            try {
                window.localStorage.setItem(STORAGE_KEY, next);
            } catch (err) {
                // ignore storage quota / privacy mode errors
            }
        }
        syncThemeButtons(next);
        try {
            window.dispatchEvent(new CustomEvent('th-theme-change', { detail: { theme: next } }));
        } catch (err) {
            // ignore
        }
        return next;
    }

    function getTheme() {
        var current = document.documentElement.getAttribute('data-theme');
        return isValidTheme(current) ? current : 'light';
    }

    // Immediate pre-paint theme initialization (runs synchronously from <head>)
    var initialTheme = readStoredTheme() || detectPreferredTheme();
    document.documentElement.setAttribute('data-theme', initialTheme);

    window.TreeHosterTheme = {
        get: getTheme,
        set: function (theme) {
            return applyTheme(theme, true);
        },
        themes: VALID_THEMES.slice(),
    };

    // Follow OS theme changes if the user hasn't picked a manual override
    try {
        if (window.matchMedia) {
            var mq = window.matchMedia('(prefers-color-scheme: dark)');
            var onSystemChange = function (evt) {
                if (!readStoredTheme()) {
                    applyTheme(evt.matches ? 'dark' : 'light', false);
                }
            };
            if (mq.addEventListener) {
                mq.addEventListener('change', onSystemChange);
            } else if (mq.addListener) {
                mq.addListener(onSystemChange);
            }
        }
    } catch (err) {
        // ignore
    }

    window.addEventListener('DOMContentLoaded', function () {
        syncThemeButtons(getTheme());

        // Theme switcher buttons
        var themeBtns = document.querySelectorAll('[data-theme-choice]');
        for (var t = 0; t < themeBtns.length; t++) {
            themeBtns[t].addEventListener('click', function () {
                var choice = this.getAttribute('data-theme-choice');
                if (choice) {
                    applyTheme(choice, true);
                }
                closeAllDropdowns(null);
            });
        }

        // Mobile navbar collapse toggle
        var navToggles = document.querySelectorAll('[data-th-toggle="nav"]');
        for (var nt = 0; nt < navToggles.length; nt++) {
            navToggles[nt].addEventListener('click', function () {
                var sel = this.getAttribute('data-th-target');
                var target = sel ? document.querySelector(sel) : null;
                if (!target) return;
                var open = target.classList.toggle('is-open');
                this.setAttribute('aria-expanded', open ? 'true' : 'false');
            });
        }

        // Navbar dropdown menus
        function closeAllDropdowns(exceptDropdown) {
            var openDrops = document.querySelectorAll('.dropdown.is-open');
            for (var d = 0; d < openDrops.length; d++) {
                if (exceptDropdown && openDrops[d] === exceptDropdown) continue;
                openDrops[d].classList.remove('is-open');
                var trig = openDrops[d].querySelector('[data-th-toggle="dropdown"]');
                if (trig) {
                    trig.setAttribute('aria-expanded', 'false');
                }
            }
        }

        var dropTriggers = document.querySelectorAll('[data-th-toggle="dropdown"]');
        for (var dt = 0; dt < dropTriggers.length; dt++) {
            dropTriggers[dt].addEventListener('click', function (evt) {
                evt.preventDefault();
                evt.stopPropagation();
                var parent = this.closest('.dropdown');
                if (!parent) return;
                var willOpen = !parent.classList.contains('is-open');
                closeAllDropdowns(parent);
                parent.classList.toggle('is-open', willOpen);
                this.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
            });
        }

        document.addEventListener('click', function (evt) {
            if (!evt.target || !evt.target.closest || !evt.target.closest('.dropdown')) {
                closeAllDropdowns(null);
            }
        });

        document.addEventListener('keydown', function (evt) {
            if (evt.key === 'Escape') {
                closeAllDropdowns(null);
            }
            // Press "/" anywhere outside a text input to focus site search
            if (evt.key === '/' && !evt.ctrlKey && !evt.metaKey && !evt.altKey) {
                var active = document.activeElement;
                var tag = active && active.tagName ? active.tagName.toLowerCase() : '';
                if (tag === 'input' || tag === 'textarea' || tag === 'select' || (active && active.isContentEditable)) {
                    return;
                }
                var searchEl = document.getElementById('th-search-query') || document.getElementById('nav-tree-search');
                if (searchEl) {
                    evt.preventDefault();
                    searchEl.focus();
                    if (typeof searchEl.select === 'function') {
                        searchEl.select();
                    }
                }
            }
        });

        // Navbar debounced live quick-search dropdown with ArrowDown/ArrowUp/Enter/Escape
        (function initNavQuickSearch() {
            var input = document.getElementById('nav-tree-search');
            var pop = document.getElementById('nav-search-suggest');
            if (!input || !pop) return;
            var suggestUrl = input.getAttribute('data-suggest-url');
            if (!suggestUrl) return;

            var timer = null;
            var activeIdx = -1;
            var aborter = null;
            var lastQuery = '';

            function getLinks() {
                return pop.querySelectorAll('a[data-suggest-item]');
            }

            function closePop() {
                pop.hidden = true;
                input.setAttribute('aria-expanded', 'false');
                activeIdx = -1;
            }

            function setActive(idx) {
                var links = getLinks();
                for (var i = 0; i < links.length; i++) {
                    var on = i === idx;
                    links[i].classList.toggle('is-kbd-active', on);
                    links[i].setAttribute('aria-selected', on ? 'true' : 'false');
                    if (on && typeof links[i].scrollIntoView === 'function') {
                        links[i].scrollIntoView({ block: 'nearest' });
                    }
                }
                activeIdx = idx;
            }

            function renderSuggestions(data) {
                while (pop.firstChild) {
                    pop.removeChild(pop.firstChild);
                }
                activeIdx = -1;
                var items = (data && data.items) || [];
                var total = (data && data.total) || 0;
                var q = (data && data.query) || '';
                if (!q) {
                    closePop();
                    return;
                }
                if (!items.length) {
                    var empty = document.createElement('div');
                    empty.className = 'nav-search-suggest-empty';
                    empty.textContent = 'No quick matches for "' + q + '"';
                    pop.appendChild(empty);
                } else {
                    for (var i = 0; i < items.length; i++) {
                        var it = items[i];
                        var a = document.createElement('a');
                        a.className = 'nav-search-suggest-item';
                        a.href = it.url;
                        a.setAttribute('role', 'option');
                        a.setAttribute('aria-selected', 'false');
                        a.setAttribute('data-suggest-item', '1');

                        var badge = document.createElement('span');
                        badge.className = 'th-search-badge th-search-badge-' + it.type;
                        badge.textContent = it.type_label;
                        a.appendChild(badge);

                        var main = document.createElement('span');
                        main.className = 'nav-search-suggest-main';
                        var titleEl = document.createElement('span');
                        titleEl.className = 'nav-search-suggest-title';
                        titleEl.textContent = it.title || '';
                        main.appendChild(titleEl);
                        if (it.meta) {
                            var metaEl = document.createElement('span');
                            metaEl.className = 'nav-search-suggest-meta';
                            metaEl.textContent = it.meta;
                            main.appendChild(metaEl);
                        }
                        a.appendChild(main);
                        (function (idxCopy) {
                            a.addEventListener('mouseenter', function () {
                                setActive(idxCopy);
                            });
                        })(i);
                        pop.appendChild(a);
                    }
                }

                var form = input.closest('form');
                var action = (data && data.search_url) || (form ? form.getAttribute('action') : '');
                if (action) {
                    var allLink = document.createElement('a');
                    allLink.className = 'nav-search-suggest-all';
                    allLink.href = action + '?q=' + encodeURIComponent(q);
                    allLink.setAttribute('role', 'option');
                    allLink.setAttribute('aria-selected', 'false');
                    allLink.setAttribute('data-suggest-item', '1');
                    allLink.textContent = total > 0
                        ? ('See all ' + total + ' results for "' + q + '" \u2192')
                        : ('Search all records for "' + q + '" \u2192');
                    var allIdx = items.length;
                    allLink.addEventListener('mouseenter', function () {
                        setActive(allIdx);
                    });
                    pop.appendChild(allLink);
                }

                pop.hidden = false;
                input.setAttribute('aria-expanded', 'true');
            }

            function fetchSuggestions(q) {
                if (aborter) {
                    try { aborter.abort(); } catch (err) { /* ignore */ }
                }
                if (typeof AbortController !== 'undefined') {
                    aborter = new AbortController();
                } else {
                    aborter = null;
                }
                var url = suggestUrl + '?q=' + encodeURIComponent(q);
                var opts = aborter ? { signal: aborter.signal, credentials: 'same-origin' } : { credentials: 'same-origin' };
                fetch(url, opts)
                    .then(function (resp) {
                        if (!resp.ok) throw new Error('HTTP ' + resp.status);
                        return resp.json();
                    })
                    .then(function (data) {
                        if (input.value.trim() !== q) return;
                        renderSuggestions(data);
                    })
                    .catch(function () {
                        // Ignore aborted / offline requests
                    });
            }

            input.addEventListener('input', function () {
                var q = input.value.trim();
                if (timer) clearTimeout(timer);
                if (q.length < 2) {
                    lastQuery = '';
                    closePop();
                    return;
                }
                timer = setTimeout(function () {
                    lastQuery = q;
                    fetchSuggestions(q);
                }, 180);
            });

            input.addEventListener('focus', function () {
                var q = input.value.trim();
                if (q.length >= 2 && q === lastQuery && pop.children.length) {
                    pop.hidden = false;
                    input.setAttribute('aria-expanded', 'true');
                }
            });

            input.addEventListener('keydown', function (evt) {
                if (evt.key === 'Escape') {
                    if (!pop.hidden) {
                        evt.preventDefault();
                        closePop();
                    } else {
                        input.blur();
                    }
                    return;
                }
                if (pop.hidden) return;
                var links = getLinks();
                if (!links.length) return;

                if (evt.key === 'ArrowDown') {
                    evt.preventDefault();
                    setActive(activeIdx < links.length - 1 ? activeIdx + 1 : 0);
                } else if (evt.key === 'ArrowUp') {
                    evt.preventDefault();
                    setActive(activeIdx > 0 ? activeIdx - 1 : links.length - 1);
                } else if (evt.key === 'Enter' && activeIdx >= 0 && links[activeIdx]) {
                    evt.preventDefault();
                    window.location.href = links[activeIdx].href;
                }
            });

            document.addEventListener('click', function (evt) {
                if (!evt.target || !evt.target.closest || !evt.target.closest('.nav-search-form')) {
                    closePop();
                }
            });
        })();
    });
})();

function $(id) {
    return document.getElementById(id);
}

function formSubmit(form) {
    var func = function() {return false;};
    form.onsubmit = func;
    // MUST DELAY so not to break multiple submit button recognition
    setTimeout(function () {
        var els = form.elements;
        for (var i = 0; i < els.length; i++) {
            var el = els[i];
            if (el.getAttribute('type') == 'submit') {
                el.setAttribute('disabled', 'disabled');
                el.onclick = func;
            }
        }
    }, 0);
    return true;
}

window.addEventListener('DOMContentLoaded', function() {
    var forms = document.forms;
    for (var i = 0; i < forms.length; i++) {
        var method = (forms[i].getAttribute('method') || 'get').toLowerCase();
        if (method === 'get') {
            continue;
        }
        forms[i].onsubmit = function() {
            return formSubmit(this);
        };
    }

    var btn = $('add-family-link');
    var pop = $('add-family-pop');
    if (btn && pop) {
        btn.addEventListener('click', function(evt) {
            var alt = pop.style.display;
            var neu = alt == 'block' ? 'none' : 'block';
            pop.style.display = neu;
            evt.stopPropagation();
            evt.preventDefault();
            return false;
        });
        document.body.addEventListener('click', function() {
            pop.style.display = 'none';
        });
    }

    // Client-side dynamic Siblings expand/collapse on Person Detail (no page reload)
    var sibToggle = $('siblings-toggle');
    var allSibs = $('all-siblings');
    if (sibToggle && allSibs) {
        sibToggle.addEventListener('click', function(evt) {
            evt.preventDefault();
            var willShow = allSibs.hidden;
            allSibs.hidden = !willShow;
            sibToggle.setAttribute('aria-expanded', willShow ? 'true' : 'false');
            var arrow = sibToggle.querySelector('.th-siblings-arrow');
            if (arrow) {
                arrow.classList.toggle('arrow-down', willShow);
                arrow.classList.toggle('arrow-up', !willShow);
            }
        });
    }

    // Inline citation language pill toggles (DE / EN / etc.)
    document.body.addEventListener('click', function(evt) {
        var langBtn = evt.target && evt.target.closest ? evt.target.closest('.cite-lang-btn') : null;
        if (!langBtn) {
            return;
        }
        evt.preventDefault();
        var card = langBtn.closest('.event-cite');
        if (!card) {
            return;
        }
        var targetId = langBtn.getAttribute('data-transcription-id');
        var buttons = card.querySelectorAll('.cite-lang-btn');
        for (var j = 0; j < buttons.length; j++) {
            var isTarget = buttons[j].getAttribute('data-transcription-id') === targetId;
            buttons[j].classList.toggle('active', isTarget);
            buttons[j].setAttribute('aria-selected', isTarget ? 'true' : 'false');
        }
        var panels = card.querySelectorAll('.event-cite-transcription');
        for (var k = 0; k < panels.length; k++) {
            panels[k].hidden = panels[k].getAttribute('data-transcription-id') !== targetId;
        }
    });

    // Optional live filter for citation/event link select boxes
    var filterInput = $('cite-filter-input');
    if (filterInput) {
        var selectEl = document.querySelector('.cite-filter-select');
        if (selectEl) {
            var allOptions = [];
            for (var m = 0; m < selectEl.options.length; m++) {
                allOptions.push({
                    value: selectEl.options[m].value,
                    text: selectEl.options[m].text,
                    selected: selectEl.options[m].selected,
                });
            }
            filterInput.addEventListener('input', function() {
                var q = filterInput.value.trim().toLowerCase();
                var currentVal = selectEl.value;
                selectEl.innerHTML = '';
                for (var n = 0; n < allOptions.length; n++) {
                    var opt = allOptions[n];
                    if (!q || !opt.value || opt.text.toLowerCase().indexOf(q) !== -1) {
                        var el = document.createElement('option');
                        el.value = opt.value;
                        el.textContent = opt.text;
                        if (opt.value === currentVal) {
                            el.selected = true;
                        }
                        selectEl.appendChild(el);
                    }
                }
            });
        }
    }

    // CSP-safe generation-limit change handler on mini-tree page
    var genLimitInputs = document.querySelectorAll('[data-gen-limit-select]');
    for (var g = 0; g < genLimitInputs.length; g++) {
        genLimitInputs[g].addEventListener('change', function () {
            selectedGenerationLimitChanged(this);
        });
    }
});

function selectedGenerationLimitChanged(el) {
    var gens = el.value;
    var url = '' + window.location;
    var i = url.indexOf('?');
    if (i > -1) {
        url = url.substring(0, i);
    }
    url = url + '?generations=' + gens;
    window.location = url;
}
