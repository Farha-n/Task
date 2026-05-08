"""Backend API tests for Pakistan-India Border Infrastructure API."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://border-routes-hub.preview.emergentagent.com").rstrip("/")
# Try frontend env first (set by main agent for testing)
try:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
                break
except Exception:
    pass

API = f"{BASE_URL}/api"
SMALL_BBOX = {"south": 31.55, "west": 74.55, "north": 31.65, "east": 74.65}


@pytest.fixture(scope="module")
def session():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


# ---------- Health ----------
def test_root(session):
    r = session.get(f"{API}/")
    assert r.status_code == 200
    data = r.json()
    assert data.get("status") == "ok"


def test_border_bbox(session):
    r = session.get(f"{API}/border-bbox")
    assert r.status_code == 200
    d = r.json()
    for k in ("south", "west", "north", "east"):
        assert k in d
        assert isinstance(d[k], (int, float))


# ---------- Infrastructure ----------
def test_infrastructure_roads(session):
    # Slightly larger bbox around Lahore as per request
    params = {"layer": "roads", "south": 31.4, "west": 74.3, "north": 31.7, "east": 74.6, "limit": 200}
    r = session.get(f"{API}/infrastructure", params=params, timeout=60)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["layer"] == "roads"
    assert "features" in data
    allowed = {"motorway", "trunk", "primary", "secondary", "tertiary"}
    water_kinds = {"river", "canal", "bridge", "headwork"}
    if data["count"] > 0:
        kinds = {f["kind"] for f in data["features"]}
        # Each feature kind should be in allowed roads
        for f in data["features"]:
            assert f["kind"] in allowed, f"Unexpected road kind: {f['kind']}"
        # Should have NO water kinds
        assert kinds.isdisjoint(water_kinds)


def test_infrastructure_water(session):
    params = {"layer": "water", "south": 31.4, "west": 74.3, "north": 31.7, "east": 74.6, "limit": 300}
    r = session.get(f"{API}/infrastructure", params=params, timeout=60)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["layer"] == "water"
    road_kinds = {"motorway", "trunk", "primary", "secondary", "tertiary"}
    allowed = {"river", "canal", "bridge", "headwork", "feature"}
    if data["count"] > 0:
        for f in data["features"]:
            assert f["kind"] in allowed, f"Unexpected water kind: {f['kind']}"
            assert f["kind"] not in road_kinds


def test_infrastructure_invalid_layer(session):
    r = session.get(f"{API}/infrastructure", params={"layer": "invalid", **SMALL_BBOX})
    assert r.status_code == 400


# ---------- Routing ----------
def test_route_basic(session):
    payload = {
        "start": {"lat": 31.55, "lng": 74.34},
        "end": {"lat": 33.69, "lng": 73.05},
    }
    r = session.post(f"{API}/route", json=payload, timeout=60)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["count"] >= 1
    assert data["traffic_source"] in ("google_live", "osrm_estimate")
    route = data["routes"][0]
    for k in ("distance_km", "duration_min", "duration_with_traffic_min", "coords", "label"):
        assert k in route
    assert isinstance(route["coords"], list) and len(route["coords"]) > 0


def test_route_with_middle(session):
    payload = {
        "start": {"lat": 31.55, "lng": 74.34},
        "middle": {"lat": 32.5, "lng": 74.0},
        "end": {"lat": 33.69, "lng": 73.05},
    }
    r = session.post(f"{API}/route", json=payload, timeout=60)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["count"] >= 1
    assert data["routes"][0]["distance_km"] > 0


# ---------- Reverse Geocode ----------
def test_reverse_geocode_lahore(session):
    r = session.get(f"{API}/reverse-geocode", params={"lat": 31.55, "lng": 74.34}, timeout=30)
    assert r.status_code == 200, r.text
    data = r.json()
    for k in ("region", "locality", "admin1", "country", "source"):
        assert k in data
    assert data["source"] in ("google", "nominatim")
    # Should resolve to Lahore region
    region_blob = " ".join(filter(None, [str(data.get("locality") or ""), str(data.get("admin1") or ""), str(data.get("region") or "")])).lower()
    assert "lahore" in region_blob or "punjab" in region_blob


# ---------- Reddit ----------
CURATED_SUBS = {
    "pakistan", "islamabad", "lahore", "karachi", "punjab",
    "PakistanFootball", "pakistanmedia", "pakhistory",
}

ROADS_KW = {
    "road", "highway", "motorway", "tunnel", "expressway",
    "construction", "closure", "blockade", "blocked", "landslide",
    "traffic", "accident", "pothole", "n-5", "n-25", "n-55", "n-50",
    "indus highway", "fwo", "nha", "ring road",
}
WATER_KW = {
    "bridge", "canal", "river", "indus", "ravi", "chenab", "jhelum", "sutlej",
    "headwork", "barrage", "dam", "flood", "flooding", "monsoon", "washed",
    "tarbela", "mangla", "kalabagh", "diamer",
}


def test_reddit_all_layer_curated_subs(session):
    """layer=all&limit=10 should return curated subs + matched_keyword + permalink."""
    r = session.get(f"{API}/reddit", params={"layer": "all", "limit": 10}, timeout=45)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "subreddits" in data
    assert set(data["subreddits"]) == CURATED_SUBS
    assert isinstance(data["posts"], list)
    # Expect at least 5 relevant posts from curated subs
    assert data["count"] >= 5, f"Expected at least 5 posts, got {data['count']}"
    for p in data["posts"]:
        assert p["permalink"].startswith("https://www.reddit.com/"), p["permalink"]
        assert "subreddit" in p and p["subreddit"].startswith("r/")
        # subreddit must be from curated list (case-insensitive)
        sub_name = p["subreddit"].replace("r/", "").lower()
        curated_lower = {s.lower() for s in CURATED_SUBS}
        assert sub_name in curated_lower, f"Non-curated sub: {p['subreddit']}"
        assert "matched_keyword" in p and p["matched_keyword"], f"missing matched_keyword: {p}"


def test_reddit_roads_layer_keyword_set(session):
    """layer=roads&region=Lahore: matched_keyword must be in roads keyword set."""
    r = session.get(f"{API}/reddit", params={"layer": "roads", "region": "Lahore", "limit": 10}, timeout=45)
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data["posts"], list)
    for p in data["posts"]:
        assert p["matched_keyword"] in ROADS_KW, f"keyword {p['matched_keyword']!r} not in roads set"
        assert p["permalink"].startswith("https://www.reddit.com/")


def test_reddit_water_layer_keyword_set(session):
    """layer=water: matched_keyword must be in water keyword set."""
    r = session.get(f"{API}/reddit", params={"layer": "water", "limit": 10}, timeout=45)
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data["posts"], list)
    for p in data["posts"]:
        assert p["matched_keyword"] in WATER_KW, f"keyword {p['matched_keyword']!r} not in water set"


def test_reddit_default(session):
    r = session.get(f"{API}/reddit", params={"limit": 5}, timeout=45)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "posts" in data
    assert isinstance(data["posts"], list)
