#!/bin/bash

# Exit on any error
set -e

echo "Setting up Python virtual environment..."
if [ ! -d "venv" ]; then
    python3 -m venv venv
    echo "Virtual environment 'venv' created."
else
    echo "Virtual environment 'venv' already exists."
fi

echo "Activating virtual environment..."
source venv/bin/activate

echo "Upgrading pip..."
pip install --upgrade pip

echo "Installing playwright..."
pip install playwright

echo "Installing browser binaries (Chromium)..."
playwright install chromium

echo "Starting the scraper..."
python facebook_reurl_scraper.py
