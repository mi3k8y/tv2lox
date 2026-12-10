<?php
require_once "loxberry_system.php";
require_once "loxberry_web.php";

$template_title = "TV2Lox";
$helplink = "https://wiki.loxberry.de/";
$helptemplate = "";
LBWeb::lbheader($template_title, $helplink, $helptemplate);
?>
<style>
  #tvc { font-family: inherit; max-width: 1100px; }
  #tvc h2 { margin: 22px 0 8px; font-size: 1.25em; border-bottom: 2px solid #6dac20; padding-bottom: 4px; }
  #tvc table { border-collapse: collapse; width: 100%; font-size: .95em; }
  #tvc th, #tvc td { border-bottom: 1px solid #ddd; padding: 6px 5px; text-align: left; vertical-align: middle; }
  #tvc th { background: #f3f3f3; }
  #tvc input[type=text], #tvc input[type=number], #tvc input[type=password], #tvc select {
    padding: 5px; border: 1px solid #bbb; border-radius: 4px; width: 100%; box-sizing: border-box; font-size: .95em; }
  #tvc button { padding: 6px 11px; border: 1px solid #6dac20; background: #6dac20; color: #fff; border-radius: 4px;
    cursor: pointer; font-size: .9em; margin: 2px; }
  #tvc button.sec { background: #fff; color: #333; border-color: #999; }
  #tvc button.danger { background: #c0392b; border-color: #c0392b; }
  #tvc .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; }
  #tvc .on { background: #2ecc71; } #tvc .off { background: #bbb; } #tvc .err { background: #e74c3c; }
  #tvc .muted { color: #888; font-size: .85em; }
  #tvc .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px; }
  #tvc .grid label { font-size: .85em; color: #555; display: block; margin-bottom: 2px; }
  #tvc pre { background: #222; color: #ddd; padding: 10px; max-height: 320px; overflow: auto; font-size: .8em; white-space: pre-wrap; }
  #tvc code { background: #f2f2f2; padding: 1px 4px; border-radius: 3px; }
  #tvc .msg { padding: 8px 12px; border-radius: 4px; margin: 8px 0; display: none; }
  #tvc .msg.ok { background: #e8f6dc; border: 1px solid #6dac20; display: block; }
  #tvc .msg.bad { background: #fdecea; border: 1px solid #c0392b; display: block; }
  #tvc .tab { background: #fff; color: #333; border-color: #999; }
  #tvc .tab.act { background: #6dac20; color: #fff; border-color: #6dac20; }
  #tvc .chip { display: inline-block; padding: 2px 7px; margin: 2px; border: 1px solid #ccc; border-radius: 10px;
    font-family: monospace; font-size: .82em; cursor: pointer; background: #fafafa; }
  #tvc .chip:hover { border-color: #6dac20; background: #eef7e4; }
  #tvc td code { word-break: break-all; }
  #tvc .pairbox { background: #fff8e1; border: 1px solid #f0c36d; padding: 10px; border-radius: 4px; margin: 8px 0; display: none; }
</style>

<div id="tvc">
  <div id="msg" class="msg"></div>

  <h2>Stav televizí</h2>
  <div class="muted" id="svc">Načítám…</div>
  <table id="statustable">
    <thead><tr><th>TV</th><th>Značka / IP</th><th>Online</th><th>Zapnuto</th><th>Hlasitost</th><th>Mute</th><th>Spárováno</th><th>Akce</th></tr></thead>
    <tbody></tbody>
  </table>
  <div class="pairbox" id="pairbox">
    <b id="pairtitle">Párování</b>
    <div id="pairtext" class="muted"></div>
    <div style="display:flex; gap:6px; align-items:center; max-width:360px; margin-top:6px">
      <input type="text" id="pin" placeholder="PIN z televize" data-role="none">
      <button data-role="none" onclick="pairFinish()">Potvrdit PIN</button>
      <button data-role="none" class="sec" onclick="hidePair()">Zrušit</button>
    </div>
  </div>

  <h2>Test příkazu</h2>
  <div class="grid">
    <div><label>Televize</label><select id="t_tv" data-role="none"></select></div>
    <div><label>Příkaz</label><select id="t_cmd" data-role="none"></select></div>
    <div><label>Hodnota (volitelná)</label><input type="text" id="t_val" data-role="none" placeholder="on / off / 25 / hdmi1 / Netflix"></div>
    <div style="align-self:end"><button data-role="none" onclick="sendTest()">Odeslat</button>
      <button data-role="none" class="sec" onclick="loadApps()">Seznam aplikací</button></div>
  </div>
  <div id="t_res" class="muted"></div>

  <h2>Přehled příkazů</h2>
  <div id="reftabs"></div>
  <div id="refbody" class="muted">Načítám…</div>

  <h2>Televize</h2>
  <table id="tvtable">
    <thead><tr><th style="width:12%">ID</th><th style="width:18%">Název</th><th style="width:12%">Značka</th><th style="width:15%">IP adresa</th>
      <th style="width:17%">MAC (Wake-on-LAN)</th><th style="width:7%">Aktivní</th><th></th></tr></thead>
    <tbody></tbody>
  </table>
  <button data-role="none" class="sec" onclick="addRow({})">+ Přidat TV</button>
  <button data-role="none" class="sec" id="discbtn" onclick="discover()">Vyhledat TV v síti</button>
  <div id="discres" class="muted"></div>

  <h2>Nastavení</h2>
  <div class="grid">
    <div><label>HTTP port (API pro Loxone)</label><input type="number" id="s_port" data-role="none"></div>
    <div><label>Interval dotazování [s]</label><input type="number" id="s_poll" data-role="none"></div>
    <div><label>API klíč (volitelný, ?key=…)</label><input type="text" id="s_key" data-role="none"></div>
    <div><label>Úroveň logu</label><select id="s_log" data-role="none"><option>INFO</option><option>DEBUG</option><option>WARNING</option></select></div>
    <div><label>MQTT</label><select id="m_en" data-role="none"><option value="1">zapnuto</option><option value="0">vypnuto</option></select></div>
    <div><label>MQTT topic</label><input type="text" id="m_topic" data-role="none"></div>
    <div><label>MQTT broker (prázdné = LoxBerry)</label><input type="text" id="m_host" data-role="none"></div>
    <div><label>MQTT port</label><input type="number" id="m_port" data-role="none"></div>
    <div><label>MQTT uživatel</label><input type="text" id="m_user" data-role="none"></div>
    <div><label>MQTT heslo</label><input type="password" id="m_pass" data-role="none"></div>
  </div>
  <p><button data-role="none" onclick="saveConfig()">Uložit a restartovat</button>
     <button data-role="none" class="sec" onclick="restartSvc()">Restart služby</button></p>

  <h2>Napojení na Loxone</h2>
  <div id="loxhelp" class="muted"></div>

  <h2>Log</h2>
  <button data-role="none" class="sec" onclick="loadLog()">Obnovit log</button>
  <pre id="log"></pre>
</div>

<script>
var CFG = null, STATUS = [], PAIRING = null;
function api(path, method, body) {
  return fetch('ajax.php?path=' + encodeURIComponent(path), {
    method: method || 'GET', headers: {'Content-Type': 'application/json'},
    body: body ? JSON.stringify(body) : undefined
  }).then(function (r) { return r.text().then(function (t) {
    var j; try { j = JSON.parse(t); } catch (e) { j = {text: t}; }
    if (!r.ok) { throw new Error(j.error || t || r.status); } return j; }); });
}
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
function msg(text, ok) { var m = document.getElementById('msg'); m.className = 'msg ' + (ok ? 'ok' : 'bad'); m.textContent = text;
  clearTimeout(window._mt); window._mt = setTimeout(function () { m.className = 'msg'; }, 8000); }
function dot(v, err) { return '<span class="dot ' + (err ? 'err' : (v ? 'on' : 'off')) + '"></span>' + (v ? 'ano' : 'ne'); }

function refreshStatus() {
  api('/api/status').then(function (s) {
    STATUS = s.tvs;
    document.getElementById('svc').innerHTML = 'Služba běží (verze ' + esc(s.version) + '), MQTT: ' + (s.mqtt ? 'připojeno' : 'nepřipojeno');
    var tb = document.querySelector('#statustable tbody'); tb.innerHTML = '';
    s.tvs.forEach(function (t) {
      var tr = document.createElement('tr');
      tr.innerHTML = '<td><b>' + esc(t.name) + '</b><br><span class="muted">' + esc(t.id) + '</span></td>' +
        '<td>' + esc(t.brand) + '<br><span class="muted">' + esc(t.host) + '</span></td>' +
        '<td>' + dot(t.online) + '</td><td>' + (t.frame ? (t.mode === 'art' ? '<span class="dot" style="background:#9b59b6"></span>Art' : dot(t.power)) : dot(t.power)) + '</td>' +
        '<td>' + (t.volume != null ? esc(t.volume) + ' %' : '–') + '</td><td>' + (t.mute != null ? dot(t.mute) : '–') + '</td>' +
        '<td>' + dot(t.paired, !t.paired) + '</td>' +
        '<td><button data-role="none" onclick="pairStart(\'' + t.id + '\')">Spárovat</button>' +
        '<button data-role="none" class="sec" onclick="cmd(\'' + t.id + '\',\'power\',\'on\')">Zap</button>' +
        '<button data-role="none" class="sec" onclick="cmd(\'' + t.id + '\',\'power\',\'off\')">Vyp</button>' +
        (t.frame ? '<button data-role="none" class="sec" onclick="cmd(\'' + t.id + '\',\'art\',\'' + (t.mode === 'art' ? 'off' : 'on') + '\')">' + (t.mode === 'art' ? 'Art vyp' : 'Art') + '</button>' : '') +
        '<br><a href="ajax.php?path=' + encodeURIComponent('/api/loxone/' + t.id + '/vo.xml') + '&download=VO_TV_' + t.id + '.xml">Virtuální výstup (XML)</a> · ' +
        '<a href="ajax.php?path=' + encodeURIComponent('/api/loxone/' + t.id + '/vi.xml') + '&download=VI_TV_' + t.id + '.xml">Virtuální HTTP vstup (XML)</a>' +
        ((t.error || t.last_error) ? '<div class="muted" style="color:#c0392b">' + esc(t.error || t.last_error) + '</div>' : '') + '</td>';
      tb.appendChild(tr);
    });
    if (!s.tvs.length) tb.innerHTML = '<tr><td colspan="8" class="muted">Žádná TV – přidej ji níže nebo použij „Vyhledat TV v síti“.</td></tr>';
    fillTestSelect();
  }).catch(function (e) { document.getElementById('svc').innerHTML = '<span style="color:#c0392b">' + esc(e.message) + '</span> <button data-role="none" onclick="restartSvc()">Spustit službu</button>'; });
}

function fillTestSelect() {
  var sel = document.getElementById('t_tv'), cur = sel.value;
  sel.innerHTML = STATUS.map(function (t) { return '<option value="' + esc(t.id) + '">' + esc(t.name) + '</option>'; }).join('');
  if (cur) sel.value = cur;
  var tv = STATUS.find(function (t) { return t.id === sel.value; }) || STATUS[0];
  var cs = document.getElementById('t_cmd'), cc = cs.value;
  cs.innerHTML = (tv ? tv.commands : []).map(function (c) { return '<option>' + esc(c) + '</option>'; }).join('');
  if (cc) cs.value = cc;
}
document.addEventListener('change', function (e) { if (e.target.id === 't_tv') { document.getElementById('t_cmd').value = ''; fillTestSelect(); } });

function cmd(id, c, v) {
  return api('/api/cmd/' + id + '/' + c + (v != null && v !== '' ? '/' + encodeURIComponent(v) : '') + '?wait=1')
    .then(function (r) { msg(id + ': ' + c + ' ' + (v || '') + ' OK', true); setTimeout(refreshStatus, 1500); return r; })
    .catch(function (e) { msg(id + ': ' + e.message, false); throw e; });
}
function sendTest() {
  var id = document.getElementById('t_tv').value, c = document.getElementById('t_cmd').value, v = document.getElementById('t_val').value;
  cmd(id, c, v).then(function (r) { document.getElementById('t_res').textContent = JSON.stringify(r); })
    .catch(function (e) { document.getElementById('t_res').textContent = e.message; });
}
function loadApps() {
  var id = document.getElementById('t_tv').value;
  document.getElementById('t_res').textContent = 'Načítám aplikace…';
  api('/api/apps/' + id).then(function (r) { document.getElementById('t_res').textContent = 'Aplikace: ' + (r.result.apps || []).join(', '); })
    .catch(function (e) { document.getElementById('t_res').textContent = e.message; });
}

var REF = [], REFSEL = null;
function loadRef() {
  return api('/api/commands').then(function (r) {
    REF = r.result;
    if (!REF.length) { document.getElementById('refbody').textContent = 'Žádná TV.'; return; }
    if (!REFSEL || !REF.find(function (t) { return t.id === REFSEL; })) REFSEL = REF[0].id;
    renderRef();
  }).catch(function (e) { document.getElementById('refbody').textContent = e.message; });
}
function renderRef() {
  document.getElementById('reftabs').innerHTML = REF.map(function (t) {
    return '<button data-role="none" class="tab' + (t.id === REFSEL ? ' act' : '') + '" onclick="REFSEL=\'' + t.id + '\';renderRef()">' +
      esc(t.name) + ' <span style="opacity:.7">(' + esc(t.brand) + (t.frame ? ' Frame' : '') + ')</span></button>';
  }).join('');
  var t = REF.find(function (x) { return x.id === REFSEL; });
  var h = '<table><thead><tr><th>Příkaz</th><th>Popis</th><th>Hodnoty</th><th>Loxone – virtuální výstup (adresa ' +
    esc(t.status_url.replace(/\/api\/tv\/.*$/, '')) + ')</th><th>MQTT topic / payload</th><th></th></tr></thead><tbody>';
  t.commands.forEach(function (c) {
    h += '<tr><td><b>' + esc(c.command) + '</b></td><td>' + esc(c.description) + '</td><td>' + esc(c.values || '–') + '</td>' +
      '<td><code>' + esc(c.loxone) + '</code></td><td><code>' + esc(c.mqtt_topic) + '</code>' + (c.mqtt_payload ? ' ← <code>' + esc(c.mqtt_payload) + '</code>' : '') + '</td>' +
      '<td><button data-role="none" class="sec" onclick="fillTest(\'' + t.id + '\',\'' + c.command + '\',\'' + esc(c.example || '') + '\')">Zkusit</button></td></tr>';
  });
  h += '</tbody></table>';
  h += '<p><b>Klávesy</b> (příkaz <code>key</code>, klik = vložit do testu):<br>' + t.keys.map(function (k) {
    return '<span class="chip" onclick="fillTest(\'' + t.id + '\',\'key\',\'' + esc(k) + '\')">' + esc(k) + '</span>'; }).join('') + '</p>';
  if (t.ambilight_styles) {
    h += '<p><b>Styly Ambilightu</b> (příkaz <code>ambilight_style</code>):<br>' + t.ambilight_styles.map(function (k) {
      return '<span class="chip" onclick="fillTest(\'' + t.id + '\',\'ambilight_style\',\'' + esc(k) + '\')">' + esc(k) + '</span>'; }).join('') + '</p>';
  }
  h += '<p><b>Aplikace</b> (příkaz <code>app</code>): tlačítko „Seznam aplikací“ v Testu příkazu načte aktuální seznam z TV.</p>';
  h += '<p><b>Stav</b> – MQTT: ' + t.status_topics.map(function (x) { return '<code>' + esc(x) + '</code>'; }).join(', ') +
    '<br>HTTP (virtuální HTTP vstup): <code>' + esc(t.status_url) + '</code></p>';
  document.getElementById('refbody').innerHTML = h;
}
function fillTest(id, c, v) {
  document.getElementById('t_tv').value = id; fillTestSelect();
  document.getElementById('t_cmd').value = c; document.getElementById('t_val').value = v || '';
  document.getElementById('t_tv').scrollIntoView({behavior: 'smooth', block: 'center'});
}

function pairStart(id) {
  PAIRING = id; var box = document.getElementById('pairbox');
  document.getElementById('pairtitle').textContent = 'Párování: ' + id;
  document.getElementById('pairtext').textContent = 'Televize musí být zapnutá. Posílám požadavek…';
  box.style.display = 'block';
  api('/api/pair/' + id + '/start', 'POST', {}).then(function (r) {
    var res = r.result || {};
    if (res.status === 'pin_required') { document.getElementById('pairtext').textContent = res.message + ' (zadej PIN a potvrď)'; document.getElementById('pin').focus(); }
    else { hidePair(); msg(id + ': ' + (res.message || 'spárováno'), true); refreshStatus(); }
  }).catch(function (e) { document.getElementById('pairtext').textContent = 'Chyba: ' + e.message; });
}
function pairFinish() {
  var pin = document.getElementById('pin').value.trim();
  api('/api/pair/' + PAIRING + '/finish', 'POST', {pin: pin}).then(function () {
    msg(PAIRING + ': spárováno', true); hidePair(); refreshStatus(); loadConfig();
  }).catch(function (e) { document.getElementById('pairtext').textContent = 'Chyba: ' + e.message; });
}
function hidePair() { document.getElementById('pairbox').style.display = 'none'; document.getElementById('pin').value = ''; }

function addRow(t) {
  var tr = document.createElement('tr');
  tr.innerHTML = '<td><input type="text" data-role="none" class="f_id" value="' + esc(t.id || '') + '" placeholder="obyvak"></td>' +
    '<td><input type="text" data-role="none" class="f_name" value="' + esc(t.name || '') + '"></td>' +
    '<td><select data-role="none" class="f_brand"><option value="panasonic">Panasonic</option><option value="philips">Philips</option><option value="samsung">Samsung</option></select>' +
    '<select data-role="none" class="f_frameoff" title="The Frame: co dělá art/off (power/off vždy úplně vypne)" style="margin-top:4px"><option value="off">Frame: Art vyp = zhasnout (úplně vypnout)</option><option value="tv">Frame: Art vyp = TV obraz</option></select></td>' +
    '<td><input type="text" data-role="none" class="f_host" value="' + esc(t.host || '') + '" placeholder="192.168.0.x"></td>' +
    '<td><input type="text" data-role="none" class="f_mac" value="' + esc(t.mac || '') + '" placeholder="aa:bb:cc:dd:ee:ff"></td>' +
    '<td><input type="checkbox" data-role="none" class="f_en" ' + (t.enabled === false ? '' : 'checked') + '></td>' +
    '<td><button data-role="none" class="danger" onclick="this.closest(\'tr\').remove()">×</button></td>';
  tr.querySelector('.f_brand').value = t.brand || 'panasonic';
  tr.querySelector('.f_frameoff').value = t.frame_art_off || 'off';
  var syncFrame = function () { tr.querySelector('.f_frameoff').style.display = tr.querySelector('.f_brand').value === 'samsung' ? '' : 'none'; };
  tr.querySelector('.f_brand').addEventListener('change', syncFrame); syncFrame();
  tr._orig = t;
  document.querySelector('#tvtable tbody').appendChild(tr);
}
function loadConfig() {
  return api('/api/config').then(function (c) {
    CFG = c;
    document.querySelector('#tvtable tbody').innerHTML = '';
    c.tvs.forEach(addRow);
    document.getElementById('s_port').value = c.http_port; document.getElementById('s_poll').value = c.poll_interval;
    document.getElementById('s_key').value = c.api_key || ''; document.getElementById('s_log').value = c.loglevel || 'INFO';
    document.getElementById('m_en').value = c.mqtt.enabled ? '1' : '0'; document.getElementById('m_topic').value = c.mqtt.topic || 'tv2lox';
    document.getElementById('m_host').value = c.mqtt.host || ''; document.getElementById('m_port').value = c.mqtt.port || 1883;
    document.getElementById('m_user').value = c.mqtt.user || ''; document.getElementById('m_pass').value = c.mqtt.password || '';
    renderHelp();
  });
}
function collect() {
  var tvs = [];
  document.querySelectorAll('#tvtable tbody tr').forEach(function (tr) {
    var o = Object.assign({}, tr._orig || {});
    o.id = tr.querySelector('.f_id').value.trim(); o.name = tr.querySelector('.f_name').value.trim();
    o.brand = tr.querySelector('.f_brand').value; o.host = tr.querySelector('.f_host').value.trim();
    o.mac = tr.querySelector('.f_mac').value.trim(); o.enabled = tr.querySelector('.f_en').checked;
    delete o.frame_off_mode; if (o.brand === 'samsung') { o.frame_art_off = tr.querySelector('.f_frameoff').value; } else { delete o.frame_art_off; }
    if (!o.name) o.name = o.id || o.host;
    if (o.host) tvs.push(o);
  });
  return {
    http_port: parseInt(document.getElementById('s_port').value, 10) || 8077,
    poll_interval: parseInt(document.getElementById('s_poll').value, 10) || 10,
    api_key: document.getElementById('s_key').value.trim(), loglevel: document.getElementById('s_log').value,
    mqtt: { enabled: document.getElementById('m_en').value === '1', topic: document.getElementById('m_topic').value.trim() || 'tv2lox',
      host: document.getElementById('m_host').value.trim(), port: parseInt(document.getElementById('m_port').value, 10) || 1883,
      user: document.getElementById('m_user').value.trim(), password: document.getElementById('m_pass').value },
    tvs: tvs
  };
}
function saveConfig() {
  var c = collect(), portChanged = CFG && (c.http_port !== CFG.http_port || JSON.stringify(c.mqtt) !== JSON.stringify(CFG.mqtt));
  api('/api/config', 'POST', c).then(function () {
    msg('Uloženo', true);
    if (portChanged) { return restartSvc(); }
  }).then(function () { setTimeout(function () { loadConfig(); refreshStatus(); loadRef(); }, 1500); })
    .catch(function (e) { msg('Uložení selhalo: ' + e.message, false); });
}
function restartSvc() {
  return fetch('ajax.php?action=restart').then(function (r) { return r.json(); })
    .then(function (r) { msg('Služba: ' + r.output, true); setTimeout(function () { loadConfig(); refreshStatus(); }, 2500); });
}
function discover() {
  var b = document.getElementById('discbtn'); b.disabled = true;
  document.getElementById('discres').textContent = 'Hledám (cca 10–20 s)…';
  api('/api/discover').then(function (r) {
    b.disabled = false;
    var known = {}; document.querySelectorAll('#tvtable .f_host').forEach(function (i) { known[i.value.trim()] = 1; });
    var added = 0;
    r.result.forEach(function (t) {
      if (known[t.host]) return;
      addRow({ id: (t.brand + '_' + t.host.split('.').pop()), name: (t.model || t.name || t.brand), brand: t.brand, host: t.host, mac: t.mac });
      added++;
    });
    document.getElementById('discres').textContent = 'Nalezeno: ' + r.result.map(function (t) { return t.brand + ' ' + (t.model || '') + ' (' + t.host + ')'; }).join(', ') +
      (added ? ' – přidáno ' + added + ', nezapomeň uložit.' : '');
  }).catch(function (e) { b.disabled = false; document.getElementById('discres').textContent = e.message; });
}
function loadLog() { api('/api/log?lines=300').then(function (r) { var p = document.getElementById('log'); p.textContent = r.text || ''; p.scrollTop = p.scrollHeight; }); }
function renderHelp() {
  var host = location.hostname, port = CFG.http_port, topic = CFG.mqtt.topic || 'tv2lox', key = CFG.api_key ? '?key=' + CFG.api_key : '';
  document.getElementById('loxhelp').innerHTML =
    '<p><b>Ovládání (virtuální výstup)</b>: adresa <code>http://' + esc(host) + ':' + port + '</code>, příkaz např. ' +
    '<code>/api/cmd/&lt;id&gt;/power/on' + esc(key) + '</code>, <code>/api/cmd/&lt;id&gt;/volume/&lt;v&gt;' + esc(key) + '</code>, ' +
    '<code>/api/cmd/&lt;id&gt;/input/hdmi1</code>, <code>/api/cmd/&lt;id&gt;/key/&lt;KLÁVESA&gt;</code>, <code>/api/cmd/&lt;id&gt;/app/Netflix</code>, ' +
    '<code>/api/cmd/&lt;id&gt;/ambilight_color/&lt;v&gt;</code> (Philips, přímo výstup barevného bloku), <code>/api/cmd/&lt;id&gt;/art/on|off</code> (Samsung The Frame; <code>power/off</code> = vždy dlouhý stisk = úplné vypnutí; <code>art/on</code> TV v případě potřeby probudí přes Wake-on-LAN). Hotové šablony stáhneš u každé TV nahoře (Loxone Config → Virtuální výstupy → Import šablony).</p>' +
    '<p>Příkaz se jen přijme a odpověď přijde hned (<code>"queued":true</code>), TV se ovládá na pozadí a příkazy pro jednu TV jdou po sobě. Případná chyba je ve stavu TV (<code>last_error</code>, topic <code>error</code>). S <code>?wait=1</code> odpověď počká na výsledek.</p>' +
    '<p><b>Stav přes MQTT</b>: topicy <code>' + esc(topic) + '/&lt;id&gt;/power|online|volume|mute|paired|ambilight|app|error</code> (0/1, %), u The Frame navíc <code>artmode</code> (0/1) a <code>mode_num</code> (0 vyp, 1 art, 2 TV), ' +
    'v MQTT Gateway přihlas <code>' + esc(topic) + '/+/+</code>. Příkazy: <code>' + esc(topic) + '/&lt;id&gt;/cmd/&lt;příkaz&gt;</code> s hodnotou v payloadu.</p>' +
    '<p><b>Stav bez MQTT</b>: virtuální HTTP vstup na <code>http://' + esc(host) + ':' + port + '/api/tv/&lt;id&gt;</code> (šablona XML nahoře).</p>';
}
loadConfig().catch(function () {});
refreshStatus(); loadLog(); setTimeout(loadRef, 800);
setInterval(refreshStatus, 10000);
</script>
<?php
LBWeb::lbfooter();
?>
