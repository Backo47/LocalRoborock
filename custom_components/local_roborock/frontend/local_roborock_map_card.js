// LocalRoborock S6 - Native Authenticated Lovelace Map Card
(function () {
  class LocalRoborockMapCard extends HTMLElement {
    constructor() {
      super();
      this._config = null;
      this._hass = null;
      this._loadedEntityId = null;
      this._loading = false;
      this._iframe = null;
      this._messageHandler = null;
      this.attachShadow({ mode: "open" });
    }

    static getStubConfig(hass) {
      if (hass && hass.states) {
        const match = Object.values(hass.states).find(
          (s) =>
            s &&
            typeof s.entity_id === "string" &&
            s.entity_id.startsWith("vacuum.") &&
            s.attributes &&
            s.attributes.local_roborock_entry_id
        );
        if (match) {
          return { entity: match.entity_id };
        }
      }
      return { entity: "vacuum.roborock_s6" };
    }

    setConfig(config) {
      if (!config || !config.entity) {
        throw new Error("You must define a 'entity' (e.g. vacuum.roborock_s6).");
      }
      this._config = {
        height: "520px",
        ...config,
      };
      this._loadedEntityId = null;
      this._renderShell();
      if (this._hass) {
        this._loadMapIfNeeded();
        this._updateHeaderState();
      }
    }

    getCardSize() {
      return 8;
    }

    connectedCallback() {
      if (!this._messageHandler) {
        this._messageHandler = (evt) => {
          if (!this._iframe || !evt || evt.source !== this._iframe.contentWindow) {
            return;
          }
          if (evt.data === "local_roborock_reload_modal") {
            this._loadedEntityId = null;
            this._loadMapIfNeeded(true);
          } else if (
            evt.data &&
            typeof evt.data === "object" &&
            evt.data.type === "local_roborock_open_native_more_info"
          ) {
            const targetId = evt.data.entityId || (this._config && this._config.entity);
            if (typeof window.__localRoborockOpenNativeMoreInfo === "function") {
              window.__localRoborockOpenNativeMoreInfo(targetId);
            }
          } else if (evt.data === "local_roborock_close_modal") {
            // Card remains embedded on dashboard; ignore close requests.
          }
        };
        window.addEventListener("message", this._messageHandler);
      }
    }

    disconnectedCallback() {
      if (this._messageHandler) {
        window.removeEventListener("message", this._messageHandler);
        this._messageHandler = null;
      }
    }

    set hass(hass) {
      this._hass = hass;
      if (!this._config) return;
      if (!this.shadowRoot.innerHTML) {
        this._renderShell();
      }
      this._updateHeaderState();
      this._loadMapIfNeeded();
    }

    _renderShell() {
      const height = (this._config && this._config.height) || "520px";
      const title = (this._config && this._config.title) || "Roborock S6";
      this.shadowRoot.innerHTML = `
        <style>
          ha-card {
            overflow: hidden;
            background: #0f172a;
            color: #f8fafc;
            border: 1px solid rgba(255, 255, 255, 0.1);
          }
          .card-bar {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            padding: 10px 14px;
            background: rgba(30, 41, 59, 0.92);
            border-bottom: 1px solid rgba(255, 255, 255, 0.08);
          }
          .card-meta {
            display: flex;
            align-items: center;
            gap: 8px;
            min-width: 0;
          }
          .card-title {
            font-weight: 700;
            font-size: 0.95rem;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
          }
          .status-pill {
            font-size: 0.74rem;
            font-weight: 600;
            color: #38bdf8;
            background: rgba(56, 189, 248, 0.12);
            border: 1px solid rgba(56, 189, 248, 0.28);
            border-radius: 999px;
            padding: 2px 8px;
            white-space: nowrap;
          }
          .card-actions {
            display: flex;
            align-items: center;
            gap: 6px;
          }
          .act-btn {
            background: rgba(15, 23, 42, 0.8);
            color: #f8fafc;
            border: 1px solid rgba(255, 255, 255, 0.14);
            border-radius: 8px;
            padding: 5px 8px;
            font-size: 0.78rem;
            font-weight: 600;
            cursor: pointer;
          }
          .act-btn:hover {
            border-color: #38bdf8;
            color: #38bdf8;
          }
          .map-frame {
            display: block;
            width: 100%;
            height: ${height};
            border: none;
            background: #0f172a;
          }
        </style>
        <ha-card>
          <div class="card-bar">
            <div class="card-meta">
              <span class="card-title" id="lr-card-title"></span>
              <span class="status-pill" id="lr-card-status">—</span>
            </div>
            <div class="card-actions">
              <button class="act-btn" id="lr-btn-start" title="Start / Pause">▶</button>
              <button class="act-btn" id="lr-btn-dock" title="Return to Dock">🔌</button>
              <button class="act-btn" id="lr-btn-reload" title="Reload Map">🔄</button>
              <button class="act-btn" id="lr-btn-full" title="Fullscreen">⛶</button>
            </div>
          </div>
          <iframe class="map-frame" id="lr-card-frame"></iframe>
        </ha-card>
      `;

      this.shadowRoot.getElementById("lr-card-title").textContent = title;
      this._iframe = this.shadowRoot.getElementById("lr-card-frame");

      this.shadowRoot.getElementById("lr-btn-start").onclick = () => {
        if (!this._hass || !this._config) return;
        const st = this._hass.states && this._hass.states[this._config.entity];
        const isCleaning = st && st.state === "cleaning";
        this._hass.callService("vacuum", isCleaning ? "pause" : "start", {
          entity_id: this._config.entity,
        });
      };

      this.shadowRoot.getElementById("lr-btn-dock").onclick = () => {
        if (!this._hass || !this._config) return;
        this._hass.callService("vacuum", "return_to_base", {
          entity_id: this._config.entity,
        });
      };

      this.shadowRoot.getElementById("lr-btn-reload").onclick = () => {
        this._loadedEntityId = null;
        this._loadMapIfNeeded(true);
      };

      this.shadowRoot.getElementById("lr-btn-full").onclick = () => {
        if (!this._config) return;
        if (typeof window.__localRoborockOpenModal === "function") {
          window.__localRoborockOpenModal(this._config.entity);
        }
      };
    }

    _updateHeaderState() {
      if (!this._hass || !this._config || !this.shadowRoot) return;
      const st = this._hass.states && this._hass.states[this._config.entity];
      if (!st) return;
      const titleEl = this.shadowRoot.getElementById("lr-card-title");
      const statusEl = this.shadowRoot.getElementById("lr-card-status");
      const startBtn = this.shadowRoot.getElementById("lr-btn-start");
      const attrs = st.attributes || {};
      if (titleEl && !this._config.title && attrs.friendly_name) {
        titleEl.textContent = attrs.friendly_name;
      }
      if (statusEl) {
        const bat = attrs.battery_level !== undefined ? ` · ${attrs.battery_level}%` : "";
        statusEl.textContent = `${attrs.roborock_state || st.state}${bat}`;
      }
      if (startBtn) {
        startBtn.textContent = st.state === "cleaning" ? "⏸" : "▶";
      }
    }

    async _loadMapIfNeeded(force = false) {
      if (!this._hass || !this._config || !this._iframe) return;
      const entityId = this._config.entity;
      if (!force && (this._loading || this._loadedEntityId === entityId)) {
        return;
      }
      this._loading = true;
      const url = `/api/local_roborock/map?entity_id=${encodeURIComponent(entityId)}&t=${Date.now()}`;
      try {
        let resp;
        if (typeof this._hass.fetchWithAuth === "function") {
          resp = await this._hass.fetchWithAuth(url, { cache: "no-store" });
        } else {
          const token =
            this._hass.auth && this._hass.auth.data && this._hass.auth.data.access_token;
          const headers = token ? { Authorization: `Bearer ${token}` } : {};
          resp = await fetch(url, { headers: headers, cache: "no-store" });
        }
        if (!resp.ok) {
          throw new Error(`HTTP ${resp.status}`);
        }
        const html = await resp.text();
        this._iframe.srcdoc = html;
        this._loadedEntityId = entityId;
      } catch (err) {
        const msg = err && err.message ? err.message : String(err);
        this._iframe.srcdoc =
          `<!DOCTYPE html><html><body style="margin:0;background:#0f172a;color:#fca5a5;` +
          `display:flex;align-items:center;justify-content:center;height:100vh;` +
          `font-family:system-ui,sans-serif;font-size:14px;">Nelze načíst mapu (${msg})</body></html>`;
      } finally {
        this._loading = false;
      }
    }
  }

  if (!customElements.get("local-roborock-map-card")) {
    customElements.define("local-roborock-map-card", LocalRoborockMapCard);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === "local-roborock-map-card")) {
    window.customCards.push({
      type: "local-roborock-map-card",
      name: "Local Roborock S6 Map Card",
      description: "Interactive fullscreen-style floor map, zone cleaning, and editor for Local Roborock S6.",
      preview: false,
    });
  }
})();
