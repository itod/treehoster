# Contributing to TreeHoster

Thank you for your interest in contributing to TreeHoster.

## Local Development Setup

TreeHoster runs out of the box without a `.env` file:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python manage.py test trees
```

To try the app interactively with the built-in fictional demo dataset:

```bash
python manage.py build_deployment demo --data-dir examples/demo_data
python manage.py preview_deployment demo --data-dir examples/demo_data
```

## Coding & Architecture Guidelines

- **Zero external JS/CSS CDNs & Strict CSP**: All scripts and stylesheets must be self-hosted under `trees/static/trees/`. Never add inline `<script>` blocks, inline `on*=` event attributes, or inline `style="..."` HTML attributes in templates or form widgets.
- **No personal data in this repository**: Keep all tests, fixtures, examples, and documentation 100% synthetic. Personal family data belongs in an external directory pointed to by `TREEHOSTER_DATA_DIR`.
- **Pure Python tooling**: Implement operational tooling as Django management commands under `trees/management/commands/` rather than shell scripts.
- **Model conventions**: Inherit domain models from `Entity`, use `trees_*` table names, and keep `*_set` reverse relations consistent. During pre-1.0 development, regenerate a single clean `trees/migrations/0001_initial.py` when changing models.

## Pull Request Checklist

Before opening a pull request, run:

```bash
python manage.py test trees
python manage.py validate_config --data-dir examples/demo_data
node --check trees/static/trees/*.js
```
