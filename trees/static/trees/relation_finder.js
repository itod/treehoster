/* Two-Person Relationship Finder — keyboard-accessible dual person picker (CSP-safe) */
(function () {
    'use strict';

    function initRelationFinder() {
        var dataEl = document.getElementById('relation-finder-data');
        var form = document.getElementById('rel-finder-form');
        if (!dataEl || !form) return;

        var data;
        try {
            data = JSON.parse(dataEl.textContent);
        } catch (err) {
            return;
        }

        var people = (data && data.people) || [];
        var urlTemplate = (data && data.url_template) || '';
        var byId = {};
        for (var i = 0; i < people.length; i++) {
            byId[String(people[i].id)] = people[i];
        }

        var state = {
            a: data.lhs_id ? String(data.lhs_id) : '',
            b: data.rhs_id ? String(data.rhs_id) : '',
        };

        var inputA = document.getElementById('rel-picker-a');
        var listA = document.getElementById('rel-results-a');
        var inputB = document.getElementById('rel-picker-b');
        var listB = document.getElementById('rel-results-b');
        var swapBtn = document.getElementById('rel-swap-btn');
        var submitBtn = document.getElementById('rel-compare-btn');
        var errorEl = document.getElementById('rel-finder-error');

        function formatPersonLabel(p) {
            if (!p) return '';
            return p.years ? (p.name + ' (' + p.years + ')') : p.name;
        }

        function setError(msg) {
            if (!errorEl) return;
            errorEl.textContent = msg || '';
            errorEl.hidden = !msg;
        }

        function navigateToRelation(idA, idB) {
            if (!idA || !idB || !urlTemplate) return;
            var target = urlTemplate
                .replace('111111', encodeURIComponent(idA))
                .replace('222222', encodeURIComponent(idB));
            window.location.href = target;
        }

        function scoreMatch(person, tokens) {
            var hay = (person.name + ' ' + (person.years || '')).toLowerCase();
            for (var t = 0; t < tokens.length; t++) {
                if (hay.indexOf(tokens[t]) === -1) return -1;
            }
            var nameLower = person.name.toLowerCase();
            if (nameLower.indexOf(tokens[0]) === 0) return 0;
            return 1;
        }

        function wirePicker(slotKey, inputEl, resultsEl) {
            if (!inputEl || !resultsEl) return;

            var kbd = (window.TreeHosterViz && window.TreeHosterViz.wireListKeyboard)
                ? window.TreeHosterViz.wireListKeyboard(inputEl, resultsEl, { itemSelector: 'button[data-person-id]' })
                : null;

            function closeResults() {
                resultsEl.hidden = true;
                inputEl.setAttribute('aria-expanded', 'false');
                if (kbd) kbd.reset();
            }

            function selectPerson(p) {
                state[slotKey] = String(p.id);
                inputEl.value = formatPersonLabel(p);
                closeResults();
                setError('');
                updateButtons();
            }

            function renderMatches(query) {
                while (resultsEl.firstChild) resultsEl.removeChild(resultsEl.firstChild);
                var q = (query || '').trim().toLowerCase();
                var matches = [];
                if (!q) {
                    matches = people.slice(0, 12);
                } else {
                    var tokens = q.split(/\s+/);
                    var scored = [];
                    for (var i = 0; i < people.length; i++) {
                        var sc = scoreMatch(people[i], tokens);
                        if (sc >= 0) scored.push({ sc: sc, p: people[i] });
                    }
                    scored.sort(function (x, y) {
                        if (x.sc !== y.sc) return x.sc - y.sc;
                        return x.p.name.localeCompare(y.p.name);
                    });
                    for (var j = 0; j < Math.min(14, scored.length); j++) {
                        matches.push(scored[j].p);
                    }
                }

                if (!matches.length) {
                    var empty = document.createElement('div');
                    empty.className = 'viz-ev-focus-empty';
                    empty.textContent = 'No matching people';
                    resultsEl.appendChild(empty);
                } else {
                    for (var k = 0; k < matches.length; k++) {
                        (function (p) {
                            var btn = document.createElement('button');
                            btn.type = 'button';
                            btn.className = 'viz-ev-focus-item';
                            btn.setAttribute('role', 'option');
                            btn.setAttribute('data-person-id', String(p.id));

                            var dot = document.createElement('span');
                            dot.className = 'th-rel-dot th-rel-dot-' + (p.gender || 'unknown');
                            dot.setAttribute('aria-hidden', 'true');
                            btn.appendChild(dot);

                            var nameSpan = document.createElement('span');
                            nameSpan.className = 'viz-ev-focus-name';
                            nameSpan.textContent = p.name;
                            btn.appendChild(nameSpan);

                            if (p.years) {
                                var yrSpan = document.createElement('span');
                                yrSpan.className = 'viz-ev-focus-meta';
                                yrSpan.textContent = p.years;
                                btn.appendChild(yrSpan);
                            }

                            btn.addEventListener('click', function () {
                                selectPerson(p);
                            });
                            resultsEl.appendChild(btn);
                        })(matches[k]);
                    }
                }

                resultsEl.hidden = false;
                inputEl.setAttribute('aria-expanded', 'true');
                if (kbd) kbd.reset();
            }

            inputEl.addEventListener('focus', function () {
                renderMatches(inputEl.value);
            });

            inputEl.addEventListener('input', function () {
                state[slotKey] = '';
                updateButtons();
                renderMatches(inputEl.value);
            });

            document.addEventListener('click', function (evt) {
                if (!evt.target || !evt.target.closest) return;
                if (!evt.target.closest('.th-rel-picker-field') || (evt.target !== inputEl && !resultsEl.contains(evt.target))) {
                    closeResults();
                }
            });
        }

        function updateButtons() {
            if (submitBtn) {
                submitBtn.disabled = !(state.a && state.b);
            }
            if (swapBtn) {
                swapBtn.disabled = !(state.a || state.b);
            }
        }

        // Pre-populate inputs
        if (state.a && byId[state.a] && inputA) {
            inputA.value = formatPersonLabel(byId[state.a]);
        }
        if (state.b && byId[state.b] && inputB) {
            inputB.value = formatPersonLabel(byId[state.b]);
        }

        wirePicker('a', inputA, listA);
        wirePicker('b', inputB, listB);
        updateButtons();

        if (swapBtn) {
            swapBtn.addEventListener('click', function () {
                var prevA = state.a;
                var prevB = state.b;
                state.a = prevB;
                state.b = prevA;
                if (inputA) inputA.value = state.a && byId[state.a] ? formatPersonLabel(byId[state.a]) : '';
                if (inputB) inputB.value = state.b && byId[state.b] ? formatPersonLabel(byId[state.b]) : '';
                updateButtons();
                if (state.a && state.b) {
                    navigateToRelation(state.a, state.b);
                }
            });
        }

        form.addEventListener('submit', function (evt) {
            evt.preventDefault();
            if (!state.a || !state.b) {
                setError('Please select both Person A and Person B from the list.');
                return;
            }
            setError('');
            navigateToRelation(state.a, state.b);
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initRelationFinder);
    } else {
        initRelationFinder();
    }
})();
