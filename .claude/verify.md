# anysms — Verify-Kontrakt

Diese Datei sagt Prüf-Agents (`mother`, `jones`, `ash`), was in diesem Repo gilt.
Was hier nicht steht, wird nicht geraten. Öffentliches Repo: keine echten Zugangsdaten oder Nummern.

## Prüfen (führt `mother` aus)

```bash
uv run -q --python 3.14 --no-project --with-requirements requirements_test.txt python -m pytest -q -p no:cacheprovider
```

- `requirements_test.txt` pinnt `pytest-homeassistant-custom-component==0.13.367`, das bringt
  Home Assistant `2026.9.4` mit, dieselbe Version wie `hacs.json` → `homeassistant`.
  Ändert sich die Mindestversion, ziehen beide im selben Commit mit.
- Die Tests mocken das Gateway (`aioclient_mock`), es geht nie eine echte SMS raus.
- Stand 2026-12-15: 12 grün.
- `hassfest` lokal (Beleg 2026-12-15: „Invalid integrations: 0“), Core-Skripte im Tag der Mindestversion:

  ```bash
  git clone -q --depth 1 --branch 2026.9.4 --filter=blob:none --sparse https://github.com/home-assistant/core.git <tmp>/core
  git -C <tmp>/core sparse-checkout set script
  cd <tmp>/core && uv run -q --python 3.14 --no-project --with-requirements <repo>/requirements_test.txt \
    --with infrared-protocols --with ruff python -m script.hassfest --integration-path <repo>/custom_components/anysms
  ```

- GitHub Actions (`.github/workflows/validate.yml`): hassfest, HACS-Prüfung, pytest.

## Deploy (liest `jones`, führt niemand automatisch aus)

- Version: `custom_components/anysms/manifest.json` → `version`; vor jedem Ausrollen hochzählen.
- Ab 0.1.0 gibt es keine YAML-Plattform mehr: Eine Instanz mit `notify: - platform: anysms` und
  Aufrufen von `notify.anysms` bricht, bis beides umgestellt ist.
- Weg: Ordner `custom_components/anysms` (ohne `__pycache__`) nach `/config/custom_components/anysms`
  kopieren, HA neu starten, Integration in der Oberfläche hinzufügen.
- Beleg, dass der Stand läuft: jeder anysms-Eintrag im Zustand `loaded` (Config-Entries-API) und
  `/config/custom_components/anysms/manifest.json` mit der erwarteten `version`.
- Ein echter Versand kostet Geld und schaltet beim Empfänger etwas: nur mit Martins Freigabe.
