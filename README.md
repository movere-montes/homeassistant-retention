# Home Assistant Database Retention & Downsampling

This tool helps manage the size of a Home Assistant PostgreSQL database by:

- Downsampling old high-frequency numeric sensor data to coarser intervals
- Purging very old records beyond a retention window
- Analyzing the impact before applying changes (dry-run)
- Operating per-entity with fine-grained rules

Core components:

- CLI entrypoint: see [`main.py`](main.py) and [`app/cli.py`](app/cli.py)
- Configuration loader and validation: [`app/config.py`](app/config.py)
- Orchestration and reporting: [`app/cleaner.py`](app/cleaner.py)
- Sensor analysis: [`app/analyzer.py`](app/analyzer.py)
- Downsampling logic: [`app/downsampler.py`](app/downsampler.py)
- Purge logic: [`app/purger.py`](app/purger.py)
- ORM models: [`app/models.py`](app/models.py)

Default configuration path: `/config/retention_config.yaml` (overridable with `--config`).

## How it works (summary)

- Downsampling:
  - Applies only to numeric states
  - Ignores states: `unknown`, `unavailable`, `none`
  - Uses time-bucket averages at a configured interval (minutes)
  - Keeps 1 averaged point per bucket (timestamp moved to bucket midpoint), deletes the rest
- Purging:
  - Deletes all records older than the configured retention period

These behaviors are implemented in:

- Downsampling: see `DataDownsampler` in [`app/downsampler.py`](app/downsampler.py)
- Purging: see `DataPurger` in [`app/purger.py`](app/purger.py)

## Configuration schema (.env + YAML)

Database connection is configured via environment variables loaded from a `.env` file placed next to your YAML (e.g., `/config/.env`) or via OS environment variables. The YAML config contains only the `sensors` rules.

Environment variables (with defaults if not set):
- `DB_HOST` (default `localhost`)
- `DB_PORT` (default `5432`)
- `DB_NAME` (default `homeassistant`)
- `DB_USER` (default `homeassistant`)
- `DB_PASSWORD` (no default)

YAML top-level keys:
- `sensors`: list of per-entity rules:
  - `entity_id` (str, required)
  - `downsample_after_days` (int, optional; non-negative)
  - `downsample_interval_minutes` (int, optional; default 60; min 1)
  - `retention_days` (int, optional; non-negative)

Validation, defaults, and .env loading are applied by [`app/config.py`](app/config.py).

## .env database configuration examples

- Local machine (tool and PostgreSQL on the same host):

```
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=homeassistant
DB_USER=homeassistant
DB_PASSWORD=your-db-password
```
Note: If your password contains special URL characters, prefer simple alphanumerics. The tool builds the URL directly and does not URL-encode credentials.

## Example

`.env`:
```
DB_HOST=host.docker.internal   # Works from Docker on macOS/Windows to reach host Postgres
DB_PORT=5432
DB_NAME=homeassistant
DB_USER=ha_user
DB_PASSWORD=ha_password
```

`retention_config.yaml`:
```yaml
sensors:
  # Keep 90 days total; downsample to hourly after 3 days
  - entity_id: sensor.outdoor_temperature
    downsample_after_days: 3
    downsample_interval_minutes: 60
    retention_days: 90

  # Only purge: keep 60 days of humidity data
  - entity_id: sensor.garden_humidity
    retention_days: 60

  # Aggressive downsample and purge for high-frequency voltage readings
  - entity_id: sensor.inverter_voltage
    downsample_after_days: 1
    downsample_interval_minutes: 5
    retention_days: 30
```

```bash
# Preview only
python main.py cleanup --config /config/retention_config.yaml --dry-run

# Apply for all sensors
python main.py cleanup --config /config/retention_config.yaml

# Apply for one entity, verbose
python main.py cleanup -c /config/retention_config.yaml -e sensor.main_power -v
```

## Running

Ensure your environment has access to your Home Assistant PostgreSQL database.

```bash
python main.py validate -c /path/to/retention_config.yaml
python main.py analyze -c /path/to/retention_config.yaml
python main.py cleanup -c /path/to/retention_config.yaml --dry-run
```

## Running with Docker / Docker Compose

The image uses `ENTRYPOINT ["python", "main.py"]` with a default `CMD ["cleanup", "--config", "/config/retention_config.yaml"]`. Mount your YAML config into `/config` and override the command's arguments to pick a different subcommand, config path, or flags.

Build the image:

```bash
docker build -t ha-retention -f Containerfile .
```

Run with a mounted config (defaults to `cleanup --config /config/retention_config.yaml`):

```bash
docker run --rm \
  -v /path/to/retention_config.yaml:/config/retention_config.yaml:ro \
  --env-file .env \
  ha-retention
```

Override the arguments, e.g. a dry-run analyze pass, or a different config filename:

```bash
docker run --rm \
  -v /path/to/retention_config.yaml:/config/my_config.yaml:ro \
  --env-file .env \
  ha-retention analyze --config /config/my_config.yaml --verbose

docker run --rm \
  -v /path/to/retention_config.yaml:/config/retention_config.yaml:ro \
  --env-file .env \
  ha-retention cleanup --config /config/retention_config.yaml --dry-run
```

A [`docker-compose.yml`](docker-compose.yml) is included in the repo with the same setup:

```bash
docker compose run --rm ha-retention
docker compose run --rm ha-retention analyze --config /config/retention_config.yaml --dry-run
```

## Notes and recommendations

- Always run `validate` and `analyze` before `cleanup`.
- Start with `--dry-run` to confirm expected impact.
- Downsampling only affects numeric states; non-numeric or special states (`unknown`, `unavailable`, `none`) are excluded from averaging and deletion is constrained to maintain 1 representative numeric point per bucket when applicable.
- Choose `downsample_interval_minutes` based on how much granularity you’re willing to lose for older data.
- Use more aggressive rules for very chatty sensors (e.g., power) and conservative rules for sensors that benefit from long-term trends (e.g., temperature).
- Make regular backups of your database before applying retention policies.
