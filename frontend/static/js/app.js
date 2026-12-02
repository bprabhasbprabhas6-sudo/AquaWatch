/* AquaWatch operations dashboard — vanilla JS, custom SVG charts, no CDN. */
(function () {
  "use strict";

  var TOKEN_KEY = "aquawatch_token";
  var USER_KEY = "aquawatch_user";
  var SVG_NS = "http://www.w3.org/2000/svg";
  var PALETTE = ["#0e8492", "#2563eb", "#e59a20", "#7c5cd6", "#d94f4f", "#17845c", "#0891b2"];

  function $(id) { return document.getElementById(id); }

  function getToken() { return localStorage.getItem(TOKEN_KEY); }

  function getUser() {
    try { return JSON.parse(localStorage.getItem(USER_KEY) || "{}") || {}; }
    catch (ignored) { return {}; }
  }

  function clearSession() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }

  function redirectToLogin() {
    clearSession();
    window.location.replace("/login");
  }

  /* ------------------------------------------------------------ transport */

  async function request(path, options) {
    options = options || {};
    var token = getToken();
    if (!token) { redirectToLogin(); throw new Error("Not signed in"); }

    var headers = { "Authorization": "Bearer " + token };
    var hasBody = Object.prototype.hasOwnProperty.call(options, "body");
    if (hasBody) headers["Content-Type"] = "application/json";

    var response;
    try {
      response = await fetch(path, {
        method: options.method || "GET",
        headers: headers,
        body: hasBody ? JSON.stringify(options.body) : undefined
      });
    } catch (error) {
      throw new Error("Could not reach the server.");
    }

    if (response.status === 401) {
      redirectToLogin();
      throw new Error("Session expired");
    }

    if (!response.ok) {
      var message = "Request failed (" + response.status + ").";
      try {
        var payload = await response.json();
        if (payload && payload.detail) {
          message = typeof payload.detail === "string"
            ? payload.detail
            : JSON.stringify(payload.detail);
        }
      } catch (ignored) { /* Non-JSON error body: keep the fallback. */ }
      var error = new Error(message);
      error.status = response.status;
      throw error;
    }

    if (options.raw) return response;
    if (response.status === 204) return null;
    try { return await response.json(); }
    catch (ignored) { return null; }
  }

  function apiGet(path) { return request(path); }
  function apiPost(path, body) {
    return request(path, { method: "POST", body: body === undefined ? {} : body });
  }

  /* --------------------------------------------------------------- formatting */

  function setText(id, value) {
    var element = $(id);
    if (!element) return;
    element.textContent = (value === null || value === undefined || value === "") ? "—" : String(value);
  }

  function formatNumber(value, digits) {
    if (value === null || value === undefined || value === "") return "—";
    var number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return new Intl.NumberFormat(undefined, {
      maximumFractionDigits: digits === undefined ? 1 : digits
    }).format(number);
  }

  function formatCompact(value) {
    var number = Number(value);
    if (!Number.isFinite(number)) return "—";
    var absolute = Math.abs(number);
    if (absolute >= 1000000) return (number / 1000000).toFixed(1) + "M";
    if (absolute >= 10000) return (number / 1000).toFixed(1) + "k";
    if (absolute >= 1000) return (number / 1000).toFixed(1) + "k";
    if (absolute >= 100) return formatNumber(number, 0);
    return formatNumber(number, 1);
  }

  function formatDateTime(value) {
    if (!value) return "—";
    var text = String(value);
    var hasZone = /(Z|[+-]\d{2}:?\d{2})$/i.test(text);
    var date = new Date(hasZone ? text : text + "Z");
    if (Number.isNaN(date.getTime())) return text;
    return date.toLocaleString(undefined, {
      year: "numeric", month: "short", day: "2-digit",
      hour: "2-digit", minute: "2-digit", timeZone: "UTC"
    }) + " UTC";
  }

  function slug(value) {
    return String(value === null || value === undefined ? "" : value)
      .toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  }

  function truncate(value, max) {
    var text = String(value === null || value === undefined ? "—" : value);
    return text.length > max ? text.slice(0, Math.max(1, max - 1)) + "…" : text;
  }

  function finiteOrNull(value) {
    var number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function statusColor(status) {
    var key = slug(status);
    if (["active", "normal", "online", "healthy", "resolved"].indexOf(key) !== -1) return "#12a3a8";
    if (["warning", "low", "medium", "elevated", "acknowledged"].indexOf(key) !== -1) return "#e59a20";
    if (["critical", "high", "danger", "leak", "fault", "open", "severe"].indexOf(key) !== -1) return "#d94f4f";
    return "#7b939b";
  }

  function levelColor(level) {
    var value = finiteOrNull(level);
    if (value === null) return "#7b939b";
    if (value < 30) return "#d94f4f";
    if (value > 90) return "#e59a20";
    return "#12a3a8";
  }

  function pill(value) {
    var span = document.createElement("span");
    span.className = "pill pill--" + (slug(value) || "default");
    span.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
    return span;
  }

  function twoLineCell(title, subtitle) {
    var wrapper = document.createElement("span");
    var strong = document.createElement("strong");
    strong.className = "cell-strong";
    strong.textContent = title === null || title === undefined ? "—" : String(title);
    wrapper.appendChild(strong);
    if (subtitle !== null && subtitle !== undefined && subtitle !== "") {
      var small = document.createElement("small");
      small.className = "cell-muted";
      small.style.display = "block";
      small.textContent = String(subtitle);
      wrapper.appendChild(small);
    }
    return wrapper;
  }

  function valueWithUnit(value, unit, digits) {
    var wrapper = document.createElement("span");
    wrapper.textContent = formatNumber(value, digits) + (unit ? " " + unit : "");
    return wrapper;
  }

  function scoreCell(score, priority) {
    var wrapper = document.createElement("span");
    var bar = document.createElement("span");
    bar.className = "bar-mini is-" + (slug(priority) || "default");
    var fill = document.createElement("span");
    var numeric = finiteOrNull(score) || 0;
    fill.style.width = Math.max(0, Math.min(100, numeric)) + "%";
    bar.appendChild(fill);
    wrapper.appendChild(bar);
    wrapper.appendChild(document.createTextNode(formatNumber(score, 1)));
    return wrapper;
  }

  function toast(message, type) {
    var region = $("toastRegion");
    if (!region) return;
    var item = document.createElement("div");
    item.className = "toast toast--" + (type || "info");
    item.textContent = message;
    region.appendChild(item);
    window.setTimeout(function () {
      if (item.parentNode) item.parentNode.removeChild(item);
    }, 5500);
  }

  function setInlineStatus(id, message, type) {
    var element = $(id);
    if (!element) return;
    element.textContent = message || "";
    element.className = "inline-status" + (type ? " is-" + type : "");
  }

  async function safeLoad(label, loader) {
    try { await loader(); }
    catch (error) {
      if (error && error.message === "Session expired") return;
      toast(label + " could not be loaded: " + (error && error.message ? error.message : "unknown error"), "error");
    }
  }

  /* ---------------------------------------------------------------- SVG helpers */

  function svgElement(tag, attributes) {
    var element = document.createElementNS(SVG_NS, tag);
    Object.keys(attributes || {}).forEach(function (key) {
      element.setAttribute(key, String(attributes[key]));
    });
    return element;
  }

  function clearSvg(svg) {
    while (svg.firstChild) svg.removeChild(svg.firstChild);
  }

  function viewBoxSize(svg) {
    var parts = String(svg.getAttribute("viewBox") || "0 0 900 330")
      .trim().split(/[\s,]+/).map(Number);
    return { width: parts[2] || 900, height: parts[3] || 330 };
  }

  function emptyChart(svg, message) {
    if (!svg) return;
    clearSvg(svg);
    var size = viewBoxSize(svg);
    var text = svgElement("text", {
      x: size.width / 2, y: size.height / 2, class: "empty-text"
    });
    text.textContent = message || "No data available.";
    svg.appendChild(text);
  }

  function makeLegend(container, items) {
    if (!container) return;
    container.textContent = "";
    (items || []).forEach(function (item) {
      if (item.note) {
        var note = document.createElement("span");
        note.className = "legend__note";
        note.textContent = item.note;
        container.appendChild(note);
        return;
      }
      var entry = document.createElement("span");
      entry.className = "legend__item";
      if (item.color) {
        var swatch = document.createElement("span");
        swatch.className = "legend__swatch" + (item.shape === "line" ? " legend__swatch--line" : "");
        swatch.style.backgroundColor = item.color;
        entry.appendChild(swatch);
      }
      entry.appendChild(document.createTextNode(item.label));
      container.appendChild(entry);
    });
  }

  function renderLineChart(svg, legendEl, payload, options) {
    if (!svg) return;
    options = options || {};
    var labels = payload && Array.isArray(payload.labels) ? payload.labels : [];
    var series = payload && Array.isArray(payload.series)
      ? payload.series.filter(function (item) { return item && Array.isArray(item.values); })
      : [];

    if (!labels.length || !series.length) {
      emptyChart(svg, options.emptyMessage || "No data available for this period.");
      makeLegend(legendEl, []);
      return;
    }

    var allValues = [];
    series.forEach(function (item) {
      item.values.forEach(function (value) {
        var number = finiteOrNull(value);
        if (number !== null) allValues.push(number);
      });
    });
    if (!allValues.length) {
      emptyChart(svg, "No numeric values available.");
      makeLegend(legendEl, []);
      return;
    }

    clearSvg(svg);
    var size = viewBoxSize(svg);
    var width = size.width, height = size.height;
    var margin = { top: 18, right: 22, bottom: 44, left: 66 };
    var plotWidth = width - margin.left - margin.right;
    var plotHeight = height - margin.top - margin.bottom;

    var dataMin = allValues.reduce(function (current, value) { return Math.min(current, value); }, allValues[0]);
    var dataMax = allValues.reduce(function (current, value) { return Math.max(current, value); }, allValues[0]);
    var minimum, maximum;
    if (options.zeroBased !== false) {
      minimum = 0;
      maximum = dataMax;
    } else {
      var spread = (dataMax - dataMin) || Math.max(1, Math.abs(dataMax) * 0.1);
      var padding = spread * 0.18;
      minimum = Math.max(0, dataMin - padding);
      maximum = dataMax + padding;
    }
    if (maximum <= minimum) maximum = minimum + 1;

    function xFor(index) {
      if (labels.length === 1) return margin.left + plotWidth / 2;
      return margin.left + (index / (labels.length - 1)) * plotWidth;
    }
    function yFor(value) {
      return margin.top + plotHeight - ((value - minimum) / (maximum - minimum)) * plotHeight;
    }

    var grid = svgElement("g", { "aria-hidden": "true" });
    for (var tick = 0; tick <= 4; tick += 1) {
      var value = minimum + (maximum - minimum) * tick / 4;
      var y = yFor(value);
      grid.appendChild(svgElement("line", {
        x1: margin.left, y1: y, x2: width - margin.right, y2: y, class: "grid-line"
      }));
      var yLabel = svgElement("text", {
        x: margin.left - 10, y: y + 4, class: "axis-label", "text-anchor": "end"
      });
      yLabel.textContent = formatCompact(value);
      grid.appendChild(yLabel);
    }
    grid.appendChild(svgElement("line", {
      x1: margin.left, y1: margin.top + plotHeight,
      x2: width - margin.right, y2: margin.top + plotHeight, class: "axis-line"
    }));
    svg.appendChild(grid);

    var labelIndices = [];
    var step = Math.max(1, Math.ceil(labels.length / 7));
    for (var index = 0; index < labels.length; index += step) labelIndices.push(index);
    if (labelIndices[labelIndices.length - 1] !== labels.length - 1) labelIndices.push(labels.length - 1);

    var xLabels = svgElement("g", { "aria-hidden": "true" });
    labelIndices.forEach(function (index) {
      var label = svgElement("text", {
        x: xFor(index), y: height - 16, class: "axis-label", "text-anchor": "middle"
      });
      label.textContent = truncate(labels[index], 13);
      xLabels.appendChild(label);
    });
    svg.appendChild(xLabels);

    var legendItems = [];
    var seriesGroup = svgElement("g");
    series.forEach(function (item, seriesIndex) {
      var color = PALETTE[seriesIndex % PALETTE.length];
      var points = [];
      item.values.forEach(function (raw, index) {
        var number = finiteOrNull(raw);
        if (number !== null) points.push({ x: xFor(index), y: yFor(number), value: number });
      });
      if (!points.length) return;

      var pathData = points.map(function (point, pointIndex) {
        return (pointIndex === 0 ? "M " : "L ") + point.x.toFixed(1) + " " + point.y.toFixed(1);
      }).join(" ");
      var path = svgElement("path", { d: pathData, class: "series-line", stroke: color });
      var title = svgElement("title");
      title.textContent = (item.name || "Series " + (seriesIndex + 1)) + ": latest " +
        formatNumber(points[points.length - 1].value, 2) + (options.unit ? " " + options.unit : "");
      path.appendChild(title);
      seriesGroup.appendChild(path);

      if (points.length <= 24) {
        points.forEach(function (point) {
          var circle = svgElement("circle", {
            cx: point.x, cy: point.y, r: 2.8, fill: color, class: "series-point"
          });
          var pointTitle = svgElement("title");
          pointTitle.textContent = formatNumber(point.value, 2) + (options.unit ? " " + options.unit : "");
          circle.appendChild(pointTitle);
          seriesGroup.appendChild(circle);
        });
      }

      legendItems.push({
        label: item.name || "Series " + (seriesIndex + 1),
        color: color, shape: "line"
      });
    });
    svg.appendChild(seriesGroup);
    makeLegend(legendEl, legendItems);
  }

  function renderBarChart(svg, legendEl, items, options) {
    if (!svg) return;
    options = options || {};
    var valueKey = options.valueKey || "value";
    var labelKey = options.labelKey || "label";
    var rows = (Array.isArray(items) ? items : []).filter(function (item) {
      return item && finiteOrNull(item[valueKey]) !== null;
    }).sort(function (a, b) {
      return Number(b[valueKey]) - Number(a[valueKey]);
    });
    var totalRows = rows.length;
    rows = rows.slice(0, options.maxBars || 8);

    if (!rows.length) {
      emptyChart(svg, options.emptyMessage || "No data available.");
      makeLegend(legendEl, []);
      return;
    }

    clearSvg(svg);
    var size = viewBoxSize(svg);
    var width = size.width, height = size.height;
    var margin = { top: 16, right: 76, bottom: 30, left: 178 };
    var plotWidth = width - margin.left - margin.right;
    var plotHeight = height - margin.top - margin.bottom;
    var rowHeight = Math.min(42, plotHeight / rows.length);
    var barHeight = Math.max(10, rowHeight * 0.54);
    var maximum = Math.max.apply(null, rows.map(function (row) { return Number(row[valueKey]); }));
    if (maximum <= 0) maximum = 1;

    var grid = svgElement("g", { "aria-hidden": "true" });
    for (var tick = 0; tick <= 4; tick += 1) {
      var x = margin.left + plotWidth * tick / 4;
      grid.appendChild(svgElement("line", {
        x1: x, y1: margin.top, x2: x, y2: margin.top + rows.length * rowHeight, class: "grid-line"
      }));
      var tickLabel = svgElement("text", {
        x: x, y: height - 10, class: "axis-label", "text-anchor": "middle"
      });
      tickLabel.textContent = formatCompact(maximum * tick / 4) + (options.unit || "");
      grid.appendChild(tickLabel);
    }
    svg.appendChild(grid);

    rows.forEach(function (row, index) {
      var value = Number(row[valueKey]);
      var barWidth = Math.max(0, (value / maximum) * plotWidth);
      var y = margin.top + index * rowHeight + (rowHeight - barHeight) / 2;
      var color = options.colorFn ? options.colorFn(row) : PALETTE[index % PALETTE.length];
      var middleY = y + barHeight / 2 + 4;

      var label = svgElement("text", {
        x: margin.left - 10, y: middleY, class: "bar-label", "text-anchor": "end"
      });
      label.textContent = truncate(row[labelKey], 24);
      svg.appendChild(label);

      var rect = svgElement("rect", {
        x: margin.left, y: y, width: barWidth, height: barHeight,
        rx: 4, fill: color, class: "bar-rect"
      });
      var title = svgElement("title");
      title.textContent = row[labelKey] + ": " + formatNumber(value, 2) + (options.unit || "");
      rect.appendChild(title);
      svg.appendChild(rect);

      var valueLabel = svgElement("text", {
        x: Math.min(margin.left + barWidth + 8, width - 6), y: middleY, class: "bar-value"
      });
      valueLabel.textContent = formatNumber(value, options.unit === "%" ? 1 : 0) + (options.unit || "");
      svg.appendChild(valueLabel);
    });

    var note = totalRows > rows.length
      ? "Showing top " + rows.length + " of " + totalRows
      : (options.note || "");
    makeLegend(legendEl, note ? [{ note: note }] : []);
  }

  function renderGauge(svg, value, captionEl) {
    if (!svg) return;
    clearSvg(svg);
    var numeric = finiteOrNull(value);
    var percentage = numeric === null ? 0 : Math.max(0, Math.min(100, numeric));
    var centerX = 160, centerY = 126, radius = 88;
    var circumference = 2 * Math.PI * radius;
    var color = numeric === null ? "#7b939b" : percentage >= 85 ? "#17845c" : percentage >= 60 ? "#e59a20" : "#d94f4f";

    var track = svgElement("circle", {
      cx: centerX, cy: centerY, r: radius, class: "gauge-track"
    });
    svg.appendChild(track);

    var arc = svgElement("circle", {
      cx: centerX, cy: centerY, r: radius, class: "gauge-value", stroke: color,
      "stroke-dasharray": (percentage / 100 * circumference).toFixed(2) + " " + circumference.toFixed(2),
      transform: "rotate(-90 " + centerX + " " + centerY + ")"
    });
    var title = svgElement("title");
    title.textContent = numeric === null ? "No efficiency data" : "Distribution efficiency " + formatNumber(numeric, 2) + "%";
    arc.appendChild(title);
    svg.appendChild(arc);

    var center = svgElement("text", { x: centerX, y: centerY + 9, class: "gauge-center" });
    center.textContent = numeric === null ? "—" : formatNumber(numeric, 1) + "%";
    svg.appendChild(center);

    var unit = svgElement("text", { x: centerX, y: centerY + 33, class: "gauge-unit" });
    unit.textContent = "efficiency";
    svg.appendChild(unit);

    var sub = svgElement("text", { x: centerX, y: 228, class: "gauge-sub" });
    sub.textContent = numeric === null
      ? "Waiting for dashboard data"
      : formatNumber(Math.max(0, 100 - percentage), 1) + "% unaccounted";
    svg.appendChild(sub);

    if (captionEl) {
      captionEl.textContent = "Computed from recorded distributed and consumed volumes";
    }
  }

  function renderNetworkMap(svg, legendEl, data) {
    if (!svg) return;
    var zones = data && Array.isArray(data.zones) ? data.zones : [];
    if (!zones.length) {
      emptyChart(svg, "No zones available for the network schematic.");
      makeLegend(legendEl, []);
      return;
    }
    var pipelines = data && Array.isArray(data.pipelines) ? data.pipelines : [];
    var tanks = data && Array.isArray(data.tanks) ? data.tanks : [];

    clearSvg(svg);
    var width = 900, height = 440, padX = 95, padY = 70;
    var latitudes = zones.map(function (zone) { return finiteOrNull(zone.latitude); }).filter(function (value) { return value !== null; });
    var longitudes = zones.map(function (zone) { return finiteOrNull(zone.longitude); }).filter(function (value) { return value !== null; });
    var minLat = latitudes.length ? Math.min.apply(null, latitudes) : 0;
    var maxLat = latitudes.length ? Math.max.apply(null, latitudes) : 0;
    var minLng = longitudes.length ? Math.min.apply(null, longitudes) : 0;
    var maxLng = longitudes.length ? Math.max.apply(null, longitudes) : 0;

    function project(latitude, longitude) {
      var lat = finiteOrNull(latitude);
      var lng = finiteOrNull(longitude);
      var latRatio = maxLat === minLat ? 0.5 : (maxLat - (lat === null ? minLat : lat)) / (maxLat - minLat);
      var lngRatio = maxLng === minLng ? 0.5 : ((lng === null ? minLng : lng) - minLng) / (maxLng - minLng);
      return {
        x: padX + lngRatio * (width - 2 * padX),
        y: padY + latRatio * (height - 2 * padY)
      };
    }

    svg.appendChild(svgElement("rect", {
      x: 0, y: 0, width: width, height: height, fill: "#fbfdfd"
    }));
    for (var gridX = 0; gridX <= width; gridX += 60) {
      svg.appendChild(svgElement("line", {
        x1: gridX, y1: 0, x2: gridX, y2: height, class: "map-grid-line"
      }));
    }
    for (var gridY = 0; gridY <= height; gridY += 60) {
      svg.appendChild(svgElement("line", {
        x1: 0, y1: gridY, x2: width, y2: gridY, class: "map-grid-line"
      }));
    }

    var zonePoints = {};
    zones.forEach(function (zone) {
      zonePoints[zone.id] = project(zone.latitude, zone.longitude);
    });

    pipelines.forEach(function (pipeline, index) {
      var point = zonePoints[pipeline.zone_id];
      if (!point) return;
      var color = statusColor(pipeline.status);
      var angle = (index * 137.5) * Math.PI / 180;
      var distance = 62 + (index % 3) * 15;
      var junctionX = point.x + Math.cos(angle) * distance;
      var junctionY = point.y + Math.sin(angle) * distance;
      var inactive = slug(pipeline.status) !== "active";

      var link = svgElement("line", {
        x1: point.x, y1: point.y, x2: junctionX, y2: junctionY,
        stroke: color, class: "map-link" + (inactive ? " is-inactive" : "")
      });
      var linkTitle = svgElement("title");
      linkTitle.textContent = (pipeline.code || "Pipeline") + " · " + (pipeline.name || "unnamed") +
        " · " + (pipeline.status || "unknown") +
        (finiteOrNull(pipeline.latest_pressure) !== null
          ? " · " + formatNumber(pipeline.latest_pressure, 2) + " bar" : "");
      link.appendChild(linkTitle);
      svg.appendChild(link);

      var junction = svgElement("circle", {
        cx: junctionX, cy: junctionY, r: 5, fill: color, class: "map-junction"
      });
      var junctionTitle = svgElement("title");
      junctionTitle.textContent = (pipeline.code || "Pipeline") +
        (finiteOrNull(pipeline.latest_flow_in) !== null
          ? " · flow " + formatNumber(pipeline.latest_flow_in, 1) + " L/min" : "");
      junction.appendChild(junctionTitle);
      svg.appendChild(junction);
    });

    tanks.forEach(function (tank, index) {
      var point = zonePoints[tank.zone_id];
      if (!point) return;
      var angle = ((index + 1) / (tanks.length + 1)) * Math.PI * 2 + 0.6;
      var tankX = point.x + Math.cos(angle) * 40;
      var tankY = point.y + Math.sin(angle) * 40;
      var rect = svgElement("rect", {
        x: tankX - 7, y: tankY - 7, width: 14, height: 14,
        fill: levelColor(tank.level_pct), class: "map-tank"
      });
      var tankTitle = svgElement("title");
      tankTitle.textContent = (tank.name || "Tank") + " · " +
        formatNumber(tank.level_pct, 1) + "% · " + (tank.status || "unknown");
      rect.appendChild(tankTitle);
      svg.appendChild(rect);
    });

    zones.forEach(function (zone, index) {
      var point = zonePoints[zone.id];
      var color = PALETTE[index % PALETTE.length];
      var circle = svgElement("circle", {
        cx: point.x, cy: point.y, r: 21, stroke: color, class: "map-zone"
      });
      var zoneTitle = svgElement("title");
      zoneTitle.textContent = (zone.name || "Zone") + " · " + (zone.code || "—") +
        " · " + formatNumber(zone.latitude, 4) + ", " + formatNumber(zone.longitude, 4);
      circle.appendChild(zoneTitle);
      svg.appendChild(circle);

      var code = svgElement("text", {
        x: point.x, y: point.y + 4, class: "map-zone-code"
      });
      code.textContent = truncate(zone.code || index + 1, 4);
      svg.appendChild(code);

      var name = svgElement("text", {
        x: point.x, y: point.y + 39, class: "map-zone-label"
      });
      name.textContent = truncate(zone.name, 26);
      svg.appendChild(name);
    });

    var activeCount = pipelines.filter(function (pipeline) { return slug(pipeline.status) === "active"; }).length;
    makeLegend(legendEl, [
      { label: "Zones: " + zones.length, color: PALETTE[0] },
      { label: "Pipelines active: " + activeCount + " / " + pipelines.length, color: "#12a3a8" },
      { label: "Pipelines inactive: " + (pipelines.length - activeCount), color: "#d94f4f" },
      { label: "Tanks: " + tanks.length, color: "#e59a20" }
    ]);
  }

  /* ------------------------------------------------------------------ tables */

  function renderRows(tbodyId, rows, columns, emptyMessage) {
    var tbody = $(tbodyId);
    if (!tbody) return;
    tbody.textContent = "";
    if (!Array.isArray(rows) || !rows.length) {
      var emptyRow = document.createElement("tr");
      var emptyCell = document.createElement("td");
      emptyCell.colSpan = columns.length;
      emptyCell.className = "table-empty";
      emptyCell.textContent = emptyMessage || "No records available.";
      emptyRow.appendChild(emptyCell);
      tbody.appendChild(emptyRow);
      return;
    }

    rows.forEach(function (row) {
      var tr = document.createElement("tr");
      columns.forEach(function (column) {
        var td = document.createElement("td");
        if (column.className) td.className = column.className;
        var content = column.render ? column.render(row) : row[column.key];
        if (content instanceof Node) td.appendChild(content);
        else td.textContent = (content === null || content === undefined || content === "") ? "—" : String(content);
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
  }

  function renderTankLevels(tanks) {
    var list = $("tankLevelList");
    if (!list) return;
    list.textContent = "";
    if (!Array.isArray(tanks) || !tanks.length) {
      var empty = document.createElement("li");
      empty.className = "muted";
      empty.textContent = "No tank data available.";
      list.appendChild(empty);
      return;
    }
    tanks.forEach(function (tank) {
      var item = document.createElement("li");
      var row = document.createElement("div");
      row.className = "tank-strip__row";
      var name = document.createElement("strong");
      name.textContent = tank.name || "Tank";
      var level = document.createElement("span");
      level.textContent = formatNumber(tank.level_pct, 1) + "%";
      row.appendChild(name);
      row.appendChild(level);
      var meter = document.createElement("div");
      var numeric = finiteOrNull(tank.level_pct) || 0;
      meter.className = "meter" + (numeric < 30 ? " is-low" : numeric > 90 ? " is-high" : "");
      var fill = document.createElement("span");
      fill.style.width = Math.max(0, Math.min(100, numeric)) + "%";
      meter.appendChild(fill);
      item.appendChild(row);
      item.appendChild(meter);
      list.appendChild(item);
    });
  }

  /* ------------------------------------------------------------- data loaders */

  async function loadHealth() {
    var health = await apiGet("/api/health");
    var dot = $("healthDot");
    if (dot) {
      dot.classList.toggle("is-healthy", health.status === "healthy");
      dot.classList.toggle("is-unhealthy", health.status && health.status !== "healthy");
    }
    setText("healthBadge", health.status === "healthy" ? "System healthy" : "System: " + health.status);
    setText("footerHealth", (health.app || "AquaWatch") + " · v" + (health.version || "—") +
      " · " + formatNumber(health.sensor_readings, 0) + " readings");
  }

  async function loadDashboard() {
    var data = await apiGet("/api/analytics/dashboard");
    if (!data) return;

    setText("kpiDistributed", formatNumber(data.total_distributed_liters, 1));
    setText("kpiConsumed", formatNumber(data.total_consumed_liters, 1));
    setText("kpiLoss", formatNumber(data.estimated_loss_liters, 1));
    setText("kpiEfficiency", formatNumber(data.distribution_efficiency_pct, 1));
    setText("kpiAlerts", formatNumber(data.active_leakage_alerts, 0));
    setText("kpiPipelines", formatNumber(data.active_pipelines, 0));
    setText("kpiPipelinesTotal", data.total_pipelines === undefined ? "" : "/ " + formatNumber(data.total_pipelines, 0));
    setText("kpiSensors", formatNumber(data.active_sensors, 0));
    setText("kpiTankLevel", formatNumber(data.average_tank_level_pct, 1));
    setText("kpiLatest", formatDateTime(data.latest_reading_at));

    var mode = data.data_mode || "Unknown mode";
    var badge = $("dataModeBadge");
    if (badge) {
      badge.textContent = mode;
      badge.classList.remove("is-sim", "is-live", "is-none");
      if (/simul|mixed/i.test(mode)) badge.classList.add("is-sim");
      else if (/live/i.test(mode)) badge.classList.add("is-live");
      else badge.classList.add("is-none");
    }
    var notice = $("simulationNotice");
    if (notice) notice.hidden = !/simul|mixed/i.test(mode);

    setText("lastUpdated", "Synced " + new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }));
    renderTankLevels(data.tank_levels);
    renderGauge($("efficiencyGauge"), data.distribution_efficiency_pct, $("gaugeCaption"));
  }

  async function loadConsumption() {
    var group = $("consumptionGroup") ? $("consumptionGroup").value : "day";
    var days = $("consumptionDays") ? $("consumptionDays").value : "30";
    var data = await apiGet("/api/analytics/consumption?group_by=" +
      encodeURIComponent(group) + "&days=" + encodeURIComponent(days));

    renderLineChart($("consumptionChart"), $("consumptionLegend"), data, {
      unit: "L", zeroBased: true,
      emptyMessage: "No consumption records in the selected period."
    });

    var series = data && Array.isArray(data.series) ? data.series : [];
    var zoneTotals = series.map(function (item) {
      var sum = (item.values || []).reduce(function (total, value) {
        var number = finiteOrNull(value);
        return total + (number === null ? 0 : number);
      }, 0);
      return { zone: item.name, liters: sum };
    });
    renderBarChart($("zoneChart"), $("zoneLegend"), zoneTotals, {
      labelKey: "zone", valueKey: "liters", unit: "L", maxBars: 8,
      emptyMessage: "No zone totals available."
    });
  }

  async function loadWaterLoss() {
    var data = await apiGet("/api/analytics/water-loss?days=30");
    var byPipeline = data && Array.isArray(data.by_pipeline) ? data.by_pipeline : [];
    var rows = byPipeline.map(function (item) {
      return {
        label: (item.pipeline || "Pipeline") + " · " + (item.zone || "—"),
        value: item.loss_percent,
        loss_liters: item.loss_liters
      };
    });

    var summary = data && data.summary ? data.summary : {};
    renderBarChart($("lossChart"), $("lossLegend"), rows, {
      valueKey: "value", unit: "%", maxBars: 8,
      emptyMessage: "No water-loss readings in the selected period.",
      note: summary.loss_percent === undefined ? "" : "Overall loss " + formatNumber(summary.loss_percent, 1) + "%",
      colorFn: function (row) {
        var value = Number(row.value);
        return value >= 20 ? "#d94f4f" : value >= 10 ? "#e59a20" : "#12a3a8";
      }
    });

    var summaryEl = $("lossSummary");
    if (summaryEl) {
      summaryEl.textContent = "";
      if (!summary || Object.keys(summary).length === 0) {
        var empty = document.createElement("p");
        empty.className = "muted";
        empty.textContent = "No water-loss data available for this period.";
        summaryEl.appendChild(empty);
      } else {
        [
          { label: "Input volume", value: summary.input_liters, unit: "L" },
          { label: "Output volume", value: summary.output_liters, unit: "L" },
          { label: "Estimated loss", value: summary.loss_liters, unit: "L" },
          { label: "Loss rate", value: summary.loss_percent, unit: "%" }
        ].forEach(function (item) {
          var block = document.createElement("div");
          block.className = "summary-item";
          var label = document.createElement("span");
          label.textContent = item.label;
          var strong = document.createElement("strong");
          strong.textContent = formatNumber(item.value, 1);
          var unit = document.createElement("small");
          unit.textContent = item.unit;
          block.appendChild(label);
          block.appendChild(strong);
          block.appendChild(unit);
          summaryEl.appendChild(block);
        });
      }
    }
  }

  async function loadPressure() {
    var data = await apiGet("/api/analytics/pressure?hours=72");
    renderLineChart($("pressureChart"), $("pressureLegend"), data, {
      unit: "bar", zeroBased: false,
      emptyMessage: "No pressure readings in the last 72 hours."
    });
  }

  async function loadNetwork() {
    var data = await apiGet("/api/analytics/network-map");
    if (!data) return;
    renderNetworkMap($("networkMap"), $("mapLegend"), data);

    var zoneNames = {};
    (data.zones || []).forEach(function (zone) { zoneNames[zone.id] = zone.name; });
    var pipelines = (data.pipelines || []).map(function (pipeline) {
      return {
        code: pipeline.code, name: pipeline.name,
        zone_name: zoneNames[pipeline.zone_id] || "—",
        status: pipeline.status,
        latest_flow_in: pipeline.latest_flow_in,
        latest_pressure: pipeline.latest_pressure
      };
    });

    renderRows("pipelinesBody", pipelines, [
      { key: "code", className: "cell-strong" },
      { key: "name" },
      { key: "zone_name" },
      { key: "status", render: function (row) { return pill(row.status); } },
      { key: "latest_flow_in", render: function (row) { return valueWithUnit(row.latest_flow_in, "L/min", 1); } },
      { key: "latest_pressure", render: function (row) { return valueWithUnit(row.latest_pressure, "bar", 2); } }
    ], "No pipelines registered.");
  }

  async function loadTanks() {
    var tanks = await apiGet("/api/tanks");
    renderRows("tanksBody", tanks, [
      { key: "name", render: function (row) { return twoLineCell(row.name, row.code); } },
      { key: "zone_name" },
      { key: "current_level_pct", render: function (row) {
          var wrapper = document.createElement("span");
          wrapper.appendChild(document.createTextNode(formatNumber(row.current_level_pct, 1) + "%"));
          var meter = document.createElement("span");
          meter.className = "bar-mini" + ((Number(row.current_level_pct) || 0) < 30 ? " is-low" : "");
          var fill = document.createElement("span");
          fill.style.width = Math.max(0, Math.min(100, Number(row.current_level_pct) || 0)) + "%";
          meter.appendChild(fill);
          wrapper.insertBefore(meter, wrapper.firstChild);
          return wrapper;
        } },
      { key: "capacity_liters", render: function (row) { return valueWithUnit(row.capacity_liters, "L", 0); } },
      { key: "status", render: function (row) { return pill(row.status); } }
    ], "No tanks registered.");
  }

  async function loadAlerts() {
    var alerts = await apiGet("/api/alerts?limit=8");
    var count = $("navAlertCount");
    if (count) {
      count.hidden = !alerts.length;
      count.textContent = String(alerts.length);
    }
    renderRows("alertsBody", alerts, [
      { key: "severity", render: function (row) { return pill(row.severity); } },
      { key: "title", render: function (row) { return twoLineCell(row.title, row.message); } },
      { key: "pipeline_code" },
      { key: "zone_name" },
      { key: "created_at", render: function (row) { return formatDateTime(row.created_at); } },
      { key: "status", render: function (row) { return pill(row.status); } }
    ], "No alerts to display.");
  }

  async function loadLeakages() {
    var events = await apiGet("/api/leakages?limit=8");
    renderRows("leakagesBody", events, [
      { key: "pipeline_code", render: function (row) { return twoLineCell(row.pipeline_code, row.pipeline_name); } },
      { key: "severity", render: function (row) { return pill(row.severity); } },
      { key: "loss_percent", render: function (row) {
          var wrapper = document.createElement("span");
          wrapper.appendChild(document.createTextNode(formatNumber(row.loss_percent, 1) + "%"));
          var small = document.createElement("small");
          small.className = "cell-muted";
          small.style.display = "block";
          small.textContent = formatNumber(row.loss_liters, 1) + " L";
          wrapper.appendChild(small);
          return wrapper;
        } },
      { key: "confidence", render: function (row) { return formatNumber(row.confidence, 3); } },
      { key: "detected_at", render: function (row) { return formatDateTime(row.detected_at); } },
      { key: "status", render: function (row) { return pill(row.status); } }
    ], "No leakage events detected.");
  }

  async function loadMaintenance() {
    var priorities = await apiGet("/api/analytics/maintenance-priorities");
    renderRows("maintenanceBody", priorities, [
      { key: "pipeline_code", render: function (row) { return twoLineCell(row.pipeline_code, row.pipeline_name); } },
      { key: "zone" },
      { key: "priority", render: function (row) { return pill(row.priority); } },
      { key: "score", render: function (row) { return scoreCell(row.score, row.priority); } },
      { key: "reasons", render: function (row) {
          return Array.isArray(row.reasons) && row.reasons.length ? row.reasons.join(" · ") : "—";
        } }
    ], "No maintenance priorities available.");
  }

  /* ------------------------------------------------------------------ actions */

  async function withButton(button, action) {
    if (!button || button.disabled) return;
    var label = button.querySelector(".btn__label");
    var original = label ? label.textContent : null;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    try {
      await action();
    } catch (error) {
      if (error && error.message === "Session expired") return;
      toast((error && error.message) || "Action failed.", "error");
    } finally {
      button.disabled = false;
      button.setAttribute("aria-busy", "false");
      if (label && original) label.textContent = original;
    }
  }

  async function runAnalysis(event) {
    await withButton(event.currentTarget, async function () {
      setInlineStatus("analysisStatus", "Running leakage analysis…");
      var data = await apiPost("/api/leakages/analyze", { dry_run: false });
      var results = data && Array.isArray(data.results) ? data.results : [];
      var flags = results.filter(function (item) { return item && item.is_leak; }).length;
      setInlineStatus("analysisStatus", "Analysis complete.", "success");
      toast("Analysis complete: " + formatNumber(results.length, 0) + " pipelines checked, " +
        formatNumber(flags, 0) + " leak flag(s).", "success");
      await Promise.allSettled([loadLeakages(), loadAlerts(), loadDashboard(), loadMaintenance(), loadWaterLoss()]);
    });
  }

  async function simulateTick(event) {
    await withButton(event.currentTarget, async function () {
      var data = await apiPost("/api/simulation/tick");
      var readings = data && data.readings_created !== undefined ? data.readings_created : 0;
      var flags = data && Array.isArray(data.leakage_flags) ? data.leakage_flags.length : 0;
      toast("Simulation tick: " + formatNumber(readings, 0) + " readings created, " +
        formatNumber(flags, 0) + " leakage flag(s).", "success");
      await Promise.allSettled([loadDashboard(), loadAlerts(), loadLeakages(), loadPressure(),
        loadWaterLoss(), loadMaintenance(), loadNetwork()]);
    });
  }

  async function exportReport(format, event) {
    await withButton(event.currentTarget, async function () {
      setInlineStatus("exportStatus", "Preparing " + format.toUpperCase() + " export…");
      var response = await request("/api/reports/export?format=" + encodeURIComponent(format), { raw: true });
      var blob = await response.blob();
      var disposition = response.headers.get("Content-Disposition") || "";
      var match = /filename="?([^";]+)"?/i.exec(disposition);
      var filename = match ? decodeURIComponent(match[1]) : "AquaWatch-Report-latest." + format;
      var url = URL.createObjectURL(blob);
      var link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      setInlineStatus("exportStatus", "Export downloaded: " + filename, "success");
      toast(format.toUpperCase() + " report downloaded.", "success");
    });
  }

  function loadAll() {
    return Promise.allSettled([
      safeLoad("Health", loadHealth),
      safeLoad("Dashboard", loadDashboard),
      safeLoad("Consumption", loadConsumption),
      safeLoad("Water loss", loadWaterLoss),
      safeLoad("Pressure", loadPressure),
      safeLoad("Network", loadNetwork),
      safeLoad("Tanks", loadTanks),
      safeLoad("Alerts", loadAlerts),
      safeLoad("Leakages", loadLeakages),
      safeLoad("Maintenance", loadMaintenance)
    ]);
  }

  /* --------------------------------------------------------------- realtime */

  function connectRealtime() {
    if (!("WebSocket" in window) || !getToken()) return;
    var scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
    var socket;
    try {
      socket = new WebSocket(scheme + "//" + window.location.host + "/ws/dashboard");
    } catch (ignored) {
      return;
    }
    socket.addEventListener("message", function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (ignored) { return; }
      if (!message || message.type !== "refresh") return;
      Promise.allSettled([
        safeLoad("Dashboard", loadDashboard),
        safeLoad("Alerts", loadAlerts),
        safeLoad("Leakages", loadLeakages),
        safeLoad("Tanks", loadTanks)
      ]);
    });
    socket.addEventListener("close", function () {
      window.setTimeout(connectRealtime, 5000);
    });
  }

  /* -------------------------------------------------------------- navigation */

  function navLabel(link) {
    var label = link.querySelector("span");
    return label ? label.textContent.trim() : link.textContent.trim();
  }

  function initNavigation() {
    var links = Array.prototype.slice.call(document.querySelectorAll(".side-nav__link"));
    var menuButton = $("menuToggle");
    var overlay = $("navOverlay");

    function closeMenu() {
      document.body.classList.remove("nav-open");
      if (overlay) overlay.hidden = true;
      if (menuButton) menuButton.setAttribute("aria-expanded", "false");
    }

    if (menuButton) {
      menuButton.addEventListener("click", function () {
        var open = !document.body.classList.contains("nav-open");
        document.body.classList.toggle("nav-open", open);
        if (overlay) overlay.hidden = !open;
        menuButton.setAttribute("aria-expanded", open ? "true" : "false");
      });
    }
    if (overlay) overlay.addEventListener("click", closeMenu);

    links.forEach(function (link) {
      link.addEventListener("click", function () {
        links.forEach(function (other) {
          other.classList.remove("is-active");
          other.removeAttribute("aria-current");
        });
        link.classList.add("is-active");
        link.setAttribute("aria-current", "page");
        setText("pageTitle", navLabel(link));
        closeMenu();
      });
    });

    if ("IntersectionObserver" in window) {
      var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          var activeLink = links.filter(function (link) {
            return link.getAttribute("href") === "#" + entry.target.id;
          })[0];
          if (!activeLink) return;
          links.forEach(function (link) {
            var active = link === activeLink;
            link.classList.toggle("is-active", active);
            if (active) link.setAttribute("aria-current", "page");
            else link.removeAttribute("aria-current");
          });
          setText("pageTitle", navLabel(activeLink));
        });
      }, { rootMargin: "-15% 0px -75% 0px", threshold: 0 });
      document.querySelectorAll(".section").forEach(function (section) { observer.observe(section); });
    }
  }

  function initUser() {
    var user = getUser();
    var name = user.full_name || user.username || user.email || "Operator";
    setText("userName", name);
    setText("userRole", user.role_name || "Water utility user");
    var initials = String(name).trim().split(/\s+/).slice(0, 2).map(function (part) {
      return part.charAt(0).toUpperCase();
    }).join("") || "AW";
    setText("userInitials", initials);
  }

  function init() {
    if (!getToken()) { redirectToLogin(); return; }
    initUser();
    initNavigation();

    var analyzeButtons = [$("actionAnalyze"), $("actionAnalyzeLeakage")].filter(Boolean);
    analyzeButtons.forEach(function (button) { button.addEventListener("click", runAnalysis); });
    var tickButton = $("actionTick");
    if (tickButton) tickButton.addEventListener("click", simulateTick);

    var pdfButton = $("exportPdf");
    if (pdfButton) pdfButton.addEventListener("click", function (event) { exportReport("pdf", event); });
    var xlsxButton = $("exportXlsx");
    if (xlsxButton) xlsxButton.addEventListener("click", function (event) { exportReport("xlsx", event); });

    var refreshButton = $("refreshBtn");
    if (refreshButton) {
      refreshButton.addEventListener("click", async function () {
        await withButton(refreshButton, async function () {
          await loadAll();
          toast("Dashboard data refreshed.", "success");
        });
      });
    }

    var logoutButton = $("logoutBtn");
    if (logoutButton) logoutButton.addEventListener("click", redirectToLogin);

    var groupSelect = $("consumptionGroup");
    var daysSelect = $("consumptionDays");
    if (groupSelect) groupSelect.addEventListener("change", function () {
      safeLoad("Consumption", loadConsumption);
    });
    if (daysSelect) daysSelect.addEventListener("change", function () {
      safeLoad("Consumption", loadConsumption);
    });

    loadAll();
    connectRealtime();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
