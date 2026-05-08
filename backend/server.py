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
import feedparser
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
    """Try Google Geocoding first, fall back to Nominatim (OSM)."""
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
    "pakistan", "islamabad", "lahore", "karachi", "punjab",
    "PakistanFootball", "pakistanmedia", "pakhistory",
]

INFRA_KEYWORDS = {
    "roads": [
        "road", "highway", "motorway", "tunnel", "expressway",
        "construction", "closure", "blockade", "blocked", "landslide",
        "traffic", "accident", "pothole", "n-5", "n-25", "n-55", "n-50",
        "indus highway", "fwo", "nha", "ring road",
    ],
    "water": [
        "bridge", "canal", "river", "indus", "ravi", "chenab", "jhelum", "sutlej",
        "headwork", "barrage", "dam", "flood", "flooding", "monsoon", "washed",
        "tarbela", "mangla", "kalabagh", "diamer",
    ],
    "all": [
        "road", "highway", "motorway", "tunnel", "bridge", "canal", "river",
        "construction", "closure", "blockade", "flood", "flooding", "landslide",
        "barrage", "dam", "fwo", "nha", "ndma", "pdma", "indus highway",
    ],
}


@api_router.get("/reddit")
async def reddit_posts(
    region: Optional[str] = Query(None, description="Optional region/city name to scope posts"),
    layer: Optional[str] = Query(None, description="roads | water | all"),
    limit: int = Query(20, le=50),
):
    """Aggregate real Reddit posts from Pakistan-specific subreddits, filtered to
    transport-infrastructure keywords (roads/highways/bridges/rivers/canals/floods/etc.).

    Sources: r/pakistan, r/islamabad, r/lahore, r/karachi, r/punjab — fetched via
    each subreddit's public Atom RSS feed (no auth required, not rate-limited from
    datacenter IPs unlike search.json).
    """
    keyword_set = INFRA_KEYWORDS.get(layer or "all", INFRA_KEYWORDS["all"])
    region_lower = (region or "").lower().strip()

    # Cache key: layer + region + limit
    cache_key = f"reddit:{layer or 'all'}:{region_lower}:{limit}"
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
        "Accept": "application/atom+xml, application/xml, text/xml",
    }

    # Reddit blocks per-subreddit RSS endpoints from datacenter IPs (403/429),
    # so make ONE global search.rss call combining all subreddits with OR.
    sub_filter = " OR ".join(f"subreddit:{s}" for s in PAKISTAN_SUBREDDITS)
    kw_query = "(road OR highway OR bridge OR canal OR river OR flood OR construction OR tunnel OR motorway OR fwo OR nha)"
    q = f"({sub_filter}) {kw_query}"
    if region_lower:
        q += f" {region_lower}"

    all_entries: List[Any] = []
    async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as cx:
        try:
            resp = await cx.get(
                "https://www.reddit.com/search.rss",
                params={"q": q, "sort": "new", "limit": "50"},
            )
            if resp.status_code == 200 and resp.text:
                feed = feedparser.parse(resp.text)
                all_entries = list(feed.entries)
        except Exception as e:
            logging.warning(f"Reddit search.rss failed: {e}")

    # Filter & rank
    filtered: List[Dict[str, Any]] = []
    for entry in all_entries:
        title = (entry.get("title") or "")
        summary_raw = entry.get("summary") or ""
        haystack = title + " " + summary_raw
        m = kw_pattern.search(haystack)
        if not m:
            continue
        matched_kw = m.group(1).lower()
        # If a region is given, prefer posts that mention it (but don't strictly require it)
        region_score = 1 if region_lower and region_lower in haystack.lower() else 0

        permalink = entry.get("link", "")
        rid_match = re.search(r"/comments/([a-z0-9]+)/", permalink)
        pid = rid_match.group(1) if rid_match else entry.get("id", "")
        sub_match = re.search(r"/r/([^/]+)/", permalink)
        sub = f"r/{sub_match.group(1)}" if sub_match else "r/pakistan"

        author = ""
        if entry.get("authors"):
            author = entry["authors"][0].get("name", "").lstrip("/u/")
        elif entry.get("author"):
            author = entry.get("author", "").lstrip("/u/")

        summary = re.sub(r"<[^>]+>", " ", summary_raw)
        summary = re.sub(r"\s+", " ", summary).strip()[:300]

        created = None
        if entry.get("published_parsed"):
            try:
                import calendar
                created = calendar.timegm(entry["published_parsed"])
            except Exception:
                created = None

        filtered.append({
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
        })

    # Rank: region matches first, then newest
    filtered.sort(
        key=lambda p: (p["_region_score"], p["created_utc"] or 0),
        reverse=True,
    )
    posts = filtered[:limit]
    for p in posts:
        p.pop("_region_score", None)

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
