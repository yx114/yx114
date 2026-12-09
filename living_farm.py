#!/usr/bin/env python3
"""Kuala Lumpur Living Pixel Farm (weather-aware, ordered seasonal animation).

The Kuala Lumpur weather and sunrise/sunset determine the rendered weather and
sun/moon. The four seasons are **fictional, decorative themes**, shown in their
natural order: spring -> summer -> autumn -> winter, 20 seconds each.

When invoked by GitHub Actions, the script generates FOUR SVGs:
  banner-light.svg and banner-dark.svg
  footer-light.svg and footer-dark.svg
The README uses <picture> to follow the visitor's GitHub color scheme. Both
color themes display the same actual KL sun or moon (chosen at generation time).
The seasons animate inside each SVG between workflow updates.
GitHub Actions is not a real-time clock: sunrise/sunset and weather may lag by
roughly one scheduled update (or longer if GitHub delays the workflow).

Examples (no network needed when weather and daytime are both specified):
    python3 living_farm.py --weather stormy --daytime day
    python3 living_farm.py --weather cloudy --daytime night --season autumn
    python3 living_farm.py --weather auto --daytime auto

Requires Python 3.9+ and the existing generate.py in the same directory.
"""

import argparse
import copy
import json
import os
import random
import re
import sys
import time
from urllib.error import HTTPError, URLError
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import generate as farm

BASE = Path(__file__).resolve().parent
OUT = BASE / "assets"
LATITUDE = 3.1390  # Public reference point for Kuala Lumpur, not a user's address
LONGITUDE = 101.6869
TIMEZONE = "Asia/Kuala_Lumpur"

SEASONS = ("spring", "summer", "autumn", "winter")
SEASON_HOLD_SECONDS = 20  # 20 s per season, with a 2 s transition
SEASON_TRANSITION_SECONDS = 2  # Gentle cross-fade at the end of each season

WEATHER_OPTIONS = (
    "sunny", "partly_cloudy", "cloudy", "drizzle", "rainy", "showers",
    "stormy", "windy", "foggy",
)

THUNDER_CODES = {95, 96, 99}
FOG_CODES = {45, 48}
DRIZZLE_CODES = {51, 53, 55, 56, 57}
RAIN_CODES = {61, 63, 65, 66, 67}
SHOWER_CODES = {80, 81, 82}
# Wind thresholds are illustrative visual-effect decisions, not weather alerts.
WIND_SPEED_THRESHOLD_KMH = 25.0
WIND_GUST_THRESHOLD_KMH = 40.0

# Temporary API/network outages should not interrupt the whole profile workflow.
WEATHER_FETCH_ATTEMPTS = 3
WEATHER_FETCH_TIMEOUT_SECONDS = 18
PUBLISHED_SVG_NAMES = (
    "banner-light.svg", "banner-dark.svg", "footer-light.svg", "footer-dark.svg",
)


@dataclass(frozen=True)
class Conditions:
    weather: str
    windy: bool
    sunrise: datetime
    sunset: datetime


def number(value, default=0.0):
    try:
        return float(value) if value is not None else default
    except (ValueError, TypeError):
        return default


def classify_weather(current):
    """Assign a tropical-friendly visual category using Open-Meteo WMO codes.

    Priority: thunderstorms > precipitation > fog > strong wind > cloud cover.
    Strong wind can also animate alongside a rainy/thunderstorm scene.
    """
    code = int(number(current.get("weather_code"), 0))