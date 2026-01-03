#!/usr/bin/env python3
"""
Home Assistant Database Retention Tool - Entry Point
"""

import logging
import sys

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)

if __name__ == '__main__':
    from app.cli import cli
    cli()
