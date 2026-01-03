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
              help='Path to configuration file')
@click.option('--entity', '-e', help='Analyze only this entity')
def analyze(config, entity):
    """Analyze the database without making changes"""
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
              help='Path to configuration file')
@click.option('--dry-run', '-d', is_flag=True,
              help='Show what would happen without deleting')
@click.option('--entity', '-e', help='Process only this entity')
@click.option('--verbose', '-v', is_flag=True, help='Verbose logging')
def cleanup(config, dry_run, entity, verbose):
    """Perform database cleanup"""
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
              help='Path to configuration file')
def validate(config):
    """Validate configuration file"""
    try:
        cfg = Config(config)
        console.print(f"[green]✓ Configuration is valid[/green]")
        console.print(f"  Database: {cfg.database.host}:{cfg.database.port}/{cfg.database.database}")
        console.print(f"  Sensors: {len(cfg.sensors)}")
        
        for sensor in cfg.sensors:
            console.print(f"    - {sensor.entity_id}")
    
    except Exception as e:
        console.print(f"[red]✗ Configuration error: {e}[/red]")
        raise click.Abort()
