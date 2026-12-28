/**
 * Initializes the Leaflet mini-map on Fort detail pages using data attributes
 * and safe DOM text nodes (no inline script or HTML string interpolation).
 */
let _activeFortMap = null;

function initFortMiniMap() {
  const el = document.getElementById('fort-mini-map');
  if (!el || typeof window.L === 'undefined') return;

  if (_activeFortMap) {
    try {
      _activeFortMap.remove();
    } catch (_) {}
    _activeFortMap = null;
  }

  const lat = Number.parseFloat(el.dataset.lat || '');
  const lng = Number.parseFloat(el.dataset.lng || '');
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;

  const fortName = el.dataset.name || 'Fort';
  const map = window.L.map(el, { zoomControl: true }).setView([lat, lng], 10);
  _activeFortMap = map;
  window.L.tileLayer('/tiles/voyager/{z}/{x}/{y}.png?v=2', {
    attribution: '&copy; OpenStreetMap &copy; CARTO',
    maxZoom: 18,
  }).addTo(map);

  const popupLabel = document.createElement('strong');
  popupLabel.textContent = fortName;

  window.L.circleMarker([lat, lng], {
    radius: 8,
    color: '#1b1610',
    fillColor: '#c59220',
    fillOpacity: 0.94,
    weight: 2,
  })
    .addTo(map)
    .bindPopup(popupLabel)
    .openPopup();
}

document.addEventListener('DOMContentLoaded', initFortMiniMap);
document.addEventListener('ma:content-swapped', initFortMiniMap);
