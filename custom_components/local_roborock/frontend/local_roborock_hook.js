// LocalRoborock S6 - Authenticated Frontend More-Info Interceptor Hook
(function () {
  if (window.__localRoborockHookInstalled) return;
  window.__localRoborockHookInstalled = true;

  const MODAL_ID = "local-roborock-fullscreen-modal";
  let bypassEntityId = null;

  function getHass() {
    const ha = document.querySelector("home-assistant");
    return (ha && ha.hass) || null;
  }

  function isLocalRoborockVacuum(entityId) {
    if (typeof entityId !== "string" || !entityId.startsWith("vacuum.")) {
      return false;
    }
    const hass = getHass();
    if (!hass) {
      return false;
    }
    const stateObj = hass.states && hass.states[entityId];
    if (
      stateObj &&
      stateObj.attributes &&
      stateObj.attributes.local_roborock_hook_enabled === false
    ) {
      return false;
    }
    const regEntry = hass.entities && hass.entities[entityId];
    if (regEntry && regEntry.platform) {
      return regEntry.platform === "local_roborock";
    }
    return Boolean(
      stateObj && stateObj.attributes && stateObj.attributes.local_roborock_entry_id
    );
  }

  function openNativeMoreInfoDialog(entityId) {
    if (!entityId) return;
    bypassEntityId = entityId;
    const ha = document.querySelector("home-assistant");
    if (ha) {
      ha.dispatchEvent(
        new CustomEvent("hass-more-info", {
          detail: { entityId: entityId },
          bubbles: true,
          composed: true,
        })
      );
    }
  }

  window.__localRoborockOpenNativeMoreInfo = openNativeMoreInfoDialog;

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function buildStatusHtml(bodyHtml) {
    return (
      "<!DOCTYPE html><html lang='cs'><head><meta charset='utf-8'>" +
      "<meta name='viewport' content='width=device-width,initial-scale=1'>" +
      "<style>html,body{height:100%;}body{margin:0;background:#0f172a;color:#f8fafc;" +
      "font-family:system-ui,-apple-system,sans-serif;display:flex;" +
      "align-items:center;justify-content:center;padding:24px;box-sizing:border-box;}" +
      ".card{background:rgba(30,41,59,0.9);border:1px solid rgba(148,163,184,0.2);" +
      "border-radius:16px;padding:24px;max-width:380px;text-align:center;}" +
      "button{margin-top:16px;padding:10px 18px;border-radius:10px;border:1px solid #38bdf8;" +
      "background:#0284c7;color:#fff;font-size:14px;font-weight:600;cursor:pointer;}</style>" +
      "</head><body><div class='card'>" +
      bodyHtml +
      "</div></body></html>"
    );
  }

  async function fetchAuthenticatedMapHtml(entityId) {
    const url =
      "/api/local_roborock/map?entity_id=" +
      encodeURIComponent(entityId) +
      "&t=" +
      Date.now();
    const hass = getHass();
    let resp;
    if (hass && typeof hass.fetchWithAuth === "function") {
      resp = await hass.fetchWithAuth(url, { cache: "no-store" });
    } else {
      let token = hass && hass.auth && hass.auth.data && hass.auth.data.access_token;
      if (!token) {
        try {
          const raw = window.localStorage.getItem("hassTokens");
          if (raw) {
            const parsed = JSON.parse(raw);
            token = parsed && parsed.access_token;
          }
        } catch (err) {}
      }
      const headers = token ? { Authorization: "Bearer " + token } : {};
      resp = await fetch(url, { headers: headers, cache: "no-store" });
    }
    if (!resp.ok) {
      throw new Error("HTTP " + resp.status);
    }
    return await resp.text();
  }

  async function loadMapIntoIframe(iframe, entityId) {
    iframe.srcdoc = buildStatusHtml(
      "<div style='font-size:16px;font-weight:600;'>Načítám mapu…</div>"
    );
    try {
      const html = await fetchAuthenticatedMapHtml(entityId);
      iframe.srcdoc = html;
    } catch (err) {
      const msg = escapeHtml(err && err.message ? err.message : String(err));
      iframe.srcdoc = buildStatusHtml(
        "<div style='font-size:16px;font-weight:600;color:#fca5a5;'>Nepodařilo se načíst mapu</div>" +
          "<div style='margin-top:8px;font-size:13px;color:#cbd5e1;'>" +
          msg +
          "</div>" +
          "<button type='button' onclick=\"window.parent.postMessage('local_roborock_close_modal','*')\">Zavřít</button>"
      );
    }
  }

  function closeRoborockAppModal() {
    const modal = document.getElementById(MODAL_ID);
    if (modal) {
      modal.remove();
    }
  }

  function openRoborockAppModal(entityId) {
    if (document.getElementById(MODAL_ID)) {
      return;
    }
    const modal = document.createElement("div");
    modal.id = MODAL_ID;
    modal.dataset.entityId = entityId;
    modal.style.cssText =
      "position:fixed;inset:0;width:100%;height:100%;box-sizing:border-box;z-index:99999;" +
      "background:#0f172a;display:flex;flex-direction:column;" +
      "padding-top:max(env(safe-area-inset-top,0px),var(--safe-area-inset-top,0px),var(--ha-safe-area-inset-top,0px));" +
      "padding-right:max(env(safe-area-inset-right,0px),var(--safe-area-inset-right,0px),var(--ha-safe-area-inset-right,0px));" +
      "padding-bottom:max(env(safe-area-inset-bottom,0px),var(--safe-area-inset-bottom,0px),var(--ha-safe-area-inset-bottom,0px));" +
      "padding-left:max(env(safe-area-inset-left,0px),var(--safe-area-inset-left,0px),var(--ha-safe-area-inset-left,0px));";

    const iframe = document.createElement("iframe");
    iframe.style.cssText = "width:100%;height:100%;border:none;flex:1;min-height:0;";
    modal.appendChild(iframe);
    document.body.appendChild(modal);

    const computedPadBottom = parseFloat(window.getComputedStyle(modal).paddingBottom) || 0;
    if (/Android/i.test(navigator.userAgent || "") && computedPadBottom < 12) {
      modal.style.paddingBottom = "48px";
    }

    loadMapIntoIframe(iframe, entityId);
  }

  window.__localRoborockOpenModal = openRoborockAppModal;

  window.addEventListener("message", function (evt) {
    const modal = document.getElementById(MODAL_ID);
    if (!modal || !evt) {
      return;
    }
    const iframe = modal.querySelector("iframe");
    if (!iframe || evt.source !== iframe.contentWindow) {
      return;
    }
    if (evt.data === "local_roborock_close_modal") {
      closeRoborockAppModal();
    } else if (evt.data === "local_roborock_reload_modal") {
      loadMapIntoIframe(iframe, modal.dataset.entityId || "");
    } else if (
      evt.data &&
      typeof evt.data === "object" &&
      evt.data.type === "local_roborock_open_native_more_info"
    ) {
      const targetId = evt.data.entityId || modal.dataset.entityId || "";
      closeRoborockAppModal();
      openNativeMoreInfoDialog(targetId);
    }
  });

  // Intercept Home Assistant 'hass-more-info' event only for local_roborock vacuum entities
  window.addEventListener(
    "hass-more-info",
    function (evt) {
      const entityId = evt && evt.detail && evt.detail.entityId;
      if (bypassEntityId && entityId === bypassEntityId) {
        bypassEntityId = null;
        return;
      }
      if (isLocalRoborockVacuum(entityId)) {
        evt.stopPropagation();
        evt.preventDefault();
        openRoborockAppModal(entityId);
      }
    },
    true
  );
})();
