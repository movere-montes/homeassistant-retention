"""Hoofdlogica voor database cleanup"""

import logging
from typing import List, Dict, Optional
from rich.console import Console
from rich.table import Table
from rich.progress import track

from .config import Config, SensorConfig
from .database import DatabaseManager, SensorAnalyzer, DataDownsampler, DataPurger

logger = logging.getLogger(__name__)
console = Console()


class HADatabaseCleaner:
    """Home Assistant database cleanup orchestrator"""
    
    def __init__(self, config: Config, dry_run: bool = False):
        """Initialiseer cleaner met configuratie"""
        self.config = config
        self.dry_run = dry_run
        self.db_manager = DatabaseManager(config.database)
        
        if dry_run:
            console.print("[yellow]🔍 DRY RUN MODE - Geen data wordt verwijderd[/yellow]\n")
    
    def show_analysis(self, entity_filter: Optional[str] = None):
        """Toon analyse van alle sensors"""
        session = self.db_manager.get_session()
        analyzer = SensorAnalyzer(session)
        
        sensors = self._filter_sensors(entity_filter)
        
        table = Table(title="📊 Database Analyse")
        table.add_column("Entity", style="cyan")
        table.add_column("Totaal Records", justify="right", style="white")
        table.add_column("Te Downsamplen", justify="right", style="yellow")
        table.add_column("Te Verwijderen", justify="right", style="red")
        table.add_column("Oudste Data", style="dim")
        
        for sensor in sensors:
            analysis = analyzer.analyze_sensor(sensor)
            if analysis:
                table.add_row(
                    analysis['entity_id'],
                    f"{analysis['total_records']:,}",
                    f"{analysis['downsample_count']:,}",
                    f"{analysis['purge_count']:,}",
                    analysis['oldest_record'].strftime('%Y-%m-%d') if analysis['oldest_record'] else 'N/A'
                )
        
        console.print(table)
        session.close()
    
    def run_cleanup(self, entity_filter: Optional[str] = None):
        """Voer cleanup uit voor geconfigureerde sensors"""
        sensors = self._filter_sensors(entity_filter)
        
        if not sensors:
            console.print(f"[red]❌ Geen sensors gevonden{f' voor filter: {entity_filter}' if entity_filter else ''}[/red]")
            return
        
        console.print(f"\n[bold]🧹 Start cleanup voor {len(sensors)} sensor(s)[/bold]\n")
        
        results = []
        for sensor in sensors:
            console.print(f"\n[bold cyan]Processing: {sensor.entity_id}[/bold cyan]")
            result = self._process_sensor(sensor)
            results.append(result)
        
        self._print_summary(results)
    
    def _filter_sensors(self, entity_filter: Optional[str] = None) -> List[SensorConfig]:
        """Filter sensors op basis van entity_id"""
        if entity_filter:
            sensor = self.config.get_sensor(entity_filter)
            return [sensor] if sensor else []
        return self.config.sensors
    
    def _process_sensor(self, sensor_config: SensorConfig) -> Dict:
        """Process een individuele sensor"""
        session = self.db_manager.get_session()
        analyzer = SensorAnalyzer(session)
        
        stats = {
            'entity_id': sensor_config.entity_id,
            'downsampled': 0,
            'purged': 0,
            'error': None
        }
        
        try:
            # Haal metadata_id op
            metadata_id = analyzer.get_metadata_id(sensor_config.entity_id)
            if not metadata_id:
                stats['error'] = "Entity niet gevonden in database"
                return stats
            
            # Downsample indien geconfigureerd
            if sensor_config.downsample_after_days:
                downsampler = DataDownsampler(session, self.dry_run)
                stats['downsampled'] = downsampler.downsample_sensor(metadata_id, sensor_config)
            
            # Purge oude data indien geconfigureerd
            if sensor_config.retention_days:
                purger = DataPurger(session, self.dry_run)
                stats['purged'] = purger.purge_old_data(metadata_id, sensor_config)
        
        except Exception as e:
            logger.error(f"Error processing {sensor_config.entity_id}: {e}", exc_info=True)
            stats['error'] = str(e)
            if not self.dry_run:
                session.rollback()
        
        finally:
            session.close()
        
        return stats
    
    def _print_summary(self, results: List[Dict]):
        """Print samenvatting van cleanup resultaten"""
        table = Table(title="\n✨ Cleanup Samenvatting")
        table.add_column("Entity", style="cyan")
        table.add_column("Downsampled", justify="right", style="yellow")
        table.add_column("Purged", justify="right", style="red")
        table.add_column("Status", style="green")
        
        total_downsampled = 0
        total_purged = 0
        
        for result in results:
            status = "✓" if not result['error'] else f"✗ {result['error']}"
            style = "" if not result['error'] else "red"
            
            table.add_row(
                result['entity_id'],
                f"{result['downsampled']:,}",
                f"{result['purged']:,}",
                status,
                style=style
            )
            total_downsampled += result['downsampled']
            total_purged += result['purged']
        
        table.add_row(
            "[bold]TOTAAL[/bold]",
            f"[bold]{total_downsampled:,}[/bold]",
            f"[bold]{total_purged:,}[/bold]",
            ""
        )
        
        console.print(table)
        
        if self.dry_run:
            console.print("\n[yellow]⚠️  Dit was een dry run - geen data is verwijderd[/yellow]")
    
    def close(self):
        """Cleanup resources"""
        self.db_manager.close()
