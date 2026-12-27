# GEDCOM, Subtree Pruning, Citations & Geocoding

## GEDCOM Import

TreeHoster parses standard GEDCOM 5.5.1 files (including both Ancestry-style `GIVN`/`SURN` subtags and standard `1 NAME Given /Family/` + `CHR` christening records).

For standalone CLI imports:

```bash
python manage.py import_tree \
  --gedcom /path/to/family.ged \
  --owner admin \
  --tree-name "My Family Tree" \
  --tree-slug my-family \
  --visibility public
```

### Root Scoping & Build-Time Pruning

Every tree supports a `root_person` and `root_scope`:

- `all` — Full tree (default).
- `upstream` — `root_person`, all direct ancestors, and collateral relatives of ancestors; hides `root_person`'s spouse and all descendants.
- `downstream` — `root_person`, spouses, and all descendants; hides ancestors.

Setting `prune_to_root: true` (or `--prune-to-root`) physically deletes everyone outside `root_scope` (along with orphaned families, events, places, and unmatched citations) during build. On `upstream` pruned trees where `me_person` is a direct descendant of `root_person`, TreeHoster records `me_generation_offset` and `me_gender` before pruning so relationship labels (*"His relation to me"*) stay accurate with zero living/downstream records in the database.

---

## Scoped Tag Groups (`lob::` and `sur::`)

During GEDCOM import, TreeHoster automatically populates two mutually exclusive `TagGroup`s (used to color the Fan Chart, Origin Flow, and Maps):

- **Land of Birth (`lob::*`)**: Derived from birth/baptism locations plus any `geo_region_rules` in `config.yaml`.
- **Origin of Surname (`sur::*`)**: Derived from ancestor birthplaces plus any `surname_origin_overrides` in `config.yaml`.

Pass `--no-lob` or `--no-surname-origin` to `import_tree` / `build_deployment` to skip either pass.

---

## Archival XML Citations & Scan Images

Place citation XML files and companion scan images (`.jpg`, `.jpeg`, `.png`, `.webp`) under:

```text
<data_dir>/citations/<tree_slug>/
├── xml/
│   └── 1847_Vogel_FriedrichKarl_Baptism_Heidelberg.xml
└── jpg/
    └── 1847_Vogel_FriedrichKarl_Baptism_Heidelberg.jpg
```

*(A legacy flat `<data_dir>/citations/{xml,jpg}` directory is also detected automatically.)*

### Filename Convention

`YYYY_Surname_GivenName_EventType_Place.xml` (companion scan shares the exact same filename stem):

- `EventType` supports English and German aliases: `Birth`/`Geburt`, `Baptism`/`Christening`/`Taufe`, `Confirmation`, `Marriage`/`Trauung`/`Banns`, `Divorce`, `Death`/`Tod`, `Burial`/`Begräbnis`, `Residence`/`Census`, `Occupation`, `Arrival`/`Immigration`, `Departure`/`Emigration`.
- Optional relationship prefixes (e.g. `AuntAnnaMaria`, `BrotherJohann`) and `Sr`/`Jr` suffixes are recognized automatically.

### XML Schema

```xml
<record>
  <source>
    <title>Heidelberg, Evangelische Kirche, Taufen 1840-1860</title>
    <page>42</page>
    <slide>21</slide>
    <date>14 May 1847</date>
    <url>https://archive.example.org/entry/123</url>
    <notes>Optional archival note.</notes>
  </source>
  <bodies>
    <body lang="de">
      <table>
        <tr><td>18</td><td>Original German ledger transcription...</td></tr>
      </table>
    </body>
    <body lang="en">
      <table>
        <tr><td>18</td><td>English translation...</td></tr>
      </table>
    </body>
  </bodies>
</record>
```

When `include_citations: true`, `build_deployment` automatically imports matching XMLs and scans (filtering to matched people when `prune_to_root: true`). You can also run citation imports manually with `python manage.py import_citations`.

---

## Offline Place Geocoding

Builds never make network requests during `import_tree`. Instead, coordinates are read from `<data_dir>/place_coords.json` (plus any `place_overrides` in `config.yaml`).

To geocode newly added places into `place_coords.json` using the GOV Historic Gazetteer + OpenStreetMap Nominatim:

```bash
TREEHOSTER_DEPLOYMENT=mysite python manage.py geocode_places
# Or target a single tree in a multi-tree deployment:
TREEHOSTER_DEPLOYMENT=mysite python manage.py geocode_places --tree my-tree-slug
```

Commit `place_coords.json` to your private data repo so future rebuilds remain fast and 100% offline.
