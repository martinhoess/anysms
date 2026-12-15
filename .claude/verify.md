# anysms — Verify-Kontrakt

Diese Datei sagt Prüf-Agents, was in diesem Repo gilt.
Was hier nicht steht, wird nicht geraten. Öffentliches Repo: keine echten Zugangsdaten oder Nummern.

## Prüfen

```bash
uv run -q --python 3.14 --no-project --with-requirements requirements_test.txt python -m pytest -q -p no:cacheprovider
```

- `requirements_test.txt` pinnt `pytest-homeassistant==2026.12.2` (Testpaket aus HA Core, Nachfolger von
  `pytest-homeassistant-custom-component`, das bei HA 2026.10.4 stehen blieb). Paketversion = HA-Version;
  `hacs.json` → `homeassistant` ist die Mindestversion 2026.12.0. Ändert sich eins, ziehen beide im selben Commit mit.
- Python 3.14, `uv` baut eine Wegwerf-Umgebung. `pytest.ini` braucht `-p no:respx`, sonst bricht der Start am httpx-Alias.
- Die Tests mocken das Gateway (`aioclient_mock`), es geht nie eine echte SMS raus.
- Stand 2026-12-15: 30 grün (HA 2026.12.2).
- `hassfest` lokal (Beleg 2026-12-15: „Invalid integrations: 0“), Core-Skripte im Tag der Testversion (`requirements_test.txt`):

  ```bash
  git clone -q --depth 1 --branch 2026.12.2 --filter=blob:none --sparse https://github.com/home-assistant/core.git <tmp>/core
  git -C <tmp>/core sparse-checkout set script packages/hassfest
  cd <tmp>/core && PYTHONPATH=packages/hassfest uv run -q --python 3.14 --no-project --with-requirements <repo>/requirements_test.txt \
    --with ruff --with tqdm python -m script.hassfest --integration-path <repo>/custom_components/anysms
  ```

- GitHub Actions (`.github/workflows/validate.yml`): hassfest, HACS-Prüfung (gilt auch für den Marketplace), pytest.

## Deploy (führt niemand automatisch aus)

- Version: `custom_components/anysms/manifest.json` → `version`; vor jedem Ausrollen hochzählen.
- Ab 0.1.0 gibt es keine YAML-Plattform mehr: `notify: - platform: anysms` wird einmal in einen Eintrag
  übernommen, Aufrufe von `notify.anysms` brechen, bis sie auf `notify.send_message` umgestellt sind.
- 0.1.0-Einträge (einer je Empfänger, Version 1) werden nicht migriert: löschen und neu einrichten.
- Weg: Ordner `custom_components/anysms` (ohne `__pycache__`) nach `/config/custom_components/anysms`
  kopieren, HA neu starten, Integration in der Oberfläche hinzufügen.
- Beleg, dass der Stand läuft: jeder anysms-Eintrag im Zustand `loaded` (Config-Entries-API), Guthaben-Sensor mit Zahl, und
  `/config/custom_components/anysms/manifest.json` mit der erwarteten `version`.
- Ein echter Versand kostet Geld und schaltet beim Empfänger etwas: nur mit Freigabe des Maintainers.
