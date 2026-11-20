# Generates the M7 test clips. Our own content only (ffmpeg lavfi sources); no third-party assets are used or needed.
#
# Keyed clips: the M4 shape (two soft-edged discs, 14 and 10 pixel ramps) with a known colour, laid over a plain
# screen exactly as  picture = colour * alpha + screen * (1 - alpha)  on the encoded values, then encoded as an ordinary
# opaque VP9 clip (yuv420p). What differs is the colour of the subject, because that is what decides how well a
# per-pixel key can work:
#   keyed_green_neutral.webm   green never differs from the larger of red and blue (greys, yellows, cyans, white):
#                              the keying rule is exact for these
#   keyed_green_warm.webm      the M4 colours (orange / red, green between red and blue): like skin or fire
#   keyed_green_mixed.webm     every hue except green, from red and blue (green far below) to yellow and cyan
#   keyed_blue_warm.webm       the warm colours over a blue screen
#   truth_<neutral|warm|mixed>_f<00|20|40>.png   the subject as straight RGBA, frames 0, 20 and 40, no chroma
#                              subsampling, no codec (the alpha is the same in all three sets)
# The green screen is 20,220,50 and the blue one 30,50,230 (not pure primaries on purpose).
#
# edge_shapes.webm (native_alpha, straight colour): shapes for the edge pass: a hard-edged rectangle with a 1-pixel
# and a 2x2-pixel hole, a disc with a 1.5-pixel edge, a disc with a 12-pixel ramp, isolated specks of 1x1, 2x2 and 3x3
# pixels, lines 1, 2 and 3 pixels thick and a diagonal line. Nothing moves.
#
# Colour is BT.601, limited range (what ffmpeg writes for RGB input). CRF is low (10) so that codec noise stays small
# next to the effects the tests look for. The keyed sidecars are what `alphaclip key` wrote for these clips
# (-Cli <alphaclip.exe> writes them again); edge_shapes.acmeta.json is hand-written. They are committed.
param(
  [string]$Out = $PSScriptRoot,
  [string]$Ffmpeg = 'E:\Tools\ffmpeg-9.0.2-full_build\bin\ffmpeg.exe',
  [string]$Cli = ''
)
$ErrorActionPreference = 'Stop'

$w = 320; $h = 180; $fps = 30; $dur = 2
$base = "nullsrc=s=${w}x${h}:r=${fps}:d=${dur}"

# Alpha: the M4 shape. A big disc (radius 62, 14 px ramp) that orbits, and a small one (radius 22, 10 px ramp).
$d1 = 'clip((62-hypot(X-160-60*sin(2*T),Y-90-18*cos(2*T)))*255/14,0,255)'
$d2 = 'clip((22-hypot(X-70-30*cos(3*T),Y-135))*255/10,0,255)'
$A = "max($d1,$d2)"

# Subject colours (R, G, B in 0..255), defined for the whole frame.
$colors = @{
  neutral = @{ R = '128+100*sin(X/17+3*T)'; B = '128+100*sin((X+Y)/29+T)'
               G = 'max(128+100*sin(X/17+3*T),128+100*sin((X+Y)/29+T))' }
  warm    = @{ R = '210+45*sin(X/17+3*T)'; G = '70+60*sin(Y/23+T)'; B = '40+40*sin((X+Y)/29)' }
  mixed   = @{ R = '128+127*sin(X/31+T)'; B = '128+127*sin(Y/19+2*T)'
               G = 'min(max(128+127*sin(X/31+T),128+127*sin(Y/19+2*T)),128+127*sin((X+2*Y)/37+T))' }
}
$screens = @{ green = @(20, 220, 50); blue = @(30, 50, 230) }

$enc = @('-c:v', 'libvpx-vp9', '-b:v', '0', '-crf', '10', '-g', '30', '-auto-alt-ref', '0', '-lag-in-frames', '0',
         '-deadline', 'good', '-cpu-used', '2', '-threads', '1', '-an')

function Run([string[]]$ffArgs) {
  & $Ffmpeg -hide_banner -loglevel error -y @ffArgs
  if ($LASTEXITCODE -ne 0) { throw "ffmpeg failed: $($ffArgs -join ' ')" }
}

function Keyed([string]$screen, [string]$color) {
  $c = $colors[$color]; $k = $screens[$screen]
  $mix = { param($f, $kv) "(($f)*($A)+$kv*(255-($A)))/255" }
  $filter = "$base,format=gbrp,geq=r='$(& $mix $c.R $k[0])':g='$(& $mix $c.G $k[1])':b='$(& $mix $c.B $k[2])',format=yuv420p[v]"
  Run (@('-lavfi', $filter, '-map', '[v]') + $enc + @('-pix_fmt', 'yuv420p', (Join-Path $Out "keyed_${screen}_${color}.webm")))
}

Keyed 'green' 'neutral'
Keyed 'green' 'warm'
Keyed 'green' 'mixed'
Keyed 'blue' 'warm'

# Ground truth: straight RGBA of frames 0, 20, 40 (the file name carries the frame number).
foreach ($name in $colors.Keys) {
  $c = $colors[$name]
  Run @('-lavfi', "$base,format=gbrp,geq=r='$($c.R)':g='$($c.G)':b='$($c.B)'[c];$base,format=gray,geq=lum='$A'[a];[c][a]alphamerge,format=rgba,select='eq(n,0)+eq(n,20)+eq(n,40)'[v]",
        '-map', '[v]', '-fps_mode', 'passthrough', '-frame_pts', '1', '-pix_fmt', 'rgba', (Join-Path $Out "truth_${name}_f%02d.png"))
}

# The edge shapes: alpha 0 or 255 except for the two discs.
$rect = 'between(X,20,119)*between(Y,20,89)*(1-eq(X,40)*eq(Y,40))*(1-between(X,60,61)*between(Y,40,41))'
$discHard = 'clip((30-hypot(X-200,Y-55))/1.5,0,1)'
$discSoft = 'clip((30-hypot(X-265,Y-125))/12,0,1)'
$specks = 'eq(X,150)*eq(Y,20)+eq(X,160)*eq(Y,24)+between(X,150,151)*between(Y,40,41)+between(X,150,152)*between(Y,60,62)'
$lines = 'between(X,20,119)*eq(Y,110)+between(X,20,119)*between(Y,125,126)+between(X,20,119)*between(Y,140,142)+between(X,140,220)*eq(Y-100,X-140)'
$shapeA = "255*clip(max(max($rect,max($discHard,$discSoft)),$specks+$lines),0,1)"
$shapeColor = "nullsrc=s=${w}x${h}:r=${fps}:d=1,format=gbrp,geq=r='200+40*sin(X/23+2*T)':g='120+50*sin(Y/19)':b='60+40*sin((X+Y)/31)'"
$shapeAlpha = "nullsrc=s=${w}x${h}:r=${fps}:d=1,format=gray,geq=lum='$shapeA'"
Run (@('-lavfi', "${shapeColor}[c];${shapeAlpha}[a];[c][a]alphamerge,format=yuva420p[v]", '-map', '[v]') + $enc +
     @('-pix_fmt', 'yuva420p', '-metadata:s:v:0', 'alpha_mode=1', (Join-Path $Out 'edge_shapes.webm')))

if ($Cli) {
  foreach ($clip in 'keyed_green_neutral', 'keyed_green_warm', 'keyed_green_mixed', 'keyed_blue_warm') {
    & $Cli key (Join-Path $Out "$clip.webm") --no-meta --force
    if ($LASTEXITCODE -ne 0) { throw "alphaclip key failed for $clip" }
  }
}

Get-ChildItem $Out | Where-Object { $_.Extension -in '.webm', '.png' } |
  Select-Object Name, @{n = 'KB'; e = { [math]::Round($_.Length / 1KB, 1) } } | Format-Table -AutoSize
