# Watts On — Home Assistant integration

A Home Assistant custom integration for personal water and heating consumption from the Watts On app. It talks to the same service the Watts On app uses, so it requires a Watts On account connected to your water/heating provider. There is no official public API; the client in `pywatts_on` is a reverse-engineered client and may need maintenance if Watts On changes its sign-in or API.

## Installation

### Home Assistant Marketplace (recommended)

1. Open **Settings → Marketplace**.
2. Add `https://github.com/achimento/homeassistant-watts-on` from a GitHub link if it is not already listed.
3. Install **Watts On**.
4. Go to **Settings → Devices & services → Add integration** and select **Watts On**.
5. Sign in with the account you use in the Watts On app.

### HACS or manual

- **HACS:** add `https://github.com/achimento/homeassistant-watts-on` as a custom integration repository, install it, and restart Home Assistant.
- **Manual:** copy `custom_components/watts-on` into your Home Assistant configuration directory and restart Home Assistant.

The integration requires Home Assistant 2026.12 or newer.

## Entities

The integration creates one device (**Watts On**) with the same sensor set for water (`m³`) and heating (`MWh`):

| Sensor | Meaning | State class |
| --- | --- | --- |
| `sensor.watts_on_water_total` / `sensor.watts_on_heating_total` | Cumulative total consumption across all readings returned by Watts On | `total_increasing` |
| `sensor.watts_on_water_hourly` / `sensor.watts_on_heating_hourly` | Latest hourly consumption bucket | none |
| `sensor.watts_on_water_day` / `sensor.watts_on_heating_day` | Latest day bucket | none |
| `sensor.watts_on_water_week` / `sensor.watts_on_heating_week` | Latest ISO week bucket | none |
| `sensor.watts_on_water_month` / `sensor.watts_on_heating_month` | Latest month bucket | none |
| `sensor.watts_on_water_year` / `sensor.watts_on_heating_year` | Latest year bucket | none |

Older installations may have entity IDs with a suffix such as `_2` or different friendly names. The integration preserves the existing unique IDs so entity IDs and dashboards keep working after upgrading.

The **total** sensors are the modern cumulative meters. Use them in the Energy dashboard or for long-term statistics. The hourly/day/week/month/year sensors are period summaries: they expose their latest bucket as the state and a bounded history in the `data` attribute:

- hourly: last 96 hours
- day: last 35 days
- week: last 13 weeks
- month: last 24 months
- year: last 5 years

Keeping the attributes bounded avoids Home Assistant's 16 KB recorder state-attribute limit. The hourly attribute entries use `{"hour": ISO8601, "value": number}`; the other period sensors use `{"date": "YYYY-MM-DD", "value": number}`, with `month`/`year` added for monthly/yearly entries. Buckets use Home Assistant's configured time zone, so day boundaries follow local time and daylight saving changes.

The total sensors expose a `last_reading` timestamp. Values are rounded to three decimals to match the display precision.

## Migrating from the old YAML `command_line` sensors

Earlier setups used `/config/scripts/watts.py` and `command_line` sensors named `sensor.watts_water_*` / `sensor.watts_heating_*`. Those are not created by this integration. After moving dashboards to the integration sensors above:

1. Update any dashboard or template that still references `sensor.watts_water_*` or `sensor.watts_heating_*` to use the integration entities (use the `_hourly` sensor for the 48-hour graph).
2. Remove the `command_line` entries from `configuration.yaml`.
3. Remove the legacy scripts (`/config/scripts/watts.py` and `/config/scripts/watts_api.py`) if nothing else uses them. They contained plaintext account credentials and are no longer needed.

## Updating

The Marketplace creates an update entity for the repository. Updates come from GitHub releases, so maintainers should:

1. Bump `custom_components/watts-on/manifest.json` `version`.
2. Open and merge a pull request.
3. Publish a GitHub release with the same version as the tag (for example `v0.2.0`).
4. After the Marketplace refresh, update **Watts On** from **Settings → Updates** and restart Home Assistant so the custom component Python modules reload.

If no GitHub release exists, the Marketplace falls back to the latest commit on the default branch and shows a commit SHA as the version. Releases plus matching manifest versions are preferred so users can see and roll back clear versions.

After updating, verify:

- the `watts-on` config entry is loaded;
- the total and period sensors have recent values and attributes are below the recorder limit;
- no repair issues are open;
- no `custom_components.watts-on` errors appear in the Home Assistant logs.

Existing config entries are migrated automatically (config entry version 2 adds a stable account unique ID).

## Troubleshooting

- **Invalid credentials:** the integration starts a reauthentication flow. Enter the current password for the same account; reconfigure is also available from the integration menu for credential changes.
- **Login flow changed:** the reverse-engineered sign-in flow no longer matched. Check for an integration update or open an issue.
- **Unexpected data format:** the API returned an unknown payload shape. Check for an update or open an issue.
- **No devices:** link your utility meter to the account in the Watts On app, then reload the integration.
- **Diagnostics:** download diagnostics from the integration page. Username, password, tokens, and device IDs are redacted; only series lengths, totals, timestamps, and coordinator status are included.

## Development

```
custom_components/watts-on/
  __init__.py          config entry lifecycle and migration
  config_flow.py       user, reauth and reconfigure flows
  const.py             entity descriptions and history limits
  coordinator.py       coordinator, error mapping and token persistence
  diagnostics.py       redacted diagnostics
  model.py             shared types
  sensor.py            sensor entities
  pywatts_on/          API client, login flow, exceptions and summarisation
  translations/en.json user-facing strings
tests/                 unit tests for API helpers, flows, entities, diagnostics
```

Run locally:

```sh
python -m pip install -r requirements_test.txt ruff
ruff check .
ruff format --check .
pytest -q
```

CI runs the same lint, formatting, and test checks on every pull request and on pushes to `main`.

## Security and limitations

- Credentials and OAuth tokens are stored by Home Assistant in the config entry; tokens are refreshed automatically and persisted back to the entry. They are never logged by this integration or included in diagnostics.
- The API is reverse-engineered and has no automated upstream contract. Account/API changes are detected as login-flow or data-format repair issues rather than silent failures.
- Each account currently exposes the first water and first heating device returned by Watts On. Multiple meters per account are not supported yet.
- The integration polls every 30 minutes, which matches the hourly data cadence. It does not add extra polling options.
