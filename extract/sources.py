"""where every public input file comes from"""

TRIP_BUCKET = "https://s3.amazonaws.com/baywheels-data"  # public s3 bucket for bay wheels system data
STATION_INFO_URL = "https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json"  # live gbfs feed, no key
WEATHER_BASE = "https://archive-api.open-meteo.com/v1/archive"  # open-meteo historical api, no key
SF_LAT, SF_LON = 37.7749, -122.4194  # downtown san francisco
WEATHER_FIELDS = "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max"

LICENSES = {
    "trips": "Bay Wheels System Data License Agreement, https://www.lyft.com/bikes/bay-wheels/system-data",
    "stations": "Bay Wheels System Data License Agreement (GBFS feed)",
    "weather": "CC BY 4.0, Open-Meteo (https://open-meteo.com)",
}


def trip_url(month: str) -> str:
    # month is yyyymm like 202406
    if len(month) != 6 or not month.isdigit():
        raise ValueError(f"month must look like 202406, got {month!r}")
    return f"{TRIP_BUCKET}/{month}-baywheels-tripdata.csv.zip"


def weather_url(start_date: str, end_date: str) -> str:
    # dates are iso yyyy-mm-dd, timezone keeps days aligned with local trip dates
    return (
        f"{WEATHER_BASE}?latitude={SF_LAT}&longitude={SF_LON}"
        f"&start_date={start_date}&end_date={end_date}"
        f"&daily={WEATHER_FIELDS}&timezone=America%2FLos_Angeles"
    )


def month_range(first: str, last: str) -> list[str]:
    # inclusive list of yyyymm strings
    y, m = int(first[:4]), int(first[4:])
    out = []
    while f"{y:04d}{m:02d}" <= last:
        out.append(f"{y:04d}{m:02d}")
        m += 1
        if m == 13:  # roll over to next year
            y, m = y + 1, 1
    return out
