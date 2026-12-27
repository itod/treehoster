/* Archival Scan & Document Lightbox Viewer (Zero dependencies, strict CSP safe)
 * Features:
 * - Click any [data-th-lightbox] image link (or image link inside .page-content figure)
 * - Mouse-wheel zoom, drag-to-pan, double-click zoom toggle, zoom +/- / fit controls
 * - Rotate left/right (90 deg steps) and Invert/High-Contrast mode for faded scans
 * - Side-by-side DE/EN transcription drawer when opened from a citation scan
 * - Multi-image group navigation (ArrowLeft / ArrowRight / prev-next buttons)
 * - Full keyboard shortcuts: Esc, +/-, 0, R, I, T, Left/Right
 */
(function () {
    'use strict';

    var IMAGE_HREF_RE = /\.(jpe?g|png|webp|gif)(\?.*)?$/i;
    var MIN_SCALE = 0.5;
    var MAX_SCALE = 6;

    var state = {
        open: false,
        items: [],
        index: 0,
        scale: 1,
        tx: 0,
        ty: 0,
        rotation: 0,
        inverted: false,
        highContrast: false,
        showTranscript: false,
        dragging: false,
        dragStartX: 0,
        dragStartY: 0,
        dragBaseTx: 0,
        dragBaseTy: 0,
        lastFocus: null,
        transcriptSourceCard: null,
    };

    var dom = null;

    function el(tag, className, attrs) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (attrs) {
            var keys = Object.keys(attrs);
            for (var i = 0; i < keys.length; i++) {
                node.setAttribute(keys[i], attrs[keys[i]]);
            }
        }
        return node;
    }

    function buildDom() {
        if (dom) return dom;

        var overlay = el('div', 'th-lightbox', {
            id: 'th-lightbox',
            role: 'dialog',
            'aria-modal': 'true',
            'aria-label': 'Archival Document Viewer',
            hidden: 'hidden',
        });

        // Top toolbar
        var toolbar = el('div', 'th-lb-toolbar');
        var titleWrap = el('div', 'th-lb-title-wrap');
        var counterEl = el('span', 'th-lb-counter');
        var captionEl = el('span', 'th-lb-caption');
        titleWrap.appendChild(counterEl);
        titleWrap.appendChild(captionEl);

        var controls = el('div', 'th-lb-controls');
        var btnZoomOut = el('button', 'th-lb-btn', { type: 'button', title: 'Zoom out (-)', 'aria-label': 'Zoom out' });
        btnZoomOut.textContent = '\u2212';
        var zoomReadout = el('span', 'th-lb-zoom-readout');
        zoomReadout.textContent = '100%';
        var btnZoomIn = el('button', 'th-lb-btn', { type: 'button', title: 'Zoom in (+)', 'aria-label': 'Zoom in' });
        btnZoomIn.textContent = '+';
        var btnReset = el('button', 'th-lb-btn', { type: 'button', title: 'Reset view (0)', 'aria-label': 'Reset zoom and rotation' });
        btnReset.textContent = 'Fit';
        var btnRotL = el('button', 'th-lb-btn', { type: 'button', title: 'Rotate left', 'aria-label': 'Rotate left 90 degrees' });
        btnRotL.textContent = '\u21BA';
        var btnRotR = el('button', 'th-lb-btn', { type: 'button', title: 'Rotate right (R)', 'aria-label': 'Rotate right 90 degrees' });
        btnRotR.textContent = '\u21BB';
        var btnContrast = el('button', 'th-lb-btn', { type: 'button', title: 'Boost contrast for faded ink', 'aria-label': 'Toggle high contrast', 'aria-pressed': 'false' });
        btnContrast.textContent = 'Contrast';
        var btnInvert = el('button', 'th-lb-btn', { type: 'button', title: 'Invert colors (I)', 'aria-label': 'Toggle invert colors', 'aria-pressed': 'false' });
        btnInvert.textContent = 'Invert';
        var btnTranscript = el('button', 'th-lb-btn th-lb-btn-transcript', { type: 'button', title: 'Toggle transcription panel (T)', 'aria-label': 'Toggle transcription', 'aria-pressed': 'false', hidden: 'hidden' });
        btnTranscript.textContent = 'Transcription';
        var linkOpen = el('a', 'th-lb-btn th-lb-link', { target: '_blank', rel: 'noopener noreferrer', title: 'Open full-resolution file in new tab', 'aria-label': 'Open full-resolution file' });
        linkOpen.textContent = 'Original \u2197';
        var btnClose = el('button', 'th-lb-btn th-lb-btn-close', { type: 'button', title: 'Close (Esc)', 'aria-label': 'Close viewer' });
        btnClose.textContent = '\u00D7';

        controls.appendChild(btnZoomOut);
        controls.appendChild(zoomReadout);
        controls.appendChild(btnZoomIn);
        controls.appendChild(btnReset);
        controls.appendChild(btnRotL);
        controls.appendChild(btnRotR);
        controls.appendChild(btnContrast);
        controls.appendChild(btnInvert);
        controls.appendChild(btnTranscript);
        controls.appendChild(linkOpen);
        controls.appendChild(btnClose);

        toolbar.appendChild(titleWrap);
        toolbar.appendChild(controls);

        // Main body (canvas + optional transcription sidebar)
        var body = el('div', 'th-lb-body');
        var stage = el('div', 'th-lb-stage');
        var imgWrap = el('div', 'th-lb-img-wrap');
        var img = el('img', 'th-lb-img', { alt: '', draggable: 'false' });
        imgWrap.appendChild(img);
        stage.appendChild(imgWrap);

        var btnPrev = el('button', 'th-lb-nav th-lb-prev', { type: 'button', title: 'Previous scan (Left arrow)', 'aria-label': 'Previous image', hidden: 'hidden' });
        btnPrev.textContent = '\u2039';
        var btnNext = el('button', 'th-lb-nav th-lb-next', { type: 'button', title: 'Next scan (Right arrow)', 'aria-label': 'Next image', hidden: 'hidden' });
        btnNext.textContent = '\u203A';
        stage.appendChild(btnPrev);
        stage.appendChild(btnNext);

        var aside = el('aside', 'th-lb-transcript', { 'aria-label': 'Document Transcription', hidden: 'hidden' });
        var asideHead = el('div', 'th-lb-transcript-head');
        var asideTitle = el('strong');
        asideTitle.textContent = 'Transcription';
        var asidePills = el('div', 'th-lb-transcript-pills');
        asideHead.appendChild(asideTitle);
        asideHead.appendChild(asidePills);
        var asideBody = el('div', 'th-lb-transcript-body');
        aside.appendChild(asideHead);
        aside.appendChild(asideBody);

        body.appendChild(stage);
        body.appendChild(aside);

        // Footer hint bar
        var hint = el('div', 'th-lb-hint');
        hint.textContent = 'Scroll to zoom \u00B7 Drag to pan \u00B7 Double-click to zoom \u00B7 R rotate \u00B7 I invert \u00B7 Esc close';

        overlay.appendChild(toolbar);
        overlay.appendChild(body);
        overlay.appendChild(hint);
        document.body.appendChild(overlay);

        dom = {
            overlay: overlay,
            counterEl: counterEl,
            captionEl: captionEl,
            zoomReadout: zoomReadout,
            btnZoomOut: btnZoomOut,
            btnZoomIn: btnZoomIn,
            btnReset: btnReset,
            btnRotL: btnRotL,
            btnRotR: btnRotR,
            btnContrast: btnContrast,
            btnInvert: btnInvert,
            btnTranscript: btnTranscript,
            linkOpen: linkOpen,
            btnClose: btnClose,
            stage: stage,
            imgWrap: imgWrap,
            img: img,
            btnPrev: btnPrev,
            btnNext: btnNext,
            aside: aside,
            asidePills: asidePills,
            asideBody: asideBody,
        };

        // Wire controls
        btnClose.addEventListener('click', closeLightbox);
        btnZoomIn.addEventListener('click', function () { zoomBy(1.3); });
        btnZoomOut.addEventListener('click', function () { zoomBy(1 / 1.3); });
        btnReset.addEventListener('click', resetTransform);
        btnRotL.addEventListener('click', function () { rotateBy(-90); });
        btnRotR.addEventListener('click', function () { rotateBy(90); });
        btnContrast.addEventListener('click', function () {
            state.highContrast = !state.highContrast;
            applyImageFilter();
        });
        btnInvert.addEventListener('click', function () {
            state.inverted = !state.inverted;
            applyImageFilter();
        });
        btnTranscript.addEventListener('click', function () {
            setTranscriptVisible(!state.showTranscript);
        });
        btnPrev.addEventListener('click', function () { stepItem(-1); });
        btnNext.addEventListener('click', function () { stepItem(1); });

        // Close on backdrop click (only when clicking directly on empty stage background)
        stage.addEventListener('click', function (evt) {
            if (evt.target === stage && !state.dragging) {
                closeLightbox();
            }
        });

        // Double-click image to toggle 1x <-> 2.25x zoom
        img.addEventListener('dblclick', function (evt) {
            evt.preventDefault();
            if (state.scale > 1.15) {
                resetTransform();
            } else {
                state.scale = 2.25;
                state.tx = 0;
                state.ty = 0;
                applyTransform();
            }
        });

        // Mouse-wheel zoom
        stage.addEventListener('wheel', function (evt) {
            if (!state.open) return;
            evt.preventDefault();
            var factor = evt.deltaY < 0 ? 1.18 : 1 / 1.18;
            zoomBy(factor);
        }, { passive: false });

        // Prevent iPadOS/iOS Safari native page pinch-zoom over the lightbox stage
        stage.addEventListener('gesturestart', function (evt) { evt.preventDefault(); }, { passive: false });
        stage.addEventListener('gesturechange', function (evt) { evt.preventDefault(); }, { passive: false });

        // Pointer drag-to-pan + two-finger pinch-to-zoom + touch double-tap toggle
        var lbPointers = new Map();
        var lbDragId = null;
        var lbPinchStartDist = 0;
        var lbPinchStartScale = 1;
        var lbPinchStartTx = 0;
        var lbPinchStartTy = 0;
        var lbPinchStartMidX = 0;
        var lbPinchStartMidY = 0;
        var lbLastTapTime = 0;
        var lbLastTapX = 0;
        var lbLastTapY = 0;
        var lbDragMoved = false;

        stage.addEventListener('pointerdown', function (evt) {
            if (evt.pointerType === 'mouse' && evt.button !== 0) return;
            if (evt.target !== img && evt.target !== imgWrap) return;
            evt.preventDefault();
            if (stage.setPointerCapture) {
                try { stage.setPointerCapture(evt.pointerId); } catch (err) { /* ignore */ }
            }
            lbPointers.set(evt.pointerId, { x: evt.clientX, y: evt.clientY });

            if (lbPointers.size === 1) {
                lbDragId = evt.pointerId;
                state.dragging = true;
                lbDragMoved = false;
                state.dragStartX = evt.clientX;
                state.dragStartY = evt.clientY;
                state.dragBaseTx = state.tx;
                state.dragBaseTy = state.ty;
                stage.classList.add('is-dragging');
            } else if (lbPointers.size === 2) {
                lbDragId = null;
                state.dragging = true;
                lbDragMoved = true;
                var pts = Array.from(lbPointers.values());
                lbPinchStartDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) || 1;
                lbPinchStartScale = state.scale;
                lbPinchStartTx = state.tx;
                lbPinchStartTy = state.ty;
                lbPinchStartMidX = (pts[0].x + pts[1].x) * 0.5;
                lbPinchStartMidY = (pts[0].y + pts[1].y) * 0.5;
                stage.classList.add('is-dragging');
            }
        });

        stage.addEventListener('pointermove', function (evt) {
            if (!lbPointers.has(evt.pointerId)) return;
            lbPointers.set(evt.pointerId, { x: evt.clientX, y: evt.clientY });

            if (lbPointers.size >= 2) {
                var pts = Array.from(lbPointers.values());
                var dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) || 1;
                var midX = (pts[0].x + pts[1].x) * 0.5;
                var midY = (pts[0].y + pts[1].y) * 0.5;
                var rect = stage.getBoundingClientRect();
                var cx = rect.left + rect.width * 0.5;
                var cy = rect.top + rect.height * 0.5;
                var nextScale = Math.max(MIN_SCALE, Math.min(MAX_SCALE, lbPinchStartScale * (dist / lbPinchStartDist)));
                var ratio = nextScale / lbPinchStartScale;
                var offX = lbPinchStartMidX - cx;
                var offY = lbPinchStartMidY - cy;
                state.scale = nextScale;
                state.tx = (midX - lbPinchStartMidX) + offX - (offX - lbPinchStartTx) * ratio;
                state.ty = (midY - lbPinchStartMidY) + offY - (offY - lbPinchStartTy) * ratio;
                applyTransform();
                return;
            }

            if (lbDragId === evt.pointerId && state.dragging) {
                var dx = evt.clientX - state.dragStartX;
                var dy = evt.clientY - state.dragStartY;
                if (!lbDragMoved && Math.hypot(dx, dy) > 6) {
                    lbDragMoved = true;
                }
                if (lbDragMoved) {
                    state.tx = state.dragBaseTx + dx;
                    state.ty = state.dragBaseTy + dy;
                    applyTransform();
                }
            }
        });

        function endDrag(evt) {
            if (evt && evt.pointerId !== undefined) {
                lbPointers.delete(evt.pointerId);
                if (stage.releasePointerCapture) {
                    try { stage.releasePointerCapture(evt.pointerId); } catch (err) { /* ignore */ }
                }
            } else {
                lbPointers.clear();
            }

            if (lbPointers.size === 1) {
                var rem = lbPointers.entries().next().value;
                lbDragId = rem[0];
                state.dragStartX = rem[1].x;
                state.dragStartY = rem[1].y;
                state.dragBaseTx = state.tx;
                state.dragBaseTy = state.ty;
                lbDragMoved = true;
                return;
            }

            var wasTap = evt && evt.type === 'pointerup' && evt.pointerType === 'touch' && !lbDragMoved;
            lbDragId = null;
            state.dragging = false;
            stage.classList.remove('is-dragging');

            if (wasTap) {
                var now = Date.now();
                if (now - lbLastTapTime < 320 && Math.hypot(evt.clientX - lbLastTapX, evt.clientY - lbLastTapY) < 32) {
                    lbLastTapTime = 0;
                    if (state.scale > 1.15) {
                        resetTransform();
                    } else {
                        state.scale = 2.25;
                        state.tx = 0;
                        state.ty = 0;
                        applyTransform();
                    }
                } else {
                    lbLastTapTime = now;
                    lbLastTapX = evt.clientX;
                    lbLastTapY = evt.clientY;
                }
            }
        }
        stage.addEventListener('pointerup', endDrag);
        stage.addEventListener('pointercancel', endDrag);

        return dom;
    }

    function applyTransform() {
        if (!dom) return;
        dom.img.style.transform =
            'translate(' + state.tx.toFixed(1) + 'px, ' + state.ty.toFixed(1) + 'px) ' +
            'scale(' + state.scale.toFixed(3) + ') ' +
            'rotate(' + state.rotation + 'deg)';
        dom.zoomReadout.textContent = Math.round(state.scale * 100) + '%';
        dom.stage.classList.toggle('is-zoomed', state.scale > 1.01);
    }

    function applyImageFilter() {
        if (!dom) return;
        dom.img.classList.toggle('th-lb-inverted', state.inverted);
        dom.img.classList.toggle('th-lb-contrast', state.highContrast);
        dom.btnInvert.classList.toggle('is-active', state.inverted);
        dom.btnInvert.setAttribute('aria-pressed', state.inverted ? 'true' : 'false');
        dom.btnContrast.classList.toggle('is-active', state.highContrast);
        dom.btnContrast.setAttribute('aria-pressed', state.highContrast ? 'true' : 'false');
    }

    function resetTransform() {
        state.scale = 1;
        state.tx = 0;
        state.ty = 0;
        state.rotation = 0;
        applyTransform();
    }

    function zoomBy(factor) {
        var next = Math.max(MIN_SCALE, Math.min(MAX_SCALE, state.scale * factor));
        if (Math.abs(next - 1) < 0.04) {
            next = 1;
            state.tx = 0;
            state.ty = 0;
        }
        state.scale = next;
        applyTransform();
    }

    function rotateBy(deg) {
        state.rotation = (state.rotation + deg) % 360;
        applyTransform();
    }

    function setTranscriptVisible(visible) {
        if (!dom) return;
        var hasTranscript = !dom.btnTranscript.hidden;
        state.showTranscript = Boolean(visible && hasTranscript);
        dom.aside.hidden = !state.showTranscript;
        dom.btnTranscript.classList.toggle('is-active', state.showTranscript);
        dom.btnTranscript.setAttribute('aria-pressed', state.showTranscript ? 'true' : 'false');
    }

    function populateTranscriptFromCard(card) {
        while (dom.asidePills.firstChild) dom.asidePills.removeChild(dom.asidePills.firstChild);
        while (dom.asideBody.firstChild) dom.asideBody.removeChild(dom.asideBody.firstChild);

        if (!card) {
            dom.btnTranscript.hidden = true;
            setTranscriptVisible(false);
            return;
        }

        var panels = card.querySelectorAll('.event-cite-transcription');
        if (!panels.length) {
            dom.btnTranscript.hidden = true;
            setTranscriptVisible(false);
            return;
        }

        var pillBtns = card.querySelectorAll('.cite-lang-btn');
        var clonedPanels = [];
        var activeId = null;

        for (var i = 0; i < panels.length; i++) {
            var tid = panels[i].getAttribute('data-transcription-id') || String(i);
            var clone = panels[i].cloneNode(true);
            var isVis = !panels[i].hidden;
            if (isVis && activeId === null) activeId = tid;
            clone.setAttribute('data-lb-tid', tid);
            dom.asideBody.appendChild(clone);
            clonedPanels.push(clone);
        }
        if (activeId === null && clonedPanels.length) {
            activeId = clonedPanels[0].getAttribute('data-lb-tid');
        }

        function selectTid(tid) {
            for (var p = 0; p < clonedPanels.length; p++) {
                clonedPanels[p].hidden = clonedPanels[p].getAttribute('data-lb-tid') !== tid;
            }
            var btns = dom.asidePills.querySelectorAll('button');
            for (var b = 0; b < btns.length; b++) {
                var on = btns[b].getAttribute('data-lb-tid') === tid;
                btns[b].classList.toggle('active', on);
                btns[b].setAttribute('aria-selected', on ? 'true' : 'false');
            }
        }

        for (var j = 0; j < pillBtns.length; j++) {
            (function (origBtn) {
                var tid = origBtn.getAttribute('data-transcription-id') || '';
                var btn = el('button', 'cite-lang-btn', {
                    type: 'button',
                    'data-lb-tid': tid,
                    title: origBtn.getAttribute('title') || origBtn.textContent,
                    'aria-selected': tid === activeId ? 'true' : 'false',
                });
                btn.textContent = origBtn.textContent;
                if (tid === activeId) btn.classList.add('active');
                btn.addEventListener('click', function () {
                    selectTid(tid);
                });
                dom.asidePills.appendChild(btn);
            })(pillBtns[j]);
        }

        selectTid(activeId);
        dom.btnTranscript.hidden = false;
        // Default open on wider desktop viewports so reader sees scan + transcription together
        setTranscriptVisible(window.innerWidth >= 960);
    }

    function renderCurrentItem() {
        var item = state.items[state.index];
        if (!item) return;

        resetTransform();
        dom.img.src = item.src;
        dom.img.alt = item.caption || 'Archival scan';
        dom.captionEl.textContent = item.caption || '';
        dom.linkOpen.href = item.src;

        var multi = state.items.length > 1;
        dom.btnPrev.hidden = !multi;
        dom.btnNext.hidden = !multi;
        dom.counterEl.textContent = multi ? ((state.index + 1) + ' / ' + state.items.length) : '';
        dom.counterEl.hidden = !multi;

        populateTranscriptFromCard(item.citeCard);
    }

    function stepItem(delta) {
        if (state.items.length <= 1) return;
        state.index = (state.index + delta + state.items.length) % state.items.length;
        renderCurrentItem();
    }

    function openLightbox(items, startIndex, triggerEl) {
        buildDom();
        state.items = items;
        state.index = Math.max(0, Math.min(items.length - 1, startIndex || 0));
        state.inverted = false;
        state.highContrast = false;
        state.lastFocus = triggerEl || document.activeElement;
        state.open = true;

        applyImageFilter();
        renderCurrentItem();

        dom.overlay.hidden = false;
        document.documentElement.classList.add('th-lightbox-open');
        dom.btnClose.focus();
    }

    function closeLightbox() {
        if (!state.open || !dom) return;
        state.open = false;
        dom.overlay.hidden = true;
        dom.img.removeAttribute('src');
        document.documentElement.classList.remove('th-lightbox-open');
        if (state.lastFocus && typeof state.lastFocus.focus === 'function') {
            try { state.lastFocus.focus(); } catch (err) { /* ignore */ }
        }
        state.lastFocus = null;
    }

    function extractCaption(linkEl) {
        var explicit = linkEl.getAttribute('data-th-lightbox-caption');
        if (explicit) return explicit.trim();
        var fig = linkEl.closest('figure');
        if (fig) {
            var fc = fig.querySelector('figcaption');
            if (fc && fc.textContent.trim()) return fc.textContent.trim();
        }
        var img = linkEl.querySelector('img');
        if (img && img.alt && img.alt.trim()) return img.alt.trim();
        return '';
    }

    function findCiteCard(linkEl) {
        var citeId = linkEl.getAttribute('data-th-lightbox-cite-id');
        if (citeId) {
            var byId = document.getElementById(citeId);
            if (byId) return byId;
        }
        return linkEl.closest('.event-cite');
    }

    function collectGroup(linkEl) {
        var groupName = linkEl.getAttribute('data-th-lightbox-group');
        var groupLinks;
        if (groupName) {
            groupLinks = Array.prototype.slice.call(
                document.querySelectorAll('a[data-th-lightbox-group]')
            ).filter(function (a) {
                return a.getAttribute('data-th-lightbox-group') === groupName;
            });
        } else {
            groupLinks = [linkEl];
        }

        var items = [];
        var startIndex = 0;
        for (var i = 0; i < groupLinks.length; i++) {
            var a = groupLinks[i];
            if (a === linkEl) startIndex = items.length;
            items.push({
                src: a.href,
                caption: extractCaption(a),
                citeCard: findCiteCard(a),
            });
        }
        return { items: items, startIndex: startIndex };
    }

    function isLightboxLink(linkEl) {
        if (!linkEl || !linkEl.href) return false;
        if (linkEl.hasAttribute('data-th-lightbox')) return true;
        if (linkEl.closest('.page-content') && linkEl.querySelector('img') && IMAGE_HREF_RE.test(linkEl.getAttribute('href') || '')) {
            return true;
        }
        return false;
    }

    document.addEventListener('click', function (evt) {
        // Let modifier-clicks open in a new tab as usual
        if (evt.metaKey || evt.ctrlKey || evt.shiftKey || evt.altKey || evt.button !== 0) return;
        var link = evt.target && evt.target.closest ? evt.target.closest('a') : null;
        if (!isLightboxLink(link)) return;
        evt.preventDefault();
        var grp = collectGroup(link);
        if (grp.items.length) {
            openLightbox(grp.items, grp.startIndex, link);
        }
    });

    document.addEventListener('keydown', function (evt) {
        if (!state.open) return;
        if (evt.key === 'Escape') {
            evt.preventDefault();
            closeLightbox();
        } else if (evt.key === 'ArrowLeft') {
            evt.preventDefault();
            stepItem(-1);
        } else if (evt.key === 'ArrowRight') {
            evt.preventDefault();
            stepItem(1);
        } else if (evt.key === '+' || evt.key === '=') {
            evt.preventDefault();
            zoomBy(1.25);
        } else if (evt.key === '-' || evt.key === '_') {
            evt.preventDefault();
            zoomBy(1 / 1.25);
        } else if (evt.key === '0') {
            evt.preventDefault();
            resetTransform();
        } else if (evt.key === 'r' || evt.key === 'R') {
            evt.preventDefault();
            rotateBy(90);
        } else if (evt.key === 'i' || evt.key === 'I') {
            evt.preventDefault();
            state.inverted = !state.inverted;
            applyImageFilter();
        } else if (evt.key === 't' || evt.key === 'T') {
            if (dom && !dom.btnTranscript.hidden) {
                evt.preventDefault();
                setTranscriptVisible(!state.showTranscript);
            }
        }
    });

    window.TreeHosterLightbox = {
        open: openLightbox,
        close: closeLightbox,
    };
})();
