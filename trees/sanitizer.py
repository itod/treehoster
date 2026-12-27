import nh3


ALLOWED_TRANSCRIPTION_TAGS = {
    'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'caption', 'colgroup', 'col',
    'p', 'br', 'div', 'span', 'hr',
    'em', 'i', 'strong', 'b', 'u', 's', 'strike', 'del', 'ins', 'sup', 'sub', 'small', 'mark',
    'ul', 'ol', 'li', 'dl', 'dt', 'dd', 'blockquote',
    'a',
}

ALLOWED_TRANSCRIPTION_ATTRIBUTES = {
    'a': {'href', 'title'},
    'th': {'colspan', 'rowspan', 'scope', 'class'},
    'td': {'colspan', 'rowspan', 'class'},
    'col': {'span', 'class'},
    'colgroup': {'span', 'class'},
    'table': {'class'},
    'thead': {'class'},
    'tbody': {'class'},
    'tfoot': {'class'},
    'tr': {'class'},
    'caption': {'class'},
    'div': {'class'},
    'span': {'class'},
    'p': {'class'},
    'blockquote': {'class'},
}

ALLOWED_URL_SCHEMES = {'http', 'https', 'mailto'}

ALLOWED_PAGE_TAGS = {
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'p', 'br', 'div', 'span', 'hr',
    'section', 'article', 'aside', 'header', 'footer', 'main', 'nav',
    'figure', 'figcaption', 'img', 'video', 'source',
    'a',
    'em', 'i', 'strong', 'b', 'u', 's', 'strike', 'del', 'ins', 'sup', 'sub', 'small', 'mark', 'abbr', 'cite',
    'ul', 'ol', 'li', 'dl', 'dt', 'dd',
    'blockquote', 'pre', 'code',
    'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'caption', 'colgroup', 'col',
}

ALLOWED_PAGE_ATTRIBUTES = {
    'h1': {'class', 'id'},
    'h2': {'class', 'id'},
    'h3': {'class', 'id'},
    'h4': {'class', 'id'},
    'h5': {'class', 'id'},
    'h6': {'class', 'id'},
    'p': {'class', 'id'},
    'div': {
        'class', 'id',
        'data-th-stripes-url',
        'data-th-stripes-color',
        'data-th-stripes-gens',
        'data-th-stripes-compact',
        'data-th-stripes-full-url',
    },
    'span': {'class', 'id'},
    'section': {'class', 'id'},
    'article': {'class', 'id'},
    'aside': {'class', 'id'},
    'header': {'class', 'id'},
    'footer': {'class', 'id'},
    'main': {'class', 'id'},
    'nav': {'class', 'id'},
    'figure': {'class', 'id'},
    'figcaption': {'class'},
    'img': {'src', 'srcset', 'alt', 'title', 'class', 'width', 'height', 'loading'},
    'video': {'src', 'poster', 'width', 'height', 'controls', 'loop', 'muted', 'playsinline', 'preload', 'class'},
    'source': {'src', 'type'},
    'a': {'href', 'title', 'class', 'target', 'id', 'name'},
    'em': {'class'},
    'i': {'class'},
    'strong': {'class'},
    'b': {'class'},
    'u': {'class'},
    's': {'class'},
    'strike': {'class'},
    'small': {'class'},
    'sup': {'class'},
    'sub': {'class'},
    'ul': {'class'},
    'ol': {'class', 'start'},
    'li': {'class'},
    'dl': {'class'},
    'dt': {'class'},
    'dd': {'class'},
    'blockquote': {'class'},
    'pre': {'class'},
    'code': {'class'},
    'hr': {'class'},
    'abbr': {'title', 'class'},
    'table': {'class'},
    'thead': {'class'},
    'tbody': {'class'},
    'tfoot': {'class'},
    'tr': {'class'},
    'th': {'colspan', 'rowspan', 'scope', 'class'},
    'td': {'colspan', 'rowspan', 'class'},
    'caption': {'class'},
    'colgroup': {'span', 'class'},
    'col': {'span', 'class'},
}


def sanitize_transcription_html(html):
    if not html:
        return ''
    return nh3.clean(
        html,
        tags=ALLOWED_TRANSCRIPTION_TAGS,
        attributes=ALLOWED_TRANSCRIPTION_ATTRIBUTES,
        url_schemes=ALLOWED_URL_SCHEMES,
        link_rel='noopener noreferrer',
    )


def sanitize_page_html(html):
    if not html:
        return ''
    return nh3.clean(
        html,
        tags=ALLOWED_PAGE_TAGS,
        attributes=ALLOWED_PAGE_ATTRIBUTES,
        url_schemes=ALLOWED_URL_SCHEMES,
        link_rel='noopener noreferrer',
    )
