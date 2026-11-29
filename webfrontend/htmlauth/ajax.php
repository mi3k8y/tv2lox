<?php
// Proxy between the plugin web UI and the local TV2Lox service.
// Paths come from the LoxBerry PHP SDK (LBPCONFIGDIR/LBPBINDIR); fallback = derived from this file's location
// (<LBHOMEDIR>/webfrontend/htmlauth/plugins/<folder>/ajax.php).
@include_once "loxberry_system.php";
$folder = basename(__DIR__);
$lbhome = getenv('LBHOMEDIR') ?: realpath(__DIR__ . '/../../../..');
$cfgdir = defined('LBPCONFIGDIR') ? LBPCONFIGDIR : "$lbhome/config/plugins/$folder";
$bindir = defined('LBPBINDIR') ? LBPBINDIR : "$lbhome/bin/plugins/$folder";
$cfgfile = "$cfgdir/config.json";
$ctl = escapeshellarg("$bindir/tv2lox_ctl.sh");
$envp = 'LBHOMEDIR=' . escapeshellarg($lbhome);
$cfg = @json_decode(@file_get_contents($cfgfile), true) ?: [];
$port = intval($cfg['http_port'] ?? 8077);
$action = $_GET['action'] ?? 'api';

if ($action === 'restart') {
    header('Content-Type: application/json');
    $out = shell_exec("$envp $ctl restart 2>&1");
    echo json_encode(['ok' => true, 'output' => trim((string)$out)]);
    exit;
}
if ($action === 'svcstatus') {
    header('Content-Type: application/json');
    $out = shell_exec("$envp $ctl status 2>&1");
    echo json_encode(['running' => strpos((string)$out, 'running') === 0, 'output' => trim((string)$out)]);
    exit;
}

$path = $_GET['path'] ?? '/api/status';
if (!preg_match('~^/api/[A-Za-z0-9_\-./%:,#?=&]*$~', $path)) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'bad path']);
    exit;
}
$url = "http://127.0.0.1:$port$path";
$method = $_SERVER['REQUEST_METHOD'];
$body = file_get_contents('php://input');
$ctx = stream_context_create(['http' => [
    'method' => $method,
    'header' => "Content-Type: application/json\r\nX-Forwarded-Host: " . $_SERVER['HTTP_HOST'] . "\r\n",
    'content' => $method === 'POST' ? $body : '',
    'timeout' => 90,
    'ignore_errors' => true,
]]);
$resp = @file_get_contents($url, false, $ctx);
if ($resp === false) {
    http_response_code(503);
    header('Content-Type: application/json');
    echo json_encode(['ok' => false, 'error' => 'TV2Lox service not running (port ' . $port . ')']);
    exit;
}
$code = 200;
$ctype = 'application/json';
foreach ($http_response_header as $h) {
    if (preg_match('#^HTTP/\S+\s+(\d+)#', $h, $m)) $code = intval($m[1]);
    if (stripos($h, 'Content-Type:') === 0) $ctype = trim(substr($h, 13));
}
http_response_code($code);
header("Content-Type: $ctype");
if (isset($_GET['download'])) {
    header('Content-Disposition: attachment; filename="' . basename($_GET['download']) . '"');
}
echo $resp;
