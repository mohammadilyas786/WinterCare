"""Weather-aware relief intelligence using the free Open-Meteo API with caching.

Never fabricates temperature or forecast values. When the API is unreachable or
a city is unsupported, returns an explicit unavailable state.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from domain import get_city_info

CACHE_TTL_SECONDS = 1800  # 30 minutes
_WEATHER_CACHE = {}

WMO_CODES = {
    0: 'Clear sky',
    1: 'Mainly clear',
    2: 'Partly cloudy',
    3: 'Overcast',
    45: 'Fog',
    48: 'Rime fog',
    51: 'Light drizzle',
    53: 'Drizzle',
    55: 'Dense drizzle',
    61: 'Light rain',
    63: 'Moderate rain',
    65: 'Heavy rain',
    71: 'Light snow',
    73: 'Moderate snow',
    75: 'Heavy snow',
    77: 'Snow grains',
    80: 'Rain showers',
    81: 'Heavy showers',
    85: 'Snow showers',
    86: 'Heavy snow showers',
    95: 'Thunderstorm',
}


def _classify_cold_risk(min_temp_c, current_temp_c):
    ref = min(min_temp_c, current_temp_c) if min_temp_c is not None else current_temp_c
    if ref <= 2:
        return {
            'severity': 100,
            'level': 'Extreme Cold',
            'badge': 'critical',
            'recommendation': 'Prioritize heavy thermal blankets, insulated jackets, gloves, and caps immediately.',
        }
    if ref <= 8:
        return {
            'severity': 80,
            'level': 'Severe Cold',
            'badge': 'high',
            'recommendation': 'Increase allocation of blankets, thermal wear, and full winter kits for night shelters.',
        }
    if ref <= 14:
        return {
            'severity': 58,
            'level': 'Cold',
            'badge': 'medium',
            'recommendation': 'Maintain steady blanket and sweater stock ahead of overnight temperature drops.',
        }
    if ref <= 20:
        return {
            'severity': 32,
            'level': 'Cool',
            'badge': 'low',
            'recommendation': 'Standard shelter inventory recommended; focus on vulnerable groups overnight.',
        }
    return {
        'severity': 12,
        'level': 'Mild',
        'badge': 'mild',
        'recommendation': 'Low cold stress right now; pre-position surplus supplies for colder regions.',
    }


def get_weather_for_city(city_name, force_refresh=False):
    info = get_city_info(city_name)
    if not info:
        return {
            'city': str(city_name or 'Unknown'),
            'available': False,
            'source': 'Unavailable',
            'cached': False,
            'error': 'Reference coordinates not available for this location.',
        }

    key = info['name'].casefold()
    now = time.time()
    cached = _WEATHER_CACHE.get(key)
    if cached and not force_refresh and (now - cached['ts']) < CACHE_TTL_SECONDS:
        payload = dict(cached['data'])
        payload['cached'] = True
        return payload

    params = urllib.parse.urlencode({
        'latitude': info['lat'],
        'longitude': info['lon'],
        'current': 'temperature_2m,apparent_temperature,weather_code,wind_speed_10m',
        'daily': 'temperature_2m_min,temperature_2m_max',
        'timezone': 'auto',
        'forecast_days': 3,
    })
    url = f'https://api.open-meteo.com/v1/forecast?{params}'

    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'WinterCare-Relief-Platform/2.0'})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            raw = json.loads(resp.read().decode('utf-8'))

        current = raw.get('current', {})
        daily = raw.get('daily', {})
        cur_temp = current.get('temperature_2m')
        feels_like = current.get('apparent_temperature')
        wmo = current.get('weather_code')
        wind = current.get('wind_speed_10m')
        mins = daily.get('temperature_2m_min') or []
        maxs = daily.get('temperature_2m_max') or []
        dates = daily.get('time') or []

        if cur_temp is None:
            raise ValueError('Incomplete weather response from provider.')

        min_forecast = min(mins) if mins else cur_temp
        risk = _classify_cold_risk(min_forecast, cur_temp)

        data = {
            'city': info['name'],
            'state': info['state'],
            'lat': info['lat'],
            'lon': info['lon'],
            'available': True,
            'source': 'Open-Meteo Live API',
            'cached': False,
            'fetched_at': datetime.now(timezone.utc).isoformat(),
            'current_temp_c': round(float(cur_temp), 1),
            'feels_like_c': round(float(feels_like), 1) if feels_like is not None else None,
            'wind_kmh': round(float(wind), 1) if wind is not None else None,
            'condition': WMO_CODES.get(wmo, 'Observed'),
            'min_temp_c': round(float(min_forecast), 1),
            'forecast': [
                {
                    'date': dates[i],
                    'min_c': round(float(mins[i]), 1) if i < len(mins) and mins[i] is not None else None,
                    'max_c': round(float(maxs[i]), 1) if i < len(maxs) and maxs[i] is not None else None,
                }
                for i in range(min(3, len(dates)))
            ],
            'cold_severity': risk['severity'],
            'risk_level': risk['level'],
            'risk_badge': risk['badge'],
            'recommendation': risk['recommendation'],
        }
        _WEATHER_CACHE[key] = {'ts': now, 'data': data}
        return data
    except (urllib.error.URLError, TimeoutError, ValueError, OSError, json.JSONDecodeError) as exc:
        return {
            'city': info['name'],
            'state': info['state'],
            'available': False,
            'source': 'Unavailable (API fallback)',
            'cached': False,
            'fetched_at': datetime.now(timezone.utc).isoformat(),
            'error': f'Live weather temporarily unavailable ({exc.__class__.__name__}). Relief workflows remain fully operational.',
        }


def get_weather_map(cities, force_refresh=False):
    seen = {}
    for city in cities:
        if not city:
            continue
        k = str(city).strip().casefold()
        if k not in seen:
            seen[k] = get_weather_for_city(city, force_refresh=force_refresh)
    return seen
