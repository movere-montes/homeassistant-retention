"""Core logic for database cleanup"""

import logging
import time
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from sqlalchemy import text
from rich.console import Console
from rich.table import Table
from rich.progress import track

from .config import Config, SensorConfig
from .database import DatabaseManager
from .analyzer import SensorAnalyzer
from .downsampler import DataDownsampler
from .purger import DataPurger

logger = logging.getLogger(__name__)
console = Console()


class HADatabaseCleaner:
    """Home Assistant database cleanup orchestrator"""
    
    def __init__(self, config: Config, dry_run: bool = False):
        """Initialize cleaner with configuration"""
        self.config = config
        self.dry_run = dry_run
        self.db_manager = DatabaseManager(config.database)
        
        if dry_run:
            console.print("[yellow]🔍 DRY RUN MODE - No data will be deleted[/yellow]\n")
    
    def show_analysis(self, entity_filter: Optional[str] = None):
        """Show analysis of all sensors"""
        session = self.db_manager.get_session()
        analyzer = SensorAnalyzer(session)
        
        sensors = self._filter_sensors(entity_filter)
        
        table = Table(title="📊 Database Analysis")
        table.add_column("Entity", style="cyan")
        table.add_column("Total Records", justify="right", style="white")
        table.add_column("To Downsample", justify="right", style="yellow")
        table.add_column("To Delete", justify="right", style="red")
        table.add_column("Oldest Data", style="dim")
        
        for sensor in sensors:
            analysis = analyzer.analyze_sensor(sensor)
            if analysis:
                table.add_row(
                    analysis['entity_id'],
                    f"{analysis['total_records']:,}",
                    f"{analysis['downsample_count']:,}",
                    f"{analysis['purge_count']:,}",
                    datetime.fromtimestamp(analysis['oldest_record']).strftime('%Y-%m-%d') if analysis['oldest_record'] else 'N/A'
                )
        
        console.print(table)
        session.close()
    
    def run_cleanup(self, entity_filter: Optional[str] = None):
        """Run cleanup for configured sensors"""
        sensors = self._filter_sensors(entity_filter)
        
        if not sensors:
            console.print(f"[red]❌ No sensors found{f' for filter: {entity_filter}' if entity_filter else ''}[/red]")
            return
        
        console.print(f"\n[bold]🧹 Start cleanup for {len(sensors)} sensor(s)[/bold]\n")

        size_before = self._get_states_table_size()

        start = time.monotonic()
        results = []
        for sensor in sensors:
            console.print(f"\n[bold cyan]Processing: {sensor.entity_id}[/bold cyan]")
            result = self._process_sensor(sensor)
            results.append(result)
        total_duration = time.monotonic() - start

        size_after = self._get_states_table_size()

        self._print_summary(results, size_before, size_after, total_duration)

    @staticmethod
    def _format_duration(seconds: float) -> str:
        """Human-readable duration (e.g. '3.2s' or '2m 05s')."""
        if seconds < 60:
            return f"{seconds:.1f}s"
        minutes, secs = divmod(seconds, 60)
        return f"{int(minutes)}m {secs:02.0f}s"

    def _get_states_table_size(self) -> str:
        """Human-readable size (data + indexes) of the states table right now."""
        session = self.db_manager.get_session()
        try:
            return session.execute(
                text("SELECT pg_size_pretty(pg_total_relation_size('states'))")
            ).scalar()
        finally:
            session.close()

    def _filter_sensors(self, entity_filter: Optional[str] = None) -> List[SensorConfig]:
        """Filter sensors based on entity_id"""
        if entity_filter:
            sensor = self.config.get_sensor(entity_filter)
            return [sensor] if sensor else []
        return self.config.sensors
    
    def _process_sensor(self, sensor_config: SensorConfig) -> Dict:
        """Process an individual sensor"""
        session = self.db_manager.get_session()
        analyzer = SensorAnalyzer(session)

        stats = {
            'entity_id': sensor_config.entity_id,
            'total_before': 0,
            'total_after': 0,
            'downsampled': 0,
            'purged': 0,
            'duration': 0.0,
            'error': None
        }

        start = time.monotonic()

        try:
            # Fetch metadata_id
            metadata_id = analyzer.get_metadata_id(sensor_config.entity_id)
            if not metadata_id:
                stats['error'] = "Entity not found in database"
                console.print(f"  [red]⚠ Entity not found in database[/red]")
                return stats

            stats['total_before'] = analyzer.get_record_count(metadata_id)

            # Downsample if configured
            if sensor_config.downsample_after_days:
                cutoff = datetime.now() - timedelta(days=sensor_config.downsample_after_days)
                console.print(
                    f"  Downsampling records older than [dim]{cutoff.date()}[/dim]"
                    f" to [dim]{sensor_config.downsample_interval_minutes}m[/dim] intervals..."
                )
                downsampler = DataDownsampler(session, self.dry_run)
                stats['downsampled'] = downsampler.downsample_sensor(metadata_id, sensor_config)
                console.print(f"  [yellow]→ {stats['downsampled']:,} records downsampled[/yellow]")

            # Purge old data if configured
            if sensor_config.retention_days:
                cutoff = datetime.now() - timedelta(days=sensor_config.retention_days)
                console.print(
                    f"  Purging records older than [dim]{cutoff.date()}[/dim]"
                    f" (retention: [dim]{sensor_config.retention_days}d[/dim])..."
                )
                purger = DataPurger(session, self.dry_run)
                stats['purged'] = purger.purge_old_data(metadata_id, sensor_config)
                console.print(f"  [red]→ {stats['purged']:,} records purged[/red]")

            if self.dry_run:
                # Nothing was actually written; project the resulting count instead.
                stats['total_after'] = stats['total_before'] - stats['downsampled'] - stats['purged']
            else:
                stats['total_after'] = analyzer.get_record_count(metadata_id)

        except Exception as e:
            logger.error(f"Error processing {sensor_config.entity_id}: {e}", exc_info=True)
            stats['error'] = str(e)
            if not self.dry_run:
                session.rollback()

        finally:
            stats['duration'] = time.monotonic() - start
            session.close()

        return stats

    def _print_summary(self, results: List[Dict], size_before: str, size_after: str, total_duration: float):
        """Print before/after summary of cleanup results"""
        table = Table(title="\n✨ Cleanup Summary")
        table.add_column("Entity", style="cyan")
        table.add_column("Before", justify="right", style="white")
        table.add_column("After", justify="right", style="white")
        table.add_column("Downsampled", justify="right", style="yellow")
        table.add_column("Purged", justify="right", style="red")
        table.add_column("Reduction", justify="right", style="green")
        table.add_column("Duration", justify="right", style="dim")
        table.add_column("Status", style="green")

        total_before = 0
        total_after = 0
        total_downsampled = 0
        total_purged = 0

        for result in results:
            status = "✓" if not result['error'] else f"✗ {result['error']}"
            style = "" if not result['error'] else "red"
            reduction = (
                f"{(1 - result['total_after'] / result['total_before']) * 100:.1f}%"
                if result['total_before'] else "—"
            )

            table.add_row(
                result['entity_id'],
                f"{result['total_before']:,}",
                f"{result['total_after']:,}",
                f"{result['downsampled']:,}",
                f"{result['purged']:,}",
                reduction,
                self._format_duration(result['duration']),
                status,
                style=style
            )
            total_before += result['total_before']
            total_after += result['total_after']
            total_downsampled += result['downsampled']
            total_purged += result['purged']

        total_reduction = (
            f"{(1 - total_after / total_before) * 100:.1f}%" if total_before else "—"
        )

        table.add_row(
            "[bold]TOTAL[/bold]",
            f"[bold]{total_before:,}[/bold]",
            f"[bold]{total_after:,}[/bold]",
            f"[bold]{total_downsampled:,}[/bold]",
            f"[bold]{total_purged:,}[/bold]",
            f"[bold]{total_reduction}[/bold]",
            f"[bold]{self._format_duration(total_duration)}[/bold]",
            ""
        )

        console.print(table)
        console.print(f"\n[bold]States table size:[/bold] {size_before} → {size_after}")
        console.print(f"[bold]Total duration:[/bold] {self._format_duration(total_duration)}")

        if self.dry_run:
            console.print("\n[yellow]⚠️  This was a dry run - no data was deleted (table size unchanged)[/yellow]")
    
    def close(self):
        """Cleanup resources"""
        self.db_manager.close()
