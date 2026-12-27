# Pages, Shortcodes & Menus

TreeHoster includes a lightweight archival CMS for authoring a custom Home Page and Story Pages (`/p/<slug>/`, index at `/pages/`) — either via the web UI (`/pages/`, `/site/settings/`, `/site/menu/`) or declaratively in your data repository.

## Folder-per-Page Bundles

Each page lives in its own folder under `deployments/<slug>/pages/<page_slug>/`:

```text
pages/
└── crossing-the-atlantic/
    ├── body.html         # Main page HTML (sanitized with nh3)
    ├── preview.html      # Optional teaser shown on /pages/ and [[page_preview:...]]
    └── images/           # Auto-discovered images & PDFs (also checks files/)
        └── voyage.jpg
```

Declare the page once in `deployment.yaml`:

```yaml
pages:
  - slug: crossing-the-atlantic
    title: Crossing the Atlantic (1866-1871)
    short_title: Crossing the Atlantic
    pub_date: "2024-06-01"
    visibility: public     # public | unlisted | private
    sort_order: 20
```

- `dir` defaults to `pages/<slug>` automatically when that folder exists.
- All supported files under `images/` and `files/` (`.jpg`, `.jpeg`, `.png`, `.webp`, `.gif`, `.pdf`, `.mp4`, `.m4v`, `.webm`) are automatically synced into `MEDIA_ROOT/pages/<page_slug>/`.
- Set `visibility: unlisted` for supporting appendix pages that should be reachable by direct link (e.g. from another story) without appearing in `/pages/` or public search.
- To refresh page HTML, images, and menus after an initial build without re-importing GEDCOMs:
  ```bash
  TREEHOSTER_DEPLOYMENT=mysite python manage.py import_site
  ```

## Privacy-Aware Shortcodes

Shortcodes inside `body.html` and `preview.html` resolve dynamically at render time, stay valid across database rebuilds, and automatically mask private people as `Private` for unauthorized visitors:

| Shortcode | Output |
|---|---|
| `[[person:Jane Doe 1870]]` | `<a>` link to person (also accepts `@I123@` or numeric ID) |
| `[[person:Jane Doe 1870\|Grandmother Jane]]` | `<a>` link with custom label |
| `[[person_url:Jane Doe 1870]]` | Bare URL for custom `<a href="...">` markup (`#` if hidden) |
| `[[page:origin-story]]` or `[[page:origin-story\|Read more]]` | `<a>` link to another Story Page |
| `[[page_url:origin-story#section]]` | Bare URL to a page (supports `#anchors`) |
| `[[page_preview:origin-story]]` | Embedded `preview.html` teaser card for another page |
| `[[image:voyage.jpg]]` | Bare URL for an asset in this page's `images/` folder, `<other_slug>/file.jpg`, or global `PageImage` slug |
| `[[file:memoir.pdf]]` | Bare URL for a downloadable file in `images/` or `files/` |
| `[[figure:voyage.jpg\|Optional caption]]` | Responsive `<figure>` with lightbox click-to-zoom and caption |
| `[[citation:external_key]]` | Link to a Citation detail page |
| `[[tag:lob-ger]]` | Link to a Tag detail page |
| `[[tree]]`, `[[people]]`, `[[tags]]`, `[[places]]`, `[[citations]]`, `[[sources]]`, `[[fan]]`, `[[time_machine]]`, `[[constellation]]`, `[[search]]`, `[[pages]]` | Bare URLs (or `<a>` links when `\|Label` is supplied, e.g. `[[fan\|Open Fan Chart]]`) |
| `[[stripes]]` or `[[stripes:color=lob,gens=6,compact=0\|Caption]]` | Interactive Lineage Stripes tapestry banner (`color`: `lob`, `sur`, `village`, `evidence`, `quadrant`, `gender`; optional `person=@I1@`) |

## Navigation Menu (`menu:`)

Menus support top-level links and 1-level dropdowns. Private targets are hidden automatically from visitors without access.

```yaml
menu:
  - label: Tree
    preset: tree                # Expands Info, People, Tags, Places, Citations, Sources
    sort_order: 5
  - label: Visualizations
    preset: visualizations      # Expands all 12 built-in visualization views
    sort_order: 10
  - label: Stories
    sort_order: 50
    children:
      - label: Crossing the Atlantic
        page: crossing-the-atlantic
      - label: All Stories
        type: page_index
  - label: Contact
    type: contact
    sort_order: 60
```

Supported `type` values: `home`, `page`, `page_index`, `tree`, `people`, `fan`, `hourglass`, `descendants`, `timeline`, `time_machine`, `stripes`, `completeness`, `origin_flow`, `evidence`, `migrations`, `map`, `constellation`, `places`, `search`, `tags`, `sources`, `citations`, `contact`, `url`, `dropdown`.

Shorthand inference:
- Providing `preset:` or `children:` automatically sets `type: dropdown`.
- Providing `page:` automatically sets `type: page`.
- Providing `url:` automatically sets `type: url`.
- Omitting `sort_order` assigns ascending order (`10, 20, 30, ...`) in list order.
