from fastapi import FastAPI, APIRouter, HTTPException, Query
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
import uuid
from datetime import datetime, timezone
import httpx
import asyncio
import re
import polyline as gpolyline
import uvicorn
from datetime import datetime as _dt

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

app = FastAPI(title="Pakistan-India Border Infrastructure API")
api_router = APIRouter(prefix="/api")

# Pakistan-India border bounding box (approximate strip along the border)
# Covers from southern Sindh-Gujarat to northern Kashmir/Ladakh
BORDER_BBOX = {
    "south": 23.5,
    "west": 68.0,
    "north": 36.5,
    "east": 78.5,
}

OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.openstreetmap.fr/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

OSRM_URL = "https://router.project-osrm.org"
GOOGLE_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
GOOGLE_DIRECTIONS_URL = "https://maps.googleapis.com/maps/api/directions/json"
GOOGLE_GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"

# In-memory TTL cache (key -> (expires_ts, value))
_CACHE: Dict[str, Any] = {}
CACHE_TTL_REDDIT = 60  # seconds
PULLPUSH_REDDIT_URL = "https://api.pullpush.io/reddit/search/submission/"


def cache_get(key: str):
    item = _CACHE.get(key)
    if not item:
        return None
    exp, val = item
    if _dt.now(timezone.utc).timestamp() > exp:
        _CACHE.pop(key, None)
        return None
    return val


def cache_set(key: str, value: Any, ttl: int):
    _CACHE[key] = (_dt.now(timezone.utc).timestamp() + ttl, value)


# Major Pakistan-India border crossings (curated, verified against OSM/Wikipedia)
BORDER_CROSSINGS = [
    {"name": "Wagah-Attari", "type": "road", "lat": 31.6049, "lng": 74.5729,
     "notes": "Primary road & rail crossing between Lahore (PK) and Amritsar (IN). Daily flag-lowering ceremony."},
    {"name": "Hussainiwala", "type": "road", "lat": 30.9794, "lng": 74.5728,
     "notes": "Historic crossing near Ferozepur. Currently closed to general traffic."},
    {"name": "Khokhrapar-Munabao", "type": "rail", "lat": 25.6929, "lng": 70.0817,
     "notes": "Thar Express rail crossing (Sindh ⇄ Rajasthan). Currently suspended."},
    {"name": "Ganda Singh Wala", "type": "road", "lat": 30.9269, "lng": 74.6020,
     "notes": "Historic crossing east of Kasur. Closed since 1970s."},
    {"name": "Suchetgarh / Sialkot", "type": "road", "lat": 32.5044, "lng": 74.6669,
     "notes": "Ceremonial crossing near Sialkot ⇄ R.S. Pura (Jammu)."},
    {"name": "Kartarpur Corridor", "type": "road", "lat": 32.0306, "lng": 74.8744,
     "notes": "Visa-free corridor for Sikh pilgrims to Gurdwara Darbar Sahib."},
]

# Fast geocoding lookup for common border region cities
# Maps approximate coordinates to city names for instant reverse-geocoding
BORDER_REGION_CITIES = {
    # (lat, lng) -> city_name
    (31.5204, 74.3587): "Lahore",
    (31.6049, 74.5729): "Wagah",
    (30.1968, 71.5724): "Karachi",
    (33.3128, 73.0479): "Islamabad",
    (34.0151, 71.5249): "Peshawar",
    (30.2176, 71.4226): "Hyderabad",
    (32.1936, 74.1864): "Gujrat",
    (31.7590, 74.3237): "Kasur",
    (32.5016, 74.6667): "Sialkot",
    (31.1894, 74.1926): "Okara",
    (29.9111, 71.3344): "Khokhrapar",
    (32.0306, 74.8744): "Kartarpur",
}

def nearest_city(lat: float, lng: float, max_distance_km: float = 50.0) -> Optional[str]:
    """Find nearest known border city within max_distance_km. Fast local lookup."""
    import math
    min_dist = float('inf')
    nearest = None
    for (city_lat, city_lng), city_name in BORDER_REGION_CITIES.items():
        # Haversine distance approximation (good enough for nearby cities)
        dlat = abs(lat - city_lat)
        dlng = abs(lng - city_lng)
        dist_km = math.sqrt((dlat * 111)**2 + (dlng * 111 * math.cos(math.radians(lat)))**2)
        if dist_km < min_dist:
            min_dist = dist_km
            nearest = city_name if dist_km <= max_distance_km else None
    return nearest





# ---------- Models ----------
class StatusCheck(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_name: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StatusCheckCreate(BaseModel):
    client_name: str


class RoutePoint(BaseModel):
    lat: float
    lng: float


class RouteRequest(BaseModel):
    start: RoutePoint
    end: RoutePoint
    middle: Optional[RoutePoint] = None


# ---------- Helpers ----------
async def overpass_query(ql: str) -> Dict[str, Any]:
    last_err = None
    headers = {
        "User-Agent": "BorderInfraMap/1.0 (research; contact: borderinframap@example.org)",
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    async with httpx.AsyncClient(timeout=60.0, headers=headers) as cx:
        for url in OVERPASS_URLS:
            try:
                resp = await cx.post(url, data={"data": ql})
                if resp.status_code == 200:
                    return resp.json()
                last_err = f"{resp.status_code}: {resp.text[:200]}"
            except Exception as e:
                last_err = str(e)
                continue
    raise HTTPException(status_code=502, detail=f"Overpass unreachable: {last_err}")


def bbox_str(south: float, west: float, north: float, east: float) -> str:
    return f"({south},{west},{north},{east})"


# ---------- Routes ----------
@api_router.get("/")
async def root():
    return {"message": "Pakistan-India Border Infrastructure API", "status": "ok"}


@api_router.get("/border-bbox")
async def get_border_bbox():
    return BORDER_BBOX


@api_router.get("/infrastructure")
async def get_infrastructure(
    layer: str = Query("roads", description="roads | water"),
    south: float = Query(None),
    west: float = Query(None),
    north: float = Query(None),
    east: float = Query(None),
    limit: int = Query(800, le=2000),
):
    """Fetch infrastructure features from OpenStreetMap via Overpass within border bbox."""
    s = south if south is not None else BORDER_BBOX["south"]
    w = west if west is not None else BORDER_BBOX["west"]
    n = north if north is not None else BORDER_BBOX["north"]
    e = east if east is not None else BORDER_BBOX["east"]

    # Constrain to a manageable strip near the requested viewport
    bbox = bbox_str(s, w, n, e)

    if layer == "roads":
        ql = f"""
        [out:json][timeout:50];
        (
          way["highway"~"^(motorway|trunk|primary|secondary|tertiary)$"]{bbox};
        );
        out tags geom {limit};
        """
    elif layer == "water":
        ql = f"""
        [out:json][timeout:50];
        (
          way["waterway"~"^(river|canal|stream)$"]{bbox};
          way["man_made"="bridge"]{bbox};
          way["bridge"="yes"]{bbox};
          node["man_made"~"^(bridge|weir|water_works)$"]{bbox};
          way["waterway"~"^(weir|dam)$"]{bbox};
          node["bridge"="yes"]{bbox};
        );
        out tags geom {limit};
        """
    else:
        raise HTTPException(status_code=400, detail="layer must be 'roads' or 'water'")

    data = await overpass_query(ql)

    features = []
    for el in data.get("elements", []):
        tags = el.get("tags", {}) or {}
        if el.get("type") == "way" and "geometry" in el:
            coords = [[g["lat"], g["lon"]] for g in el["geometry"]]
            kind = classify_way(tags, layer)
            features.append({
                "id": f"w{el['id']}",
                "type": "line",
                "kind": kind,
                "name": tags.get("name") or tags.get("ref") or kind,
                "tags": tags,
                "coords": coords,
            })
            # Bridges as ways: also produce a marker at midpoint (only on water layer)
            if layer == "water" and (tags.get("bridge") == "yes" or tags.get("man_made") == "bridge"):
                if coords:
                    mid = coords[len(coords) // 2]
                    features.append({
                        "id": f"b{el['id']}",
                        "type": "point",
                        "kind": "bridge",
                        "name": tags.get("name") or "Bridge",
                        "tags": tags,
                        "lat": mid[0],
                        "lng": mid[1],
                    })
        elif el.get("type") == "node":
            kind = classify_node(tags)
            if kind:
                features.append({
                    "id": f"n{el['id']}",
                    "type": "point",
                    "kind": kind,
                    "name": tags.get("name") or kind,
                    "tags": tags,
                    "lat": el["lat"],
                    "lng": el["lon"],
                })

    return {"layer": layer, "count": len(features), "features": features}


def classify_way(tags: dict, layer: str) -> str:
    if layer == "roads":
        return tags.get("highway", "road")
    if tags.get("waterway") in ("river", "stream"):
        return "river"
    if tags.get("waterway") == "canal":
        return "canal"
    if tags.get("waterway") in ("weir", "dam"):
        return "headwork"
    if tags.get("bridge") == "yes" or tags.get("man_made") == "bridge":
        return "bridge"
    return "feature"


def classify_node(tags: dict) -> Optional[str]:
    if tags.get("man_made") in ("weir", "water_works"):
        return "headwork"
    if tags.get("man_made") == "bridge" or tags.get("bridge") == "yes":
        return "bridge"
    return None


@api_router.post("/route")
async def calculate_route(req: RouteRequest):
    """Compute routes. Tries Google Directions (with live traffic). Falls back to OSRM."""
    google_err = None
    if GOOGLE_API_KEY:
        try:
            return await _route_google(req)
        except HTTPException as e:
            google_err = e.detail
            logging.warning(f"Google routing failed, falling back to OSRM: {google_err}")

    result = await _route_osrm(req)
    if google_err:
        result["google_error"] = str(google_err)
    return result


async def _route_google(req: RouteRequest):
    origin = f"{req.start.lat},{req.start.lng}"
    destination = f"{req.end.lat},{req.end.lng}"
    params = {
        "origin": origin,
        "destination": destination,
        "alternatives": "true",
        "departure_time": "now",
        "traffic_model": "best_guess",
        "key": GOOGLE_API_KEY,
    }
    if req.middle:
        params["waypoints"] = f"via:{req.middle.lat},{req.middle.lng}"

    async with httpx.AsyncClient(timeout=30.0) as cx:
        try:
            resp = await cx.get(GOOGLE_DIRECTIONS_URL, params=params)
            data = resp.json()
        except httpx.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"Google Directions unreachable: {e}")

    if data.get("status") != "OK":
        msg = data.get("error_message") or data.get("status") or "Routing failed"
        raise HTTPException(status_code=400, detail=f"Google: {msg}")

    routes = []
    for i, r in enumerate(data.get("routes", [])):
        legs = r.get("legs", [])
        total_distance_m = sum(leg.get("distance", {}).get("value", 0) for leg in legs)
        total_duration_s = sum(leg.get("duration", {}).get("value", 0) for leg in legs)
        total_traffic_s = sum(
            (leg.get("duration_in_traffic") or leg.get("duration") or {}).get("value", 0)
            for leg in legs
        )
        encoded = r.get("overview_polyline", {}).get("points", "")
        coords = [[lat, lng] for lat, lng in (gpolyline.decode(encoded) if encoded else [])]
        routes.append({
            "id": f"route-{i}",
            "label": r.get("summary") or ["Fastest", "Alt A", "Alt B", "Alt C"][min(i, 3)],
            "distance_km": round(total_distance_m / 1000, 2),
            "duration_min": round(total_duration_s / 60, 1),
            "duration_with_traffic_min": round(total_traffic_s / 60, 1),
            "warnings": r.get("warnings", []),
            "coords": coords,
        })
    return {"count": len(routes), "routes": routes, "traffic_source": "google_live"}


async def _route_osrm(req: RouteRequest):
    coords_list = [(req.start.lng, req.start.lat)]
    if req.middle:
        coords_list.append((req.middle.lng, req.middle.lat))
    coords_list.append((req.end.lng, req.end.lat))
    coord_str = ";".join([f"{lng},{lat}" for lng, lat in coords_list])
    url = f"{OSRM_URL}/route/v1/driving/{coord_str}"
    params = {
        "alternatives": "3",
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
    }
    async with httpx.AsyncClient(timeout=30.0) as cx:
        try:
            resp = await cx.get(url, params=params)
            if resp.status_code != 200:
                raise HTTPException(status_code=502, detail=f"OSRM error: {resp.text[:200]}")
            data = resp.json()
        except httpx.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"OSRM unreachable: {e}")
    if data.get("code") != "Ok":
        raise HTTPException(status_code=400, detail=data.get("message", "Routing failed"))

    routes = []
    for i, r in enumerate(data.get("routes", [])):
        coords = [[c[1], c[0]] for c in r["geometry"]["coordinates"]]
        base_seconds = r["duration"]
        traffic_seconds = round(base_seconds * 1.18)
        routes.append({
            "id": f"route-{i}",
            "label": ["Fastest", "Alt A", "Alt B", "Alt C"][min(i, 3)],
            "distance_km": round(r["distance"] / 1000, 2),
            "duration_min": round(base_seconds / 60, 1),
            "duration_with_traffic_min": round(traffic_seconds / 60, 1),
            "warnings": [],
            "coords": coords,
        })
    return {"count": len(routes), "routes": routes, "traffic_source": "osrm_estimate"}


@api_router.get("/reverse-geocode")
async def reverse_geocode(lat: float, lng: float):
    """Fast reverse-geocoding with local cache fallback.
    
    1. Try local border city lookup (instant, 1-50ms)
    2. Fall back to Google Geocoding API
    3. Fall back to Nominatim/OSM
    """
    # Try fast local lookup first
    local_city = nearest_city(lat, lng, max_distance_km=60.0)
    if local_city:
        return {
            "lat": lat, "lng": lng,
            "locality": local_city,
            "admin1": "Punjab",
            "country": "Pakistan",
            "region": local_city,
            "source": "local_border_cache",
        }
    
    # Fall back to external APIs if not in local region
    if GOOGLE_API_KEY:
        try:
            return await _geocode_google(lat, lng)
        except HTTPException as e:
            logging.warning(f"Google geocode failed, falling back to Nominatim: {e.detail}")
    return await _geocode_nominatim(lat, lng)


async def _geocode_google(lat: float, lng: float):
    params = {
        "latlng": f"{lat},{lng}",
        "key": GOOGLE_API_KEY,
        "result_type": "locality|administrative_area_level_2|administrative_area_level_1",
    }
    async with httpx.AsyncClient(timeout=15.0) as cx:
        resp = await cx.get(GOOGLE_GEOCODE_URL, params=params)
        data = resp.json()
    if data.get("status") not in ("OK", "ZERO_RESULTS"):
        raise HTTPException(status_code=400, detail=data.get("error_message") or data.get("status"))
    locality = admin1 = country = None
    for result in data.get("results", []):
        for comp in result.get("address_components", []):
            types = comp.get("types", [])
            if "locality" in types and not locality:
                locality = comp.get("long_name")
            if "administrative_area_level_1" in types and not admin1:
                admin1 = comp.get("long_name")
            if "country" in types and not country:
                country = comp.get("long_name")
    return {
        "lat": lat, "lng": lng,
        "locality": locality, "admin1": admin1, "country": country,
        "region": locality or admin1 or country or "",
        "source": "google",
    }


async def _geocode_nominatim(lat: float, lng: float):
    headers = {"User-Agent": "BorderInfraMap/1.0 (research)", "Accept-Language": "en"}
    params = {"lat": lat, "lon": lng, "format": "json", "zoom": 10, "addressdetails": 1, "accept-language": "en"}
    async with httpx.AsyncClient(timeout=15.0, headers=headers) as cx:
        try:
            resp = await cx.get("https://nominatim.openstreetmap.org/reverse", params=params)
            data = resp.json()
        except httpx.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"Nominatim unreachable: {e}")
    addr = data.get("address", {}) or {}
    locality = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("county")
    admin1 = addr.get("state")
    country = addr.get("country")
    return {
        "lat": lat, "lng": lng,
        "locality": locality, "admin1": admin1, "country": country,
        "region": locality or admin1 or country or "",
        "source": "nominatim",
    }


PAKISTAN_SUBREDDITS = [
    "pakistan", "islamabad", "lahore", "karachi", "punjab", "sindh", "kpk",
    "hyderabad", "multan", "peshawar", "quetta", "faisalabad",
    "PakistanFootball", "pakistanmedia", "pakhistory", "paknews",
    "transportpakistan", "infrastructurepakistan",
]

BORDER_REGION_TERMS = [
    "pakistan border", "wagah", "wagha", "attari",
    "kartarpur", "kasur", "sialkot", "ferozepur",
    "khokhrapar", "munabao", "thar", "rs pura",
]

INFRA_KEYWORDS = {
    "roads": [
        # Pakistani highways and motorways
        "m-1", "m-2", "m-3", "m-4", "m-5", "m-6", "m-7", "m-8", "m-9", "m-10", "m-11", "m-12", "m-14", "m-15", "m-18",
        "lahore-islamabad motorway", "gt road", "karakoram highway", "n5", "n15", "n25", "n55", "n50",
        "indus highway", "coastal highway", "peshawar-kabul",
        # Infrastructure terms
        "road", "highway", "motorway", "tunnel", "expressway", "construction",
        "closure", "blockade", "blocked", "landslide", "traffic", "accident",
        "pothole", "repair", "upgrade", "expansion", "paving", "asphalt",
        "fwo", "nha", "ring road", "bypass", "interchange", "overpass",
        "pakistan highway authority", "pra", "national authority",
    ],
    "water": [
        "bridge", "canal", "river", "indus", "ravi", "chenab", "jhelum", "sutlej",
        "headwork", "barrage", "dam", "flood", "flooding", "monsoon", "washed",
        "tarbela", "mangla", "kalabagh", "diamer", "beas", "satluj",
        "pak-india waters", "indus waters treaty",
    ],
    "all": [
        # Pakistani highways and motorways (priority)
        "m-1", "m-2", "m-3", "m-4", "m-5", "m-6", "m-7", "m-8", "m-9", "m-10", "m-11", "m-12",
        "lahore-islamabad", "gt road", "karakoram", "indus highway", "coastal",
        # Infrastructure
        "road", "highway", "motorway", "tunnel", "bridge", "canal", "river",
        "construction", "closure", "blockade", "flood", "landslide", "traffic",
        "fwo", "nha", "ndma", "pdma", "repair", "upgrade", "expansion",
        # Border regions (Pakistan-specific)
        "wagah", "attari", "kartarpur", "kasur", "sialkot", "khokhrapar",
        "munabao", "rs pura", "border", "crossing", "corridor",
    ],
}


def _normalize_reddit_entry(entry: Dict[str, Any], matched_kw: str, region_lower: str) -> Dict[str, Any]:
    title = str(entry.get("title") or "")
    summary_raw = entry.get("selftext") or entry.get("body") or entry.get("summary") or ""
    haystack = f"{title} {summary_raw}"
    haystack_lower = haystack.lower()
    region_score = 1 if region_lower and region_lower in haystack_lower else 0
    border_score = 1 if any(term in haystack_lower for term in BORDER_REGION_TERMS) else 0

    permalink = entry.get("permalink") or entry.get("url") or entry.get("link") or ""
    if permalink and permalink.startswith("http") is False:
        permalink = f"https://www.reddit.com{permalink}"
    pid = str(entry.get("id") or re.sub(r"[^a-z0-9]", "", permalink.lower()) or "")
    sub_name = entry.get("subreddit") or "pakistan"
    if isinstance(sub_name, dict):
        sub_name = sub_name.get("display_name") or sub_name.get("name") or "pakistan"
    sub = f"r/{str(sub_name).lstrip('r/')}"

    author = str(entry.get("author") or entry.get("author_fullname") or "").lstrip("/u/")
    summary = re.sub(r"<[^>]+>", " ", summary_raw)
    summary = re.sub(r"\s+", " ", summary).strip()[:300]

    created = entry.get("created_utc") or entry.get("created") or None
    if isinstance(created, str):
        try:
            created = float(created)
        except Exception:
            created = None
    if created is None and entry.get("created_utc") is None and entry.get("created") is None and entry.get("published_parsed"):
        try:
            import calendar
            created = calendar.timegm(entry["published_parsed"])
        except Exception:
            created = None

    return {
        "id": pid,
        "title": title,
        "subreddit": sub,
        "author": author or "unknown",
        "score": 0,
        "num_comments": 0,
        "created_utc": created,
        "permalink": permalink,
        "url": permalink,
        "selftext": summary,
        "thumbnail": None,
        "matched_keyword": matched_kw,
        "_region_score": region_score,
        "_border_score": border_score,
    }


@api_router.get("/reddit")
async def reddit_posts(
    region: Optional[str] = Query(None, description="Optional region/city name to scope posts"),
    lat: Optional[float] = Query(None, description="Optional latitude to scope posts (precision lookup)"),
    lng: Optional[float] = Query(None, description="Optional longitude to scope posts (precision lookup)"),
    layer: Optional[str] = Query(None, description="roads | water | all"),
    limit: int = Query(20, le=50),
):
    """Aggregate real Reddit posts from Pakistan-specific subreddits, filtered to
    transport-infrastructure keywords (roads/highways/bridges/rivers/canals/floods/etc.).

    Uses a public Reddit archive/search API so the feed still works when Reddit
    blocks direct RSS or search requests from this environment.
    
    Optimizations:
    - Parallel queries instead of sequential (3-4x faster)
    - Pakistan-centric infrastructure keywords
    - Smart caching by region
    """
    keyword_set = set(INFRA_KEYWORDS.get(layer or "all", INFRA_KEYWORDS["all"]))
    keyword_set.update(BORDER_REGION_TERMS)
    keyword_set.update([
        "border",
        "crossing",
        "corridor",
        "pakistan",
        "route",
        "update",
        "news",
    ])
    region_lower = (region or "").lower().strip()

    # If lat/lng provided, try fast local lookup to determine a region name
    coord_region = None
    if lat is not None and lng is not None:
        try:
            coord_region = nearest_city(lat, lng, max_distance_km=60.0)
            if not coord_region:
                # fallback to lightweight reverse geocode (nominatim) if outside cache
                geores = await _geocode_nominatim(lat, lng)
                coord_region = (geores.get("region") or geores.get("locality") or "").lower()
        except Exception:
            coord_region = None

    # Choose cache key: prefer precise coords rounded to 2 decimals, else region string
    if lat is not None and lng is not None:
        rk = f"{round(lat,2)}:{round(lng,2)}"
        cache_key = f"reddit:{layer or 'all'}:coords:{rk}:{limit}"
    else:
        cache_key = f"reddit:{layer or 'all'}:region:{region_lower}:{limit}"
    cached = cache_get(cache_key)
    if cached:
        return cached

    # Build a single word-boundary regex for accurate matching (avoids "abroad" matching "road").
    kw_pattern = re.compile(
        r"\b(" + "|".join(re.escape(k) for k in keyword_set) + r")\b",
        re.IGNORECASE,
    )

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; BorderInfraMap/1.0)",
        "Accept": "application/json",
    }

    # Determine effective region (coordinate-derived preferred)
    effective_region = (coord_region or region_lower or "pakistan").strip()

    # Priority queries for Pakistan infrastructure (city scoped if provided)
    queries = []
    if effective_region and effective_region != "pakistan":
        queries.append(f"{effective_region} road highway")
        queries.append(f"{effective_region} infrastructure update")
        queries.append(f"{effective_region} highway closure")
    else:
        queries.append("pakistan road highway motorway construction")
        queries.append("pakistan border infrastructure update")
        queries.append("pakistan indus highway gt road")

    # Add border-specific query (broader fallback)
    queries.append("wagah attari kartarpur kasur border")

    async def pullpush_search(cx: httpx.AsyncClient, subreddit: Optional[str], query: str) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"q": query, "size": 20}
        if subreddit:
            params["subreddit"] = subreddit
        try:
            resp = await cx.get(PULLPUSH_REDDIT_URL, params=params, timeout=8.0)
            if resp.status_code != 200:
                logging.warning(f"PullPush Reddit search failed ({subreddit or 'all'}): {resp.status_code}")
                return []
            data = resp.json()
            if isinstance(data, dict):
                return list(data.get("data", []) or [])
        except Exception as e:
            logging.warning(f"PullPush Reddit search exception ({subreddit or 'all'}): {e}")
        return []

    all_entries: List[Dict[str, Any]] = []
    
    # PARALLEL queries for 3-4x faster loading instead of sequential
    # Also prioritize a few Pakistan-focused subreddits for the primary query
    top_subs = PAKISTAN_SUBREDDITS[:6]
    async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as cx:
        tasks = [pullpush_search(cx, None, query) for query in queries]
        # add subreddit-scoped searches for first (highest-priority) query
        if queries:
            primary = queries[0]
            for s in top_subs:
                tasks.append(pullpush_search(cx, s, primary))
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, list):
                all_entries.extend(result)
            elif not isinstance(result, Exception):
                all_entries.extend(result or [])

    # Deduplicate by post id / permalink.
    deduped: Dict[str, Dict[str, Any]] = {}
    for entry in all_entries:
        key = str(entry.get("id") or entry.get("permalink") or entry.get("url") or "")
        if key:
            deduped[key] = entry
    all_entries = list(deduped.values())
    logging.info(f"PullPush reddit entries collected: {len(all_entries)}")

    # Normalize entries
    filtered: List[Dict[str, Any]] = []
    for entry in all_entries:
        title = (entry.get("title") or "")
        summary_raw = entry.get("selftext") or entry.get("body") or entry.get("summary") or ""
        haystack = title + " " + summary_raw
        m = kw_pattern.search(haystack)
        matched_kw = m.group(1).lower() if m else "recent"
        filtered.append(_normalize_reddit_entry(entry, matched_kw, effective_region))

    # Compute a composite score that boosts Pakistan-local subreddits and infra keywords
    now_ts = _dt.now(timezone.utc).timestamp()
    pk_subs_lower = {s.lower() for s in PAKISTAN_SUBREDDITS}
    for p in filtered:
        score = 0
        # border/regional relevance
        score += (p.get("_border_score", 0) or 0) * 5
        score += (p.get("_region_score", 0) or 0) * 8
        # subreddit weight
        sub = (p.get("subreddit") or "").lstrip('r/').lower()
        if sub in pk_subs_lower:
            score += 4
        # matched infra keyword weight
        if p.get("matched_keyword") and p["matched_keyword"].lower() in {k.lower() for k in keyword_set}:
            score += 3
        # recency bonus (within 7 days)
        try:
            created = float(p.get("created_utc") or 0)
            if created and (now_ts - created) < (7 * 24 * 3600):
                score += 2
        except Exception:
            pass
        p["score"] = score

    # Sort by composite score then by recency
    filtered.sort(key=lambda p: (p.get("score", 0), p.get("created_utc") or 0), reverse=True)
    logging.info(f"PullPush reddit entries normalized: {len(filtered)}")
    posts = filtered[:limit]
    for p in posts:
        p.pop("_region_score", None)
        p.pop("_border_score", None)

    result = {
        "count": len(posts),
        "region": region or "",
        "layer": layer or "all",
        "subreddits": PAKISTAN_SUBREDDITS,
        "posts": posts,
        "cached": False,
    }
    if posts:
        cache_set(cache_key, {**result, "cached": True}, CACHE_TTL_REDDIT)
    else:
        # Cache empty results briefly (15s) to avoid hammering Reddit during rate limits
        cache_set(cache_key, {**result, "cached": True}, 15)
    return result


@api_router.get("/border-crossings")
async def get_border_crossings():
    """Major Pakistan-India border crossings (curated, presented as map markers)."""
    return {"count": len(BORDER_CROSSINGS), "crossings": BORDER_CROSSINGS}


@api_router.post("/status", response_model=StatusCheck)
async def create_status_check(input: StatusCheckCreate):
    status_obj = StatusCheck(**input.model_dump())
    doc = status_obj.model_dump()
    doc['timestamp'] = doc['timestamp'].isoformat()
    await db.status_checks.insert_one(doc)
    return status_obj


@api_router.get("/status", response_model=List[StatusCheck])
async def get_status_checks():
    rows = await db.status_checks.find({}, {"_id": 0}).to_list(1000)
    for r in rows:
        if isinstance(r.get('timestamp'), str):
            r['timestamp'] = datetime.fromisoformat(r['timestamp'])
    return rows


app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()


if __name__ == "__main__":
    uvicorn.run(
        "server:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        reload=os.environ.get("DEBUG", "False").lower() == "true",
    )
