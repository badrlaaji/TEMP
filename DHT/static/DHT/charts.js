/* Graphes de l'historique (Apache ECharts, servi localement).
 * Règle : un graphe par grandeur (jamais deux axes Y). Les deux graphes sont
 * synchronisés : zoom et survol se propagent de l'un à l'autre. */
(function () {
    "use strict";

    var COL = { t: 0, temp: 1, temp_min: 2, temp_max: 3, hum: 4, hum_min: 5, hum_max: 6, n: 7 };
    var css = getComputedStyle(document.documentElement);
    function v(name, fallback) { return (css.getPropertyValue(name) || "").trim() || fallback; }
    var C = {
        temp: v("--series-temp", "#257de0"),
        hum: v("--series-hum", "#00a888"),
        critical: v("--critical", "#dc3c3d"),
        ink: v("--ink", "#1d2b25"),
        muted: v("--muted", "#6f7a72"),
        line: v("--line", "#e8e2d7"),
        surface: v("--surface", "#fffefa"),
    };
    var META = {
        temp: { label: "Température", unit: "°C", min: "temp_min", max: "temp_max", lo: COL.temp_min, hi: COL.temp_max, val: COL.temp, digits: 1 },
        hum: { label: "Humidité", unit: "%", min: "hum_min", max: "hum_max", lo: COL.hum_min, hi: COL.hum_max, val: COL.hum, digits: 0 },
    };
    var fmtDate = new Intl.DateTimeFormat("fr-FR", { weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
    function num(x, d) { return x == null ? "–" : x.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d }); }
    function hexA(hex, a) {
        var h = hex.replace("#", "");
        return "rgba(" + parseInt(h.substr(0, 2), 16) + "," + parseInt(h.substr(2, 2), 16) + "," + parseInt(h.substr(4, 2), 16) + "," + a + ")";
    }

    function option(data, metric, opts) {
        var m = META[metric];
        var color = C[metric];
        var lo = data.seuils[m.min], hi = data.seuils[m.max];
        var agg = data.pas_secondes > 0;
        var pts = data.points;

        var line = pts.map(function (p) { return [p[0], p[m.val]]; });
        var envLow = pts.map(function (p) { return [p[0], p[m.lo]]; });
        var envDiff = pts.map(function (p) { return [p[0], p[m.lo] == null ? null : +(p[m.hi] - p[m.lo]).toFixed(2)]; });
        var out = pts.filter(function (p) { return p[m.val] != null && (p[m.val] > hi || p[m.val] < lo); })
            .map(function (p) { return [p[0], p[m.val]]; });

        var vals = [];
        pts.forEach(function (p) { if (p[m.lo] != null) { vals.push(p[m.lo], p[m.hi]); } });
        var dmin = Math.min.apply(null, vals.concat([lo])), dmax = Math.max.apply(null, vals.concat([hi]));
        var pad = Math.max((dmax - dmin) * 0.12, metric === "temp" ? 0.5 : 2);
        var ymin = dmin - pad, ymax = dmax + pad;
        var step = metric === "hum" ? 10 : (ymax - ymin > 12 ? 5 : (ymax - ymin > 6 ? 2 : 1));
        ymin = Math.floor(ymin / step) * step; ymax = Math.ceil(ymax / step) * step;
        if (metric === "hum") { ymin = Math.max(0, ymin); ymax = Math.min(100, ymax); }

        var areas = [[{ yAxis: lo, itemStyle: { color: "rgba(10,172,35,.07)" } }, { yAxis: hi }]];
        (data.alertes || []).forEach(function (a) {
            var concerne = metric === "temp" ? a.type.indexOf("temp") === 0 : a.type.indexOf("hum") === 0;
            if (a.type === "hors_ligne") { concerne = true; }
            if (!concerne) { return; }
            areas.push([
                { xAxis: Math.max(a.debut, data.debut), name: "#" + a.id, alerteId: a.id, libelle: a.libelle,
                  itemStyle: { color: a.type === "hors_ligne" ? "rgba(91,95,102,.09)" : "rgba(220,60,61,.09)" } },
                { xAxis: Math.min(a.fin, data.fin) },
            ]);
        });

        var series = [];
        if (agg) {
            series.push({ name: "_bas", type: "line", data: envLow, stack: "env", symbol: "none", lineStyle: { opacity: 0 }, silent: true, connectNulls: false, tooltip: { show: false } });
            series.push({ name: "Plage min–max", type: "line", data: envDiff, stack: "env", symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { color: hexA(color, 0.16) }, silent: true, connectNulls: false, tooltip: { show: false } });
        }
        series.push({
            name: m.label, type: "line", data: line, showSymbol: line.length < 80, symbolSize: 6,
            symbol: "circle", connectNulls: false, sampling: "lttb",
            lineStyle: { width: 2, color: color }, itemStyle: { color: color, borderColor: C.surface, borderWidth: 2 },
            emphasis: { focus: "none", scale: 1.6 },
            markArea: { silent: false, label: { show: false }, data: areas },
            markLine: {
                silent: true, symbol: "none",
                lineStyle: { type: "dashed", color: "#8a948c", width: 1 },
                label: { position: "insideEndTop", color: C.muted, fontSize: 11, formatter: function (d) { return d.name + " " + num(d.value, m.digits) + " " + m.unit; } },
                data: [{ yAxis: hi, name: "max" }, { yAxis: lo, name: "min" }],
            },
            z: 3,
        });
        series.push({
            name: "Hors limites", type: "scatter", data: out, symbolSize: 8, z: 4,
            itemStyle: { color: C.critical, borderColor: C.surface, borderWidth: 2 }, tooltip: { show: false },
        });

        var zoom = [{ type: "inside", filterMode: "none", zoomOnMouseWheel: "ctrl", moveOnMouseWheel: false, moveOnMouseMove: true }];
        if (opts.slider) {
            zoom.push({
                type: "slider", height: 22, bottom: 8, filterMode: "none", borderColor: C.line,
                fillerColor: "rgba(196,166,106,.15)", handleStyle: { color: "#c4a66a" }, textStyle: { color: C.muted, fontSize: 10 },
                dataBackground: { lineStyle: { color: "#b8b0a0" }, areaStyle: { color: "rgba(184,176,160,.2)" } },
                labelFormatter: function (val) { return new Date(val).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }); },
            });
        }

        return {
            animation: false,
            textStyle: { fontFamily: "IBM Plex Sans, Helvetica Neue, Arial, sans-serif" },
            grid: { left: 44, right: 18, top: 14, bottom: opts.slider ? 62 : 28 },
            xAxis: {
                type: "time", min: data.debut, max: data.fin,
                axisLine: { lineStyle: { color: C.line } }, axisTick: { show: false },
                axisLabel: { color: C.muted, fontSize: 11, hideOverlap: true },
                splitLine: { show: false },
            },
            yAxis: {
                type: "value", min: ymin, max: ymax, interval: step * Math.max(1, Math.round((ymax - ymin) / step / 5)),
                axisLabel: { color: C.muted, fontSize: 11, formatter: function (x) { return num(x, 0); } },
                splitLine: { lineStyle: { color: C.line } },
            },
            dataZoom: zoom,
            tooltip: {
                trigger: "axis", confine: true,
                axisPointer: { type: "line", lineStyle: { color: "#9aa39c", width: 1 } },
                backgroundColor: C.surface, borderColor: C.line, padding: [8, 11],
                textStyle: { color: C.ink, fontSize: 12 },
                formatter: function (items) {
                    var it = items.filter(function (i) { return i.seriesName === m.label; })[0];
                    if (!it || it.value[1] == null) { return ""; }
                    var t = it.value[0], idx = it.dataIndex, p = pts[idx], val = it.value[1];
                    var ok = val >= lo && val <= hi;
                    var h = '<div style="color:' + C.muted + ';margin-bottom:4px">' + fmtDate.format(new Date(t)) + "</div>";
                    h += '<div><span style="display:inline-block;width:10px;height:2px;background:' + color + ';margin:0 6px 3px 0"></span>' +
                        m.label + (agg ? " (moy.)" : "") + " : <b>" + num(val, 1) + " " + m.unit + "</b></div>";
                    if (agg && p) {
                        h += '<div style="color:' + C.muted + '">min ' + num(p[m.lo], 1) + " · max " + num(p[m.hi], 1) + " · " + p[COL.n] + " mesures</div>";
                    }
                    h += '<div style="margin-top:4px;font-weight:600;color:' + (ok ? "#006c10" : "#a32526") + '">' +
                        (ok ? "✓ Dans les limites" : "▲ Hors limites") + " (" + num(lo, m.digits) + "–" + num(hi, m.digits) + " " + m.unit + ")</div>";
                    return h;
                },
            },
            series: series,
        };
    }

    var instances = [];

    function render(el, data, metric, opts) {
        opts = opts || {};
        if (!window.echarts) {
            el.innerHTML = '<div class="chart-fallback">Le graphique n’a pas pu être chargé.</div>';
            return null;
        }
        var chart = echarts.getInstanceByDom(el) || echarts.init(el, null, { renderer: opts.svg ? "svg" : "canvas", locale: "FR" });
        chart.setOption(option(data, metric, opts), true);
        chart.off("click");
        chart.on("click", function (e) {
            if (e.componentType === "markArea" && e.data && e.data.alerteId) {
                window.location.href = "/alertes/" + e.data.alerteId + "/";
            }
        });
        if (opts.group) { chart.group = opts.group; echarts.connect(opts.group); }
        if (instances.indexOf(chart) < 0) { instances.push(chart); }
        return chart;
    }

    function resetZoom() {
        instances.forEach(function (c) { c.dispatchAction({ type: "dataZoom", start: 0, end: 100 }); });
    }

    window.addEventListener("resize", function () { instances.forEach(function (c) { c.resize(); }); });
    window.addEventListener("beforeprint", function () { instances.forEach(function (c) { c.resize(); }); });

    /* Charge /api/historique/?… et dessine les graphes déclarés dans la page. */
    function load(url, targets, onData) {
        return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
            .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); })
            .then(function (data) {
                if (onData) { onData(data); }
                if (!data.points.length) { return data; }
                Object.keys(targets).forEach(function (metric) {
                    var t = targets[metric];
                    if (t && t.el) { render(t.el, data, metric, t); }
                });
                return data;
            })
            .catch(function () {
                Object.keys(targets).forEach(function (k) {
                    if (targets[k] && targets[k].el) { targets[k].el.innerHTML = '<div class="chart-fallback">Impossible de charger les données.</div>'; }
                });
            });
    }

    window.ColdCharts = { render: render, load: load, resetZoom: resetZoom };
})();
