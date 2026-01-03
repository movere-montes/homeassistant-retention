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
- Database operations (analyze/downsample/purge): [`app/database.py`](app/database.py)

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
- Downsampling: see DataDownsampler in [`app/database.py`](app/database.py)
- Purging: see DataPurger in [`app/database.py`](app/database.py)



## Configuration schema (YAML)

Top-level keys:
- `database`:
  - `host` (str)
  - `port` (int, default 5432)
  - `database` (str, default `homeassistant`)
  - `user` (str, default `homeassistant`)
  - `password` (str)
- `sensors`: list of per-entity rules:
  - `entity_id` (str, required)
  - `downsample_after_days` (int, optional; non-negative)
  - `downsample_interval_minutes` (int, optional; default 60; min 1)
  - `retention_days` (int, optional; non-negative)

Validation and defaults are applied by [`app/config.py`](app/config.py).



## At least 3 configuration examples

Below are four ready-to-use examples. Copy one to `/config/retention_config.yaml` (or another path and pass with `--config`).

### Example 1 — Purge-only (no downsampling)

```yaml
# retention_config.yaml
database:
  host: 127.0.0.1
  port: 5432
  database: homeassistant
  user: homeassistant
  password: your-db-password

sensors:
  # Keep last 30 days for humidity; older data is deleted
  - entity_id: sensor.living_room_humidity
    retention_days: 30

  # Keep last 14 days for motion; motion is typically boolean/non-numeric
  - entity_id: binary_sensor.kitchen_motion
    retention_days: 14
```

Behavior:
- Deletes records older than the specified retention window
- No downsampling is performed


### Example 2 — Downsample-only (no purging)

```yaml
database:
  host: 192.168.1.10
  port: 5432
  database: homeassistant
  user: homeassistant
  password: supersecret

sensors:
  # After 7 days, average power draw into 15-minute buckets
  - entity_id: sensor.house_power_w
    downsample_after_days: 7
    downsample_interval_minutes: 15

  # After 3 days, average temperature into 5-minute buckets
  - entity_id: sensor.bedroom_temperature
    downsample_after_days: 3
    downsample_interval_minutes: 5
```

Behavior:
- For data older than the `downsample_after_days`, keeps 1 averaged numeric point per bucket
- No deletion based on age (no `retention_days`)


### Example 3 — Mixed rules (downsample + purge)

```yaml
database:
  host: host.docker.internal   # Works from Docker on macOS/Windows to reach host Postgres
  port: 5432
  database: homeassistant
  user: ha_user
  password: ha_password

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

Behavior:
- For each sensor, both downsampling and purging rules apply when configured


### Example 4 — Multiple entities with different intervals

```yaml
database:
  host: postgres.internal
  port: 5432
  database: homeassistant
  user: ha
  password: change-me

sensors:
  # Fast-changing power: downsample to 1-minute after 2 days, retain 14 days
  - entity_id: sensor.main_power
    downsample_after_days: 2
    downsample_interval_minutes: 1
    retention_days: 14

  # Temperature: downsample to 30-minute after 7 days, retain 120 days
  - entity_id: sensor.attic_temperature
    downsample_after_days: 7
    downsample_interval_minutes: 30
    retention_days: 120

  # Motion: purge after 21 days (no downsample)
  - entity_id: binary_sensor.hall_motion
    retention_days: 21
```



## Commands

The CLI provides three subcommands. The default config path is `/config/retention_config.yaml`; override with `--config` or `-c`.

- Validate configuration:
  - Check structure and show a summary
  - Source: `validate` in [`app/cli.py`](app/cli.py)

```bash
python3 main.py validate --config /config/retention_config.yaml
```

- Analyze impact (no changes):
  - Shows total records, would-be downsample count, would-be purge count, oldest record
  - Optional: `--entity` to filter a single entity_id
  - Source: `analyze` in [`app/cli.py`](app/cli.py)

```bash
python3 main.py analyze --config /config/retention_config.yaml
python3 main.py analyze --config /config/retention_config.yaml --entity sensor.main_power
```

- Cleanup (apply changes):
  - Use `--dry-run` to preview first
  - Optional: `--entity` to process a single sensor
  - Optional: `--verbose` for debug logs
  - Source: `cleanup` in [`app/cli.py`](app/cli.py)

```bash
# Preview only
python3 main.py cleanup --config /config/retention_config.yaml --dry-run

# Apply for all sensors
python3 main.py cleanup --config /config/retention_config.yaml

# Apply for one entity, verbose
python3 main.py cleanup -c /config/retention_config.yaml -e sensor.main_power -v
```



## Running

### Python

Ensure your environment has access to your Home Assistant PostgreSQL database.

```bash
# From the repository root:
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies (refer to your package manager, e.g., pip/poetry/uv)
# Example with pip if a wheel/sdist is available locally:
pip install -e .

# Then run commands (examples):
python3 main.py validate -c /path/to/retention_config.yaml
python3 main.py analyze -c /path/to/retention_config.yaml
python3 main.py cleanup -c /path/to/retention_config.yaml --dry-run
```


### Docker

The CLI defaults to `/config/retention_config.yaml` inside the container. Mount your config directory to `/config`. Ensure the container can reach your Postgres (e.g., via `--network host` on Linux, or use `host.docker.internal` for the DB host on macOS/Windows).

Build:

```bash
docker build -t ha-retention .
```

Validate:

```bash
docker run --rm \
  -v $(pwd)/examples:/config \
  ha-retention validate
```

Analyze a single entity:

```bash
docker run --rm \
  -v $(pwd)/examples:/config \
  ha-retention analyze -e sensor.main_power
```

Cleanup dry-run:

```bash
docker run --rm \
  -v $(pwd)/examples:/config \
  ha-retention cleanup --dry-run
```



## Notes and recommendations

- Always run `validate` and `analyze` before `cleanup`.
- Start with `--dry-run` to confirm expected impact.
- Downsampling only affects numeric states; non-numeric or special states (`unknown`, `unavailable`, `none`) are excluded from averaging and deletion is constrained to maintain 1 representative numeric point per bucket when applicable.
- Choose `downsample_interval_minutes` based on how much granularity you’re willing to lose for older data.
- Use more aggressive rules for very chatty sensors (e.g., power) and conservative rules for sensors that benefit from long-term trends (e.g., temperature).
- Make regular backups of your database before applying retention policies.



## Troubleshooting

- Connection issues:
  - Verify host/port/user/password in `database` config.
  - From Docker on macOS/Windows, set `host: host.docker.internal` to reach the host DB.
- Entity not found:
  - Ensure the `entity_id` exists in `states_meta` and `states` tables.
- Performance:
  - Run off-hours.
  - Use smaller intervals only when they add value; coarse intervals reduce compute and storage.



## License

MIT