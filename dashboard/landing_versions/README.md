# Landing page versions

Snapshots of the KubePilot product page (`/product`): `templates/product.html`,
`static/css/product.css`, `static/js/product.js` and `static/img/product/*`.
Each script restores only the files in its own folder; the backend is never touched.
This folder is not served by Flask and is not referenced by the app.

| Folder         | What it is                                                                  | Restore with                      |
|----------------|------------------------------------------------------------------------------|-----------------------------------|
| `v2_pre_mascot/` | **Current "revert" target**: poster hero + dashboard preview, before the sidebar mascot. Also includes `templates/base.html` and `static/css/ui-overrides.css` | `revert_to_v2.py` ("revert") |
| `v1/`          | **Version 1**: the refined page with the dashboard preview hero (saved before the infographic hero) | `revert_to_v1.py`                 |
| `v0_original/` | The first landing page, before the refinement pass                            | `revert_to_original.py`           |

Run from the project root, e.g.:

    python dashboard/landing_versions/revert_to_v2.py
