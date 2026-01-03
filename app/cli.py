"""Click CLI interface"""

import click
import logging
from rich.console import Console

from .config import Config
from .cleaner import HADatabaseCleaner

console = Console()


@click.group()
@click.version_option(version="1.0.0")
def cli():
    """Home Assistant Database Retention & Downsampling Tool"""
    pass


@cli.command()
@click.option('--config', '-c', default='/config/retention_config.yaml',
              help='Pad naar configuratie bestand')
@click.option('--entity', '-e', help='Analyseer alleen deze entity')
def analyze(config, entity):
    """Analyseer database zonder wijzigingen"""
    try:
        cfg = Config(config)
        cleaner = HADatabaseCleaner(cfg, dry_run=True)
        cleaner.show_analysis(entity_filter=entity)
        cleaner.close()
    except Exception as e:
        console.print(f"[red]❌ Error: {e}[/red]")
        raise click.Abort()


@cli.command()
@click.option('--config', '-c', default='/config/retention_config.yaml',
              help='Pad naar configuratie bestand')
@click.option('--dry-run', '-d', is_flag=True,
              help='Toon wat zou gebeuren zonder te verwijderen')
@click.option('--entity', '-e', help='Process alleen deze entity')
@click.option('--verbose', '-v', is_flag=True, help='Verbose logging')
def cleanup(config, dry_run, entity, verbose):
    """Voer database cleanup uit"""
    if verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    
    try:
        cfg = Config(config)
        cleaner = HADatabaseCleaner(cfg, dry_run=dry_run)
        cleaner.run_cleanup(entity_filter=entity)
        cleaner.close()
    except Exception as e:
        console.print(f"[red]❌ Error: {e}[/red]")
        raise click.Abort()


@cli.command()
@click.option('--config', '-c', default='/config/retention_config.yaml',
              help='Pad naar configuratie bestand')
def validate(config):
    """Valideer configuratie bestand"""
    try:
        cfg = Config(config)
        console.print(f"[green]✓ Configuratie is geldig[/green]")
        console.print(f"  Database: {cfg.database.host}:{cfg.database.port}/{cfg.database.database}")
        console.print(f"  Sensors: {len(cfg.sensors)}")
        
        for sensor in cfg.sensors:
            console.print(f"    - {sensor.entity_id}")
    
    except Exception as e:
        console.print(f"[red]✗ Configuratie fout: {e}[/red]")
        raise click.Abort()
