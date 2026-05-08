import { useEffect, useState, useRef, useMemo, useCallback } from "react";
import "@/App.css";
import axios from "axios";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  MapContainer,
  TileLayer,
  Polyline,
  Marker,
  Popup,
  CircleMarker,
  useMap,
  useMapEvents,
} from "react-leaflet";
import {
  MapPin,
  Navigation,
  Route as RouteIcon,
  Waves,
  Construction,
  Loader2,
  X,
  ExternalLink,
  MessageSquare,
  TrendingUp,
  Crosshair,
  Sun,
  Moon,
  Share2,
} from "lucide-react";
import { Toaster, toast } from "sonner";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "http://localhost:8001";
const API = `${BACKEND_URL.replace(/\/$/, "")}/api`;

const BORDER_CENTER = [29.9, 71.7]; // Pakistan-side border corridor
const BORDER_ZOOM = 7;

// ---------- Custom Pin Icons (DivIcon) ----------
const makeDivIcon = (color, label) =>
  L.divIcon({
    className: "border-pin",
    html: `<div style="
      width:28px;height:28px;border-radius:50%;
      background:${color};color:#000;font-weight:900;
      display:flex;align-items:center;justify-content:center;
      border:2px solid #000;box-shadow:0 0 0 2px ${color};
      font-family:'IBM Plex Mono',monospace;font-size:13px;
    ">${label}</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });

const ICONS = {
  start: makeDivIcon("#34C759", "S"),
  middle: makeDivIcon("#FFD60A", "M"),
  end: makeDivIcon("#FF3B30", "E"),
};

const bridgeIcon = (cond) => {
  const color =
    cond === "broken" || cond === "destroyed"
      ? "#EF4444"
      : cond === "construction"
      ? "#F59E0B"
      : "#FF9F0A";
  return L.divIcon({
    className: "bridge-icon",
    html: `<div style="
      width:14px;height:14px;transform:rotate(45deg);
      background:${color};border:2px solid #0A0A0A;
      box-shadow:0 0 6px ${color};
    "></div>`,
    iconSize: [14, 14],
    iconAnchor: [7, 7],
  });
};

const headworkIcon = L.divIcon({
  className: "hw-icon",
  html: `<div style="
    width:16px;height:16px;border-radius:2px;
    background:#22D3EE;border:2px solid #0A0A0A;
    box-shadow:0 0 8px #22D3EE;
  "></div>`,
  iconSize: [16, 16],
  iconAnchor: [8, 8],
});

// ---------- Map click & cursor capture ----------
function MapInteractions({ onClickPoint, onMouseMove, onMoveEnd, onZoom }) {
  const map = useMapEvents({
    click(e) {
      onClickPoint([e.latlng.lat, e.latlng.lng]);
    },
    mousemove(e) {
      onMouseMove([e.latlng.lat, e.latlng.lng]);
    },
    moveend() {
      const b = map.getBounds();
      onMoveEnd({
        south: b.getSouth(),
        west: b.getWest(),
        north: b.getNorth(),
        east: b.getEast(),
      });
    },
    zoomend() {
      onZoom(map.getZoom());
    },
  });
  return null;
}

function FlyTo({ target }) {
  const map = useMap();
  useEffect(() => {
    if (target) map.flyTo(target, Math.max(map.getZoom(), 11), { duration: 1.2 });
  }, [target, map]);
  return null;
}

// ---------- Sidebar pieces ----------
const fmt = (n, d = 4) => (typeof n === "number" ? n.toFixed(d) : "—");

function LayerToggle({ value, onChange }) {
  return (
    <div className="grid grid-cols-2 p-1 bg-[#141414] border border-zinc-800">
      <button
        data-testid="map-layer-toggle-roads"
        onClick={() => onChange("roads")}
        className={`flex items-center justify-center gap-2 px-3 py-2.5 text-xs uppercase tracking-[0.2em] font-bold transition-colors ${
          value === "roads"
            ? "bg-zinc-800 text-white"
            : "text-zinc-500 hover:text-zinc-200"
        }`}
      >
        <RouteIcon size={14} /> Roads
      </button>
      <button
        data-testid="map-layer-toggle-water"
        onClick={() => onChange("water")}
        className={`flex items-center justify-center gap-2 px-3 py-2.5 text-xs uppercase tracking-[0.2em] font-bold transition-colors ${
          value === "water"
            ? "bg-zinc-800 text-white"
            : "text-zinc-500 hover:text-zinc-200"
        }`}
      >
        <Waves size={14} /> Rivers · Bridges
      </button>
    </div>
  );
}

function PinInput({ label, point, color, onClear, testId }) {
  return (
    <div className="flex items-center gap-3 bg-[#0A0A0A] border border-zinc-800 px-3 h-12">
      <div
        className="w-3 h-3 rounded-full flex-shrink-0"
        style={{ background: color, boxShadow: `0 0 0 2px ${color}40` }}
      />
      <div className="flex-1 min-w-0">
        <div className="text-[10px] uppercase tracking-[0.2em] font-bold text-zinc-500">
          {label}
        </div>
        <div
          data-testid={testId}
          className="font-mono text-xs text-zinc-200 truncate"
        >
          {point ? `${fmt(point[0])}, ${fmt(point[1])}` : "Click on map…"}
        </div>
      </div>
      {point && (
        <button
          onClick={onClear}
          className="text-zinc-500 hover:text-white"
          aria-label="clear pin"
        >
          <X size={14} />
        </button>
      )}
    </div>
  );
}

function RouteCard({ r, active, onSelect, trafficSource }) {
  const trafficLabel = trafficSource === "google_live" ? "Live Traffic" : "Est. + Buffer";
  return (
    <div
      data-testid="route-result-card"
      onClick={onSelect}
      className={`border p-4 bg-[#141414] cursor-pointer relative overflow-hidden group transition-colors ${
        active ? "border-[#FF3B30]" : "border-zinc-800 hover:border-zinc-600"
      }`}
    >
      <div className="flex items-center justify-between">
        <div className="text-xs uppercase tracking-[0.2em] font-bold text-zinc-300 truncate pr-2">
          {r.label}
        </div>
        {active && (
          <div className="text-[10px] uppercase tracking-[0.2em] text-[#FF3B30] font-bold flex-shrink-0">
            ● Selected
          </div>
        )}
      </div>
      <div className="grid grid-cols-3 gap-3 mt-4 pt-4 border-t border-zinc-800/60">
        <div>
          <div className="text-[10px] uppercase tracking-[0.18em] text-zinc-500 font-bold">
            Distance
          </div>
          <div className="font-mono text-base text-white mt-1">{r.distance_km} km</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-[0.18em] text-zinc-500 font-bold">
            Free flow
          </div>
          <div className="font-mono text-base text-white mt-1">{r.duration_min} min</div>
        </div>
        <div>
          <div
            className="text-[10px] uppercase tracking-[0.18em] text-zinc-500 font-bold truncate"
            title={trafficLabel}
          >
            {trafficLabel}
          </div>
          <div className="font-mono text-base text-amber-300 mt-1">
            {r.duration_with_traffic_min} min
          </div>
        </div>
      </div>
    </div>
  );
}

function FeaturePanel({ feature, onClose }) {
  if (!feature) return null;
  const t = feature.tags || {};
  const cond =
    t["bridge:condition"] ||
    (t["construction"] ? "construction" : null) ||
    (t["disused"] === "yes" ? "broken" : null) ||
    "operational";
  const condStyles = {
    operational: "text-emerald-400 bg-emerald-400/10 border-emerald-400/20",
    construction: "text-amber-400 bg-amber-400/10 border-amber-400/20",
    broken: "text-red-400 bg-red-400/10 border-red-400/20",
  };
  const lat = feature.lat ?? feature.coords?.[0]?.[0];
  const lng = feature.lng ?? feature.coords?.[0]?.[1];
  return (
    <div
      data-testid="bridge-detail-panel"
      className="border border-zinc-800 bg-[#141414] p-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[10px] uppercase tracking-[0.2em] text-zinc-500 font-bold">
            {feature.kind}
          </div>
          <div className="text-base font-bold text-white mt-1">
            {feature.name || "Unnamed"}
          </div>
        </div>
        <button onClick={onClose} className="text-zinc-500 hover:text-white">
          <X size={16} />
        </button>
      </div>
      <div className="grid grid-cols-2 gap-3 mt-4 pt-3 border-t border-zinc-800/60">
        <div>
          <div className="text-[10px] uppercase tracking-[0.18em] text-zinc-500 font-bold">
            Latitude
          </div>
          <div className="font-mono text-xs text-zinc-200 mt-1">{fmt(lat, 5)}</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-[0.18em] text-zinc-500 font-bold">
            Longitude
          </div>
          <div className="font-mono text-xs text-zinc-200 mt-1">{fmt(lng, 5)}</div>
        </div>
      </div>
      {feature.kind === "bridge" && (
        <div className="mt-3">
          <span
            className={`inline-block border px-2 py-1 text-[10px] uppercase tracking-[0.2em] font-bold ${
              condStyles[cond] || condStyles.operational
            }`}
          >
            {cond}
          </span>
        </div>
      )}
      {Object.keys(t).length > 0 && (
        <div className="mt-4 pt-3 border-t border-zinc-800/60 max-h-40 overflow-y-auto">
          {Object.entries(t)
            .slice(0, 14)
            .map(([k, v]) => (
              <div
                key={k}
                className="flex justify-between text-[11px] font-mono text-zinc-400 py-0.5 gap-3"
              >
                <span className="text-zinc-500">{k}</span>
                <span className="truncate text-zinc-300">{String(v)}</span>
              </div>
            ))}
        </div>
      )}
    </div>
  );
}

function RedditFeed({ posts, loading }) {
  return (
    <div data-testid="reddit-feed-container" className="flex flex-col gap-3">
      {loading && (
        <div className="text-zinc-500 text-xs flex items-center gap-2 font-mono">
          <Loader2 className="animate-spin" size={14} /> fetching reddit…
        </div>
      )}
      {!loading && posts.length === 0 && (
        <div className="text-zinc-600 text-xs font-mono">No posts.</div>
      )}
      {posts.map((p) => (
        <a
          key={p.id}
          href={p.permalink}
          target="_blank"
          rel="noreferrer"
          className="p-3 border border-zinc-800 bg-[#141414] hover:bg-zinc-900 hover:border-zinc-600 transition-colors block"
        >
          <div className="flex items-center gap-2 text-[10px] text-zinc-500 mb-1.5 font-mono">
            <span className="text-zinc-300">{p.subreddit}</span>
            <span>·</span>
            <span>{p.author}</span>
            {p.matched_keyword && (
              <>
                <span>·</span>
                <span className="text-amber-400 uppercase tracking-[0.15em] font-bold">
                  {p.matched_keyword}
                </span>
              </>
            )}
            <ExternalLink size={10} className="ml-auto text-zinc-600" />
          </div>
          <div className="text-sm text-zinc-100 leading-snug line-clamp-3">
            {p.title}
          </div>
        </a>
      ))}
    </div>
  );
}

// Parse initial state from URL hash (for shareable deep links)
function parseHash() {
  try {
    const hash = window.location.hash.replace(/^#/, "");
    const params = new URLSearchParams(hash);
    const parsePt = (s) => {
      if (!s) return null;
      const [a, b] = s.split(",").map(Number);
      return Number.isFinite(a) && Number.isFinite(b) ? [a, b] : null;
    };
    return {
      layer: ["roads", "water"].includes(params.get("l")) ? params.get("l") : "roads",
      start: parsePt(params.get("s")),
      middle: parsePt(params.get("m")),
      end: parsePt(params.get("e")),
    };
  } catch {
    return { layer: "roads", start: null, middle: null, end: null };
  }
}

// ---------- Main App ----------
function App() {
  const initial = parseHash();
  const [layer, setLayer] = useState(initial.layer);
  const [features, setFeatures] = useState([]);
  const [loadingFeatures, setLoadingFeatures] = useState(false);
  const [redditPosts, setRedditPosts] = useState([]);
  const [redditLoading, setRedditLoading] = useState(false);

  const [start, setStart] = useState(initial.start);
  const [middle, setMiddle] = useState(initial.middle);
  const [end, setEnd] = useState(initial.end);
  const [pinMode, setPinMode] = useState("start"); // start | middle | end
  const [routes, setRoutes] = useState([]);
  const [activeRouteId, setActiveRouteId] = useState(null);
  const [routing, setRouting] = useState(false);

  const [hoverPos, setHoverPos] = useState(null);
  const [selectedFeature, setSelectedFeature] = useState(null);
  const [flyTarget, setFlyTarget] = useState(null);
  // Initial bbox = Pakistan-side border corridor, spanning Sindh to Kashmir
  const [bbox, setBbox] = useState({
    south: 24.0,
    west: 66.4,
    north: 36.5,
    east: 76.4,
  });
  const [trafficSource, setTrafficSource] = useState(null);
  const [region, setRegion] = useState("");
  const [theme, setTheme] = useState("dark"); // dark | light
  const [zoom, setZoom] = useState(BORDER_ZOOM);
  const [bridgeFilter, setBridgeFilter] = useState("all"); // all | operational | construction | broken
  const [crossings, setCrossings] = useState([]);
  const debounceRef = useRef(null);

  const fetchFeatures = useCallback(async () => {
    setLoadingFeatures(true);
    try {
      const params = { layer, limit: 500 };
      if (bbox) {
        params.south = bbox.south;
        params.west = bbox.west;
        params.north = bbox.north;
        params.east = bbox.east;
      }
      const { data } = await axios.get(`${API}/infrastructure`, { params });
      setFeatures(data.features || []);
      toast.success(`Loaded ${data.features?.length || 0} ${layer} features`);
    } catch (e) {
      toast.error(`Could not load ${layer} data`);
      setFeatures([]);
    } finally {
      setLoadingFeatures(false);
    }
  }, [layer, bbox]);

  const fetchReddit = useCallback(async ({ regionName, lat, lng } = {}) => {
    setRedditLoading(true);
    try {
      const params = { layer, limit: 15 };
      if (typeof lat === "number" && typeof lng === "number") {
        params.lat = lat;
        params.lng = lng;
      } else {
        params.region = regionName || "";
      }
      const { data } = await axios.get(`${API}/reddit`, { params });
      setRedditPosts(data.posts || []);
    } catch (e) {
      toast.error("Reddit feed unavailable");
      setRedditPosts([]);
    } finally {
      setRedditLoading(false);
    }
  }, [layer]);

  const BORDER_REGION_SCOPE = "Pakistan border corridor";

  // Reverse-geocode the map center, then fetch reddit for that area
  const refreshAreaAndFeed = useCallback(async (b) => {
    try {
      const lat = (b.south + b.north) / 2;
      const lng = (b.west + b.east) / 2;
      setRegion("");
      // Use coordinate-based reddit query for faster, locality-aware results
      fetchReddit({ lat, lng });
    } catch (e) {
      setRegion(BORDER_REGION_SCOPE);
      fetchReddit({ regionName: BORDER_REGION_SCOPE });
    }
  }, [fetchReddit]);

  useEffect(() => {
    // initial geocode + reddit fetch using initial bbox
    refreshAreaAndFeed(bbox);
    // load border crossings once
    axios.get(`${API}/border-crossings`).then((r) => setCrossings(r.data.crossings || [])).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Sync pins to URL hash for shareable links
  useEffect(() => {
    const params = new URLSearchParams();
    params.set("l", layer);
    if (start) params.set("s", `${start[0].toFixed(5)},${start[1].toFixed(5)}`);
    if (middle) params.set("m", `${middle[0].toFixed(5)},${middle[1].toFixed(5)}`);
    if (end) params.set("e", `${end[0].toFixed(5)},${end[1].toFixed(5)}`);
    const newHash = params.toString();
    if (window.location.hash.replace(/^#/, "") !== newHash) {
      window.history.replaceState(null, "", `#${newHash}`);
    }
  }, [layer, start, middle, end]);

  // When layer toggles: clear features, routes, and pins immediately, then refetch
  useEffect(() => {
    setFeatures([]);
    setSelectedFeature(null);
    setRoutes([]);
    setActiveRouteId(null);
    setStart(null);
    setMiddle(null);
    setEnd(null);
    setPinMode("start");
    fetchFeatures();
    fetchReddit(region || BORDER_REGION_SCOPE);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layer]);

  const handleMapClick = (latlng) => {
    if (pinMode === "start") {
      setStart(latlng);
      setPinMode("end");
    } else if (pinMode === "middle") {
      setMiddle(latlng);
    } else {
      setEnd(latlng);
    }
    setFlyTarget(latlng);
    // Fetch nearby Reddit posts for the clicked point
    try {
      fetchReddit({ lat: latlng[0], lng: latlng[1] });
    } catch (e) {
      // swallow
    }
  };

  const calculateRoute = async () => {
    if (!start || !end) {
      toast.error("Pick a Start and End pin first");
      return;
    }
    setRouting(true);
    setRoutes([]);
    try {
      const { data } = await axios.post(`${API}/route`, {
        start: { lat: start[0], lng: start[1] },
        end: { lat: end[0], lng: end[1] },
        middle: middle ? { lat: middle[0], lng: middle[1] } : null,
      });
      setRoutes(data.routes || []);
      setActiveRouteId(data.routes?.[0]?.id || null);
      setTrafficSource(data.traffic_source || null);
      const note = data.traffic_source === "google_live" ? "live traffic" : "estimated, no live traffic";
      toast.success(`${data.count} route(s) computed (${note})`);
    } catch (e) {
      toast.error("Routing failed: " + (e?.response?.data?.detail || e.message));
    } finally {
      setRouting(false);
    }
  };

  const clearAll = () => {
    setStart(null);
    setMiddle(null);
    setEnd(null);
    setRoutes([]);
    setActiveRouteId(null);
    setPinMode("start");
  };

  const styleFor = (kind) => {
    if (layer === "roads") {
      // Thin, hierarchical road styling — heavier for arterials, hairline for local
      const weights = {
        motorway: 2.4,
        trunk: 2.0,
        primary: 1.6,
        secondary: 1.1,
        tertiary: 0.7,
      };
      const opacities = {
        motorway: 0.95,
        trunk: 0.9,
        primary: 0.8,
        secondary: 0.55,
        tertiary: 0.35,
      };
      return {
        color: "#FF3B30",
        weight: weights[kind] || 0.6,
        opacity: opacities[kind] || 0.3,
      };
    }
    if (kind === "river") return { color: "#007AFF", weight: 2.5, opacity: 0.85 };
    if (kind === "canal") return { color: "#22D3EE", weight: 1.8, opacity: 0.75, dashArray: "4 4" };
    if (kind === "headwork") return { color: "#22D3EE", weight: 2.5, opacity: 0.9 };
    return { color: "#94A3B8", weight: 1.2, opacity: 0.5 };
  };

  const lines = useMemo(() => {
    const all = features.filter((f) => f.type === "line");
    if (layer !== "roads") return all;
    // At low zoom, only show arterials (motorway / trunk / primary)
    if (zoom <= 9) return all.filter((f) => ["motorway", "trunk", "primary"].includes(f.kind));
    if (zoom <= 11) return all.filter((f) => ["motorway", "trunk", "primary", "secondary"].includes(f.kind));
    return all;
  }, [features, layer, zoom]);

  const points = useMemo(() => {
    const all = features.filter((f) => f.type === "point");
    // Bridge condition filter (water layer only)
    if (layer !== "water" || bridgeFilter === "all") {
      return all;
    }
    return all.filter((f) => {
      if (f.kind !== "bridge") return true; // headworks always shown
      const cond = (f.tags && (f.tags["bridge:condition"] || f.tags["construction"])) || "";
      if (bridgeFilter === "broken") return cond === "broken" || cond === "destroyed";
      if (bridgeFilter === "construction") return !!f.tags?.construction || cond === "construction";
      if (bridgeFilter === "operational") return !cond || cond === "operational";
      return true;
    });
  }, [features, layer, bridgeFilter]);

  const isDark = theme === "dark";
  const cls = {
    appBg: isDark ? "bg-[#0A0A0A] text-white" : "bg-[#F8FAFC] text-zinc-900",
    sidebarBg: isDark ? "bg-[#0A0A0A] border-zinc-800" : "bg-white border-zinc-200",
    cardBg: isDark ? "bg-[#141414] border-zinc-800" : "bg-white border-zinc-200",
    cardBgInput: isDark ? "bg-[#0A0A0A] border-zinc-800" : "bg-zinc-50 border-zinc-200",
    textMuted: isDark ? "text-zinc-500" : "text-zinc-500",
    textBody: isDark ? "text-zinc-200" : "text-zinc-800",
    overlay: isDark
      ? "bg-black/85 backdrop-blur-md border-zinc-700 text-white"
      : "bg-white/90 backdrop-blur-md border-zinc-300 text-zinc-900",
    btnPrimary: isDark
      ? "bg-white text-black hover:bg-zinc-200 disabled:bg-zinc-700 disabled:text-zinc-500"
      : "bg-zinc-900 text-white hover:bg-zinc-700 disabled:bg-zinc-300 disabled:text-zinc-500",
    btnGhost: isDark
      ? "border-zinc-800 text-zinc-400 hover:text-white hover:border-zinc-600"
      : "border-zinc-300 text-zinc-600 hover:text-zinc-900 hover:border-zinc-500",
    toggleBg: isDark ? "bg-[#141414] border-zinc-800" : "bg-zinc-100 border-zinc-200",
    toggleActive: isDark ? "bg-zinc-800 text-white" : "bg-zinc-900 text-white",
    toggleInactive: isDark ? "text-zinc-500 hover:text-zinc-200" : "text-zinc-500 hover:text-zinc-900",
  };

  return (
    <div data-theme={theme} className={`h-screen w-full flex overflow-hidden ${cls.appBg}`}>
      <Toaster theme={theme} position="top-right" />

      {/* Sidebar */}
      <aside className="w-[420px] h-full flex-shrink-0 bg-[#0A0A0A] border-r border-zinc-800 flex flex-col z-10">
        {/* Header */}
        <div className="p-5 border-b border-zinc-800">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 bg-[#FF3B30] flex items-center justify-center">
              <Crosshair size={16} className="text-black" />
            </div>
            <div className="flex-1">
              <h1
                className="text-[15px] font-black tracking-tight leading-none"
                style={{ fontFamily: "Chivo, sans-serif" }}
              >
                BORDER · INFRA · MAP
              </h1>
              <div className="text-[10px] uppercase tracking-[0.25em] text-zinc-500 mt-1 font-mono">
                Pakistan ⇄ India · Live OSM
              </div>
            </div>
            <button
              data-testid="theme-toggle"
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              className="w-8 h-8 flex items-center justify-center border border-zinc-800 text-zinc-300 hover:text-white hover:border-zinc-500 transition-colors"
              aria-label="Toggle theme"
              title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
            </button>
          </div>
        </div>

        {/* Layer toggle */}
        <div className="p-4 border-b border-zinc-800">
          <LayerToggle value={layer} onChange={setLayer} />
          {loadingFeatures && (
            <div className="mt-3 flex items-center gap-2 text-[11px] text-zinc-500 font-mono">
              <Loader2 className="animate-spin" size={12} /> querying overpass…
            </div>
          )}
          {!loadingFeatures && (
            <div className="mt-3 flex items-center justify-between text-[11px] font-mono">
              <span className="text-zinc-500">
                {features.length} features loaded
              </span>
              <button
                data-testid="refresh-features-button"
                onClick={fetchFeatures}
                className="text-zinc-300 hover:text-white underline underline-offset-2"
              >
                refresh
              </button>
            </div>
          )}

          {/* Bridge condition filter — only on water layer */}
          {layer === "water" && (
            <div className="mt-3">
              <div className="text-[10px] uppercase tracking-[0.2em] font-bold text-zinc-500 mb-1.5">
                Bridge Condition
              </div>
              <div className="grid grid-cols-4 gap-1 p-1 bg-[#141414] border border-zinc-800">
                {[
                  ["all", "All", "#A1A1AA"],
                  ["operational", "OK", "#34C759"],
                  ["construction", "Const.", "#F59E0B"],
                  ["broken", "Broken", "#EF4444"],
                ].map(([k, label, c]) => (
                  <button
                    key={k}
                    data-testid={`bridge-filter-${k}`}
                    onClick={() => setBridgeFilter(k)}
                    className={`text-[10px] uppercase tracking-[0.15em] font-bold py-1.5 transition-colors ${
                      bridgeFilter === k ? "bg-zinc-800 text-white" : "text-zinc-500 hover:text-zinc-200"
                    }`}
                    style={bridgeFilter === k ? { borderBottom: `2px solid ${c}` } : {}}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Tabs: Plan / Feed */}
        <div className="flex-1 flex flex-col overflow-hidden">
          <div className="flex border-b border-zinc-800">
            <SidebarTab label="ROUTE PLAN" active />
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-5">
            {/* Pin mode selector */}
            <div>
              <div className="text-[10px] uppercase tracking-[0.2em] font-bold text-zinc-500 mb-2">
                Set Next Pin
              </div>
              <div className="grid grid-cols-3 gap-1 p-1 bg-[#141414] border border-zinc-800">
                {[
                  ["start", "Start", "#34C759"],
                  ["middle", "Middle", "#FFD60A"],
                  ["end", "End", "#FF3B30"],
                ].map(([k, l, c]) => (
                  <button
                    key={k}
                    data-testid={`pin-mode-${k}`}
                    onClick={() => setPinMode(k)}
                    className={`text-[10px] uppercase tracking-[0.18em] font-bold py-2 transition-colors ${
                      pinMode === k
                        ? "bg-zinc-800 text-white"
                        : "text-zinc-500 hover:text-zinc-200"
                    }`}
                    style={pinMode === k ? { borderBottom: `2px solid ${c}` } : {}}
                  >
                    {l}
                  </button>
                ))}
              </div>
            </div>

            {/* Pin coordinates */}
            <div className="flex flex-col gap-2.5">
              <PinInput
                label="Start"
                point={start}
                color="#34C759"
                onClear={() => setStart(null)}
                testId="route-start-input"
              />
              <PinInput
                label="Middle (optional)"
                point={middle}
                color="#FFD60A"
                onClear={() => setMiddle(null)}
                testId="route-middle-input"
              />
              <PinInput
                label="End"
                point={end}
                color="#FF3B30"
                onClear={() => setEnd(null)}
                testId="route-end-input"
              />
            </div>

            <div className="flex gap-2">
              <button
                data-testid="calculate-route-button"
                onClick={calculateRoute}
                disabled={!start || !end || routing}
                className="flex-1 bg-white text-black font-bold tracking-wider text-xs uppercase py-3 hover:bg-zinc-200 disabled:bg-zinc-700 disabled:text-zinc-500 disabled:cursor-not-allowed transition-colors flex items-center justify-center gap-2"
              >
                {routing ? (
                  <>
                    <Loader2 className="animate-spin" size={14} /> Computing…
                  </>
                ) : (
                  <>
                    <Navigation size={14} /> Calculate
                  </>
                )}
              </button>
              <button
                data-testid="share-route-button"
                onClick={() => {
                  const url = window.location.href;
                  if (navigator.clipboard) {
                    navigator.clipboard.writeText(url).then(
                      () => toast.success("Link copied — pins & layer encoded in URL"),
                      () => toast.error("Could not copy. URL: " + url)
                    );
                  } else {
                    toast.success("Share URL: " + url);
                  }
                }}
                disabled={!start && !end}
                className="px-3 border border-zinc-800 text-zinc-400 hover:text-white hover:border-zinc-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors text-xs uppercase tracking-wider flex items-center gap-1"
                title="Copy shareable link"
              >
                <Share2 size={13} />
              </button>
              <button
                data-testid="clear-pins-button"
                onClick={clearAll}
                className="px-4 border border-zinc-800 text-zinc-400 hover:text-white hover:border-zinc-600 transition-colors text-xs uppercase tracking-wider"
              >
                Clear
              </button>
            </div>

            {/* Routes results */}
            {routes.length > 0 && (
              <div>
                <div className="flex items-center justify-between mb-2">
                  <div className="text-[10px] uppercase tracking-[0.2em] font-bold text-zinc-500">
                    {middle ? "Routes via Middle" : "Available Routes"}
                  </div>
                  <div className="text-[9px] uppercase tracking-[0.18em] font-bold">
                    {trafficSource === "google_live" ? (
                      <span className="text-emerald-400">● Live Traffic</span>
                    ) : (
                      <span className="text-amber-400" title="Google Directions falls back to OSRM when billing isn't enabled">
                        ● Avg Estimate
                      </span>
                    )}
                  </div>
                </div>
                <div className="flex flex-col gap-2.5">
                  {routes.map((r) => (
                    <RouteCard
                      key={r.id}
                      r={r}
                      active={activeRouteId === r.id}
                      onSelect={() => setActiveRouteId(r.id)}
                      trafficSource={trafficSource}
                    />
                  ))}
                </div>
              </div>
            )}

            {/* Selected feature details */}
            {selectedFeature && (
              <FeaturePanel
                feature={selectedFeature}
                onClose={() => setSelectedFeature(null)}
              />
            )}

            {/* Reddit feed */}
            <div className="pt-2 border-t border-zinc-800">
              <div className="flex items-center justify-between mb-1">
                <div className="text-[10px] uppercase tracking-[0.2em] font-bold text-zinc-500">
                  Reddit · Live Updates
                </div>
                <button
                  data-testid="reddit-refresh-button"
                  onClick={() => fetchReddit(region || BORDER_REGION_SCOPE)}
                  className="text-[10px] uppercase tracking-[0.18em] text-zinc-300 hover:text-white"
                >
                  refresh
                </button>
              </div>
              <div className="text-[10px] font-mono text-zinc-500 mb-3">
                {region ? `area: ${region} · ` : ""}from r/pakistan, r/lahore, r/islamabad, r/karachi…
              </div>
              <RedditFeed posts={redditPosts} loading={redditLoading} />
            </div>
          </div>
        </div>
      </aside>

      {/* Map */}
      <main className="flex-grow h-full relative z-0">
        <MapContainer
          center={BORDER_CENTER}
          zoom={BORDER_ZOOM}
          minZoom={5}
          maxZoom={17}
          preferCanvas={true}
          style={{ height: "100%", width: "100%", background: theme === "dark" ? "#0A0A0A" : "#F8FAFC" }}
          zoomControl={false}
        >
          <TileLayer
            attribution='&copy; OpenStreetMap &copy; CARTO'
            url={
              theme === "dark"
                ? "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png"
                : "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png"
            }
            subdomains="abcd"
          />
          <MapInteractions
            onClickPoint={handleMapClick}
            onMouseMove={setHoverPos}
            onZoom={setZoom}
            onMoveEnd={(b) => {
              setBbox(b);
              if (debounceRef.current) clearTimeout(debounceRef.current);
              debounceRef.current = setTimeout(() => {
                refreshAreaAndFeed(b);
              }, 1200);
            }}
          />
          <FlyTo target={flyTarget} />

          {/* Infra lines */}
          {lines.map((f) => (
            <Polyline
              key={f.id}
              positions={f.coords}
              pathOptions={styleFor(f.kind)}
              eventHandlers={{ click: () => setSelectedFeature(f) }}
            >
              <Popup>
                <div style={{ minWidth: 180 }}>
                  <div style={{ fontWeight: 700 }}>{f.name}</div>
                  <div style={{ fontSize: 11, color: "#666" }}>{f.kind}</div>
                </div>
              </Popup>
            </Polyline>
          ))}

          {/* Infra points — CircleMarker (canvas-rendered, much faster than DOM markers) */}
          {points.map((f) => {
            const isHeadwork = f.kind === "headwork";
            const cond = (f.tags && (f.tags["bridge:condition"] || f.tags["construction"])) || "";
            const color = isHeadwork
              ? "#22D3EE"
              : cond === "broken" || cond === "destroyed"
              ? "#EF4444"
              : cond === "construction"
              ? "#F59E0B"
              : "#FF9F0A";
            return (
              <CircleMarker
                key={f.id}
                center={[f.lat, f.lng]}
                radius={isHeadwork ? 6 : 5}
                pathOptions={{
                  color: theme === "dark" ? "#0A0A0A" : "#FFFFFF",
                  weight: 1.5,
                  fillColor: color,
                  fillOpacity: 0.95,
                }}
                eventHandlers={{ click: () => setSelectedFeature(f) }}
              >
                <Popup>
                  <strong>{f.name}</strong>
                  <br />
                  {isHeadwork ? "Headwork" : "Bridge"}
                  <br />
                  <span style={{ fontFamily: "monospace", fontSize: 11 }}>
                    {fmt(f.lat)}, {fmt(f.lng)}
                  </span>
                </Popup>
              </CircleMarker>
            );
          })}

          {/* Custom pins */}
          {start && <Marker position={start} icon={ICONS.start} />}
          {middle && <Marker position={middle} icon={ICONS.middle} />}
          {end && <Marker position={end} icon={ICONS.end} />}

          {/* Border crossings — always visible across both layers */}
          {crossings.map((c) => (
            <CircleMarker
              key={`xing-${c.name}`}
              center={[c.lat, c.lng]}
              radius={7}
              pathOptions={{
                color: theme === "dark" ? "#FFFFFF" : "#0A0A0A",
                weight: 2,
                fillColor: "#A855F7",
                fillOpacity: 0.95,
              }}
            >
              <Popup>
                <strong>{c.name}</strong>
                <br />
                <span style={{ fontSize: 11, color: "#666", textTransform: "uppercase", letterSpacing: 1 }}>
                  {c.type} crossing
                </span>
                <br />
                <span style={{ fontFamily: "monospace", fontSize: 11 }}>
                  {fmt(c.lat)}, {fmt(c.lng)}
                </span>
                <div style={{ marginTop: 6, fontSize: 11 }}>{c.notes}</div>
              </Popup>
            </CircleMarker>
          ))}

          {/* Route polylines */}
          {routes.map((r) => (
            <Polyline
              key={r.id}
              positions={r.coords}
              pathOptions={{
                color: r.id === activeRouteId ? "#34C759" : "#A1A1AA",
                weight: r.id === activeRouteId ? 5 : 3,
                opacity: r.id === activeRouteId ? 0.95 : 0.5,
              }}
            />
          ))}
        </MapContainer>

        {/* Lat-long readout */}
        <div
          data-testid="lat-long-display"
          className="absolute bottom-4 right-4 bg-black/85 backdrop-blur-md border border-zinc-700 px-3 py-2 z-[1000]"
        >
          <div className="text-[10px] uppercase tracking-[0.2em] text-zinc-500 font-bold">
            Cursor
          </div>
          <div className="font-mono text-xs text-zinc-100 mt-0.5">
            {hoverPos ? `${fmt(hoverPos[0])}, ${fmt(hoverPos[1])}` : "—"}
          </div>
        </div>

        {/* Legend */}
        <div className="absolute top-4 right-4 bg-black/85 backdrop-blur-md border border-zinc-700 px-3 py-2 z-[1000] min-w-[180px]">
          <div className="text-[10px] uppercase tracking-[0.2em] text-zinc-500 font-bold mb-2">
            Legend · {layer}
          </div>
          <div className="flex flex-col gap-1.5 text-[11px] font-mono text-zinc-300">
            {layer === "roads" ? (
              <>
                <LegendRow color="#FF3B30" label="Road network" />
                <LegendRow color="#34C759" label="Start pin" shape="circle" />
                <LegendRow color="#FFD60A" label="Middle pin" shape="circle" />
                <LegendRow color="#FF3B30" label="End pin" shape="circle" />
                <LegendRow color="#A855F7" label="Border crossing" shape="circle" />
              </>
            ) : (
              <>
                <LegendRow color="#007AFF" label="River / stream" />
                <LegendRow color="#22D3EE" label="Canal" shape="dash" />
                <LegendRow color="#22D3EE" label="Headwork" shape="circle" />
                <LegendRow color="#FF9F0A" label="Bridge" shape="circle" />
                <LegendRow color="#EF4444" label="Bridge (broken)" shape="circle" />
                <LegendRow color="#F59E0B" label="Bridge (construction)" shape="circle" />
                <LegendRow color="#A855F7" label="Border crossing" shape="circle" />
              </>
            )}
          </div>
        </div>

        {/* Pin mode hint */}
        <div className="absolute top-4 left-4 bg-black/85 backdrop-blur-md border border-zinc-700 px-3 py-2 z-[1000]">
          <div className="text-[10px] uppercase tracking-[0.2em] text-zinc-500 font-bold">
            Click map to set
          </div>
          <div className="font-mono text-sm text-white mt-0.5 capitalize">
            {pinMode} pin
          </div>
        </div>
      </main>
    </div>
  );
}

function SidebarTab({ label, active }) {
  return (
    <div
      className={`px-4 py-3 text-[10px] uppercase tracking-[0.25em] font-bold ${
        active
          ? "text-white border-b-2 border-white"
          : "text-zinc-500"
      }`}
    >
      {label}
    </div>
  );
}

function LegendRow({ color, label, shape = "line" }) {
  const style =
    shape === "circle"
      ? { width: 10, height: 10, background: color, borderRadius: "50%" }
      : shape === "dash"
      ? { width: 14, height: 0, borderTop: `2px dashed ${color}` }
      : { width: 14, height: 2, background: color };
  return (
    <div className="flex items-center gap-2">
      <div style={style} />
      <span>{label}</span>
    </div>
  );
}

export default App;
